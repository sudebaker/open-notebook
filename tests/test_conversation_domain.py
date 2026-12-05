from open_notebook.domain.conversation import (
    ConversationAttachment,
    ConversationMessage,
    ConversationShare,
    ConversationToolCall,
)
from open_notebook.domain.notebook import ChatSession


def test_chat_session_defaults_to_untyped_for_legacy_source_sessions():
    session = ChatSession(title="Legacy")
    assert session.mode is None
    assert session.pinned is False
    assert session.mcp_enabled is False
    assert session.mcp_tools == []
    assert session.history_migrated is False


def test_conversation_message_defaults_to_complete():
    message = ConversationMessage(
        session="chat_session:1", type="human", content="hello"
    )
    assert message.status == "complete"
    assert message.attachments == []
    assert message.citations == []


def test_tool_call_defaults_to_pending():
    call = ConversationToolCall(
        session="chat_session:1",
        tool="web_scraper",
        arguments={"url": "https://example.com"},
    )
    assert call.status == "pending"


def test_share_requires_target_and_owner():
    share = ConversationShare(
        session="chat_session:1", owner="user:a", shared_with="user:b"
    )
    assert share.shared_with == "user:b"


def test_attachment_keeps_source_and_message_links():
    attachment = ConversationAttachment(
        session="chat_session:1",
        source="source:1",
        kind="image",
        mode="vision",
        message="chat_message:1",
    )
    assert attachment.source == "source:1"
    assert attachment.message == "chat_message:1"
