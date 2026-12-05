from unittest.mock import AsyncMock

import pytest

from open_notebook.ai.mcp_tooling import mcp_tool_to_langchain
from open_notebook.mcp_client import McpToolCallResult, McpToolDefinition


@pytest.mark.asyncio
async def test_mcp_tool_to_langchain_preserves_name_and_schema():
    client = AsyncMock()
    client.call_tool.return_value = McpToolCallResult(
        name="web_scraper",
        text="scraped",
        structured=None,
        is_error=False,
    )
    tool = McpToolDefinition(
        name="web_scraper",
        description="Scrape a URL",
        input_schema={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "URL"}},
            "required": ["url"],
        },
    )

    langchain_tool = mcp_tool_to_langchain(tool, client)
    result = await langchain_tool.ainvoke({"url": "https://example.com"})

    assert langchain_tool.name == "web_scraper"
    assert langchain_tool.description == "Scrape a URL"
    assert result == "scraped"
    client.call_tool.assert_awaited_once_with(
        "web_scraper", {"url": "https://example.com"}
    )
