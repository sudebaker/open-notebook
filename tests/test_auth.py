"""Tests for bearer-session authentication on protected routes."""

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from api.main import app
from open_notebook.domain.user import Session, User


def _user() -> User:
    return User(
        id="user:1",
        username="alice",
        password_hash="h",
        role="member",
        status="active",
    )


def _session() -> Session:
    now = datetime.now(timezone.utc)
    return Session(
        id="session:1",
        user="user:1",
        token_hash="h",
        expires_at=now + timedelta(days=1),
        last_seen_at=now,
    )


def test_missing_header_401(no_auth_override):
    response = TestClient(app).get("/api/notebooks")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_invalid_scheme_401(no_auth_override):
    response = TestClient(app).get(
        "/api/notebooks", headers={"Authorization": "Basic abc"}
    )
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_valid_bearer_200(no_auth_override):
    with (
        patch("api.auth.Session.get_by_token", AsyncMock(return_value=_session())),
        patch("api.auth.User.get", AsyncMock(return_value=_user())),
    ):
        response = TestClient(app).get(
            "/api/capabilities", headers={"Authorization": "Bearer raw-token"}
        )
    assert response.status_code == 200


def test_revoked_token_401(no_auth_override):
    with patch("api.auth.Session.get_by_token", AsyncMock(return_value=None)):
        response = TestClient(app).get(
            "/api/capabilities", headers={"Authorization": "Bearer revoked-token"}
        )
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
