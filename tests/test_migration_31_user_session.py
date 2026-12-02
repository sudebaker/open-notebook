"""Migration 31 defines the local account and session tables (multi-user, §1).

The migration only adds schema: `user` holds local accounts (username,
password hash, role, status) and `session` holds server-side sessions keyed by
a token hash. Nothing consumes the tables yet. Applied to an embedded SurrealDB
that already carries unrelated data, as the migration playbook requires: the
new tables must coexist with existing rows and never require an empty database.
"""

from pathlib import Path
from typing import Any

import pytest
from surrealdb import AsyncSurreal

from open_notebook.database.async_migrate import AsyncMigrationManager

MIGRATION = Path("open_notebook/database/migrations/31.surrealql")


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

    Migration 30 ships in a separate PR (#18). Depending on merge order the
    manager holds 30 (1-29 + 31) or 31 entries, but the up/down lists must stay
    aligned and migration 31 must remain the latest registered one.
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
    # Appended last: no later migration is registered on top of it.
    assert index == len(manager.up_migrations) - 1
    assert "DEFINE TABLE IF NOT EXISTS session SCHEMAFULL;" in (
        manager.up_migrations[index].sql
    )
    assert "REMOVE TABLE IF EXISTS session;" in manager.down_migrations[index].sql
    assert Path("open_notebook/database/migrations/31_down.surrealql").exists()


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

        await db.query(down.sql)

        assert await db.query("SELECT * FROM session;") == []
        assert await db.query("SELECT * FROM user;") == []

        # Rolling back twice must not explode.
        await db.query(down.sql)

        # And the tables can be installed again afterwards.
        await db.query(up.sql)
        assert await db.query("SELECT * FROM session;") == []
        assert await db.query("SELECT * FROM user;") == []
