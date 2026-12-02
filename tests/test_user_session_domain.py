from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from open_notebook.domain.user import (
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
    assert saved["session"].user == "user:1"
    assert saved["session"].user_agent == "pytest"
    assert saved["session"].expires_at > datetime.now(timezone.utc) + timedelta(days=29)


@pytest.mark.asyncio
async def test_get_by_token_hashes_the_token_before_querying():
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        query.return_value = []
        assert await Session.get_by_token("raw-token") is None

    query.assert_awaited_once()
    assert query.await_args.args[1] == {"token_hash": hash_session_token("raw-token")}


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
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        await fresh.touch()
    query.assert_not_awaited()

    stale = fresh.model_copy(update={"last_seen_at": now - timedelta(seconds=61)})
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        await stale.touch()
    query.assert_awaited_once()
    assert "expires_at" in query.await_args.args[0]


@pytest.mark.asyncio
async def test_revoke_for_user_deletes_all_their_sessions():
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        query.return_value = [{"id": "session:1"}, {"id": "session:2"}]
        assert await Session.revoke_for_user("user:1") == 2
    assert "DELETE session WHERE user = $user_id" in query.await_args.args[0]
