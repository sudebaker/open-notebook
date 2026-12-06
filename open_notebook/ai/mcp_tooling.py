"""Convert MCP tool definitions into LangChain tools for the chat runtime."""

import re
from typing import Any, Dict, Set, Tuple, Type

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


def _safe_field_name(raw_name: str, used: Set[str]) -> str:
    """Return a Pydantic-safe field name while preserving the MCP property."""
    name = raw_name.lstrip("_")
    if not name:
        name = "field"
    name = re.sub(r"[^0-9A-Za-z_]", "_", name)
    if name[0].isdigit() or name.startswith("model_"):
        name = f"f_{name}"
    candidate = name
    suffix = 1
    while candidate in used:
        candidate = f"{name}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _args_model(
    tool: McpToolDefinition,
) -> Tuple[Type[Any], Dict[str, str]]:
    properties = tool.input_schema.get("properties") or {}
    required = set(tool.input_schema.get("required") or [])
    fields: Dict[str, Any] = {}
    field_map: Dict[str, str] = {}
    used: Set[str] = set()
    for raw_name, schema in properties.items():
        if not isinstance(schema, dict):
            continue
        original = str(raw_name)
        safe = _safe_field_name(original, used)
        field_map[safe] = original
        type_name = str(schema.get("type") or "")
        python_type = _JSON_TYPES.get(type_name, Any)
        default = ... if original in required else None
        fields[safe] = (
            python_type,
            Field(default=default, description=schema.get("description") or ""),
        )
    model = create_model(f"{tool.name.title().replace('_', '')}Args", **fields)
    return model, field_map


def mcp_tool_to_langchain(tool: McpToolDefinition, client: McpClient) -> StructuredTool:
    args_schema, field_map = _args_model(tool)

    async def call(**kwargs: Any) -> str:
        arguments = {
            field_map.get(key, key): value
            for key, value in kwargs.items()
            if value is not None
        }
        result = await client.call_tool(tool.name, arguments)
        return result.text

    return StructuredTool.from_function(
        coroutine=call,
        name=tool.name,
        description=tool.description,
        args_schema=args_schema,
    )
