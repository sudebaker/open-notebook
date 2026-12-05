from unittest.mock import AsyncMock, patch

import pytest

from api.conversation_service import share_conversation
from open_notebook.domain.conversation import ConversationShare
from open_notebook.domain.notebook import ChatSession
from open_notebook.domain.user import User


@pytest.mark.asyncio
@patch("api.conversation_service.ConversationShare.save", new_callable=AsyncMock)
@patch("api.conversation_service._share_row", new_callable=AsyncMock)
@patch("api.conversation_service.User.get_by_username", new_callable=AsyncMock)
@patch("api.conversation_service.require_owner", new_callable=AsyncMock)
async def test_share_creates_a_read_only_share(
    mock_owner, mock_user, mock_share_row, mock_save, default_user
):
    mock_owner.return_value = (
        "chat_session:1",
        ChatSession(id="chat_session:1", title="Mine", owner=default_user.id),
    )
    mock_user.return_value = User(
        id="user:target",
        username="target",
        password_hash="pbkdf2v1$1$00$00",
        role="member",
        status="active",
    )
    mock_share_row.return_value = None

    share = await share_conversation(default_user, "chat_session:1", "target")

    assert isinstance(share, ConversationShare)
    assert share.shared_with == "user:target"
    mock_save.assert_awaited_once()
