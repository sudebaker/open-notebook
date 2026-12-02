"""Administrator user management: authorization, safety rules and deletion.

The routes are administrator-only. These tests pin the safety rules that keep
an instance usable (no self-deletion, no last active admin removed) and the
ownership contract that deleting an account reassigns its content instead of
leaving rows nobody can see. They also pin the public API surface so a later
router cannot be registered without authentication by accident.
"""

import asyncio
import os
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api.models import UserUpdate
from api.routers import users as users_module
from api.routers.users import delete_user, update_user
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.user import User


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def _user(uid="user:1", role="member", status="active"):
    return User(
        id=uid,
        username=uid.split(":")[1],
        password_hash="h",
        role=role,
        status=status,
    )


# ---------------------------------------------------------------------------
# Listing and creation
# ---------------------------------------------------------------------------


def test_admin_lists_users(client, default_user):
    with patch("api.routers.users.User.get_all", AsyncMock(return_value=[_user()])):
        response = client.get("/api/users")
    assert response.status_code == 200
    assert response.json()[0]["username"] == "1"
    assert "password_hash" not in response.json()[0]


def test_member_cannot_list_users(client, auth_as, member_user):
    auth_as(member_user)
    assert client.get("/api/users").status_code == 403


def test_users_router_requires_a_session(client, no_auth_override):
    assert client.get("/api/users").status_code == 401


def test_admin_creates_user(client):
    with (
        patch("api.routers.users.User.has_username", AsyncMock(return_value=False)),
        patch.object(User, "save", AsyncMock()),
    ):
        response = client.post(
            "/api/users",
            json={"username": "Bob", "password": "secret-pass", "role": "member"},
        )
    assert response.status_code == 201
    assert response.json()["username"] == "bob"
    assert response.json()["role"] == "member"
    assert response.json()["status"] == "active"


def test_duplicate_username_returns_409(client):
    with patch("api.routers.users.User.has_username", AsyncMock(return_value=True)):
        response = client.post(
            "/api/users",
            json={"username": "bob", "password": "secret-pass", "role": "member"},
        )
    assert response.status_code == 409


def test_invalid_username_returns_400(client):
    response = client.post(
        "/api/users",
        json={"username": "no", "password": "secret-pass", "role": "member"},
    )
    assert response.status_code == 400


def test_short_password_returns_400(client):
    response = client.post(
        "/api/users",
        json={"username": "bob", "password": "short", "role": "member"},
    )
    assert response.status_code == 400


def test_concurrent_duplicate_create_returns_409(client):
    """The unique index can win the race after has_username() returned False."""
    with (
        patch(
            "api.routers.users.User.has_username",
            AsyncMock(side_effect=[False, True]),
        ),
        patch.object(
            User, "save", AsyncMock(side_effect=RuntimeError("duplicate username"))
        ),
    ):
        response = client.post(
            "/api/users",
            json={"username": "bob", "password": "secret-pass", "role": "member"},
        )
    assert response.status_code == 409
    assert response.json()["detail"] == "Username already exists"


# ---------------------------------------------------------------------------
# Updates and password reset
# ---------------------------------------------------------------------------


def test_admin_disables_and_resets_password(client):
    target = _user()
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch.object(User, "save", AsyncMock()),
        patch(
            "api.routers.users.repo_query", AsyncMock(return_value={"allowed": True})
        ),
        patch("api.routers.users.Session.revoke_for_user", AsyncMock(return_value=1)),
        patch("api.routers.users.invalidate_user_sessions") as invalidate,
    ):
        assert (
            client.patch("/api/users/user:1", json={"status": "disabled"}).status_code
            == 200
        )
        assert target.status == "disabled"
        assert (
            client.post(
                "/api/users/user:1/reset-password",
                json={"new_password": "new-secret"},
            ).status_code
            == 200
        )
    assert target.password_hash.startswith("pbkdf2v1$600000$")
    invalidate.assert_called()


