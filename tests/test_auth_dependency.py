"""Unit tests for the session-backed authentication dependency."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from api.auth import (
    SESSION_CACHE_TTL_SECONDS,
    clear_session_cache,
    get_current_user,
    invalidate_session,
    invalidate_user_sessions,
    require_admin,
)
from open_notebook.domain.user import Session, User, hash_session_token


def _request(token: str | None = "raw-token") -> Request:
    headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/notebooks",
            "headers": headers,
        }
    )


def _user(status="active", role="member") -> User:
    return User(
        id="user:1",
        username="alice",
        password_hash="h",
        role=role,
        status=status,
    )


def _session(*, expires_at: datetime | None = None) -> Session:
    now = datetime.now(timezone.utc)
    return Session(
        id="session:1",
        user="user:1",
        token_hash="h",
        expires_at=expires_at or now + timedelta(days=1),
        last_seen_at=now,
    )


@pytest.fixture(autouse=True)
def clear_cache():
    clear_session_cache()
    yield
    clear_session_cache()


@pytest.mark.asyncio
async def test_missing_bearer_raises_401():
    with pytest.raises(HTTPException) as exc:
        await get_current_user(_request(None))
    assert exc.value.status_code == 401
    assert exc.value.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_valid_token_returns_user_and_caches_lookup():
    with (
        patch(
            "api.auth.Session.get_by_token", AsyncMock(return_value=_session())
        ) as lookup,
        patch("api.auth.User.get", AsyncMock(return_value=_user())),
    ):
        first = await get_current_user(_request())
        second = await get_current_user(_request())
    assert first.id == second.id == "user:1"
    lookup.assert_awaited_once()


@pytest.mark.asyncio
async def test_cache_is_keyed_by_the_token_digest():
    import api.auth as auth_module

    with (
        patch("api.auth.Session.get_by_token", AsyncMock(return_value=_session())),
        patch("api.auth.User.get", AsyncMock(return_value=_user())),
    ):
        await get_current_user(_request())

    assert "raw-token" not in auth_module._session_cache
    assert hash_session_token("raw-token") in auth_module._session_cache


@pytest.mark.asyncio
async def test_expired_cache_entries_are_pruned_on_lookup():
    import api.auth as auth_module

    with patch.object(
        auth_module,
        "_session_cache",
        {"stale-digest": ("user:1", 0.0), "live-digest": ("user:2", 10**12)},
    ):
        with patch("api.auth.Session.get_by_token", AsyncMock(return_value=None)):
            with pytest.raises(HTTPException):
                await get_current_user(_request())

        assert "stale-digest" not in auth_module._session_cache
        assert "live-digest" in auth_module._session_cache


@pytest.mark.asyncio
async def test_cache_entry_is_bounded_by_the_ttl():
    import api.auth as auth_module

    with (
        patch(
            "api.auth.Session.get_by_token", AsyncMock(return_value=_session())
        ) as lookup,
        patch("api.auth.User.get", AsyncMock(return_value=_user())),
    ):
        await get_current_user(_request())
        key = hash_session_token("raw-token")
        cached_user_id, expiry = auth_module._session_cache[key]
        assert expiry > 0
        assert SESSION_CACHE_TTL_SECONDS == 30

        # Move the cached entry past its deadline: the next call must ask the
        # database again, so a revocation cannot hide behind the cache.
        auth_module._session_cache[key] = (cached_user_id, 0.0)
        await get_current_user(_request())

    assert lookup.await_count == 2


@pytest.mark.asyncio
async def test_cache_never_outlives_the_session():
    import api.auth as auth_module

    soon = _session(expires_at=datetime.now(timezone.utc) + timedelta(seconds=5))
    with (
        patch("api.auth.Session.get_by_token", AsyncMock(return_value=soon)),
        patch("api.auth.User.get", AsyncMock(return_value=_user())),
        patch("api.auth.time.monotonic", return_value=100.0),
    ):
        await get_current_user(_request())

    _, cached_expiry = auth_module._session_cache[hash_session_token("raw-token")]
    assert cached_expiry <= 100.0 + 5.0


@pytest.mark.asyncio
async def test_expired_session_raises_401():
    session = _session(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    with patch("api.auth.Session.get_by_token", AsyncMock(return_value=session)):
        with pytest.raises(HTTPException) as exc:
            await get_current_user(_request())
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_disabled_user_raises_401():
    with (
        patch("api.auth.Session.get_by_token", AsyncMock(return_value=_session())),
        patch("api.auth.User.get", AsyncMock(return_value=_user("disabled"))),
    ):
        with pytest.raises(HTTPException) as exc:
            await get_current_user(_request())
    assert exc.value.status_code == 401


def test_logout_invalidation_clears_cached_token():
    import api.auth as auth_module

    key = hash_session_token("raw-token")
    with patch.object(auth_module, "_session_cache", {key: ("user:1", 10**12)}):
        auth_module.invalidate_session("raw-token")
        assert key not in auth_module._session_cache


def test_user_invalidation_clears_only_that_users_tokens():
    import api.auth as auth_module

    cache = {
        "token-a": ("user:1", 10**12),
        "token-b": ("user:2", 10**12),
        "token-c": ("user:1", 10**12),
    }
    with patch.object(auth_module, "_session_cache", cache):
        invalidate_user_sessions("user:1")
        assert set(auth_module._session_cache) == {"token-b"}


def test_invalidate_session_is_a_noop_for_an_unknown_token():
    invalidate_session("never-cached")
    clear_session_cache()


@pytest.mark.asyncio
async def test_require_admin_returns_an_admin():
    user = _user(role="admin")
    assert await require_admin(user) is user


@pytest.mark.asyncio
async def test_require_admin_rejects_member():
    with pytest.raises(HTTPException) as exc:
        await require_admin(_user())
    assert exc.value.status_code == 403
    assert exc.value.detail == "Admin access required"


def test_protected_router_requires_a_session(no_auth_override):
    from fastapi.testclient import TestClient

    from api.main import app

    assert TestClient(app).get("/api/notebooks").status_code == 401
