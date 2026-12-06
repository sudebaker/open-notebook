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


@pytest.mark.asyncio
async def test_mcp_tool_sanitizes_leading_underscore_fields_and_maps_them_back():
    client = AsyncMock()
    client.call_tool.return_value = McpToolCallResult(
        name="analyze_data",
        text="analyzed",
        structured=None,
        is_error=False,
    )
    tool = McpToolDefinition(
        name="analyze_data",
        description="Analyze data",
        input_schema={
            "type": "object",
            "properties": {
                "__files__": {"type": "array", "description": "Files"},
                "file_name": {"type": "string", "description": "Filename"},
            },
            "required": ["file_name"],
        },
    )

    langchain_tool = mcp_tool_to_langchain(tool, client)
    schema = langchain_tool.args_schema.model_json_schema()

    assert "files__" in schema["properties"]
    assert "__files__" not in schema["properties"]

    result = await langchain_tool.ainvoke(
        {
            "file_name": "sales.csv",
            "files__": [{"url": "https://example.com/sales.csv"}],
        }
    )

    assert result == "analyzed"
    client.call_tool.assert_awaited_once_with(
        "analyze_data",
        {
            "file_name": "sales.csv",
            "__files__": [{"url": "https://example.com/sales.csv"}],
        },
    )
