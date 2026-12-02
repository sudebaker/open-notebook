import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from open_notebook.domain.user import Session, User
from open_notebook.exceptions import NotFoundError
from open_notebook.utils.encryption import get_secret_from_env

_bearer_scheme = HTTPBearer(auto_error=False)

_UNAUTHORIZED_DETAIL = "Not authenticated"
_INVALID_SESSION_DETAIL = "Invalid or expired session"


def _unauthorized(detail: str = _UNAUTHORIZED_DETAIL) -> HTTPException:
    """Build a 401 that advertises the expected authentication scheme."""
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(request: Request) -> User:
    """Resolve the live account behind the request's Bearer token.

    Unknown, expired, revoked and disabled sessions all answer with the same
    401, so callers cannot tell which condition applied. The lookup is not
    cached here; Task 7 adds the short-lived in-process cache.

    Args:
        request: The incoming request carrying ``Authorization: Bearer …``.

    Returns:
        The active :class:`User` that owns the session.
    """
    credentials: Optional[HTTPAuthorizationCredentials] = await _bearer_scheme(request)
    if credentials is None or not credentials.credentials:
        raise _unauthorized()

    session = await Session.get_by_token(credentials.credentials)
    if session is None:
        raise _unauthorized(_INVALID_SESSION_DETAIL)

    expires_at = session.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= datetime.now(timezone.utc):
        raise _unauthorized(_INVALID_SESSION_DETAIL)

    try:
        user = await User.get(session.user)
    except NotFoundError:
        # The session outlived its account; treat it as an invalid session.
        raise _unauthorized(_INVALID_SESSION_DETAIL) from None

    if user.status != "active":
        raise _unauthorized(_INVALID_SESSION_DETAIL)

    return user


def invalidate_session(token: str) -> None:
    """Drop a revoked token from any in-process session cache.

    Task 6 has no cache yet, so this is intentionally a no-op placeholder;
    Task 7 fills it in when it adds the 30-second cache. Keeping the call in
    the logout path now means Task 7 does not have to touch the router.
    """
    return None


class PasswordAuthMiddleware(BaseHTTPMiddleware):
    """
    Middleware to check password authentication for all API requests.
    Auth is fully disabled (no hardcoded default password) if
    OPEN_NOTEBOOK_PASSWORD is not set.
    Supports Docker secrets via OPEN_NOTEBOOK_PASSWORD_FILE.
    """

    def __init__(
        self, app: ASGIApp, excluded_paths: Optional[list[str]] = None
    ) -> None:
        super().__init__(app)
        self.password = get_secret_from_env("OPEN_NOTEBOOK_PASSWORD")
        self.excluded_paths: list[str] = excluded_paths or [
            "/",
            "/health",
            "/docs",
            "/openapi.json",
            "/redoc",
        ]

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        # Skip authentication if no password is set
        if not self.password:
            return await call_next(request)

        # Skip authentication for excluded paths
        if request.url.path in self.excluded_paths:
            return await call_next(request)

        # Skip authentication for CORS preflight requests (OPTIONS)
        if request.method == "OPTIONS":
            return await call_next(request)

        # Check authorization header
        auth_header = request.headers.get("Authorization")

        if not auth_header:
            return JSONResponse(
                status_code=401,
                content={"detail": "Missing authorization header"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Expected format: "Bearer {password}"
        try:
            scheme, credentials = auth_header.split(" ", 1)
            if scheme.lower() != "bearer":
                raise ValueError("Invalid authentication scheme")
        except ValueError:
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid authorization header format"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Check password (constant-time to avoid a timing side-channel)
        if not secrets.compare_digest(
            credentials.encode("latin-1"), self.password.encode("utf-8")
        ):
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid password"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Password is correct, proceed with the request
        response = await call_next(request)
        return response