def test_disabling_a_user_revokes_its_sessions(client):
    target = _user()
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch.object(User, "save", AsyncMock()),
        patch(
            "api.routers.users.repo_query", AsyncMock(return_value={"allowed": True})
        ),
        patch(
            "api.routers.users.Session.revoke_for_user", AsyncMock(return_value=2)
        ) as revoke,
        patch("api.routers.users.invalidate_user_sessions") as invalidate,
    ):
        response = client.patch("/api/users/user:1", json={"status": "disabled"})
    assert response.status_code == 200
    revoke.assert_awaited_once_with("user:1")
    invalidate.assert_called_once_with("user:1")


def test_reset_password_revokes_sessions(client):
    target = _user()
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch.object(User, "save", AsyncMock()),
        patch(
            "api.routers.users.Session.revoke_for_user", AsyncMock(return_value=2)
        ) as revoke,
        patch("api.routers.users.invalidate_user_sessions") as invalidate,
    ):
        response = client.post(
            "/api/users/user:1/reset-password",
            json={"new_password": "new-secret"},
        )
    assert response.status_code == 200
    assert target.password_hash.startswith("pbkdf2v1$600000$")
    revoke.assert_awaited_once_with("user:1")
    invalidate.assert_called_once_with("user:1")


def test_reset_password_rejects_a_short_password(client):
    with patch("api.routers.users.User.get", AsyncMock(return_value=_user())):
        response = client.post(
            "/api/users/user:1/reset-password", json={"new_password": "short"}
        )
    assert response.status_code == 400


def test_cannot_demote_the_last_active_admin(client):
    target = _user(role="admin", status="active")
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch(
            "api.routers.users.repo_query", AsyncMock(return_value={"allowed": False})
        ),
    ):
        response = client.patch("/api/users/user:1", json={"role": "member"})
    assert response.status_code == 409
    assert target.role == "admin"


def test_can_demote_an_admin_when_another_remains(client):
    target = _user(role="admin", status="active")
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch(
            "api.routers.users.repo_query", AsyncMock(return_value={"allowed": True})
        ),
    ):
        response = client.patch("/api/users/user:1", json={"role": "member"})
    assert response.status_code == 200
    assert target.role == "member"


def test_cannot_disable_the_last_active_admin(client):
    target = _user(role="admin", status="active")
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch(
            "api.routers.users.repo_query", AsyncMock(return_value={"allowed": False})
        ),
    ):
        response = client.patch("/api/users/user:1", json={"status": "disabled"})
    assert response.status_code == 409
    assert target.status == "active"


def test_patch_vanished_target_returns_404(client):
    target = _user()
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch(
            "api.routers.users.repo_query",
            AsyncMock(return_value={"allowed": False, "exists": False}),
        ),
    ):
        response = client.patch("/api/users/user:1", json={"role": "member"})
    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


def test_delete_vanished_target_returns_404(client):
    target = _user()
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch("api.routers.users.invalidate_user_sessions"),
        patch(
            "api.routers.users.repo_query",
            AsyncMock(return_value={"allowed": False, "exists": False}),
        ),
    ):
        response = client.delete("/api/users/user:1")
    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


# ---------------------------------------------------------------------------
# Session revocation endpoint
# ---------------------------------------------------------------------------


def test_revoke_sessions_returns_count(client):
    target = _user()
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch("api.routers.users.Session.revoke_for_user", AsyncMock(return_value=3)),
        patch("api.routers.users.invalidate_user_sessions") as invalidate,
    ):
        response = client.post("/api/users/user:1/revoke-sessions")
    assert response.json() == {"message": "Sessions revoked", "revoked": 3}
    invalidate.assert_called_once_with("user:1")


# ---------------------------------------------------------------------------
# Deletion
# ---------------------------------------------------------------------------


