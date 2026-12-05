from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from api.conversation_service import ConversationSummary
from open_notebook.domain.conversation import ConversationShare
from open_notebook.domain.notebook import ChatSession
from open_notebook.exceptions import InvalidInputError, NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def _summary() -> ConversationSummary:
    return ConversationSummary(
        id="chat_session:1",
        title="Chat",
        mode="model",
        created="2026-12-05T00:00:00",
        updated="2026-12-05T00:00:00",
    )


def test_create_model_conversation(client):
    with patch(
        "api.routers.conversations.create_conversation",
        new=AsyncMock(return_value=_summary()),
    ):
        response = client.post(
            "/api/conversations", json={"mode": "model", "title": "Chat"}
        )
    assert response.status_code == 200
    assert response.json()["id"] == "chat_session:1"


def test_rag_without_notebook_is_400(client):
    response = client.post("/api/conversations", json={"mode": "rag"})
    assert response.status_code == 400


def test_foreign_conversation_is_404(client):
    with patch(
        "api.routers.conversations.get_conversation_summary",
        new=AsyncMock(side_effect=NotFoundError("Chat session not found")),
    ):
        response = client.get("/api/conversations/chat_session:other")
    assert response.status_code == 404


def test_send_message_streams_sse(client):
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner="user:test"
    )

    def fake_stream(*args, **kwargs):
        async def events():
            yield {"type": "user_message", "id": "chat_message:1", "content": "hi"}
            yield {"type": "token", "content": "hello"}
            yield {"type": "message_complete", "id": "chat_message:2"}
            yield {"type": "complete"}

        return events()

    with (
        patch(
            "api.routers.conversations.get_conversation",
            new=AsyncMock(return_value=("chat_session:1", session)),
        ),
        patch("api.routers.conversations.stream_turn", new=fake_stream),
    ):
        response = client.post(
            "/api/conversations/chat_session:1/messages",
            json={"content": "hi"},
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "data:" in response.text
    assert '"type": "token"' in response.text


def test_export_returns_markdown(client):
    with patch(
        "api.routers.conversations.export_markdown",
        new=AsyncMock(return_value="# Chat\n\nhello\n"),
    ):
        response = client.get("/api/conversations/chat_session:1/export")
    assert response.status_code == 200
    assert response.text.startswith("# Chat")
    assert "attachment" in response.headers["content-disposition"]


def test_share_endpoint_returns_recipient(client):
    with patch(
        "api.routers.conversations.share_conversation",
        new=AsyncMock(
            return_value=ConversationShare(
                id="chat_share:1",
                session="chat_session:1",
                owner="user:test",
                shared_with="user:target",
            )
        ),
    ):
        response = client.post(
            "/api/conversations/chat_session:1/share", json={"username": "target"}
        )
    assert response.status_code == 200
    assert response.json()["shared_with"] == "user:target"


def test_attachment_foreign_source_is_404(client):
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner="user:test"
    )
    with (
        patch(
            "api.routers.conversations.require_owner",
            new=AsyncMock(return_value=("chat_session:1", session)),
        ),
        patch(
            "api.routers.conversations.get_owned_or_404",
            new=AsyncMock(side_effect=NotFoundError("Source not found")),
        ),
    ):
        response = client.post(
            "/api/conversations/chat_session:1/attachments",
            params={"source_id": "source:other"},
        )
    assert response.status_code == 404


def test_shared_recipient_cannot_patch(client):
    with patch(
        "api.routers.conversations.update_conversation",
        new=AsyncMock(side_effect=InvalidInputError("read only")),
    ):
        response = client.patch(
            "/api/conversations/chat_session:1", json={"title": "Nope"}
        )
    assert response.status_code == 400
