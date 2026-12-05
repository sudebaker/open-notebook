"""Migration 35 defines the conversation storage used by the new chat.

Applied to an embedded SurrealDB: the four tables and the chat_session/model
fields exist, the down migration removes only what it added, and a second
application is idempotent.
"""

from pathlib import Path
from typing import Any

import pytest
from surrealdb import AsyncSurreal

from open_notebook.database.async_migrate import AsyncMigrationManager

MIGRATION_35 = Path("open_notebook/database/migrations/35.surrealql")
MIGRATION_35_DOWN = Path("open_notebook/database/migrations/35_down.surrealql")


def migration_35() -> tuple[Any, Any]:
    manager = AsyncMigrationManager()
    indexes = [
        index
        for index, migration in enumerate(manager.up_migrations)
        if "DEFINE TABLE IF NOT EXISTS chat_message SCHEMAFULL" in migration.sql
    ]
    assert len(indexes) == 1
    assert len(manager.up_migrations) == len(manager.down_migrations)
    index = indexes[0]
    return manager.up_migrations[index], manager.down_migrations[index]


def test_migration_35_files_exist_and_are_registered() -> None:
    up = MIGRATION_35.read_text()
    down = MIGRATION_35_DOWN.read_text()
    migration_35()
    for table in ("chat_message", "chat_attachment", "chat_share", "chat_tool_call"):
        assert f"DEFINE TABLE IF NOT EXISTS {table}" in up
        assert f"REMOVE TABLE IF EXISTS {table}" in down
    for field in (
        "mode",
        "system_prompt",
        "folder",
        "pinned",
        "mcp_enabled",
        "mcp_tools",
        "history_migrated",
    ):
        assert f"DEFINE FIELD IF NOT EXISTS {field} ON TABLE chat_session" in up
    assert "default_vision_model" in up
    assert "default_vision_model" in down


@pytest.mark.asyncio
async def test_migration_35_creates_conversation_tables_and_rolls_back() -> None:
    up, down = migration_35()
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("conversation_35", "migration")
        await db.query(
            """
            DEFINE TABLE chat_session SCHEMALESS;
            DEFINE TABLE source SCHEMALESS;
            DEFINE TABLE user SCHEMALESS;
            DEFINE TABLE open_notebook SCHEMALESS;
            CREATE chat_session:legacy SET title = "Legacy";
            CREATE source:1 SET title = "Doc";
            CREATE user:owner SET username = "owner";
            CREATE open_notebook:default_models;
            """
        )

        await db.query(up.sql)
        await db.query(up.sql)

        tables = await db.query("INFO FOR DB;")
        tables = tables[0] if isinstance(tables, list) else tables
        table_names = set(tables.get("tables", {}))
        assert {
            "chat_message",
            "chat_attachment",
            "chat_share",
            "chat_tool_call",
        } <= table_names

        await db.query(
            """
            CREATE chat_message:1 SET
              session = chat_session:legacy, type = "human",
              content = "hello", status = "complete";
            CREATE chat_attachment:1 SET
              session = chat_session:legacy, source = source:1,
              kind = "file", mode = "text", message = chat_message:1;
            CREATE chat_share:1 SET
              session = chat_session:legacy, owner = user:owner,
              shared_with = user:owner;
            CREATE chat_tool_call:1 SET
              session = chat_session:legacy, tool = "web_scraper",
              arguments = {url: "https://example.com"}, status = "pending";
            UPDATE chat_session:legacy SET
              mode = "rag", system_prompt = "Be useful",
              folder = "Research", pinned = true,
              mcp_enabled = true, mcp_tools = ["web_scraper"],
              history_migrated = true;
            UPDATE open_notebook:default_models SET
              default_vision_model = "model:vision";
            """
        )
        rows = await db.query("SELECT * FROM chat_session:legacy;")
        assert rows[0]["mode"] == "rag"
        assert rows[0]["history_migrated"] is True

        await db.query(down.sql)
        await db.query(down.sql)
        after = await db.query("INFO FOR DB;")
        after = after[0] if isinstance(after, list) else after
        after_tables = set(after.get("tables", {}))
        assert (
            not {"chat_message", "chat_attachment", "chat_share", "chat_tool_call"}
            & after_tables
        )

        await db.query(up.sql)
        assert await db.query("SELECT * FROM chat_message;") == []
