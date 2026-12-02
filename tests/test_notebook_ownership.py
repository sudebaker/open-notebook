"""Notebook ownership and scoping (multi-user Phase 1).

Every notebook route is scoped to the authenticated user: lists and the
recently-viewed feed filter by ``owner``, single-notebook routes load through
``api.ownership.get_owned_or_404``, and a notebook the caller does not own is
indistinguishable from one that does not exist (404, never 403).

The owner filter binds a ``RecordID`` and not a plain string: SurrealDB does not
compare a ``record<user>`` column against ``"user:1"`` (see
``tests/test_migration_32_owner.py``), so binding the raw id would silently
return no rows on a real database.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from surrealdb import RecordID

from api.ownership import assert_owner, get_owned_or_404
from open_notebook.database.repository import ensure_record_id
from open_notebook.domain.notebook import Notebook, Source
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def _owned_notebook(owner="user:test") -> Notebook:
    now = datetime.now(timezone.utc)
    return Notebook(
        id="notebook:1",
        name="Mine",
        description="",
        owner=owner,
        created=now,
        updated=now,
    )


# --- the shared helper contract ------------------------------------------------


@pytest.mark.asyncio
async def test_get_owned_or_404_returns_an_owned_record(default_user):
    notebook = _owned_notebook(default_user.id)
    with patch.object(Notebook, "get", AsyncMock(return_value=notebook)):
        assert await get_owned_or_404(Notebook, "notebook:1", default_user) is notebook


@pytest.mark.asyncio
async def test_get_owned_or_404_hides_a_foreign_record(default_user):
    with patch.object(
        Notebook, "get", AsyncMock(return_value=_owned_notebook("user:other"))
    ):
        with pytest.raises(NotFoundError):
            await get_owned_or_404(Notebook, "notebook:1", default_user)


@pytest.mark.asyncio
async def test_get_owned_or_404_is_indistinguishable_from_missing(default_user):
    """A missing row and a foreign row must answer with the same 404 detail."""
    with patch.object(
        Notebook, "get", AsyncMock(return_value=_owned_notebook("user:other"))
    ):
        with pytest.raises(NotFoundError) as foreign:
            await get_owned_or_404(Notebook, "notebook:1", default_user)

    with patch.object(
        Notebook, "get", AsyncMock(side_effect=NotFoundError("notebook:1 not found"))
    ):
        with pytest.raises(NotFoundError) as missing:
            await get_owned_or_404(Notebook, "notebook:1", default_user)

    assert str(foreign.value) == str(missing.value)


def test_assert_owner_rejects_a_foreign_record(default_user):
    assert_owner(_owned_notebook(default_user.id), default_user)
    foreign = _owned_notebook("user:other")
    with pytest.raises(NotFoundError) as rejected:
        assert_owner(foreign, default_user)
    # The foreign message matches the canonical missing-row message, so the
    # two cases stay indistinguishable when paired with get_or_404.
    assert str(rejected.value) == "Notebook not found"
    with pytest.raises(NotFoundError):
        assert_owner(_owned_notebook(owner=None), default_user)


# --- lists and feeds -----------------------------------------------------------


def test_list_notebooks_filters_by_owner(client, default_user):
    with patch("api.routers.notebooks.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/notebooks").status_code == 200
    sql, params = query.await_args.args
    assert "WHERE owner = $owner_id" in sql
    # Bound as a RecordID: SurrealDB does not match record columns against
    # plain strings.
    assert isinstance(params["owner_id"], RecordID)
    assert str(params["owner_id"]) == default_user.id


def test_recently_viewed_is_scoped(client, default_user):
    with patch("api.routers.notebooks.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/recently-viewed").status_code == 200
    assert query.await_count == 2
    for call in query.await_args_list:
        assert "owner = $owner_id" in call.args[0]
        assert str(call.args[1]["owner_id"]) == default_user.id


# --- create --------------------------------------------------------------------


def test_create_notebook_sets_owner(client, default_user):
    saved = {}

    async def fake_save(self):
        saved["owner"] = self.owner
        self.id = "notebook:1"

    with patch.object(Notebook, "save", fake_save):
        response = client.post(
            "/api/notebooks", json={"name": "Mine", "description": ""}
        )
    assert response.status_code == 200
    assert str(saved["owner"]) == default_user.id


# --- foreign notebooks are 404 everywhere --------------------------------------


@pytest.mark.parametrize(
    "method,path,kwargs",
    [
        ("get", "/api/notebooks/notebook:other", {}),
        ("get", "/api/notebooks/notebook:other/delete-preview", {}),
        ("put", "/api/notebooks/notebook:other", {"json": {"name": "Renamed"}}),
        ("delete", "/api/notebooks/notebook:other", {}),
        ("post", "/api/notebooks/notebook:other/sources/source:2", {}),
        ("delete", "/api/notebooks/notebook:other/sources/source:2", {}),
    ],
)
def test_foreign_or_missing_notebook_is_404(client, method, path, kwargs):
    not_found = AsyncMock(side_effect=NotFoundError("Notebook not found"))
    with (
        patch("api.routers.notebooks.get_owned_or_404", not_found),
        patch("api.routers.notebooks.get_or_404", not_found),
    ):
        response = getattr(client, method)(path, **kwargs)
    assert response.status_code == 404
    # No record data in the response, only the generic error detail.
    assert set(response.json()) == {"detail"}


def test_get_foreign_notebook_returns_404(client):
    foreign = _owned_notebook("user:other")
    with patch.object(Notebook, "get", AsyncMock(return_value=foreign)):
        response = client.get("/api/notebooks/notebook:1")
    assert response.status_code == 404


def test_get_missing_and_foreign_notebook_share_the_404_detail(client):
    """The route uses get_or_404 + assert_owner; a missing row and a foreign
    row must not be distinguishable through the response detail."""
    foreign = _owned_notebook("user:other")
    with patch.object(Notebook, "get", AsyncMock(return_value=foreign)):
        foreign_response = client.get("/api/notebooks/notebook:1")

    missing_error = NotFoundError("notebook with id notebook:1 not found")
    with patch.object(Notebook, "get", AsyncMock(side_effect=missing_error)):
        missing_response = client.get("/api/notebooks/notebook:1")

    assert foreign_response.status_code == missing_response.status_code == 404
    assert foreign_response.json()["detail"] == missing_response.json()["detail"]


def test_get_notebook_aggregate_binds_owner(client, default_user):
    notebook = _owned_notebook(default_user.id)
    counts = AsyncMock(return_value=[{"source_count": 3, "note_count": 4}])
    with (
        patch("api.routers.notebooks.get_or_404", AsyncMock(return_value=notebook)),
        patch("api.routers.notebooks.repo_query", counts),
    ):
        response = client.get("/api/notebooks/notebook:1")

    assert response.status_code == 200
    assert response.json()["source_count"] == 3
    assert response.json()["note_count"] == 4
    aggregate_sql, aggregate_params = counts.await_args_list[0].args
    assert "count(<-reference.in)" in aggregate_sql
    assert "owner = $owner_id" in aggregate_sql
    assert str(aggregate_params["owner_id"]) == default_user.id


# --- linking sources checks both ends ------------------------------------------


def test_add_source_to_notebook_checks_both_owners(client, default_user):
    async def owned(model_cls, record_id, user):
        if model_cls is Notebook:
            return _owned_notebook(default_user.id)
        raise NotFoundError("Source not found")

    with patch("api.routers.notebooks.get_owned_or_404", side_effect=owned):
        response = client.post("/api/notebooks/notebook:1/sources/source:2")
    assert response.status_code == 404


def test_add_source_to_foreign_notebook_returns_404(client):
    with patch(
        "api.routers.notebooks.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Notebook not found")),
    ):
        response = client.post("/api/notebooks/notebook:1/sources/source:2")
    assert response.status_code == 404


def test_remove_source_from_notebook_checks_both_owners(client, default_user):
    async def owned(model_cls, record_id, user):
        if model_cls is Notebook:
            return _owned_notebook(default_user.id)
        raise NotFoundError("Source not found")

    with patch("api.routers.notebooks.get_owned_or_404", side_effect=owned):
        response = client.delete("/api/notebooks/notebook:1/sources/source:2")
    assert response.status_code == 404


def test_remove_source_from_owned_notebook_succeeds(client, default_user):
    async def owned(model_cls, record_id, user):
        if model_cls is Notebook:
            return _owned_notebook(default_user.id)
        return Source(
            id=record_id,
            title="Source",
            topics=[],
            full_text="",
            owner=user.id,
        )

    delete_query = AsyncMock(return_value=[])
    with (
        patch("api.routers.notebooks.get_owned_or_404", side_effect=owned),
        patch("api.routers.notebooks.repo_query", delete_query),
    ):
        response = client.delete("/api/notebooks/notebook:1/sources/source:2")

    assert response.status_code == 200
    sql, params = delete_query.await_args.args
    assert sql.startswith("DELETE FROM reference")
    assert params["notebook_id"] == ensure_record_id("notebook:1")
    assert params["source_id"] == ensure_record_id("source:2")


# --- saving a loaded notebook keeps its owner ----------------------------------


def test_update_notebook_preserves_owner(client, default_user):
    """Regression: ``save()`` uses MERGE, so a partially hydrated model could
    write ``owner = NONE``. The route loads the row first, and the update data
    must still carry the owner."""
    notebook = _owned_notebook(default_user.id)
    update_data = {}

    async def fake_repo_update(table, record_id, data):
        update_data.update(data)
        return [{"id": record_id, "name": data.get("name")}]

    with (
        patch(
            "api.routers.notebooks.get_owned_or_404",
            AsyncMock(return_value=notebook),
        ),
        patch("open_notebook.domain.base.repo_update", fake_repo_update),
        patch("api.routers.notebooks.repo_query", AsyncMock(return_value=[])),
    ):
        response = client.put("/api/notebooks/notebook:1", json={"name": "Renamed"})

    assert response.status_code == 200
    assert "owner" in update_data
    assert str(update_data["owner"]) == default_user.id
