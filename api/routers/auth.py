"""
Authentication router for Open Notebook API.

Provides the first-run setup flow: ``GET /auth/status`` reports whether an
account still needs to be created, and ``POST /auth/setup`` creates the first
admin from the one-time token and returns a live session.
"""

import secrets

from fastapi import APIRouter, HTTPException

from api.models import AuthResponse, SetupRequest, UserResponse
from api.setup_service import (
    clear_setup_token,
    create_first_admin,
    get_setup_token,
    validate_credentials,
)
from open_notebook.domain.user import Session, User
from open_notebook.exceptions import InvalidInputError

router = APIRouter(prefix="/auth", tags=["auth"])


def _user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id or "",
        username=user.username,
        role=user.role,
        status=user.status,
        created=user.created.isoformat() if user.created else None,
    )


@router.get("/status")
async def get_auth_status():
    """Report whether the installation still needs its first account."""
    return {"needs_setup": not await User.has_any()}


@router.post("/setup", response_model=AuthResponse, status_code=201)
async def setup_first_admin(payload: SetupRequest):
    """Create the first admin from the one-time setup token.

    Fails closed: 409 once any account exists, 403 when the token is wrong,
    and 400 when the credentials do not satisfy the account policy.
    """
    if await User.has_any():
        raise HTTPException(status_code=409, detail="Setup already completed")

    expected_token = get_setup_token() or ""
    if not secrets.compare_digest(payload.token, expected_token):
        raise HTTPException(status_code=403, detail="Invalid setup token")

    try:
        username = validate_credentials(payload.username, payload.password)
    except InvalidInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    user = await create_first_admin(username, payload.password)
    clear_setup_token()
    _, token = await Session.create_for_user(user.id or "")

    return AuthResponse(token=token, user=_user_response(user))
