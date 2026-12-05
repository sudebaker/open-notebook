from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.conversation_runtime import stream_regeneration, stream_turn
from open_notebook.domain.notebook import ChatSession


class FakeStreamingModel:
    def __init__(self, chunks):
        self.chunks = chunks

    async def astream(self, messages):
        for chunk in self.chunks:
            yield SimpleNamespace(content=chunk)


class FailingModel:
    async def astream(self, messages):
        yield SimpleNamespace(content="partial")
        raise RuntimeError("provider down")


@pytest.mark.asyncio
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_stream_turn_emits_tokens_and_persists_messages(
    mock_provision, mock_messages, mock_save, default_user
):
    mock_messages.return_value = []
    mock_provision.return_value = FakeStreamingModel(["Hel", "lo"])
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    events = [
        event
        async for event in stream_turn(default_user, session, "Hi", attachment_ids=())
    ]

    assert [event["type"] for event in events] == [
        "user_message",
        "token",
        "token",
        "message_complete",
        "complete",
    ]
    assert (
        "".join(e.get("content", "") for e in events if e["type"] == "token") == "Hello"
    )
    assert mock_save.await_count == 2


@pytest.mark.asyncio
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_stream_turn_does_not_persist_an_empty_assistant(
    mock_provision, mock_messages, mock_save, default_user
):
    mock_messages.return_value = []
    mock_provision.return_value = FailingModel()
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    events = [
        event
        async for event in stream_turn(default_user, session, "Hi", attachment_ids=())
    ]

    assert any(event["type"] == "error" for event in events)
    assert not any(event["type"] == "message_complete" for event in events)
    assert mock_save.await_count == 1


@pytest.mark.asyncio
@patch("api.conversation_runtime.repo_query", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationMessage.get", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_regeneration_deletes_later_messages_and_streams(
    mock_provision,
    mock_messages,
    mock_save,
    mock_get,
    mock_query,
    default_user,
):
    from open_notebook.domain.conversation import ConversationMessage

    mock_messages.return_value = []
    mock_provision.return_value = FakeStreamingModel(["new"])
    target = ConversationMessage(
        id="chat_message:1",
        session="chat_session:1",
        type="human",
        content="old",
    )
    mock_get.return_value = target
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    events = [
        event
        async for event in stream_regeneration(
            default_user, session, "chat_message:1", content="edited"
        )
    ]

    assert target.content == "edited"
    assert mock_query.await_count == 1
    assert any(event["type"] == "message_complete" for event in events)
