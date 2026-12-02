"""Notes, insights and embedding ownership (multi-user Phase 1).

Every note and insight route is scoped to the authenticated user: list queries
filter by ``owner`` in SQL, single-record routes load through
``api.ownership.get_owned_or_404`` (missing and foreign both answer 404), and
the jobs that create insights or embeddings carry the caller's id instead of
falling back to global work.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import Note, SourceInsight
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_list_notes_uses_owned_query(client, default_user):
    with patch(
        "open_notebook.domain.base.repo_query", AsyncMock(return_value=[])
    ) as query:
        assert client.get("/api/notes").status_code == 200
    assert "WHERE owner = $owner_id" in query.await_args.args[0]


def test_get_update_delete_foreign_note_return_404(client):
    with patch(
        "api.routers.notes.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Note not found")),
    ):
        assert client.get("/api/notes/note:other").status_code == 404
        assert (
            client.put("/api/notes/note:other", json={"title": "x"}).status_code == 404
        )
        assert client.delete("/api/notes/note:other").status_code == 404


def test_create_note_sets_owner(client, default_user):
    saved = {}

    async def fake_save(self, user_id=None):
        saved["note"] = self
        saved["user_id"] = user_id
        self.id = "note:1"
        return None

    with patch.object(Note, "save", fake_save):
        response = client.post(
            "/api/notes", json={"content": "hello", "note_type": "human"}
        )
    assert response.status_code == 200
    assert str(saved["note"].owner) == default_user.id
    # The embed_note child job carries the same account.
    assert saved["user_id"] == default_user.id


def test_foreign_insight_and_source_insights_return_404(client):
    with patch(
        "api.routers.insights.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Insight not found")),
    ):
        assert client.get("/api/insights/insight:other").status_code == 404
        assert client.delete("/api/insights/insight:other").status_code == 404
    with patch(
        "api.routers.sources.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Source not found")),
    ):
        assert client.get("/api/sources/source:other/insights").status_code == 404


def test_save_as_note_copies_insight_owner(default_user):
    import asyncio

    from open_notebook.domain.notebook import Source

    saved = {}
    insight = SourceInsight(
        id="source_insight:1",
        insight_type="Summary",
        content="x",
        owner=default_user.id,
    )

    async def fake_save(self):
        saved["note"] = self

    with (
        patch.object(
            SourceInsight,
            "get_source",
            AsyncMock(return_value=Source(id="source:1", title="Source")),
        ),
        patch.object(Note, "save", fake_save),
    ):
        asyncio.run(insight.save_as_note())

    assert str(saved["note"].owner) == default_user.id


def test_embed_foreign_source_returns_404_before_queueing(client):
    with (
        patch(
            "api.routers.embedding.get_owned_or_404",
            AsyncMock(side_effect=NotFoundError("Source not found")),
        ),
        patch(
            "api.routers.embedding.model_manager.get_embedding_model",
            AsyncMock(return_value=object()),
        ),
        patch("api.command_service.submit_command") as submit,
    ):
        response = client.post(
            "/api/embed",
            json={
                "item_id": "source:other",
                "item_type": "source",
                "async_processing": True,
            },
        )
    assert response.status_code == 404
    submit.assert_not_called()


def test_create_insight_command_inherits_source_owner():
    from commands.embedding_commands import CreateInsightInput, create_insight_command

    source = type("S", (), {"owner": "user:1", "id": "source:1"})()
    with (
        patch("commands.embedding_commands.Source.get", AsyncMock(return_value=source)),
        patch(
            "commands.embedding_commands.repo_query",
            AsyncMock(return_value=[{"id": "source_insight:1"}]),
        ) as query,
        patch("commands.embedding_commands.submit_command"),
    ):
        input_data = CreateInsightInput(
            source_id="source:1", insight_type="summary", content="x", user_id=None
        )
        import asyncio

        asyncio.run(create_insight_command(input_data))
    assert query.await_args.args[1]["owner"] == "user:1"
