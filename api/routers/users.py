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

The last-admin check is not a separate read before the write. Each mutating
path writes a shared guard record inside the same transaction and only applies
the change when another active admin exists after that write. SurrealDB
serialises writes to the guard record, so concurrent removals are ordered and
cannot both observe the other admin as still active.
"""

import asyncio
import random
from typing import Any, Dict, List, Optional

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
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.utils.passwords import hash_password

router = APIRouter(prefix="/users", tags=["users"])

# The same seven tables the first-run flow claims. Reusing the tuple keeps the
# deletion reassignment from drifting away from the ownership schema.
_OWNED_TABLES = OWNERLESS_TABLES

# Every admin-removing transaction writes this one record. SurrealDB serialises
# writes to the same record, so a second transaction evaluates the active-admin
# guard only after the first one has committed. That is what makes the check
# and the mutation atomic: two concurrent removals cannot both observe the
# other admin as still active. The record is created lazily by UPSERT and has
# no schema beyond the timestamp.
_ADMIN_GUARD_ID = "admin_guard:singleton"
_USER_ID_PREFIX = "user:"

# SurrealDB reports an optimistic transaction conflict as a result string
# rather than a driver exception. A conflict means another admin mutation won
# the write to the guard record, so retrying re-evaluates the guard against
# the committed state. Other errors are not retried.
_TRANSACTION_CONFLICT_MARKERS = (
    "failed transaction",
    "transaction conflict",
    "read or write conflict",
    "already contains",
    "already exists",
)
_MAX_TRANSACTION_ATTEMPTS = 5


def _is_transaction_conflict(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _TRANSACTION_CONFLICT_MARKERS)


async def _run_admin_transaction(sql: str, params: Dict[str, Any]) -> Any:
    """Run an admin transaction, retrying only retriable conflicts.

    Each attempt is a single, fully-formed transaction, so a retry cannot leave
    a partial mutation behind. The delay grows with the attempt and adds jitter
    so two retrying requests do not collide forever.
    """
    last_error: Optional[RuntimeError] = None
    for attempt in range(_MAX_TRANSACTION_ATTEMPTS):
        try:
            result: Any = await repo_query(sql, params)
            return result
        except RuntimeError as exc:
            if not _is_transaction_conflict(str(exc)):
                raise
            last_error = exc
            if attempt < _MAX_TRANSACTION_ATTEMPTS - 1:
                await asyncio.sleep(0.01 * (attempt + 1) + random.uniform(0, 0.01))
    raise last_error or RuntimeError("Admin transaction failed")


def _require_password_policy(password: str) -> None:
    """Raise a 400 when a replacement password falls outside the policy."""
    if not isinstance(password, str) or not (
        PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH
    ):
        raise InvalidInputError(
            f"Password must be between {PASSWORD_MIN_LENGTH} and "
            f"{PASSWORD_MAX_LENGTH} characters."
        )


async def _load_user_or_404(user_id: str) -> User:
    """Load a user by id, refusing every other table with the same 404.

    ``ObjectModel.get`` is polymorphic: given ``source:abc`` it returns a
    ``Source``. Acting on that object from a user route would delete or mutate
    the wrong row (and, for deletion, skip the table's own cleanup), so the id
    must name a ``user`` record and the loaded object must really be a
    :class:`User` before anything else runs.
    """
    if not user_id.startswith(_USER_ID_PREFIX) or len(user_id) == len(_USER_ID_PREFIX):
        raise HTTPException(status_code=404, detail="User not found")

    try:
        target = await User.get(user_id)
    except NotFoundError:
        raise HTTPException(status_code=404, detail="User not found") from None

    if not isinstance(target, User):
        raise HTTPException(status_code=404, detail="User not found")

    return target


def _update_transaction_sql() -> str:
    """Update a user only when the last active admin would remain.

    The target row is read inside the transaction after the guard record has
    been written, so the decision uses committed state. ``$data`` carries only
    the fields the request actually changes, which keeps ``role`` and
    ``status`` independent.
    """
    statements = [
        "BEGIN TRANSACTION;",
        f"UPSERT {_ADMIN_GUARD_ID} SET touched_at = time::now();",
        "LET $target_row = (SELECT * FROM $user_id);",
        "LET $exists = (array::len($target_row) > 0);",
        "LET $other = (SELECT id FROM user WHERE role = 'admin' "
        "AND status = 'active' AND id != $user_id LIMIT 1);",
        "LET $removing = ($exists = true "
        "AND $target_row[0].role = 'admin' "
        "AND $target_row[0].status = 'active' "
        "AND (($data.role != NONE AND $data.role != 'admin') "
        "OR ($data.status != NONE AND $data.status != 'active')));",
        "LET $allowed = ($exists = true "
        "AND ($removing = false OR array::len($other) > 0));",
        "IF $allowed { UPDATE $user_id MERGE $data; };",
        "RETURN { allowed: $allowed, exists: $exists };",
        "COMMIT TRANSACTION;",
    ]
    return "\n".join(statements)


def _delete_transaction_sql() -> str:
    """Delete a user only when the last active admin would remain.

    Reassigning every owned table before deleting the user record is what keeps
    the new owner able to see the content: deleting first would leave rows
    pointing at a record that no longer exists. Sessions are removed in the
    same transaction so a deleted account cannot keep a live token even if the
    in-process cache fails to drop it. The guard expression is evaluated after
    the guard-record write, which serialises concurrent removals.
    """
    statements = [
        "BEGIN TRANSACTION;",
        f"UPSERT {_ADMIN_GUARD_ID} SET touched_at = time::now();",
        "LET $target_row = (SELECT * FROM $user_id);",
        "LET $exists = (array::len($target_row) > 0);",
        "LET $other = (SELECT id FROM user WHERE role = 'admin' "
        "AND status = 'active' AND id != $user_id LIMIT 1);",
        "LET $removing = ($exists = true "
        "AND $target_row[0].role = 'admin' "
        "AND $target_row[0].status = 'active');",
        "LET $allowed = ($exists = true "
        "AND ($removing = false OR array::len($other) > 0));",
        "IF $allowed {",
        *(
            f"  UPDATE {table} SET owner = $admin_id WHERE owner = $user_id;"
            for table in _OWNED_TABLES
        ),
        "  DELETE session WHERE user = $user_id;",
        "  DELETE $user_id;",
        "};",
        "RETURN { allowed: $allowed, exists: $exists };",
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
    try:
        await user.save()
    except Exception as exc:
        # The explicit has_username() check above is read-then-write: two
        # concurrent creates can both pass it. The unique username index is
        # the real arbiter, so a failed insert that now resolves to an
        # existing username is the same duplicate and gets the same 409.
        try:
            duplicate = await User.has_username(username)
        except Exception:
            duplicate = False
        if duplicate:
            raise HTTPException(
                status_code=409, detail="Username already exists"
            ) from exc
        raise
    return user_response(user)


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    payload: UserUpdate,
    current_user: User = Depends(require_admin),
):
    """Change an account's role and/or status.

    Demoting or disabling the only active administrator is refused with 409 so
    the instance cannot end up without anyone able to administer it. The check
    and the update run in one transaction guarded by a shared record, so
    concurrent removals cannot both pass the check.
    """
    target = await _load_user_or_404(user_id)

    data = payload.model_dump(exclude_none=True)
    if not data:
        raise HTTPException(status_code=400, detail="No fields to update")

    result = await _run_admin_transaction(
        _update_transaction_sql(),
        {
            "user_id": ensure_record_id(target.id or user_id),
            "data": data,
        },
    )
    if not result.get("exists", True):
        raise HTTPException(status_code=404, detail="User not found")
    if not result.get("allowed"):
        raise HTTPException(
            status_code=409,
            detail="Cannot remove the last active administrator",
        )

    if payload.role is not None:
        target.role = payload.role
    if payload.status is not None:
        target.status = payload.status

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
    active administrator is refused with 409 by the same transactional guard
    used for demotion.
    """
    target = await _load_user_or_404(user_id)

    if target.id == current_user.id:
        raise HTTPException(
            status_code=400,
            detail="An administrator cannot delete their own account",
        )

    result = await _run_admin_transaction(
        _delete_transaction_sql(),
        {
            "admin_id": ensure_record_id(current_user.id or ""),
            "user_id": ensure_record_id(target.id or user_id),
        },
    )
    if not result.get("exists", True):
        raise HTTPException(status_code=404, detail="User not found")
    if not result.get("allowed"):
        raise HTTPException(
            status_code=409,
            detail="Cannot remove the last active administrator",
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
    target = await _load_user_or_404(user_id)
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
    target = await _load_user_or_404(user_id)
    revoked = await Session.revoke_for_user(target.id or user_id)
    invalidate_user_sessions(target.id or user_id)
    return {"message": "Sessions revoked", "revoked": revoked}
