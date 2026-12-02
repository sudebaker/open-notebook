from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import resolve_notebook_scope
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.mark.asyncio
async def test_empty_scope_resolves_to_owned_notebooks():
    with patch(
        "open_notebook.domain.notebook.repo_query",
        AsyncMock(return_value=["notebook:1"]),
    ) as query:
        ids = await resolve_notebook_scope([], "user:1")
    assert ids == ["notebook:1"]
    assert "owner = $owner_id" in query.await_args.args[0]


@pytest.mark.asyncio
async def test_empty_scope_normalises_record_id_rows():
    from surrealdb import RecordID

    with patch(
        "open_notebook.domain.notebook.repo_query",
        AsyncMock(return_value=[RecordID("notebook", "1")]),
    ):
        assert await resolve_notebook_scope([], "user:1") == ["notebook:1"]


@pytest.mark.asyncio
async def test_explicit_foreign_scope_is_not_found():
    with patch("open_notebook.domain.notebook.repo_query", AsyncMock(return_value=[])):
        with pytest.raises(NotFoundError):
            await resolve_notebook_scope(["notebook:other"], "user:1")


@pytest.mark.asyncio
async def test_explicit_scope_query_is_owner_filtered():
    from surrealdb import RecordID

    with patch(
        "open_notebook.domain.notebook.repo_query",
        AsyncMock(return_value=[{"id": "notebook:1"}]),
    ) as query:
        ids = await resolve_notebook_scope(["notebook:1"], "user:1")
    assert ids == ["notebook:1"]
    sql, params = query.await_args.args
    assert "id IN $ids" in sql
    assert "owner = $owner_id" in sql
    assert params["ids"] == [RecordID("notebook", "1")]
    assert params["owner_id"] == RecordID("user", "1")


def test_search_with_no_notebooks_returns_empty_without_searching(client):
    with (
        patch("api.routers.search.resolve_notebook_scope", AsyncMock(return_value=[])),
        patch("api.routers.search.text_search", AsyncMock()) as search,
    ):
        response = client.post("/api/search", json={"query": "hello", "type": "text"})
    assert response.status_code == 200
    assert response.json() == {"results": [], "total_count": 0, "search_type": "text"}
    search.assert_not_awaited()


def test_ask_with_no_notebooks_returns_400(client):
    with patch("api.routers.search.resolve_notebook_scope", AsyncMock(return_value=[])):
        response = client.post(
            "/api/search/ask/simple",
            json={
                "question": "hello",
                "strategy_model": "model:1",
                "answer_model": "model:1",
                "final_answer_model": "model:1",
            },
        )
    assert response.status_code == 400


ASK_PAYLOAD = {
    "question": "hello",
    "strategy_model": "model:1",
    "answer_model": "model:1",
    "final_answer_model": "model:1",
}


def test_search_resolves_the_scope_for_the_caller(client, default_user):
    with patch(
        "api.routers.search.resolve_notebook_scope", AsyncMock(return_value=[])
    ) as resolve:
        response = client.post("/api/search", json={"query": "hello", "type": "text"})
    assert response.status_code == 200
    resolve.assert_awaited_once_with([], default_user.id)


@pytest.mark.parametrize("path", ["/api/search/ask", "/api/search/ask/simple"])
def test_ask_endpoints_resolve_the_scope_for_the_caller(client, default_user, path):
    with patch(
        "api.routers.search.resolve_notebook_scope", AsyncMock(return_value=[])
    ) as resolve:
        response = client.post(path, json=ASK_PAYLOAD)
    assert response.status_code == 400
    resolve.assert_awaited_once_with([], default_user.id)
