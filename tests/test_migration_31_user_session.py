"""Migration 31 defines the local account and session tables (multi-user, §1).

The migration only adds schema: `user` holds local accounts (username,
password hash, role, status) and `session` holds server-side sessions keyed by
a token hash. Nothing consumes the tables yet. Applied to an embedded SurrealDB
that already carries unrelated data, as the migration playbook requires: the
new tables must coexist with existing rows and never require an empty database.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from surrealdb import AsyncSurreal

from open_notebook.database.async_migrate import AsyncMigration, AsyncMigrationManager

MIGRATIONS_DIR = Path("open_notebook/database/migrations")
MIGRATION = MIGRATIONS_DIR / "31.surrealql"


def numbered_migration_files(direction: str) -> list[tuple[int, Path]]:
    """Existing migration files for one direction, sorted by numeric prefix.

    ``direction`` is ``"up"`` (``N.surrealql``) or ``"down"``
    (``N_down.surrealql``). The numeric prefix is the database version that
    ``AsyncMigrationRunner`` maps to a list position.
    """
    suffix = "" if direction == "up" else "_down"
    pattern = re.compile(rf"^(\d+){suffix}\.surrealql$")
    numbered = []
    for path in MIGRATIONS_DIR.glob("*.surrealql"):
        match = pattern.match(path.name)
        if match:
            numbered.append((int(match.group(1)), path))
    return sorted(numbered)


def test_migration_31_defines_user_and_session():
    sql = MIGRATION.read_text()
    assert "DEFINE TABLE IF NOT EXISTS user SCHEMAFULL;" in sql
    assert "DEFINE FIELD IF NOT EXISTS username ON TABLE user TYPE string;" in sql
    assert "DEFINE FIELD IF NOT EXISTS password_hash ON TABLE user TYPE string;" in sql
    assert (
        'DEFINE FIELD IF NOT EXISTS role ON TABLE user TYPE string DEFAULT "member"'
        ' ASSERT $value IN ["admin", "member"];' in sql
    )
    assert (
        'DEFINE FIELD IF NOT EXISTS status ON TABLE user TYPE string DEFAULT "active"'
        ' ASSERT $value IN ["active", "disabled"];' in sql
    )
    assert (
        "DEFINE FIELD IF NOT EXISTS created ON user DEFAULT time::now()"
        " VALUE $before OR time::now();" in sql
    )
    assert (
        "DEFINE FIELD IF NOT EXISTS updated ON user DEFAULT time::now()"
        " VALUE time::now();" in sql
    )
    assert (
        "DEFINE INDEX IF NOT EXISTS idx_user_username ON TABLE user COLUMNS username"
        " UNIQUE CONCURRENTLY;" in sql
    )
    assert "DEFINE TABLE IF NOT EXISTS session SCHEMAFULL;" in sql
    assert "DEFINE FIELD IF NOT EXISTS token_hash ON TABLE session TYPE string;" in sql
    assert "DEFINE FIELD IF NOT EXISTS user ON TABLE session TYPE record<user>;" in sql
    assert (
        "DEFINE FIELD IF NOT EXISTS expires_at ON TABLE session TYPE datetime;" in sql
    )
    assert (
        "DEFINE FIELD IF NOT EXISTS last_seen_at ON TABLE session TYPE datetime;" in sql
    )
    assert (
        "DEFINE FIELD IF NOT EXISTS user_agent ON TABLE session TYPE option<string>;"
        in sql
    )
    assert (
        "DEFINE FIELD IF NOT EXISTS created ON session DEFAULT time::now()"
        " VALUE $before OR time::now();" in sql
    )
    assert (
        "DEFINE FIELD IF NOT EXISTS updated ON session DEFAULT time::now()"
        " VALUE time::now();" in sql
    )
    assert (
        "DEFINE INDEX IF NOT EXISTS idx_session_token_hash ON TABLE session"
        " COLUMNS token_hash UNIQUE CONCURRENTLY;" in sql
    )
    assert (
        "DEFINE INDEX IF NOT EXISTS idx_session_user ON TABLE session COLUMNS user"
        " CONCURRENTLY;" in sql
    )
    assert (
        "DEFINE INDEX IF NOT EXISTS idx_session_expires ON TABLE session"
        " COLUMNS expires_at CONCURRENTLY;" in sql
    )


def registered_index(manager: AsyncMigrationManager) -> int:
    """Locate migration 31 by content, not by absolute list position.

    Migration 30 ships in a separate PR (#18), so the absolute index depends on
    merge order; this helper must keep working before and after that rebase.
    """
    indexes = [
        index
        for index, migration in enumerate(manager.up_migrations)
        if "DEFINE TABLE IF NOT EXISTS user SCHEMAFULL;" in migration.sql
    ]
    assert len(indexes) == 1
    return indexes[0]


def test_migration_31_is_registered_with_a_down_file() -> None:
    manager = AsyncMigrationManager()
    assert len(manager.up_migrations) == len(manager.down_migrations)
    index = registered_index(manager)
    up_numbers = [number for number, _ in numbered_migration_files("up")]
    # Its position follows migration 29 and matches its own numeric prefix
    # among the files that exist today (30 may close the gap later).
    assert index > up_numbers.index(29)
    assert index == up_numbers.index(31)
    assert "DEFINE TABLE IF NOT EXISTS session SCHEMAFULL;" in (
        manager.up_migrations[index].sql
    )
    assert "REMOVE TABLE IF EXISTS session;" in manager.down_migrations[index].sql
    assert "REMOVE TABLE IF EXISTS setup_guard;" in manager.down_migrations[index].sql
    assert (MIGRATIONS_DIR / "31_down.surrealql").exists()


def test_registered_migrations_are_in_numeric_order() -> None:
    """Registration order must follow numeric prefixes, not merge order.

    ``AsyncMigrationRunner`` maps database version N to list index N - 1. If a
    rebase appended migration 30 after migration 31, version 30 would map to the
    wrong entry and be silently skipped. Every existing file must be registered
    at its numeric position, in both directions.
    """
    manager = AsyncMigrationManager()
    for direction, registered in (
        ("up", manager.up_migrations),
        ("down", manager.down_migrations),
    ):
        numbered = numbered_migration_files(direction)
        numbers = [number for number, _ in numbered]
        assert numbers == sorted(set(numbers)), (
            f"{direction}: unexpected duplicate numeric prefixes"
        )
        assert len(registered) == len(numbered), (
            f"{direction}: {len(registered)} migrations registered but"
            f" {len(numbered)} files exist"
        )
        for position, ((number, path), migration) in enumerate(
            zip(numbered, registered)
        ):
            assert migration.sql == AsyncMigration.from_file(str(path)).sql, (
                f"{direction} list position {position} must hold migration"
                f" {number} ({path.name})"
            )


def migration_31() -> tuple[Any, Any]:
    manager = AsyncMigrationManager()
    assert len(manager.up_migrations) == len(manager.down_migrations)
    index = registered_index(manager)
    up, down = manager.up_migrations[index], manager.down_migrations[index]
    assert "user" in up.sql and "session" in up.sql
    assert "REMOVE TABLE" in down.sql
    return up, down


@pytest.mark.asyncio
async def test_migration_31_creates_the_tables_and_keeps_existing_data() -> None:
    up, _ = migration_31()
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("multiuser_31", "existing_data")
        # Unrelated data as a version-30 install would hold it.
        await db.query(
            "CREATE notebook:legacy SET name = 'Legacy notebook',"
            " description = 'must survive';"
        )

        await db.query(up.sql)

        # A user row persists; the declared defaults apply.
        await db.query(
            "CREATE user:1 SET username = 'alice', password_hash = 'hash-1';"
        )
        users = await db.query("SELECT * FROM user;")
        assert len(users) == 1
        user = users[0]
        assert str(user["id"]) == "user:1"
        assert user["username"] == "alice"
        assert user["password_hash"] == "hash-1"
        assert user["role"] == "member"
        assert user["status"] == "active"
        assert user["created"] is not None
        assert user["updated"] is not None

        # A session row points at the user and round-trips its timestamps.
        await db.query(
            "CREATE session:1 SET token_hash = 'token-1', user = user:1,"
            " expires_at = time::now() + 1h, last_seen_at = time::now();"
        )
        sessions = await db.query("SELECT * FROM session;")
        assert len(sessions) == 1
        session = sessions[0]
        assert str(session["id"]) == "session:1"
        assert session["token_hash"] == "token-1"
        assert str(session["user"]) == "user:1"
        assert session["expires_at"] is not None
        assert session["last_seen_at"] is not None
        # user_agent is optional and stays absent when not supplied.
        assert session.get("user_agent") is None

        # Existing unrelated data survives the migration.
        notebooks = await db.query("SELECT * FROM notebook;")
        assert notebooks[0]["name"] == "Legacy notebook"

        # The definition statements are all IF NOT EXISTS: idempotent.
        await db.query(up.sql)
        again = await db.query("SELECT * FROM user;")
        assert len(again) == 1


@pytest.mark.asyncio
async def test_migration_31_down_drops_both_tables_and_can_reapply() -> None:
    up, down = migration_31()
    db: Any
    async with AsyncSurreal("mem://") as db:
        await db.use("multiuser_31", "rollback")
        await db.query(up.sql)
        await db.query(
            "CREATE user:1 SET username = 'alice', password_hash = 'hash-1';"
        )
        await db.query(
            "CREATE session:1 SET token_hash = 'token-1', user = user:1,"
            " expires_at = time::now() + 1h, last_seen_at = time::now();"
        )
        await db.query("CREATE setup_guard:first_admin SET created_at = time::now();")

        await db.query(down.sql)

        assert await db.query("SELECT * FROM session;") == []
        assert await db.query("SELECT * FROM user;") == []
        assert await db.query("SELECT * FROM setup_guard;") == []

        # Rolling back twice must not explode.
        await db.query(down.sql)

        # And the tables can be installed again afterwards.
        await db.query(up.sql)
        assert await db.query("SELECT * FROM session;") == []
        assert await db.query("SELECT * FROM user;") == []
