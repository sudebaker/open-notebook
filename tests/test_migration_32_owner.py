"""Migration 32 adds an optional ``owner`` to every user-authored table.

The migration is applied to embedded SurrealDB instances that already carry
rows, as the migration playbook requires, and the down migration must remove
exactly what the up migration added.
"""

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from surrealdb import AsyncSurreal, RecordID

from open_notebook.database.async_migrate import AsyncMigrationManager
from open_notebook.database.repository import ensure_record_id, parse_record_ids
from open_notebook.domain.base import ObjectModel, OwnedObjectModel
from open_notebook.domain.notebook import (
    ChatSession,
    Note,
    Notebook,
    Source,
    SourceInsight,
)
from open_notebook.domain.research import ResearchCandidate
from open_notebook.exceptions import InvalidInputError
from open_notebook.podcasts.models import PodcastEpisode

MIGRATIONS_DIR = (
    Path(__file__).parent.parent / "open_notebook" / "database" / "migrations"
)

TABLES = (
    "notebook",
    "source",
    "note",
    "source_insight",
    "chat_session",
    "research_candidate",
    "episode",
)

# chat_session is schemaless in a real install; the other tables are SCHEMAFULL.
# The migration must work on both kinds of table.
SCHEMALESS_TABLES = {"chat_session"}


def migration_32() -> tuple[Any, Any]:
    """Migration 32 by content, independent of the absolute list position."""
    manager = AsyncMigrationManager()
    assert len(manager.up_migrations) == len(manager.down_migrations)
    indexes = [
        index
        for index, migration in enumerate(manager.up_migrations)
        if "DEFINE FIELD IF NOT EXISTS owner ON TABLE notebook" in migration.sql
    ]
    assert len(indexes) == 1
    index = indexes[0]
    return manager.up_migrations[index], manager.down_migrations[index]


async def _define_legacy_tables(db: Any) -> None:
    """Install the seven target tables as a pre-migration install has them.

    The user table exists because ``owner`` is typed ``record<user>``. One row
    per table is created before the migration runs, so the tests also prove
    that existing data survives.
    """
    await db.query("DEFINE TABLE IF NOT EXISTS user SCHEMAFULL;")
    for table in TABLES:
        if table in SCHEMALESS_TABLES:
            await db.query(f"DEFINE TABLE IF NOT EXISTS {table};")
        else:
            await db.query(f"DEFINE TABLE IF NOT EXISTS {table} SCHEMAFULL;")
            await db.query(
                f"DEFINE FIELD IF NOT EXISTS label ON TABLE {table} TYPE option<string>;"
            )
        await db.query(f"CREATE {table}:legacy SET label = 'legacy';")


def test_migration_32_adds_owner_to_every_content_table():
    sql = (MIGRATIONS_DIR / "32.surrealql").read_text()
    for table in TABLES:
        assert (
            f"DEFINE FIELD IF NOT EXISTS owner ON TABLE {table} TYPE option<record<user>>;"
            in sql
        )
        assert (
            f"DEFINE INDEX IF NOT EXISTS idx_{table}_owner ON TABLE {table} COLUMNS owner CONCURRENTLY;"
            in sql
        )


def test_migration_32_down_reverses_the_up_migration():
    down = (MIGRATIONS_DIR / "32_down.surrealql").read_text()
    for table in TABLES:
        assert f"REMOVE INDEX IF EXISTS idx_{table}_owner ON TABLE {table};" in down
        assert f"REMOVE FIELD IF EXISTS owner ON TABLE {table};" in down


def test_migration_32_is_registered():
    manager = AsyncMigrationManager()
    up, _ = migration_32()
    index = next(
        index
        for index, migration in enumerate(manager.up_migrations)
        if migration.sql == up.sql
    )
    # 1-29 plus 31 (the other PR) and this one: migration 30 is not in this
    # branch, so 32 is the 31st registered entry (position 30). Once PR #18
    # lands the same assertions hold at position 31; the count follows the
    # numeric prefix rather than a hardcoded list length.
    numbered_up = sorted(
        int(path.name.split(".")[0])
        for path in MIGRATIONS_DIR.glob("*.surrealql")
        if not path.name.endswith("_down.surrealql")
    )
    assert index == numbered_up.index(32)
    assert index == len(manager.up_migrations) - 1
    assert (
        "DEFINE FIELD IF NOT EXISTS owner ON TABLE notebook"
        in manager.up_migrations[index].sql
    )
    assert (
        "REMOVE FIELD IF EXISTS owner ON TABLE notebook"
        in manager.down_migrations[index].sql
    )
    assert (MIGRATIONS_DIR / "32_down.surrealql").exists()


@pytest.mark.parametrize(
    "model",
    [
        Notebook,
        Source,
        Note,
        SourceInsight,
        ChatSession,
        ResearchCandidate,
        PodcastEpisode,
    ],
)
def test_content_models_expose_owner(model):
    assert issubclass(model, OwnedObjectModel)
    assert issubclass(model, ObjectModel)
    assert "owner" in model.model_fields
    assert "owner" in model.nullable_fields


def test_owner_is_normalized_to_a_record_id():
    assert Notebook(name="n", description="d").owner is None
    assert Notebook(name="n", description="d", owner=None).owner is None
    assert Notebook(name="n", description="d", owner="").owner is None
    assert Notebook(name="n", description="d", owner="user:1").owner == RecordID(
        "user", "1"
    )
    assert Notebook(
        name="n", description="d", owner=ensure_record_id("user:1")
    ).owner == RecordID("user", "1")


