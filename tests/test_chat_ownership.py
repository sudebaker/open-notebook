"""Ownership scoping for notebook chat and source chat sessions.

Chat messages live in a shared checkpoint keyed by session id; only the
``chat_session`` metadata is in SurrealDB. Every endpoint that accepts a
client-supplied session id must therefore resolve it through an
ownership-checked helper before touching the checkpointer, so a foreign
session answers exactly like a missing one (404, never 403).
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import ChatSession
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_create_notebook_chat_session_sets_owner(client, default_user):
    saved = {}

    async def fake_save(self):
        saved["session"] = self
        self.id = "chat_session:1"

    with (
        patch(
            "api.routers.chat.get_owned_or_404",
            AsyncMock(return_value=MagicMock(id="notebook:1")),
        ),
        patch.object(ChatSession, "save", fake_save),
        patch.object(ChatSession, "relate_to_notebook", AsyncMock()),
    ):
        response = client.post("/api/chat/sessions", json={"notebook_id": "notebook:1"})
    assert response.status_code == 200
    assert str(saved["session"].owner) == default_user.id


def test_foreign_chat_session_returns_404(client):
    with patch(
        "api.routers.chat.get_session_or_404",
        AsyncMock(side_effect=NotFoundError("Session not found")),
    ):
        assert client.get("/api/chat/sessions/chat_session:other").status_code == 404
        assert client.delete("/api/chat/sessions/chat_session:other").status_code == 404


def test_foreign_notebook_chat_list_returns_404(client):
    with patch(
        "api.routers.chat.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Notebook not found")),
    ):
        assert (
            client.get("/api/chat/sessions?notebook_id=notebook:other").status_code
            == 404
        )


def test_foreign_source_chat_returns_404(client):
    with patch(
        "api.routers.source_chat.get_source_or_404",
        AsyncMock(side_effect=NotFoundError("Source not found")),
    ):
        assert client.get("/api/sources/source:other/chat/sessions").status_code == 404


def test_source_chat_create_sets_owner(client, default_user):
    saved = {}

    async def fake_save(self):
        saved["session"] = self
        self.id = "chat_session:1"

    with (
        patch(
            "api.routers.source_chat.get_source_or_404",
            AsyncMock(return_value=("source:1", MagicMock())),
        ),
        patch.object(ChatSession, "save", fake_save),
        patch.object(ChatSession, "relate", AsyncMock()),
    ):
        response = client.post("/api/sources/source:1/chat/sessions", json={})
    assert response.status_code == 200
    assert str(saved["session"].owner) == default_user.id