def test_delete_user_reassigns_content_and_deletes_sessions(client, default_user):
    target = _user()
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch("api.routers.users.Session.revoke_for_user", AsyncMock(return_value=0)),
        patch("api.routers.users.invalidate_user_sessions"),
        patch(
            "api.routers.users.repo_query", AsyncMock(return_value={"allowed": True})
        ) as query,
    ):
        response = client.delete("/api/users/user:1")
    assert response.status_code == 200
    assert response.json() == {
        "message": "User deleted successfully",
        "reassigned_to": default_user.id,
    }
    sql = "\n".join(call.args[0] for call in query.await_args_list)
    for table in (
        "notebook",
        "source",
        "note",
        "source_insight",
        "chat_session",
        "research_candidate",
        "episode",
    ):
        assert f"UPDATE {table} SET owner = $admin_id WHERE owner = $user_id" in sql
    assert "DELETE session WHERE user = $user_id" in sql
    assert "DELETE $user_id" in sql
    assert "BEGIN TRANSACTION" in sql
    assert "UPSERT admin_guard:singleton" in sql
    assert "COMMIT TRANSACTION" in sql
    # The reassignment, session cleanup and account removal are one statement
    # so SurrealDB applies them all or none of them.
    assert query.await_count == 1


def test_delete_user_reassigns_to_the_acting_admin(client, default_user):
    target = _user()
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch("api.routers.users.invalidate_user_sessions"),
        patch(
            "api.routers.users.repo_query", AsyncMock(return_value={"allowed": True})
        ) as query,
    ):
        client.delete("/api/users/user:1")
    await_args = query.await_args
    assert await_args is not None
    params = await_args.args[1]
    assert params["admin_id"] == ensure_record_id(default_user.id or "")
    assert params["user_id"] == ensure_record_id("user:1")


def test_admin_cannot_delete_their_own_account(client, default_user):
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=default_user)),
        patch("api.routers.users.repo_query", AsyncMock()) as query,
    ):
        response = client.delete(f"/api/users/{default_user.id}")
    assert response.status_code == 400
    query.assert_not_awaited()


def test_cannot_delete_the_last_active_admin(client):
    target = _user(role="admin", status="active")
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch(
            "api.routers.users.repo_query", AsyncMock(return_value={"allowed": False})
        ) as query,
        patch("api.routers.users.invalidate_user_sessions"),
    ):
        response = client.delete("/api/users/user:1")
    assert response.status_code == 409
    # Only the guarded transaction ran; it refused without deleting anything.
    assert query.await_count == 1


def test_can_delete_an_admin_when_another_remains(client):
    target = _user(role="admin", status="active")
    with (
        patch("api.routers.users.User.get", AsyncMock(return_value=target)),
        patch(
            "api.routers.users.repo_query", AsyncMock(return_value={"allowed": True})
        ),
        patch("api.routers.users.invalidate_user_sessions"),
    ):
        response = client.delete("/api/users/user:1")
    assert response.status_code == 200


# ---------------------------------------------------------------------------
# Authorization across every route and the public-surface guard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("get", "/api/users", None),
        (
            "post",
            "/api/users",
            {"username": "bob", "password": "secret-pass", "role": "member"},
        ),
        ("patch", "/api/users/user:1", {"status": "disabled"}),
        ("delete", "/api/users/user:1", None),
        (
            "post",
            "/api/users/user:1/reset-password",
            {"new_password": "new-secret"},
        ),
        ("post", "/api/users/user:1/revoke-sessions", None),
    ],
)
def test_member_cannot_manage_users(
    client, auth_as, member_user, method, path, payload
):
    auth_as(member_user)
    response = (
        getattr(client, method)(path, json=payload)
        if payload is not None
        else getattr(client, method)(path)
    )
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("delete", "/api/users/source:1", None),
        ("patch", "/api/users/notebook:1", {"role": "member"}),
        (
            "post",
            "/api/users/source:1/reset-password",
            {"new_password": "new-secret"},
        ),
        ("post", "/api/users/source:1/revoke-sessions", None),
    ],
)
def test_non_user_ids_are_rejected_without_touching_other_rows(
    client, method, path, payload
):
    with (
        patch("api.routers.users.User.get", AsyncMock()) as get,
        patch("api.routers.users.repo_query", AsyncMock()) as query,
    ):
        response = (
            getattr(client, method)(path, json=payload)
            if payload is not None
            else getattr(client, method)(path)
        )
    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"
    get.assert_not_awaited()
    query.assert_not_awaited()


