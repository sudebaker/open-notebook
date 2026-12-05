from unittest.mock import AsyncMock

import pytest

from open_notebook.mcp_client import McpClient, McpToolCallResult, McpToolDefinition


@pytest.mark.asyncio
async def test_list_tools_reads_the_mcp_catalogue():
    client = McpClient("http://mcp.example", "key")
    client._ensure_session = AsyncMock()
    client._rpc = AsyncMock(
        return_value={
            "tools": [
                {
                    "name": "web_scraper",
                    "description": "Scrape a URL",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"url": {"type": "string"}},
                        "required": ["url"],
                    },
                }
            ]
        }
    )

    tools = await client.list_tools()

    assert tools == [
        McpToolDefinition(
            name="web_scraper",
            description="Scrape a URL",
            input_schema={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        )
    ]
    client._rpc.assert_awaited_once_with("tools/list", {}, use_session=True)


@pytest.mark.asyncio
async def test_call_tool_returns_public_result():
    client = McpClient("http://mcp.example", "key")

    class Outcome:
        text = "result"
        structured = {"ok": True}
        is_error = False

    client._call_tool = AsyncMock(return_value=Outcome())

    result = await client.call_tool("web_scraper", {"url": "https://example.com"})

    assert isinstance(result, McpToolCallResult)
    assert result.text == "result"
    assert result.structured == {"ok": True}
    client._call_tool.assert_awaited_once_with(
        "web_scraper", {"url": "https://example.com"}
    )
