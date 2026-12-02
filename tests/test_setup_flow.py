from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.user import User


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.mark.asyncio
async def test_initialize_first_run_logs_token_when_no_users(monkeypatch):
    from api import setup_service

    monkeypatch.setattr(User, "has_any", AsyncMock(return_value=False))
    monkeypatch.delenv("OPEN_NOTEBOOK_ADMIN_USER", raising=False)
    monkeypatch.delenv("OPEN_NOTEBOOK_ADMIN_PASSWORD", raising=False)
    setup_service.clear_setup_token()

    with patch.object(setup_service.logger, "warning") as warning:
        await setup_service.initialize_first_run()

    token = setup_service.get_setup_token()
    assert token and len(token) >= 48
    assert token in warning.call_args.args[0]


@pytest.mark.asyncio
async def test_initialize_first_run_creates_env_admin_when_configured(monkeypatch):
    from api import setup_service

    monkeypatch.setattr(User, "has_any", AsyncMock(return_value=False))
    monkeypatch.setenv("OPEN_NOTEBOOK_ADMIN_USER", "admin")
    monkeypatch.setenv("OPEN_NOTEBOOK_ADMIN_PASSWORD", "secret-pass")
    created = User(id="user:1", username="admin", password_hash="h", role="admin")
    with patch.object(
        setup_service, "create_first_admin", AsyncMock(return_value=created)
    ) as make:
        await setup_service.initialize_first_run()
    make.assert_awaited_once_with("admin", "secret-pass")


def test_status_reports_needs_setup(client):
    with patch("api.routers.auth.User.has_any", AsyncMock(return_value=True)):
        assert client.get("/api/auth/status").json() == {"needs_setup": False}
    with patch("api.routers.auth.User.has_any", AsyncMock(return_value=False)):
        assert client.get("/api/auth/status").json() == {"needs_setup": True}


def test_setup_rejects_wrong_token(client):
    with patch("api.routers.auth.get_setup_token", return_value="right"):
        response = client.post(
            "/api/auth/setup",
            json={"token": "wrong", "username": "admin", "password": "secret-pass"},
        )
    assert response.status_code == 403


def test_setup_conflicts_when_a_user_exists(client):
    with patch("api.routers.auth.User.has_any", AsyncMock(return_value=True)):
        response = client.post(
            "/api/auth/setup",
            json={"token": "any", "username": "admin", "password": "secret-pass"},
        )
    assert response.status_code == 409


def test_setup_returns_auth_response(client):
    user = User(id="user:1", username="admin", password_hash="h", role="admin")
    with (
        patch("api.routers.auth.get_setup_token", return_value="tok"),
        patch("api.routers.auth.create_first_admin", AsyncMock(return_value=user)),
        patch(
            "api.routers.auth.Session.create_for_user",
            AsyncMock(return_value=(MagicMock(), "raw-token")),
        ),
    ):
        response = client.post(
            "/api/auth/setup",
            json={"token": "tok", "username": "admin", "password": "secret-pass"},
        )
    assert response.status_code == 201
    assert response.json()["token"] == "raw-token"
    assert response.json()["user"]["role"] == "admin"


@pytest.mark.asyncio
async def test_claim_ownerless_content_updates_all_content_tables():
    from api import setup_service

    connection = MagicMock()
    connection.query = AsyncMock()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=connection)
    cm.__aexit__ = AsyncMock(return_value=None)

    with patch.object(setup_service, "db_connection", return_value=cm):
        await setup_service.claim_ownerless_content("user:1")

    sql = connection.query.await_args.args[0]
    assert sql.startswith("BEGIN TRANSACTION;")
    for table in (
        "notebook",
        "source",
        "note",
        "source_insight",
        "chat_session",
        "research_candidate",
        "episode",
    ):
        assert f"UPDATE {table} SET owner = $admin_id WHERE owner = NONE;" in sql
    assert sql.rstrip().endswith("COMMIT TRANSACTION;")
