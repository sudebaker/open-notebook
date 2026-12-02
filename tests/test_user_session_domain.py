from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from open_notebook.database.repository import ensure_record_id
from open_notebook.domain.user import (
    SESSION_TOUCH_INTERVAL_SECONDS,
    SESSION_TTL_DAYS,
    Session,
    User,
    hash_session_token,
    normalize_username,
)


def test_normalize_username_trims_and_lowercases():
    assert normalize_username("  Alice.Example ") == "alice.example"


def test_hash_session_token_is_sha256_hex():
    # sha256("raw-token"); the brief carried the sha256("secret") digest here.
    assert hash_session_token("raw-token") == (
        "34d328009b123fbbb0dc93f18b3e6de1ecf7b1a5783c33dff7ffe1926f09e943"
    )


def test_user_check_password_uses_verify_password():
    user = User(username="alice", password_hash="encoded")
    with patch(
        "open_notebook.domain.user.verify_password", return_value=True
    ) as verify:
        assert user.check_password("pw") is True
    verify.assert_called_once_with("pw", "encoded")


def test_user_username_is_normalized_on_construction():
    user = User(username="  Alice.Example ", password_hash="encoded")
    assert user.username == "alice.example"


def test_user_rejects_blank_username():
    with pytest.raises(ValueError):
        User(username="   ", password_hash="encoded")


@pytest.mark.asyncio
async def test_create_for_user_returns_raw_token_and_stores_only_hash():
    saved = {}

    async def fake_save(self):
        saved["session"] = self
        self.id = "session:1"

    with patch.object(Session, "save", fake_save):
        session, token = await Session.create_for_user("user:1", user_agent="pytest")

    assert token
    assert session.token_hash == hash_session_token(token)
    assert token not in session.model_dump_json()
    assert saved["session"].user == "user:1"
    assert saved["session"].user_agent == "pytest"
    assert saved["session"].expires_at > datetime.now(timezone.utc) + timedelta(days=29)


@pytest.mark.asyncio
async def test_get_by_token_hashes_the_token_before_querying():
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        query.return_value = []
        assert await Session.get_by_token("raw-token") is None

    query.assert_awaited_once()
    assert "expires_at > time::now()" in query.await_args.args[0]
    assert query.await_args.args[1] == {"token_hash": hash_session_token("raw-token")}


@pytest.mark.asyncio
async def test_get_by_token_returns_none_for_expired_session():
    now = datetime.now(timezone.utc)
    expired_row = {
        "id": "session:1",
        "token_hash": hash_session_token("raw-token"),
        "user": "user:1",
        "expires_at": now - timedelta(seconds=1),
        "last_seen_at": now - timedelta(days=30),
    }
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        query.return_value = [expired_row]
        assert await Session.get_by_token("raw-token") is None


@pytest.mark.asyncio
async def test_get_by_token_returns_a_live_session():
    now = datetime.now(timezone.utc)
    live_row = {
        "id": "session:9",
        "token_hash": hash_session_token("raw-token"),
        "user": "user:1",
        "expires_at": now + timedelta(days=1),
        "last_seen_at": now,
    }
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        query.return_value = [live_row]
        session = await Session.get_by_token("raw-token")

    assert session is not None
    assert session.id == "session:9"


@pytest.mark.asyncio
async def test_touch_extends_expiry_and_is_noop_inside_interval():
    now = datetime.now(timezone.utc)
    fresh = Session(
        id="session:1",
        user="user:1",
        token_hash="h",
        expires_at=now + timedelta(days=1),
        last_seen_at=now,
    )
    fresh_expiry = fresh.expires_at
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        await fresh.touch()
    query.assert_not_awaited()
    assert fresh.last_seen_at == now
    assert fresh.expires_at == fresh_expiry

    stale = fresh.model_copy(
        update={
            "last_seen_at": now - timedelta(seconds=SESSION_TOUCH_INTERVAL_SECONDS + 1)
        }
    )
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        await stale.touch()
    query.assert_awaited_once()
    sql, params = query.await_args.args
    assert "UPDATE ONLY" in sql
    assert "expires_at" in sql

    expected_expiry = datetime.now(timezone.utc) + timedelta(days=SESSION_TTL_DAYS)
    assert abs((params["expires_at"] - expected_expiry).total_seconds()) < 5
    assert stale.expires_at == params["expires_at"]
    assert abs((stale.last_seen_at - datetime.now(timezone.utc)).total_seconds()) < 5
    assert stale.last_seen_at > now - timedelta(seconds=SESSION_TOUCH_INTERVAL_SECONDS)


@pytest.mark.asyncio
async def test_touch_revokes_expired_session_instead_of_extending():
    now = datetime.now(timezone.utc)
    expired = Session(
        id="session:2",
        user="user:1",
        token_hash="h",
        expires_at=now - timedelta(seconds=1),
        last_seen_at=now - timedelta(days=30),
    )
    original_expiry = expired.expires_at
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        await expired.touch()

    query.assert_awaited_once()
    sql, params = query.await_args.args
    assert "DELETE" in sql
    assert "UPDATE" not in sql
    assert params["id"] == ensure_record_id("session:2")
    assert expired.expires_at == original_expiry


@pytest.mark.asyncio
async def test_revoke_deletes_the_session_row():
    now = datetime.now(timezone.utc)
    session = Session(
        id="session:3",
        user="user:1",
        token_hash="h",
        expires_at=now + timedelta(days=1),
        last_seen_at=now,
    )
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        await session.revoke()

    query.assert_awaited_once()
    sql, params = query.await_args.args
    assert sql.strip().upper().startswith("DELETE")
    assert params["id"] == ensure_record_id("session:3")


@pytest.mark.asyncio
async def test_revoke_is_noop_for_unsaved_session():
    now = datetime.now(timezone.utc)
    session = Session(
        user="user:1",
        token_hash="h",
        expires_at=now + timedelta(days=1),
        last_seen_at=now,
    )
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        await session.revoke()

    query.assert_not_awaited()


@pytest.mark.asyncio
async def test_revoke_for_user_deletes_all_their_sessions():
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        query.return_value = [{"id": "session:1"}, {"id": "session:2"}]
        assert await Session.revoke_for_user("user:1") == 2
    assert "DELETE session WHERE user = $user_id" in query.await_args.args[0]
    assert "RETURN BEFORE" in query.await_args.args[0]


@pytest.mark.asyncio
async def test_has_any_reports_whether_accounts_exist():
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        query.return_value = []
        assert await User.has_any() is False

    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        query.return_value = [{"count": 2}]
        assert await User.has_any() is True


@pytest.mark.asyncio
async def test_has_any_fails_closed_on_unexpected_result_shape():
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        query.return_value = [{"total": 0}]
        with pytest.raises(KeyError):
            await User.has_any()
