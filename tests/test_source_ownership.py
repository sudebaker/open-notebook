"""Source ownership, downloads and per-user duplicate detection.

Every source route is scoped to the authenticated user: lists filter by
``owner``, single-source routes load through
``api.ownership.get_owned_or_404``, downloads resolve the record before any
filesystem check, duplicate probes only see the caller's library, and newly
created sources carry ``owner=current_user.id``. A source the caller does not
own is indistinguishable from one that does not exist (404, never 403).

The owner filter binds a ``RecordID`` rather than a plain string: SurrealDB
does not compare a ``record<user>`` column against ``"user:1"`` (see
``tests/test_migration_32_owner.py``), so binding the raw id would silently
return no rows on a real database.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.routers.sources import find_duplicate_sources
from open_notebook.database.repository import ensure_record_id
from open_notebook.domain.notebook import Notebook, Source
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_list_sources_filters_by_owner(client, default_user):
    with patch("api.routers.sources.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/sources").status_code == 200
    call = query.await_args
    assert call is not None
    sql, params = call.args
    assert "WHERE owner = $owner_id" in sql
    # Bound as a RecordID: SurrealDB does not match record columns against
    # plain strings.
    assert params["owner_id"] == ensure_record_id(default_user.id)
    assert str(params["owner_id"]) == default_user.id


def test_list_sources_in_a_notebook_checks_the_notebook_owner(client, default_user):
    owned_notebook = AsyncMock(return_value=MagicMock())
    with (
        patch("api.routers.sources.get_owned_or_404", owned_notebook),
        patch("api.routers.sources.repo_query", AsyncMock(return_value=[])) as query,
    ):
        assert client.get("/api/sources?notebook_id=notebook:1").status_code == 200

    owned_notebook.assert_awaited_once_with(Notebook, "notebook:1", default_user)
    call = query.await_args
    assert call is not None
    sql, params = call.args
    assert "WHERE owner = $owner_id" in sql
    assert params["owner_id"] == ensure_record_id(default_user.id)


def test_get_foreign_source_returns_404(client):
    with patch(
        "api.routers.sources.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Source not found")),
    ):
        assert client.get("/api/sources/source:other").status_code == 404


def test_get_missing_and_foreign_source_share_the_404_detail(client):
    foreign = Source(id="source:1", title="Theirs", owner="user:other")
    with patch.object(Source, "get", AsyncMock(return_value=foreign)):
        foreign_response = client.get("/api/sources/source:1")

    missing_error = NotFoundError("source with id source:1 not found")
    with patch.object(Source, "get", AsyncMock(side_effect=missing_error)):
        missing_response = client.get("/api/sources/source:1")

    assert foreign_response.status_code == missing_response.status_code == 404
    assert foreign_response.json()["detail"] == missing_response.json()["detail"]


def test_download_foreign_source_returns_404(client):
    with patch(
        "api.routers.sources.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Source not found")),
    ):
        assert client.get("/api/sources/source:other/download").status_code == 404
        assert client.head("/api/sources/source:other/download").status_code == 404


def test_duplicate_check_is_scoped_to_the_caller(client, default_user):
    with patch(
        "api.routers.sources.find_duplicate_sources", AsyncMock(return_value=[])
    ) as find:
        response = client.post(
            "/api/sources/check-duplicates",
            json={"type": "text", "content": "hello", "title": "Hello"},
        )
    assert response.status_code == 200
    call = find.await_args
    assert call is not None
    assert call.kwargs["owner_id"] == default_user.id


@pytest.mark.asyncio
async def test_duplicate_lookup_filters_the_query_by_owner(default_user):
    with patch("api.routers.sources.repo_query", AsyncMock(return_value=[])) as query:
        await find_duplicate_sources(
            source_type="link",
            url="https://example.com/article",
            owner_id=default_user.id,
        )

    call = query.await_args
    assert call is not None
    sql, params = call.args
    # The owner predicate is ANDed with the grouped candidate clauses, so a
    # foreign row cannot match on a candidate key alone.
    assert "owner = $owner AND (" in sql
    assert params["owner"] == ensure_record_id(default_user.id)


def test_create_source_sets_owner(client, default_user):
    saved = []

    async def fake_save(self):
        saved.append(self)
        self.id = "source:1"

    with (
        patch(
            "api.routers.sources._build_content_state",
            AsyncMock(return_value={"content": "hi"}),
        ),
        patch.object(Source, "save", fake_save),
        patch("api.routers.sources.Source.add_to_notebook", AsyncMock()),
        patch(
            "api.routers.sources.CommandService.submit_command_job",
            AsyncMock(return_value="command:1"),
        ),
    ):
        response = client.post(
            "/api/sources",
            data={"type": "text", "content": "hi", "async_processing": "true"},
        )
    assert response.status_code == 200
    assert saved
    assert all(str(source.owner) == default_user.id for source in saved)


def test_create_source_sync_path_sets_owner(client, default_user):
    saved = []

    async def fake_save(self):
        saved.append(self)
        self.id = "source:1"

    async def fake_get(source_id):
        return saved[0]

    result = MagicMock()
    result.is_success.return_value = True

    with (
        patch(
            "api.routers.sources._build_content_state",
            AsyncMock(return_value={"content": "hi"}),
        ),
        patch.object(Source, "save", fake_save),
        patch.object(Source, "get", fake_get),
        patch.object(Source, "get_embedded_chunks", AsyncMock(return_value=0)),
        patch("api.routers.sources.execute_command_sync", return_value=result),
    ):
        response = client.post(
            "/api/sources",
            data={"type": "text", "content": "hi"},
        )
    assert response.status_code == 200
    assert saved
    assert str(saved[0].owner) == default_user.id


def test_create_source_sync_path_keeps_the_link_asset_before_linking(
    client, default_user
):
    saved = []
    linked = []

    async def fake_save(self):
        saved.append(self)
        self.id = "source:1"

    async def fake_get(source_id):
        return saved[0]

    async def fake_link(self, notebook_id):
        linked.append((notebook_id, self.asset.url if self.asset else None))

    result = MagicMock()
    result.is_success.return_value = True

    with (
        patch(
            "api.routers.sources._build_content_state",
            AsyncMock(return_value={"url": "https://a.example/x"}),
        ),
        patch(
            "api.routers.sources.get_owned_or_404",
            AsyncMock(return_value=object()),
        ),
        patch.object(Source, "save", fake_save),
        patch.object(Source, "get", fake_get),
        patch.object(Source, "get_embedded_chunks", AsyncMock(return_value=0)),
        patch.object(Source, "add_to_notebook", fake_link),
        patch("api.routers.sources.execute_command_sync", return_value=result),
    ):
        response = client.post(
            "/api/sources",
            data={
                "type": "link",
                "url": "https://a.example/x",
                "notebooks": '["notebook:1"]',
            },
        )

    assert response.status_code == 200
    assert linked == [("notebook:1", "https://a.example/x")]


def test_create_source_in_a_foreign_notebook_returns_404(client):
    with patch(
        "api.routers.sources.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Notebook not found")),
    ):
        response = client.post(
            "/api/sources",
            data={
                "type": "text",
                "content": "hi",
                "notebooks": '["notebook:other"]',
            },
        )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "method,path,kwargs",
    [
        ("post", "/api/sources/source:other/retry", {}),
        ("put", "/api/sources/source:other", {"json": {"title": "x"}}),
        ("get", "/api/sources/source:other/status", {}),
        ("delete", "/api/sources/source:other", {}),
    ],
)
def test_foreign_source_routes_return_404(client, method, path, kwargs):
    with patch(
        "api.routers.sources.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Source not found")),
    ):
        response = getattr(client, method)(path, **kwargs)
    assert response.status_code == 404
    # No record data in the response, only the generic error detail.
    assert set(response.json()) == {"detail"}