def _depends_on(route, dependency) -> bool:
    """Whether a route's dependency tree reaches ``dependency`` anywhere."""
    dependant = getattr(route, "dependant", None)
    if dependant is None:
        return False

    def walk(node) -> bool:
        for sub in node.dependencies:
            if sub.call is dependency or walk(sub):
                return True
        return False

    return walk(dependant)


def test_only_the_expected_api_routes_are_public():
    """A new router cannot be added unauthenticated without failing here."""
    from api.auth import get_current_user
    from api.main import app

    public = {
        getattr(route, "path", "")
        for route in app.routes
        if getattr(route, "path", "").startswith("/api")
        and not _depends_on(route, get_current_user)
    }
    assert public == {
        "/api/auth/status",
        "/api/auth/setup",
        "/api/auth/login",
        "/api/config",
    }


# ---------------------------------------------------------------------------
# Real-database concurrency proof for the last-admin guard
# ---------------------------------------------------------------------------

_REQUIRES_REAL_DB = pytest.mark.skipif(
    not os.getenv("SURREAL_URL"),
    reason="requires a real SurrealDB (SURREAL_URL)",
)


async def _active_admin_count() -> int:
    rows = await repo_query(
        "SELECT VALUE count() FROM user "
        "WHERE role = 'admin' AND status = 'active' GROUP ALL"
    )
    return int(rows[0]["count"]) if rows else 0


async def _create_concurrent_admins(prefix: str) -> tuple[User, User]:
    if await _active_admin_count() != 0:
        pytest.skip("the real test database already has active admins")

    suffix = uuid.uuid4().hex[:10]
    admin_a = User(
        username=f"{prefix}-a-{suffix}",
        password_hash="x",
        role="admin",
        status="active",
    )
    admin_b = User(
        username=f"{prefix}-b-{suffix}",
        password_hash="x",
        role="admin",
        status="active",
    )
    await admin_a.save()
    await admin_b.save()
    return admin_a, admin_b


async def _cleanup_concurrent_admins(*users: User) -> None:
    for user in users:
        await repo_query(
            "DELETE user WHERE username = $username;", {"username": user.username}
        )
    await repo_query("DELETE admin_guard:singleton;")


def _split_admin_results(results):
    successes = [result for result in results if not isinstance(result, Exception)]
    refusals = [result for result in results if isinstance(result, HTTPException)]
    return successes, refusals


