"""Convert MCP tool definitions into LangChain tools for the chat runtime."""

from typing import Any, Dict, Type

from langchain_core.tools import StructuredTool
from pydantic import Field, create_model

from open_notebook.mcp_client import McpClient, McpToolDefinition

_JSON_TYPES: Dict[str, Type[Any]] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "object": dict,
    "array": list,
}


def _args_model(tool: McpToolDefinition) -> Type[Any]:
    properties = tool.input_schema.get("properties") or {}
    required = set(tool.input_schema.get("required") or [])
    fields: Dict[str, Any] = {}
    for raw_name, schema in properties.items():
        if not isinstance(schema, dict):
            continue
        name = str(raw_name)
        type_name = str(schema.get("type") or "")
        python_type = _JSON_TYPES.get(type_name, Any)
        default = ... if name in required else None
        fields[name] = (
            python_type,
            Field(default=default, description=schema.get("description") or ""),
        )
    return create_model(f"{tool.name.title().replace('_', '')}Args", **fields)


def mcp_tool_to_langchain(tool: McpToolDefinition, client: McpClient) -> StructuredTool:
    args_schema = _args_model(tool)

    async def call(**kwargs: Any) -> str:
        result = await client.call_tool(tool.name, kwargs)
        return result.text

    return StructuredTool.from_function(
        coroutine=call,
        name=tool.name,
        description=tool.description,
        args_schema=args_schema,
    )
