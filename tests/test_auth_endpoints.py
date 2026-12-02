from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from api.auth import get_current_user
from api.rate_limit import (
    LOGIN_IP_RATE_LIMIT_CAPACITY,
    TokenBucket,
    login_ip_rate_limiter,
    login_rate_limiter,
)
from open_notebook.domain.user import Session, User
from open_notebook.utils.passwords import hash_password


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.fixture
def default_user():
    return User(
        id="user:test",
        username="test-user",
        password_hash="pbkdf2v1$1$00$00",
        role="admin",
        status="active",
    )


@pytest.fixture(autouse=True)
def auth_override(default_user):
    from api.auth import get_current_user
    from api.main import app

    app.dependency_overrides[get_current_user] = lambda: default_user
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(autouse=True)
def reset_login_limiter():
    login_rate_limiter.clear()
    login_ip_rate_limiter.clear()
    yield
    login_rate_limiter.clear()
    login_ip_rate_limiter.clear()


def _user(password="pw") -> User:
    return User(
        id="user:1",
        username="alice",
        password_hash=hash_password(password, iterations=1),
        role="admin",
        status="active",
    )


def test_login_returns_token_and_user(client):
    with (
        patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=_user())),
        patch(
            "api.routers.auth.Session.create_for_user",
            AsyncMock(return_value=(MagicMock(), "raw-token")),
        ),
    ):
        response = client.post(
            "/api/auth/login", json={"username": " ALICE ", "password": "pw"}
        )
    assert response.status_code == 200
    assert response.json()["token"] == "raw-token"
    assert response.json()["user"] == {
        "id": "user:1",
        "username": "alice",
        "role": "admin",
        "status": "active",
        "created": None,
    }


def test_login_rejects_wrong_password_with_401(client):
    with patch(
        "api.routers.auth.User.get_by_username", AsyncMock(return_value=_user())
    ):
        response = client.post(
            "/api/auth/login", json={"username": "alice", "password": "wrong"}
        )
    assert response.status_code == 401


def test_login_rejects_unknown_user_with_the_same_401(client):
    with patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=None)):
        unknown = client.post(
            "/api/auth/login", json={"username": "nobody", "password": "wrong"}
        )
    with patch(
        "api.routers.auth.User.get_by_username", AsyncMock(return_value=_user())
    ):
        wrong = client.post(
            "/api/auth/login", json={"username": "alice", "password": "wrong"}
        )
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["detail"] == wrong.json()["detail"]


def test_login_rejects_disabled_user_with_403(client):
    user = _user()
    user.status = "disabled"
    with patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=user)):
        response = client.post(
            "/api/auth/login", json={"username": "alice", "password": "pw"}
        )
    assert response.status_code == 403


def test_login_rate_limits_after_five_failures(client):
    with patch(
        "api.routers.auth.User.get_by_username", AsyncMock(return_value=_user())
    ):
        for _ in range(5):
            assert (
                client.post(
                    "/api/auth/login", json={"username": "alice", "password": "wrong"}
                ).status_code
                == 401
            )
        response = client.post(
            "/api/auth/login", json={"username": "alice", "password": "wrong"}
        )
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) >= 1


def test_login_success_resets_the_bucket(client):
    user = _user()
    with patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=user)):
        for _ in range(4):
            assert (
                client.post(
                    "/api/auth/login", json={"username": "alice", "password": "wrong"}
                ).status_code
                == 401
            )
        with patch(
            "api.routers.auth.Session.create_for_user",
            AsyncMock(return_value=(MagicMock(), "raw-token")),
        ):
            assert (
                client.post(
                    "/api/auth/login", json={"username": "alice", "password": "pw"}
                ).status_code
                == 200
            )
        for _ in range(5):
            assert (
                client.post(
                    "/api/auth/login", json={"username": "alice", "password": "wrong"}
                ).status_code
                == 401
            )
        assert (
            client.post(
                "/api/auth/login", json={"username": "alice", "password": "wrong"}
            ).status_code
            == 429
        )


def test_rotating_usernames_from_one_address_hit_the_ip_bucket(client):
    """Fresh username buckets cannot bypass the per-IP ceiling."""
    with (
        patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=None)),
        patch("api.routers.auth.verify_password", return_value=False),
    ):
        for attempt in range(LOGIN_IP_RATE_LIMIT_CAPACITY):
            response = client.post(
                "/api/auth/login",
                json={"username": f"rotating-{attempt}", "password": "wrong"},
            )
            assert response.status_code == 401

        blocked = client.post(
            "/api/auth/login", json={"username": "fresh-name", "password": "wrong"}
        )

    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1