async def _gather_with_gated_transactions(*factories):
    """Run the route calls with both transactions forced to start together.

    The barrier sits at the entry of ``_run_admin_transaction``, so neither
    request can reach the database before the other has entered the same
    method. Without the transactional guard both would then proceed on the
    state they read before either committed; with it, exactly one is allowed.
    """
    barrier = asyncio.Barrier(len(factories))
    real_transaction = users_module._run_admin_transaction

    async def gated_transaction(sql, params):
        await asyncio.wait_for(barrier.wait(), timeout=10)
        return await real_transaction(sql, params)

    with patch.object(users_module, "_run_admin_transaction", new=gated_transaction):
        return await asyncio.gather(
            *(factory() for factory in factories), return_exceptions=True
        )


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_concurrent_demotions_leave_one_active_admin():
    admin_a, admin_b = await _create_concurrent_admins("race-demote")
    try:
        results = await _gather_with_gated_transactions(
            lambda: update_user(
                admin_b.id or "", UserUpdate(role="member"), current_user=admin_a
            ),
            lambda: update_user(
                admin_a.id or "", UserUpdate(role="member"), current_user=admin_b
            ),
        )
        successes, refusals = _split_admin_results(results)
        assert len(successes) == 1
        assert len(refusals) == 1
        assert refusals[0].status_code == 409
        assert refusals[0].detail == "Cannot remove the last active administrator"

        remaining = await repo_query(
            "SELECT id FROM user WHERE role = 'admin' AND status = 'active' "
            "AND (id = $a OR id = $b);",
            {
                "a": ensure_record_id(admin_a.id or ""),
                "b": ensure_record_id(admin_b.id or ""),
            },
        )
        assert len(remaining) == 1
    finally:
        await _cleanup_concurrent_admins(admin_a, admin_b)


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_concurrent_deletions_leave_one_active_admin():
    admin_a, admin_b = await _create_concurrent_admins("race-delete")
    try:
        results = await _gather_with_gated_transactions(
            lambda: delete_user(admin_b.id or "", current_user=admin_a),
            lambda: delete_user(admin_a.id or "", current_user=admin_b),
        )
        successes, refusals = _split_admin_results(results)
        assert len(successes) == 1
        assert len(refusals) == 1
        assert refusals[0].status_code == 409
        assert refusals[0].detail == "Cannot remove the last active administrator"

        remaining = await repo_query(
            "SELECT id, role, status FROM user WHERE (id = $a OR id = $b);",
            {
                "a": ensure_record_id(admin_a.id or ""),
                "b": ensure_record_id(admin_b.id or ""),
            },
        )
        assert len(remaining) == 1
        assert remaining[0]["role"] == "admin"
        assert remaining[0]["status"] == "active"
    finally:
        await _cleanup_concurrent_admins(admin_a, admin_b)


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_delete_non_user_id_does_not_delete_source_row():
    source = (await repo_query("CREATE source CONTENT { title: 'keep-me' };"))[0]
    source_id = source["id"]
    admin = User(id="user:admin", username="admin", password_hash="x", role="admin")
    try:
        with pytest.raises(HTTPException) as exc:
            await delete_user(source_id, current_user=admin)
        assert exc.value.status_code == 404
        assert exc.value.detail == "User not found"

        rows = await repo_query(
            "SELECT * FROM source WHERE id = $id;",
            {"id": ensure_record_id(source_id)},
        )
        assert len(rows) == 1
    finally:
        await repo_query("DELETE $id;", {"id": ensure_record_id(source_id)})


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_patch_non_user_id_does_not_mutate_notebook():
    notebook = (
        await repo_query(
            "CREATE notebook CONTENT { name: 'keep-me', description: '' };"
        )
    )[0]
    notebook_id = notebook["id"]
    admin = User(id="user:admin", username="admin", password_hash="x", role="admin")
    try:
        with pytest.raises(HTTPException) as exc:
            await update_user(
                notebook_id, UserUpdate(role="member"), current_user=admin
            )
        assert exc.value.status_code == 404
        assert exc.value.detail == "User not found"

        rows = await repo_query(
            "SELECT * FROM notebook WHERE id = $id;",
            {"id": ensure_record_id(notebook_id)},
        )
        assert len(rows) == 1
        assert rows[0]["name"] == "keep-me"
    finally:
        await repo_query("DELETE $id;", {"id": ensure_record_id(notebook_id)})


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_patch_vanished_target_creates_no_skeleton_user():
    missing = _user(uid=f"user:missing-{uuid.uuid4().hex[:8]}")
    admin = User(id="user:admin", username="admin", password_hash="x", role="admin")
    try:
        with patch("api.routers.users.User.get", AsyncMock(return_value=missing)):
            with pytest.raises(HTTPException) as exc:
                await update_user(
                    missing.id or "", UserUpdate(role="member"), current_user=admin
                )
        assert exc.value.status_code == 404
        assert exc.value.detail == "User not found"

        rows = await repo_query(
            "SELECT * FROM user WHERE id = $id;",
            {"id": ensure_record_id(missing.id or "")},
        )
        assert not rows
    finally:
        await repo_query(
            "DELETE user WHERE id = $id;",
            {"id": ensure_record_id(missing.id or "")},
        )
        await repo_query("DELETE admin_guard:singleton;")
