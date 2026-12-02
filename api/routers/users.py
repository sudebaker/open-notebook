"""
Administrator user management.

Every route here is administrator-only: an admin may create, update, delete
other accounts and reset their passwords, but gains no visibility into their
content. The routes are registered behind ``get_current_user`` in ``api.main``
and additionally declare :func:`require_admin`, so a signed-in member gets 403
while an anonymous caller gets 401.

Safety rules that keep the instance usable:

* An account cannot delete itself here. Deactivation (``PATCH`` with
  ``status="disabled"``) is the normal way to lose access.
* The last remaining active administrator cannot be deleted, demoted or
  disabled. Those attempts answer 409, matching the repository's conflict
  style (``ConflictError`` also maps to 409), because the instance would
  otherwise lock itself out.
* Deleting an account reassigns every row it owned to the acting administrator
  in a single transaction, so no content is left ownerless or invisible.
* Resetting a password and disabling an account revoke that account's sessions.
"""

from typing import List

from fastapi import APIRouter, Depends, HTTPException

from api.auth import invalidate_user_sessions, require_admin
from api.models import (
    AdminPasswordResetRequest,
    UserCreate,
    UserResponse,
    UserUpdate,
    user_response,
)
from api.setup_service import (
    OWNERLESS_TABLES,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    validate_credentials,
)
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.user import Session, User
from open_notebook.exceptions import InvalidInputError
from open_notebook.utils.passwords import hash_password

router = APIRouter(prefix="/users", tags=["users"])

# The same seven tables the first-run flow claims. Reusing the tuple keeps the
# deletion reassignment from drifting away from the ownership schema.
_OWNED_TABLES = OWNERLESS_TABLES


async def _active_admin_count() -> int:
    """Number of accounts that could still administer the instance."""
    rows = await repo_query(
        "SELECT VALUE count() FROM user "
        "WHERE role = 'admin' AND status = 'active' GROUP ALL"
    )
    return int(rows[0]["count"]) if rows else 0


def _require_password_policy(password: str) -> None:
    """Raise a 400 when a replacement password falls outside the policy."""
    if not isinstance(password, str) or not (
        PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH
    ):
        raise InvalidInputError(
            f"Password must be between {PASSWORD_MIN_LENGTH} and "
            f"{PASSWORD_MAX_LENGTH} characters."
        )


def _delete_transaction_sql() -> str:
    """One transaction that reassigns content and removes the account.

    Reassigning every owned table before deleting the user record is what keeps
    the new owner able to see the content: deleting first would leave rows
    pointing at a record that no longer exists. Sessions are removed in the
    same transaction so a deleted account cannot keep a live token even if the
    in-process cache fails to drop it.
    """
    statements = [
        "BEGIN TRANSACTION;",
        *(
            f"UPDATE {table} SET owner = $admin_id WHERE owner = $user_id;"
            for table in _OWNED_TABLES
        ),
        "DELETE session WHERE user = $user_id;",
        "DELETE $user_id;",
        "COMMIT TRANSACTION;",
    ]
    return "\n".join(statements)


@router.get("", response_model=List[UserResponse])
async def list_users(current_user: User = Depends(require_admin)):
    """List every account. Passwords and hashes are never exposed."""
    users = await User.get_all(order_by="username asc")
    return [user_response(user) for user in users]


@router.post("", response_model=UserResponse, status_code=201)
async def create_user(payload: UserCreate, current_user: User = Depends(require_admin)):
    """Create an account from an administrator-supplied username and password."""
    username = validate_credentials(payload.username, payload.password)

    if await User.has_username(username):
        raise HTTPException(status_code=409, detail="Username already exists")

    user = User(
        username=username,
        password_hash=hash_password(payload.password),
        role=payload.role,
        status="active",
    )
    await user.save()
    return user_response(user)


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    payload: UserUpdate,
    current_user: User = Depends(require_admin),
):
    """Change an account's role and/or status.

    Demoting or disabling the only active administrator is refused with 409 so
    the instance cannot end up without anyone able to administer it.
    """
    target = await User.get(user_id)

    if payload.role is None and payload.status is None:
        raise HTTPException(status_code=400, detail="No fields to update")

    would_stop_being_active_admin = (
        target.role == "admin"
        and target.status == "active"
        and (
            (payload.role is not None and payload.role != "admin")
            or (payload.status is not None and payload.status != "active")
        )
    )
    if would_stop_being_active_admin and await _active_admin_count() <= 1:
        raise HTTPException(
            status_code=409,
            detail="Cannot remove the last active administrator",
        )

    if payload.role is not None:
        target.role = payload.role
    if payload.status is not None:
        target.status = payload.status
    await target.save()

    if payload.status == "disabled" and target.id:
        # Disabling is a revocation: drop both the database sessions and the
        # in-process cache, so re-enabling later cannot resurrect old tokens.
        await Session.revoke_for_user(target.id)
        invalidate_user_sessions(target.id)

    return user_response(target)


@router.delete("/{user_id}")
async def delete_user(user_id: str, current_user: User = Depends(require_admin)):
    """Delete an account, reassigning its content to the acting administrator.

    An administrator may not delete their own account through this endpoint
    (400); deactivation is the normal path for losing access. Deleting the last
    active administrator is refused with 409.
    """
    target = await User.get(user_id)

    if target.id == current_user.id:
        raise HTTPException(
            status_code=400,
            detail="An administrator cannot delete their own account",
        )

    if (
        target.role == "admin"
        and target.status == "active"
        and await _active_admin_count() <= 1
    ):
        raise HTTPException(
            status_code=409,
            detail="Cannot remove the last active administrator",
        )

    await repo_query(
        _delete_transaction_sql(),
        {
            "admin_id": ensure_record_id(current_user.id or ""),
            "user_id": ensure_record_id(target.id or ""),
        },
    )

    if target.id:
        invalidate_user_sessions(target.id)

    return {
        "message": "User deleted successfully",
        "reassigned_to": current_user.id,
    }


@router.post("/{user_id}/reset-password")
async def reset_password(
    user_id: str,
    payload: AdminPasswordResetRequest,
    current_user: User = Depends(require_admin),
):
    """Replace an account's password and revoke every existing session."""
    target = await User.get(user_id)
    _require_password_policy(payload.new_password)

    target.password_hash = hash_password(payload.new_password)
    await target.save()

    if target.id:
        await Session.revoke_for_user(target.id)
        invalidate_user_sessions(target.id)

    return {"message": "Password reset successfully"}


@router.post("/{user_id}/revoke-sessions")
async def revoke_sessions(user_id: str, current_user: User = Depends(require_admin)):
    """Revoke every session belonging to an account and report the count."""
    revoked = await Session.revoke_for_user(user_id)
    invalidate_user_sessions(user_id)
    return {"message": "Sessions revoked", "revoked": revoked}