def test_owner_none_is_kept_in_save_data():
    """An ownerless row must not lose its owner key on a later save.

    ``ObjectModel.save()`` drops None fields unless they are listed in
    ``nullable_fields``; keeping ``owner`` there writes NONE, which leaves the
    row ownerless instead of a stale/absent field.
    """
    data = Notebook(name="n", description="d")._prepare_save_data()
    assert "owner" in data
    assert data["owner"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("order_by", ["name asc", "owner desc, name"])
async def test_get_all_for_owner_validates_order_by(order_by):
    with patch("open_notebook.domain.base.repo_query", new_callable=AsyncMock) as query:
        query.return_value = []
        await Notebook.get_all_for_owner("user:1", order_by=order_by)

    sql, _ = query.await_args.args
    assert f"ORDER BY {order_by}" in sql


@pytest.mark.asyncio
async def test_get_all_for_owner_rejects_invalid_order_by():
    with patch("open_notebook.domain.base.repo_query", new_callable=AsyncMock) as query:
        query.return_value = []
        with pytest.raises(InvalidInputError):
            await Notebook.get_all_for_owner("user:1", order_by="name; DROP TABLE note")


@pytest.mark.asyncio
async def test_get_all_for_owner_builds_the_expected_query():
    with patch("open_notebook.domain.base.repo_query", new_callable=AsyncMock) as query:
        query.return_value = []
        await Notebook.get_all_for_owner("user:1", order_by="name asc")

    sql, params = query.await_args.args
    assert "WHERE owner = $owner_id" in sql
    assert "ORDER BY name asc" in sql
    # The bound value must be a RecordID: SurrealDB does not compare a record
    # column against a plain string ("user:1" matches no row).
    assert params == {"owner_id": ensure_record_id("user:1")}


@pytest.mark.asyncio
async def test_get_all_for_owner_only_returns_that_owners_rows():
    """The filter, exercised against a real (embedded) SurrealDB engine."""
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("multiuser_32", "owner_filter")
        await db.query(
            "DEFINE TABLE notebook SCHEMAFULL;"
            "DEFINE FIELD name ON notebook TYPE string;"
            "DEFINE FIELD description ON notebook TYPE string;"
            "DEFINE FIELD owner ON notebook TYPE option<record<user>>;"
        )
        await db.query(
            "CREATE notebook:alice SET name = 'Alice notebook',"
            " description = 'a', owner = user:alice;"
            "CREATE notebook:bob SET name = 'Bob notebook',"
            " description = 'b', owner = user:bob;"
        )

        async def fake_repo_query(sql: str, params: Any = None) -> Any:
            # Mirror repo_query, which turns RecordIDs into strings on the way out.
            return parse_record_ids(await db.query(sql, params or {}))

        with patch("open_notebook.domain.base.repo_query", side_effect=fake_repo_query):
            rows = await Notebook.get_all_for_owner("user:alice")

        assert [notebook.name for notebook in rows] == ["Alice notebook"]
        assert str(rows[0].owner) == "user:alice"


@pytest.mark.asyncio
async def test_migration_32_adds_owner_columns_and_keeps_existing_data() -> None:
    up, _ = migration_32()
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("multiuser_32", "existing_data")
        await _define_legacy_tables(db)

        await db.query(up.sql)

        # Every table accepts an owner and reads it back.
        for table in TABLES:
            await db.query(f"UPDATE {table}:legacy SET owner = user:1;")
            rows = await db.query(f"SELECT * FROM {table};")
            assert len(rows) == 1
            assert str(rows[0]["owner"]) == "user:1"

        # A row that never got an owner keeps no owner key (no backfill).
        await db.query("CREATE notebook:ownerless SET name = 'ownerless';")
        ownerless = await db.query("SELECT * FROM notebook:ownerless;")
        assert "owner" not in ownerless[0] or ownerless[0].get("owner") is None

        # The indexes and the typed fields exist on every table.
        for table in TABLES:
            info = await db.query(f"INFO FOR TABLE {table};")
            assert "owner" in info["fields"]
            assert f"idx_{table}_owner" in info["indexes"]

        # Existing rows survive the migration.
        legacy = await db.query("SELECT * FROM notebook:legacy;")
        assert legacy[0]["label"] == "legacy"

        # The definition statements are all IF NOT EXISTS: idempotent.
        await db.query(up.sql)
        again = await db.query("SELECT * FROM notebook WHERE owner = user:1;")
        assert len(again) == 1


@pytest.mark.asyncio
async def test_migration_32_down_removes_fields_and_indexes_and_can_reapply() -> None:
    up, down = migration_32()
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("multiuser_32", "rollback")
        await _define_legacy_tables(db)
        await db.query(up.sql)
        for table in TABLES:
            await db.query(f"UPDATE {table}:legacy SET owner = user:1;")

        await db.query(down.sql)

        for table in TABLES:
            info = await db.query(f"INFO FOR TABLE {table};")
            assert "owner" not in info["fields"]
            assert f"idx_{table}_owner" not in info["indexes"]
            # Rows stay where they were.
            assert len(await db.query(f"SELECT * FROM {table};")) == 1

        # Rolling back twice must not explode.
        await db.query(down.sql)

        # And the migration can be installed again afterwards.
        await db.query(up.sql)
        for table in TABLES:
            info = await db.query(f"INFO FOR TABLE {table};")
            assert "owner" in info["fields"]
            assert f"idx_{table}_owner" in info["indexes"]
