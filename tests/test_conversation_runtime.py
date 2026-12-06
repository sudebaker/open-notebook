from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.conversation_runtime import stream_regeneration, stream_turn
from open_notebook.domain.notebook import ChatSession
from open_notebook.exceptions import DatabaseOperationError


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


class SuggestingModel:
    def __init__(self, chunks, suggestions):
        self.chunks = chunks
        self.suggestions = suggestions
        self.prompts = []

    async def astream(self, messages):
        for chunk in self.chunks:
            yield SimpleNamespace(content=chunk)

    async def ainvoke(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(content=self.suggestions)


class FailingSuggestionModel(SuggestingModel):
    async def ainvoke(self, prompt):
        raise RuntimeError("suggestion provider down")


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


@pytest.mark.asyncio
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_stream_turn_emits_three_follow_up_questions(
    mock_provision, mock_messages, mock_save, default_user
):
    mock_messages.return_value = []
    model = SuggestingModel(
        ["Hello"],
        "1. What is X?\n2. Why does it matter?\n- How is it measured?\nExtra question?",
    )
    mock_provision.return_value = model
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    events = [
        event
        async for event in stream_turn(default_user, session, "Hi", attachment_ids=())
    ]

    types = [event["type"] for event in events]
    assert types.index("message_complete") < types.index("suggestions")
    suggestions = [e for e in events if e["type"] == "suggestions"]
    assert suggestions[0]["suggestions"] == [
        "What is X?",
        "Why does it matter?",
        "How is it measured?",
    ]
    assert "Hello" in model.prompts[0]


@pytest.mark.asyncio
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_stream_turn_keeps_the_answer_when_suggestions_fail(
    mock_provision, mock_messages, mock_save, default_user
):
    mock_messages.return_value = []
    mock_provision.return_value = FailingSuggestionModel(["Hello"], "")
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    events = [
        event
        async for event in stream_turn(default_user, session, "Hi", attachment_ids=())
    ]

    types = [event["type"] for event in events]
    assert "message_complete" in types
    assert "suggestions" not in types
    assert "error" not in types


@pytest.mark.asyncio
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_stream_turn_parses_structured_suggestion_content(
    mock_provision, mock_messages, mock_save, default_user
):
    mock_messages.return_value = []
    mock_provision.return_value = SuggestingModel(
        ["Hello"], [{"type": "text", "text": "Q1?\nQ2?\nQ3?"}]
    )
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    events = [
        event
        async for event in stream_turn(default_user, session, "Hi", attachment_ids=())
    ]

    suggestions = [e for e in events if e["type"] == "suggestions"]
    assert suggestions[0]["suggestions"] == ["Q1?", "Q2?", "Q3?"]



@pytest.mark.asyncio
@patch("api.conversation_runtime.build_rag_context", new_callable=AsyncMock)
@patch("api.conversation_runtime._notebook_id_for_session", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
async def test_stream_turn_reports_a_rag_context_failure(
    mock_save, mock_notebook_id, mock_rag, default_user
):
    mock_notebook_id.return_value = "notebook:1"
    mock_rag.side_effect = DatabaseOperationError(
        "No embedding model configured. Please configure one in the Models section."
    )
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="rag", owner=default_user.id
    )

    events = [
        event
        async for event in stream_turn(default_user, session, "Hi", attachment_ids=())
    ]

    assert [event["type"] for event in events] == [
        "user_message",
        "error",
        "complete",
    ]
    assert "embedding model" in events[1]["message"]


@pytest.mark.asyncio
@patch("api.conversation_runtime.build_rag_context", new_callable=AsyncMock)
@patch("api.conversation_runtime._notebook_id_for_session", new_callable=AsyncMock)
@patch("api.conversation_runtime.repo_query", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationMessage.get", new_callable=AsyncMock)
async def test_regeneration_reports_a_rag_context_failure(
    mock_get, mock_query, mock_notebook_id, mock_rag, default_user
):
    from open_notebook.domain.conversation import ConversationMessage

    target = ConversationMessage(
        id="chat_message:1",
        session="chat_session:1",
        type="human",
        content="old",
    )
    mock_get.return_value = target
    mock_notebook_id.return_value = "notebook:1"
    mock_rag.side_effect = DatabaseOperationError(
        "No embedding model configured. Please configure one in the Models section."
    )
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="rag", owner=default_user.id
    )

    events = [
        event
        async for event in stream_regeneration(
            default_user, session, "chat_message:1"
        )
    ]

    assert [event["type"] for event in events] == ["error", "complete"]
    assert "embedding model" in events[0]["message"]
