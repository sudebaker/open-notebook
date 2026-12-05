from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.conversation_service import (
    ConversationMessageView,
    create_conversation,
    ensure_relational_history,
    export_markdown,
    get_conversation,
    share_conversation,
)
from open_notebook.domain.notebook import ChatSession, Notebook
from open_notebook.exceptions import InvalidInputError, NotFoundError


@pytest.mark.asyncio
async def test_rag_conversation_requires_a_notebook(default_user):
    with pytest.raises(InvalidInputError):
        await create_conversation(default_user, {"mode": "rag"})


@pytest.mark.asyncio
async def test_model_conversation_rejects_a_notebook(default_user):
    with pytest.raises(InvalidInputError):
        await create_conversation(
            default_user, {"mode": "model", "notebook_id": "notebook:1"}
        )


@pytest.mark.asyncio
@patch("api.conversation_service.Notebook.get", new_callable=AsyncMock)
async def test_rag_foreign_notebook_is_404(mock_get, default_user):
    mock_get.return_value = Notebook(
        id="notebook:1", name="Other", description="", owner="user:other"
    )
    with pytest.raises(NotFoundError):
        await create_conversation(
            default_user, {"mode": "rag", "notebook_id": "notebook:1"}
        )


@pytest.mark.asyncio
@patch("api.conversation_service._share_row", new_callable=AsyncMock)
@patch("api.conversation_service.ChatSession.get", new_callable=AsyncMock)
async def test_foreign_conversation_is_404(mock_get, mock_share, default_user):
    mock_get.return_value = ChatSession(
        id="chat_session:1", title="Other", owner="user:other"
    )
    mock_share.return_value = None
    with pytest.raises(NotFoundError):
        await get_conversation(default_user, "chat_session:1")


@pytest.mark.asyncio
@patch("api.conversation_service._share_row", new_callable=AsyncMock)
@patch("api.conversation_service.ChatSession.get", new_callable=AsyncMock)
async def test_shared_recipient_can_read(mock_get, mock_share, default_user):
    mock_get.return_value = ChatSession(
        id="chat_session:1", title="Shared", owner="user:other"
    )
    mock_share.return_value = {"id": "chat_share:1"}
    full_id, session = await get_conversation(default_user, "chat_session:1")
    assert full_id == "chat_session:1"
    assert session.title == "Shared"


@pytest.mark.asyncio
@patch("api.conversation_service.User.get_by_username", new_callable=AsyncMock)
@patch("api.conversation_service.require_owner", new_callable=AsyncMock)
async def test_share_rejects_self(mock_owner, mock_user, default_user):
    mock_owner.return_value = (
        "chat_session:1",
        ChatSession(id="chat_session:1", title="Mine", owner=default_user.id),
    )
    mock_user.return_value = default_user
    with pytest.raises(InvalidInputError):
        await share_conversation(default_user, "chat_session:1", "test-user")


@pytest.mark.asyncio
@patch("api.conversation_service.User.get_by_username", new_callable=AsyncMock)
@patch("api.conversation_service.require_owner", new_callable=AsyncMock)
async def test_share_unknown_user_is_404(mock_owner, mock_user, default_user):
    mock_owner.return_value = (
        "chat_session:1",
        ChatSession(id="chat_session:1", title="Mine", owner=default_user.id),
    )
    mock_user.return_value = None
    with pytest.raises(NotFoundError):
        await share_conversation(default_user, "chat_session:1", "nobody")


@pytest.mark.asyncio
@patch("api.conversation_service._notebook_id_for_session", new_callable=AsyncMock)
@patch("api.conversation_service.repo_query", new_callable=AsyncMock)
@patch("api.conversation_service.chat_graph.get_state")
@patch("api.conversation_service.ConversationMessage.save", new_callable=AsyncMock)
async def test_legacy_history_is_imported_once(
    mock_message_save, mock_state, mock_query, mock_notebook, default_user
):
    session = ChatSession(id="chat_session:1", title="Legacy", owner=default_user.id)
    mock_query.return_value = [{"total": 0}]
    mock_notebook.return_value = "notebook:1"
    mock_state.return_value = SimpleNamespace(
        values={
            "messages": [
                SimpleNamespace(type="human", content="hello"),
                SimpleNamespace(type="ai", content="hi"),
            ]
        }
    )

    with patch.object(
        ChatSession, "save", new_callable=AsyncMock
    ) as mock_session_save:
        await ensure_relational_history(session, default_user)
        await ensure_relational_history(session, default_user)

    assert mock_message_save.await_count == 2
    assert session.history_migrated is True
    mock_session_save.assert_awaited_once()


@pytest.mark.asyncio
@patch("api.conversation_service.list_messages", new_callable=AsyncMock)
@patch("api.conversation_service.get_conversation", new_callable=AsyncMock)
async def test_export_markdown_includes_messages_and_citations(
    mock_get, mock_messages, default_user
):
    mock_get.return_value = (
        "chat_session:1",
        ChatSession(id="chat_session:1", title="Research", owner=default_user.id),
    )
    mock_messages.return_value = [
        ConversationMessageView(
            id="chat_message:1",
            type="human",
            content="hello",
            citations=[],
        ),
        ConversationMessageView(
            id="chat_message:2",
            type="ai",
            content="answer",
            citations=[{"id": "source:1"}],
        ),
    ]

    markdown = await export_markdown(default_user, "chat_session:1")
    assert "# Research" in markdown
    assert "## User" in markdown
    assert "hello" in markdown
    assert "## Assistant" in markdown
    assert "Citations: source:1" in markdown
