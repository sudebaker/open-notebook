"""Bearer-session authentication for the API.

Every data route declares :func:`get_current_user`, which resolves the live
account behind the request's opaque session token. The database stores only
the token's digest, so a leaked row cannot be replayed. Successful lookups are
cached in-process for :data:`SESSION_CACHE_TTL_SECONDS` seconds; logout and
admin revocation drop the affected entries immediately.
"""

import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from open_notebook.domain.user import Session, User, hash_session_token
from open_notebook.exceptions import NotFoundError

_bearer_scheme = HTTPBearer(auto_error=False)

_UNAUTHORIZED_DETAIL = "Not authenticated"
_INVALID_SESSION_DETAIL = "Invalid or expired session"
_ADMIN_REQUIRED_DETAIL = "Admin access required"

# How long a successful token lookup is trusted before the session row is read
# again. Bounded so a session revoked outside this process (logout, admin reset)
# cannot outlive the window; explicit invalidation closes it immediately in the
# process that performed the action.
SESSION_CACHE_TTL_SECONDS: int = 30

# Token digest -> (owning user id, monotonic expiry). Keying by the SHA-256
# digest means the process never holds the bearer token itself, mirroring what
# the database stores: a heap dump exposes no replayable credential.
_session_cache: dict[str, tuple[str, float]] = {}


def _unauthorized(detail: str = _UNAUTHORIZED_DETAIL) -> HTTPException:
    """Build a 401 that advertises the expected authentication scheme."""
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _prune_expired_sessions(now: float) -> None:
    """Remove cache entries whose trust window has elapsed."""
    for digest in [
        digest for digest, (_, expiry) in _session_cache.items() if expiry <= now
    ]:
        _session_cache.pop(digest, None)


def invalidate_session(token: str) -> None:
    """Drop one token from the in-process cache (used on logout/revocation)."""
    _session_cache.pop(hash_session_token(token), None)


def invalidate_user_sessions(user_id: str) -> None:
    """Drop every cached token owned by ``user_id`` (used on account revocation)."""
    for digest in [
        digest
        for digest, (cached_user_id, _) in _session_cache.items()
        if cached_user_id == user_id
    ]:
        _session_cache.pop(digest, None)


def clear_session_cache() -> None:
    """Drop the whole cache. Tests use this to keep cases independent."""
    _session_cache.clear()


async def _active_user(user_id: str) -> User:
    """Load a user and reject a missing or disabled account with the same 401."""
    try:
        user = await User.get(user_id)
    except NotFoundError:
        # The session outlived its account; treat it as an invalid session.
        raise _unauthorized(_INVALID_SESSION_DETAIL) from None

    if user.status != "active":
        raise _unauthorized(_INVALID_SESSION_DETAIL)

    return user


async def get_current_user(request: Request) -> User:
    """Resolve the live account behind the request's Bearer token.

    Unknown, expired, revoked and disabled sessions all answer with the same
    401, so callers cannot tell which condition applied.

    Args:
        request: The incoming request carrying ``Authorization: Bearer …``.

    Returns:
        The active :class:`User` that owns the session.
    """
    credentials: Optional[HTTPAuthorizationCredentials] = await _bearer_scheme(request)
    if credentials is None or not credentials.credentials:
        raise _unauthorized()

    token = credentials.credentials
    token_digest = hash_session_token(token)
    now_monotonic = time.monotonic()
    _prune_expired_sessions(now_monotonic)

    cached = _session_cache.get(token_digest)
    if cached is not None and cached[1] > now_monotonic:
        return await _active_user(cached[0])

    session = await Session.get_by_token(token)
    if session is None:
        raise _unauthorized(_INVALID_SESSION_DETAIL)

    now = datetime.now(timezone.utc)
    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    seconds_until_expiry = (expires_at - now).total_seconds()
    if seconds_until_expiry <= 0:
        raise _unauthorized(_INVALID_SESSION_DETAIL)

    user = await _active_user(session.user)
    await session.touch()

    if user.id:
        # Never cache a token past the session's own expiry, even when that
        # expiry falls inside the normal 30-second window.
        cache_seconds = min(float(SESSION_CACHE_TTL_SECONDS), seconds_until_expiry)
        now_monotonic = time.monotonic()
        _prune_expired_sessions(now_monotonic)
        _session_cache[token_digest] = (user.id, now_monotonic + cache_seconds)

    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    """Require an authenticated admin, answering 403 for a valid member."""
    if user.role != "admin":
        raise HTTPException(status_code=403, detail=_ADMIN_REQUIRED_DETAIL)
    return user
