from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.conversation_runtime import stream_turn
from open_notebook.domain.conversation import ConversationAttachment
from open_notebook.domain.notebook import ChatSession


class CapturingModel:
    def __init__(self):
        self.messages = None

    async def astream(self, messages):
        self.messages = messages
        yield SimpleNamespace(content="answer")


@pytest.mark.asyncio
@patch("api.conversation_runtime.Source.get", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationAttachment.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationAttachment.get", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_attachment_text_is_added_to_the_model_context(
    mock_provision,
    mock_messages,
    mock_message_save,
    mock_attachment_get,
    mock_attachment_save,
    mock_source_get,
    default_user,
):
    model = CapturingModel()
    mock_provision.return_value = model
    mock_messages.return_value = []
    mock_attachment_get.return_value = ConversationAttachment(
        id="chat_attachment:1",
        session="chat_session:1",
        source="source:1",
        kind="file",
        mode="text",
    )
    mock_source_get.return_value = SimpleNamespace(
        id="source:1", title="Doc", full_text="attached text"
    )
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    events = [
        event
        async for event in stream_turn(
            default_user, session, "question", attachment_ids=["chat_attachment:1"]
        )
    ]

    assert any(event["type"] == "message_complete" for event in events)
    assert model.messages is not None
    assert "attached text" in model.messages[0].content
    mock_attachment_save.assert_awaited_once()
