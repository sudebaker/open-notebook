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

from open_notebook.domain.notebook import ChatSession, Note, Notebook, Source
from open_notebook.domain.user import User
from open_notebook.exceptions import NotFoundError

PATCH_NOTEBOOK = "open_notebook.domain.notebook.Notebook.get"
PATCH_SOURCE = "open_notebook.domain.notebook.Source.get"
PATCH_NOTE = "open_notebook.domain.notebook.Note.get"
PATCH_SOURCE_CONTEXT = "open_notebook.domain.notebook.Source.get_context"
PATCH_NOTE_CONTEXT = "open_notebook.domain.notebook.Note.get_context"


def _user(user_id: str) -> User:
    return User(
        id=user_id,
        username=user_id.replace(":", "-"),
        password_hash="pbkdf2v1$1$00$00",
        role="member",
        status="active",
    )


def _notebook(record_id: str, owner: str) -> Notebook:
    return Notebook(id=record_id, name="Notebook", description="", owner=owner)


def _owned_source(record_id: str, owner: str) -> Source:
    return Source(id=record_id, owner=owner, title="Source title", full_text="")


def _owned_note(record_id: str, owner: str) -> Note:
    return Note(id=record_id, owner=owner, title="Note title", content="note body")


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


# --- POST /api/chat/context: context_config ids are ownership-checked ---------


def test_foreign_source_id_returns_404_like_a_missing_one(client, auth_as):
    """A foreign source id in context_config is indistinguishable from a missing one."""
    user_b = _user("user:b")
    auth_as(user_b)
    owner_b = user_b.id
    secret = "user A private source text"

    async def get_notebook(_record_id):
        return _notebook("notebook:b", owner_b)

    async def get_source(full_id):
        if full_id == "source:a":
            return _owned_source("source:a", "user:a")
        raise NotFoundError(f"source with id {full_id} not found")

    get_context = AsyncMock(return_value={"id": "source:a", "secret": secret})

    with (
        patch(PATCH_NOTEBOOK, new=AsyncMock(side_effect=get_notebook)),
        patch(PATCH_SOURCE, new=AsyncMock(side_effect=get_source)),
        patch(PATCH_SOURCE_CONTEXT, new=get_context),
    ):
        foreign = client.post(
            "/api/chat/context",
            json={
                "notebook_id": "notebook:b",
                "context_config": {"sources": {"source:a": "full content"}},
            },
        )
        missing = client.post(
            "/api/chat/context",
            json={
                "notebook_id": "notebook:b",
                "context_config": {"sources": {"source:missing": "full content"}},
            },
        )

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"] == "Source not found"
    assert secret not in foreign.text
    get_context.assert_not_awaited()


def test_foreign_note_id_returns_404_like_a_missing_one(client, auth_as):
    """A foreign note id in context_config is indistinguishable from a missing one."""
    user_b = _user("user:b")
    auth_as(user_b)
    owner_b = user_b.id
    secret = "user A private note body"

    async def get_note(full_id):
        if full_id == "note:a":
            return _owned_note("note:a", "user:a")
        raise NotFoundError(f"note with id {full_id} not found")

    get_context = MagicMock(return_value={"id": "note:a", "content": secret})

    with (
        patch(
            PATCH_NOTEBOOK,
            new=AsyncMock(return_value=_notebook("notebook:b", owner_b)),
        ),
        patch(PATCH_NOTE, new=AsyncMock(side_effect=get_note)),
        patch(PATCH_NOTE_CONTEXT, new=get_context),
    ):
        foreign = client.post(
            "/api/chat/context",
            json={
                "notebook_id": "notebook:b",
                "context_config": {"notes": {"note:a": "full content"}},
            },
        )
        missing = client.post(
            "/api/chat/context",
            json={
                "notebook_id": "notebook:b",
                "context_config": {"notes": {"note:missing": "full content"}},
            },
        )

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"] == "Note not found"
    assert secret not in foreign.text
    get_context.assert_not_called()


def test_foreign_notebook_id_returns_404_like_a_missing_one(client, auth_as):
    """The notebook id is authorized before any configured content is read."""
    user_b = _user("user:b")
    auth_as(user_b)

    async def get_notebook(record_id):
        if record_id == "notebook:a":
            return _notebook("notebook:a", "user:a")
        raise NotFoundError(f"notebook with id {record_id} not found")

    with patch(PATCH_NOTEBOOK, new=AsyncMock(side_effect=get_notebook)):
        foreign = client.post(
            "/api/chat/context",
            json={"notebook_id": "notebook:a", "context_config": {}},
        )
        missing = client.post(
            "/api/chat/context",
            json={"notebook_id": "notebook:missing", "context_config": {}},
        )

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"] == "Notebook not found"


def test_owned_context_ids_return_content(client, auth_as):
    """The caller's own ids are authorized once and their content is returned."""
    user_b = _user("user:b")
    auth_as(user_b)
    owner_b = user_b.id

    get_source = AsyncMock(return_value=_owned_source("source:b", owner_b))
    get_note = AsyncMock(return_value=_owned_note("note:b", owner_b))

    with (
        patch(
            PATCH_NOTEBOOK,
            new=AsyncMock(return_value=_notebook("notebook:b", owner_b)),
        ),
        patch(PATCH_SOURCE, new=get_source),
        patch(PATCH_NOTE, new=get_note),
        patch(
            PATCH_SOURCE_CONTEXT,
            new=AsyncMock(return_value={"id": "source:b", "title": "B source"}),
        ),
        patch(
            PATCH_NOTE_CONTEXT,
            new=MagicMock(
                return_value={
                    "id": "note:b",
                    "title": "B note",
                    "content": "B note body",
                }
            ),
        ),
    ):
        response = client.post(
            "/api/chat/context",
            json={
                "notebook_id": "notebook:b",
                "context_config": {
                    "sources": {"source:b": "insights"},
                    "notes": {"note:b": "full content"},
                },
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["context"]["sources"] == [{"id": "source:b", "title": "B source"}]
    assert body["context"]["notes"] == [
        {"id": "note:b", "title": "B note", "content": "B note body"}
    ]
    # Resolved once for authorization; the builder consumes the pre-authorized
    # records instead of reading the ids a second time.
    get_source.assert_awaited_once_with("source:b")
    get_note.assert_awaited_once_with("note:b")
