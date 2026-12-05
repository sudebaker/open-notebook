from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.conversation_service import ensure_relational_history
from open_notebook.domain.notebook import ChatSession


@pytest.mark.asyncio
@patch("api.conversation_service._notebook_id_for_session", new_callable=AsyncMock)
@patch("api.conversation_service.repo_query", new_callable=AsyncMock)
@patch("api.conversation_service.ConversationMessage.save", new_callable=AsyncMock)
async def test_source_session_is_not_imported_as_a_notebook_conversation(
    mock_save, mock_query, mock_notebook, default_user
):
    session = ChatSession(
        id="chat_session:source", title="Source chat", owner=default_user.id
    )
    mock_query.return_value = [{"total": 0}]
    mock_notebook.return_value = None

    await ensure_relational_history(session, default_user)

    mock_save.assert_not_awaited()
    assert session.history_migrated is False


@pytest.mark.asyncio
@patch("api.conversation_service._notebook_id_for_session", new_callable=AsyncMock)
@patch("api.conversation_service.repo_query", new_callable=AsyncMock)
@patch("api.conversation_service.chat_graph.get_state")
@patch("api.conversation_service.ConversationMessage.save", new_callable=AsyncMock)
async def test_legacy_notebook_checkpoint_is_imported_with_stable_order(
    mock_save, mock_state, mock_query, mock_notebook, default_user
):
    session = ChatSession(
        id="chat_session:legacy", title="Legacy", owner=default_user.id
    )
    mock_query.return_value = [{"total": 0}]
    mock_notebook.return_value = "notebook:1"
    mock_state.return_value = SimpleNamespace(
        values={
            "messages": [
                SimpleNamespace(type="human", content="first"),
                SimpleNamespace(type="ai", content="second"),
            ]
        }
    )

    saved = []

    async def capture_save(self):
        saved.append(self)

    with patch.object(ChatSession, "save", new_callable=AsyncMock):
        with patch(
            "api.conversation_service.ConversationMessage.save", new=capture_save
        ):
            await ensure_relational_history(session, default_user)

    assert [message.type for message in saved] == ["human", "ai"]
    assert [message.content for message in saved] == ["first", "second"]
