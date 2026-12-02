"""
Authentication router for Open Notebook API.

Provides first-run setup (``GET /auth/status``, ``POST /auth/setup``), login
and logout, the current-account endpoint and self-service password change.
Sessions are server-side: the raw bearer token is returned exactly once by
setup or login, while the database only stores its digest.
"""

import secrets
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from api.auth import get_current_user, invalidate_session
from api.models import (
    AuthResponse,
    LoginRequest,
    PasswordChangeRequest,
    SetupRequest,
    UserResponse,
    user_response,
)
from api.rate_limit import login_ip_rate_limiter, login_rate_limiter
from api.setup_service import (
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    clear_setup_token,
    create_first_admin,
    get_setup_token,
    validate_credentials,
)
from open_notebook.domain.user import Session, User, normalize_username
from open_notebook.exceptions import InvalidInputError
from open_notebook.utils.passwords import hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

# A real, never-matching PBKDF2 hash with the production cost. Verifying it for
# an unknown username keeps that path as slow as a wrong password, so response
# timing does not reveal which accounts exist. The plaintext is irrelevant.
_DUMMY_PASSWORD_HASH = (
    "pbkdf2v1$600000$d08e9f675cfaf7a761d66983d639088e"
    "$b5293a021487209b38599c2a68ac9fc18d1de255ee1f33efb34a0f98741e6fb5"
)

_INVALID_CREDENTIALS_DETAIL = "Invalid username or password"


def _setup_token_matches(provided: str, expected: str) -> bool:
    """Constant-time comparison that rejects an inactive or non-UTF-8 token."""
    if not expected:
        return False
    try:
        return secrets.compare_digest(
            provided.encode("utf-8"), expected.encode("utf-8")
        )
    except UnicodeError:
        return False


def _client_ip(request: Request) -> str:
    """Best-effort client address used as part of the rate-limit key."""
    return request.client.host if request.client else "unknown"


def _too_many_login_attempts(retry_after: int) -> HTTPException:
    """Build the canonical 429 shared by both login rate-limit buckets."""
    return HTTPException(
        status_code=429,
        detail="Too many login attempts. Try again later.",
        headers={"Retry-After": str(retry_after)},
    )


def _bearer_token(request: Request) -> Optional[str]:
    """Extract the raw token from a ``Authorization: Bearer …`` header."""
    header = request.headers.get("Authorization")
    if not header:
        return None
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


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

    if not _setup_token_matches(payload.token, get_setup_token() or ""):
        raise HTTPException(status_code=403, detail="Invalid setup token")

    try:
        username = validate_credentials(payload.username, payload.password)
    except InvalidInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    user = await create_first_admin(username, payload.password)
    clear_setup_token()
    _, token = await Session.create_for_user(user.id or "")

    return AuthResponse(token=token, user=user_response(user))


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest, request: Request):
    """Exchange a username and password for a new session token.

    Unknown usernames and wrong passwords share the same 401. Repeated failures
    for the same username and client address are rate limited with a 429 and a
    ``Retry-After`` header; a successful login clears that bucket. A second
    bucket keyed on the client address alone caps the work one source can cause
    by rotating usernames, and is checked first.

    PBKDF2 is deliberately expensive, so the per-IP bucket must not be
    bypassable by choosing a new username on every attempt. It is wider than
    the per-account bucket (a shared NAT is a normal deployment), but it is the
    ceiling on sustained login CPU per address.
    """
    username = normalize_username(payload.username)
    client_ip = _client_ip(request)

    # The IP bucket uses the same two-field key shape; the empty username
    # marks it as the address-wide bucket distinct from any account bucket.
    allowed, retry_after = login_ip_rate_limiter.consume(("", client_ip))
    if not allowed:
        raise _too_many_login_attempts(retry_after)

    rate_key = (username, client_ip)
    allowed, retry_after = login_rate_limiter.consume(rate_key)
    if not allowed:
        raise _too_many_login_attempts(retry_after)

    user = await User.get_by_username(username)
    if user is None:
        # Spend the same work as a real password check before failing.
        verify_password(payload.password, _DUMMY_PASSWORD_HASH)
        raise HTTPException(status_code=401, detail=_INVALID_CREDENTIALS_DETAIL)

    if not user.check_password(payload.password):
        raise HTTPException(status_code=401, detail=_INVALID_CREDENTIALS_DETAIL)

    if user.status != "active":
        raise HTTPException(status_code=403, detail="Account is disabled")

    _, token = await Session.create_for_user(
        user.id or "", user_agent=request.headers.get("user-agent")
    )
    login_rate_limiter.reset(rate_key)

    return AuthResponse(token=token, user=user_response(user))


@router.post("/logout")
async def logout(request: Request, current_user: User = Depends(get_current_user)):
    """Revoke only the session presented in this request."""
    token = _bearer_token(request)
    if token is None:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    session = await Session.get_by_token(token)
    if session is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired session",
            headers={"WWW-Authenticate": "Bearer"},
        )

    await session.revoke()
    invalidate_session(token)

    return {"message": "Logged out"}


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    """Return the account behind the request's session."""
    return user_response(current_user)


@router.post("/password")
async def change_password(
    payload: PasswordChangeRequest,
    current_user: User = Depends(get_current_user),
):
    """Change the signed-in account's password after verifying the old one.

    The current session stays valid; other sessions are deliberately left
    alone for a self-service change (an admin reset revokes them separately).
    """
    if not current_user.check_password(payload.current_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    if not (PASSWORD_MIN_LENGTH <= len(payload.new_password) <= PASSWORD_MAX_LENGTH):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Password must be between {PASSWORD_MIN_LENGTH} and "
                f"{PASSWORD_MAX_LENGTH} characters."
            ),
        )

    current_user.password_hash = hash_password(payload.new_password)
    await current_user.save()

    return {"message": "Password changed"}
