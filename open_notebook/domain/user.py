"""
Local user accounts and server-side sessions.

Phase 1 of multi-user support stores one local account per row in the `user`
table and one server-side session per row in the `session` table. Sessions are
addressed by an opaque bearer token that is returned to the caller exactly
once; only its SHA-256 digest is stored, so a leaked database row cannot be
replayed as a live token.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, ClassVar, Dict, Literal, Optional

from pydantic import field_validator

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.base import ObjectModel
from open_notebook.utils.passwords import verify_password

SESSION_TTL_DAYS: int = 30
SESSION_TOUCH_INTERVAL_SECONDS: int = 60


def normalize_username(value: str) -> str:
    """Canonical form of a username: trimmed and lowercased."""
    return value.strip().lower()


def hash_session_token(token: str) -> str:
    """SHA-256 hex digest of a raw session token, as stored in the database."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class User(ObjectModel):
    """A local account. Passwords are stored only as an encoded slow hash."""

    table_name: ClassVar[str] = "user"
    nullable_fields: ClassVar[set[str]] = set()

    username: str
    password_hash: str
    role: Literal["admin", "member"] = "member"
    status: Literal["active", "disabled"] = "active"

    @field_validator("username")
    @classmethod
    def normalize_username_field(cls, value: str) -> str:
        return normalize_username(value)

    @classmethod
    async def get_by_username(cls, username: str) -> Optional["User"]:
        """Look an account up by its canonical username, or return None."""
        rows = await repo_query(
            "SELECT * FROM user WHERE username = $username LIMIT 1",
            {"username": normalize_username(username)},
        )
        if not rows:
            return None
        return cls(**rows[0])

    @classmethod
    async def has_any(cls) -> bool:
        """True when at least one account exists, used to gate first-run setup."""
        rows = await repo_query("SELECT VALUE count() FROM user GROUP ALL")
        if not rows:
            return False
        first = rows[0]
        count = first.get("count", 0) if isinstance(first, dict) else first
        return bool(count)

    def check_password(self, password: str) -> bool:
        """Check a plaintext password against this account's stored hash."""
        return verify_password(password, self.password_hash)


class Session(ObjectModel):
    """A server-side session, keyed by the digest of its bearer token."""

    table_name: ClassVar[str] = "session"
    nullable_fields: ClassVar[set[str]] = {"user_agent"}

    token_hash: str
    user: str
    expires_at: datetime
    last_seen_at: datetime
    user_agent: Optional[str] = None

    def _prepare_save_data(self) -> Dict[str, Any]:
        # `user` is a record<user> column; a bare string is rejected by
        # SurrealDB, so convert it the same way other models handle records.
        data = super()._prepare_save_data()
        if data.get("user"):
            data["user"] = ensure_record_id(data["user"])
        return data

    @classmethod
    async def create_for_user(
        cls, user_id: str, *, user_agent: Optional[str] = None
    ) -> tuple["Session", str]:
        """Create a session and return it together with its raw token.

        The raw token is never stored: only its SHA-256 digest is persisted.
        """
        raw_token = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        session = cls(
            token_hash=hash_session_token(raw_token),
            user=user_id,
            expires_at=now + timedelta(days=SESSION_TTL_DAYS),
            last_seen_at=now,
            user_agent=user_agent,
        )
        await session.save()
        return session, raw_token

    @classmethod
    async def get_by_token(cls, token: str) -> Optional["Session"]:
        """Look up a session by its raw token, or return None."""
        rows = await repo_query(
            "SELECT * FROM session WHERE token_hash = $token_hash LIMIT 1",
            {"token_hash": hash_session_token(token)},
        )
        if not rows:
            return None
        return cls(**rows[0])

    async def touch(self) -> None:
        """Slide the expiry forward at most once per touch interval.

        Bumping on every request would write to the database for every call, so
        a session touched less than SESSION_TOUCH_INTERVAL_SECONDS ago is left
        alone.
        """
        if self.id is None:
            return

        now = datetime.now(timezone.utc)
        if self.last_seen_at is not None:
            last_seen_at = self.last_seen_at
            if last_seen_at.tzinfo is None:
                last_seen_at = last_seen_at.replace(tzinfo=timezone.utc)
            if (now - last_seen_at).total_seconds() < SESSION_TOUCH_INTERVAL_SECONDS:
                return

        expires_at = now + timedelta(days=SESSION_TTL_DAYS)
        await repo_query(
            "UPDATE $id SET last_seen_at = time::now(), expires_at = $expires_at;",
            {"id": ensure_record_id(self.id), "expires_at": expires_at},
        )
        self.last_seen_at = now
        self.expires_at = expires_at

    async def revoke(self) -> None:
        """Delete this session's row. A session that was never saved is a no-op."""
        if self.id is None:
            return
        await repo_query("DELETE $id;", {"id": ensure_record_id(self.id)})

    @classmethod
    async def revoke_for_user(cls, user_id: str) -> int:
        """Delete every session owned by an account and return how many."""
        # SurrealDB 2.x returns nothing from DELETE by default, so RETURN
        # BEFORE is what makes the deleted-row count available here.
        result = await repo_query(
            "DELETE session WHERE user = $user_id RETURN BEFORE;",
            {"user_id": ensure_record_id(user_id)},
        )
        return len(result)
