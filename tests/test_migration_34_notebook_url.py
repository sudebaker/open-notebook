"""Migration 34 defines the per-notebook seen-URL cache.

Applied to an embedded SurrealDB that already carries unrelated data, as the
migration playbook requires: existing link sources are backfilled, a URL shared
by two notebooks gets one row per notebook, a source without a URL is skipped,
and a second application adds nothing.
"""

from typing import Any

import pytest
from surrealdb import AsyncSurreal

from open_notebook.database.async_migrate import AsyncMigrationManager


def migration_34() -> tuple[Any, Any]:
    manager = AsyncMigrationManager()
    # Locate migration 34 by content, not by absolute list position: later
    # migrations keep appending to the same lists.
    indexes = [
        index
        for index, migration in enumerate(manager.up_migrations)
        if "DEFINE TABLE IF NOT EXISTS notebook_url SCHEMAFULL;" in migration.sql
    ]
    assert len(indexes) == 1
    assert len(manager.up_migrations) == len(manager.down_migrations)
    index = indexes[0]
    up, down = manager.up_migrations[index], manager.down_migrations[index]
    assert "REMOVE TABLE" in down.sql
    return up, down


@pytest.mark.asyncio
async def test_migration_34_creates_the_table_and_backfills_existing_links() -> None:
    up, _ = migration_34()
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("notebook_url_34", "backfill")
        await db.query(
            """
            DEFINE TABLE notebook;
            DEFINE TABLE source;
            DEFINE TABLE reference TYPE RELATION FROM source TO notebook;
            CREATE notebook:1; CREATE notebook:2;
            CREATE source:1 SET asset = { url: "https://a.example/x" };
            CREATE source:2 SET asset = { url: NONE };
            CREATE source:3 SET asset = { url: "https://b.example/y" };
            RELATE source:1->reference->notebook:1;
            RELATE source:2->reference->notebook:1;
            RELATE source:1->reference->notebook:2;
            RELATE source:3->reference->notebook:2;
            """
        )

        await db.query(up.sql)

        rows = await db.query("SELECT notebook, url, status, source FROM notebook_url;")
        assert len(rows) == 3
        assert {row["url"] for row in rows} == {
            "https://a.example/x",
            "https://b.example/y",
        }
        assert all(row["status"] == "imported" for row in rows)

        # The definition statements are idempotent and the backfill does not
        # duplicate rows when the migration runs again.
        await db.query(up.sql)
        again = await db.query("SELECT * FROM notebook_url;")
        assert len(again) == 3

        # The status field only accepts the four documented outcomes. The
        # Python client returns the ASSERT failure as a result string (it does
        # not raise), and no row is created.
        await db.query(
            "CREATE notebook_url SET notebook = notebook:1,"
            " url = 'https://x.example', status = 'bogus';"
        )
        assert len(await db.query("SELECT * FROM notebook_url;")) == 3


@pytest.mark.asyncio
async def test_migration_34_down_drops_the_table_and_can_reapply() -> None:
    up, down = migration_34()
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("notebook_url_34", "rollback")
        await db.query(up.sql)
        await db.query(
            "CREATE notebook_url SET notebook = notebook:1,"
            " url = 'https://a.example/x', status = 'fetched';"
        )

        await db.query(down.sql)
        assert await db.query("SELECT * FROM notebook_url;") == []

        # Rolling back twice must not explode, and the feature can be installed
        # again afterwards.
        await db.query(down.sql)
        await db.query(up.sql)
        assert await db.query("SELECT * FROM notebook_url;") == []
