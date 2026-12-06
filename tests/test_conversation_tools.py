from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.conversation_runtime import stream_tool_decision, stream_turn
from open_notebook.domain.conversation import ConversationToolCall
from open_notebook.domain.notebook import ChatSession
from open_notebook.mcp_client import McpToolCallResult, McpToolDefinition


class FakeBoundModel:
    async def astream(self, messages):
        yield SimpleNamespace(
            content="",
            tool_calls=[
                {"name": "web_scraper", "args": {"url": "https://example.com"}}
            ],
        )


class FakeToolModel:
    def bind_tools(self, tools):
        return FakeBoundModel()

    async def astream(self, messages):
        yield SimpleNamespace(content="unused")


class FakeMcpClient:
    def __init__(self, *args, **kwargs):
        pass

    async def list_tools(self):
        return [
            McpToolDefinition(
                name="web_scraper",
                description="Scrape a URL",
                input_schema={"type": "object", "properties": {}},
            )
        ]

    async def aclose(self):
        pass

    async def call_tool(self, name, arguments):
        raise AssertionError("call_tool must not run before approval")


@pytest.mark.asyncio
@patch("open_notebook.mcp_client.McpClient", new=FakeMcpClient)
@patch(
    "api.conversation_runtime.get_mcp_orchestrator_config",
    new=AsyncMock(return_value=("http://mcp", "key")),
)
@patch("api.conversation_runtime.mcp_tool_to_langchain", new=lambda tool, client: tool)
@patch("api.conversation_runtime.ConversationToolCall.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_tool_call_requires_approval_and_is_not_executed(
    mock_provision,
    mock_messages,
    mock_save,
    mock_tool_save,
    default_user,
):
    mock_messages.return_value = []
    mock_provision.return_value = FakeToolModel()
    session = ChatSession(
        id="chat_session:1",
        title="Tools",
        mode="model",
        owner=default_user.id,
        mcp_enabled=True,
        mcp_tools=["web_scraper"],
    )

    events = [
        event async for event in stream_turn(default_user, session, "scrape this")
    ]

    approval = [event for event in events if event["type"] == "tool_approval_required"]
    assert len(approval) == 1
    assert approval[0]["tool"] == "web_scraper"
    assert approval[0]["tool_call"]["tool"] == "web_scraper"
    assert approval[0]["tool_call"]["status"] == "pending"
    assert approval[0]["tool_call"]["arguments"] == {"url": "https://example.com"}
    mock_tool_save.assert_awaited_once()


class FakeDecisionMcp:
    def __init__(self, *args, **kwargs):
        pass

    async def call_tool(self, name, arguments):
        return McpToolCallResult(
            name=name, text="scraped content", structured=None, is_error=False
        )

    async def aclose(self):
        pass


@pytest.mark.asyncio
@patch("api.conversation_runtime.McpClient", new=FakeDecisionMcp)
@patch(
    "api.conversation_runtime.get_mcp_orchestrator_config",
    new=AsyncMock(return_value=("http://mcp", "key")),
)
@patch("api.conversation_runtime.ConversationToolCall.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationToolCall.get", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_approved_tool_continues_the_model(
    mock_provision,
    mock_messages,
    mock_message_save,
    mock_tool_get,
    mock_tool_save,
    default_user,
):
    mock_messages.return_value = []
    mock_provision.return_value = FakeToolModel()
    mock_tool_get.return_value = ConversationToolCall(
        id="chat_tool_call:1",
        session="chat_session:1",
        tool="web_scraper",
        arguments={"url": "https://example.com"},
        status="pending",
    )
    session = ChatSession(
        id="chat_session:1", title="Tools", mode="model", owner=default_user.id
    )

    events = [
        event
        async for event in stream_tool_decision(
            default_user, session, "chat_tool_call:1", True
        )
    ]

    assert any(event["type"] == "tool_result" for event in events)
    assert any(event["type"] == "message_complete" for event in events)
    mock_tool_save.assert_awaited_once()