def test_ip_bucket_does_not_affect_a_different_address(client):
    """Exhausting one address must leave another address's attempts alone."""
    current = {"ip": "192.0.2.10"}

    def client_ip(_request):
        return current["ip"]

    with (
        patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=None)),
        patch("api.routers.auth.verify_password", return_value=False),
        patch("api.routers.auth._client_ip", side_effect=client_ip),
    ):
        for attempt in range(LOGIN_IP_RATE_LIMIT_CAPACITY):
            assert (
                client.post(
                    "/api/auth/login",
                    json={"username": f"same-ip-{attempt}", "password": "wrong"},
                ).status_code
                == 401
            )

        current["ip"] = "192.0.2.11"
        other = client.post(
            "/api/auth/login", json={"username": "other-ip", "password": "wrong"}
        )

        current["ip"] = "192.0.2.10"
        exhausted = client.post(
            "/api/auth/login", json={"username": "back-again", "password": "wrong"}
        )

    assert other.status_code == 401
    assert exhausted.status_code == 429


def test_logout_revokes_the_session(client, default_user):
    session = MagicMock(id="session:1")
    session.revoke = AsyncMock()
    with patch(
        "api.routers.auth.Session.get_by_token", AsyncMock(return_value=session)
    ):
        response = client.post(
            "/api/auth/logout", headers={"Authorization": "Bearer raw-token"}
        )
    assert response.status_code == 200
    session.revoke.assert_awaited_once()


def test_me_returns_the_current_user(client, default_user):
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json()["username"] == default_user.username


def test_password_change_verifies_current_and_saves_new_hash(client, default_user):
    default_user.password_hash = hash_password("old", iterations=1)
    with patch.object(User, "save", AsyncMock()) as save:
        response = client.post(
            "/api/auth/password",
            json={"current_password": "old", "new_password": "new-secret"},
        )
    assert response.status_code == 200
    assert default_user.password_hash.startswith("pbkdf2v1$600000$")
    save.assert_awaited_once()


def test_password_change_rejects_wrong_current_password(client, default_user):
    default_user.password_hash = hash_password("old", iterations=1)
    with patch.object(User, "save", AsyncMock()) as save:
        response = client.post(
            "/api/auth/password",
            json={"current_password": "nope", "new_password": "new-secret"},
        )
    assert response.status_code == 400
    assert default_user.check_password("old")
    save.assert_not_awaited()


def test_password_change_rejects_short_new_password(client, default_user):
    default_user.password_hash = hash_password("old", iterations=1)
    with patch.object(User, "save", AsyncMock()) as save:
        response = client.post(
            "/api/auth/password",
            json={"current_password": "old", "new_password": "short"},
        )
    assert response.status_code == 400
    assert default_user.check_password("old")
    save.assert_not_awaited()


def _request(token: str | None = "raw-token") -> Request:
    headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/auth/me",
            "headers": headers,
        }
    )


def _session(*, expires_at: datetime) -> Session:
    return Session(
        id="session:1",
        user="user:1",
        token_hash="h",
        expires_at=expires_at,
        last_seen_at=datetime.now(timezone.utc),
    )


@pytest.mark.asyncio
async def test_get_current_user_rejects_a_missing_token():
    with pytest.raises(HTTPException) as exc:
        await get_current_user(_request(None))
    assert exc.value.status_code == 401
    assert exc.value.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_get_current_user_rejects_an_unknown_session():
    with patch("api.auth.Session.get_by_token", AsyncMock(return_value=None)):
        with pytest.raises(HTTPException) as exc:
            await get_current_user(_request())
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_rejects_an_expired_session():
    session = _session(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
    with patch("api.auth.Session.get_by_token", AsyncMock(return_value=session)):
        with pytest.raises(HTTPException) as exc:
            await get_current_user(_request())
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_rejects_a_disabled_account():
    session = _session(expires_at=datetime.now(timezone.utc) + timedelta(days=1))
    user = User(
        id="user:1",
        username="alice",
        password_hash="h",
        role="member",
        status="disabled",
    )
    with (
        patch("api.auth.Session.get_by_token", AsyncMock(return_value=session)),
        patch("api.auth.User.get", AsyncMock(return_value=user)),
    ):
        with pytest.raises(HTTPException) as exc:
            await get_current_user(_request())
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_get_current_user_returns_an_active_account():
    session = _session(expires_at=datetime.now(timezone.utc) + timedelta(days=1))
    user = User(id="user:1", username="alice", password_hash="h", role="member")
    with (
        patch("api.auth.Session.get_by_token", AsyncMock(return_value=session)),
        patch("api.auth.User.get", AsyncMock(return_value=user)),
    ):
        current = await get_current_user(_request())
    assert current.username == "alice"


def test_token_bucket_refills_one_token_every_thirty_seconds():
    bucket = TokenBucket(updated_at=100.0)
    for _ in range(5):
        assert bucket.consume(100.0) == (True, 0)

    allowed, retry_after = bucket.consume(100.0)
    assert allowed is False
    assert retry_after == 30
    assert bucket.consume(130.0)[0] is True
