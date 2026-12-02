import asyncio
import contextlib
import os
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from surrealdb import AsyncSurreal

from open_notebook.domain.user import User

MIGRATIONS_DIR = (
    Path(__file__).resolve().parent.parent / "open_notebook/database/migrations"
)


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


@pytest.mark.asyncio
async def test_create_first_admin_is_atomic_under_concurrent_setups(monkeypatch):
    """Two simultaneous setups with different usernames produce exactly one admin.

    Uses a fresh namespace/database on the configured SurrealDB server so the
    setup guard starts empty and the test cannot disturb other suites. Skips
    when no server is reachable (for example in CI, which runs pytest without
    a SurrealDB service).
    """
    from api import setup_service
    from open_notebook.database.repository import (
        db_connection,
        ensure_record_id,
        get_database_password,
        get_database_url,
    )
    from open_notebook.exceptions import ConflictError

    if not os.getenv("SURREAL_URL"):
        pytest.skip("SURREAL_URL is not configured for a live SurrealDB test")

    namespace = f"setup_test_{uuid.uuid4().hex}"
    database = f"setup_test_{uuid.uuid4().hex}"

    async def open_database() -> Any:
        connection = AsyncSurreal(get_database_url())
        await connection.signin(
            {
                "username": os.environ.get("SURREAL_USER"),
                "password": get_database_password(),
            }
        )
        await connection.use(namespace, database)
        return connection

    try:
        database_connection = await open_database()
    except Exception as exc:  # pragma: no cover - depends on the test host
        pytest.skip(f"SurrealDB is not reachable: {exc}")

    try:
        for migration in ("31.surrealql", "32.surrealql"):
            result = await database_connection.query(
                (MIGRATIONS_DIR / migration).read_text(), {}
            )
            assert not isinstance(result, str), result
        result = await database_connection.query(
            "CREATE notebook:seed CONTENT { title: 'seed', owner: NONE };", {}
        )
        assert not isinstance(result, str), result
        await database_connection.close()

        # setup_service.db_connection() reads these at call time.
        monkeypatch.setenv("SURREAL_NAMESPACE", namespace)
        monkeypatch.setenv("SURREAL_DATABASE", database)

        results = await asyncio.gather(
            setup_service.create_first_admin("alice", "password-one"),
            setup_service.create_first_admin("bob", "password-two"),
            return_exceptions=True,
        )

        winners = [result for result in results if isinstance(result, User)]
        conflicts = [result for result in results if isinstance(result, ConflictError)]
        assert len(winners) == 1, results
        assert len(conflicts) == 1, results
        winner = winners[0]

        async with db_connection() as connection:
            users = await connection.query("SELECT * FROM user;", {})
            guards = await connection.query("SELECT * FROM setup_guard;", {})
            seeded = await connection.query(
                "SELECT owner FROM notebook WHERE id = $id;",
                {"id": ensure_record_id("notebook:seed")},
            )

        # The loser rolled back completely: one user, one guard, and the
        # ownerless seed row belongs to the winner.
        assert len(users) == 1
        assert users[0]["username"] == winner.username
        assert str(users[0]["id"]) == winner.id
        assert len(guards) == 1
        assert len(seeded) == 1
        assert str(seeded[0]["owner"]) == winner.id
    finally:
        with contextlib.suppress(Exception):
            cleanup = await open_database()
            await cleanup.query(f"REMOVE DATABASE IF EXISTS {database};", {})
            await cleanup.close()
