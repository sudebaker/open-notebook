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


def _as_utc(value: datetime) -> datetime:
    """Treat a naive datetime as UTC so comparisons never mix awareness."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


class User(ObjectModel):
    """A local account. Passwords are stored only as an encoded slow hash.

    ``ObjectModel`` does not enable ``validate_assignment``, so the username
    validator runs on construction/validation only; assigning to
    ``user.username`` afterwards is not re-normalised.
    """

    table_name: ClassVar[str] = "user"
    nullable_fields: ClassVar[set[str]] = set()

    username: str
    password_hash: str
    role: Literal["admin", "member"] = "member"
    status: Literal["active", "disabled"] = "active"

    @field_validator("username")
    @classmethod
    def normalize_username_field(cls, value: str) -> str:
        normalized = normalize_username(value)
        if not normalized:
            raise ValueError("username cannot be empty")
        return normalized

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
    async def has_username(cls, username: str) -> bool:
        """True when an account already uses this canonical username."""
        rows = await repo_query(
            "SELECT id FROM user WHERE username = $username LIMIT 1",
            {"username": normalize_username(username)},
        )
        return bool(rows)

    @classmethod
    async def has_any(cls) -> bool:
        """True when at least one account exists, used to gate first-run setup.

        An unexpected result shape raises instead of reading as "no accounts":
        this value decides whether first-run setup is open, so it must fail
        closed rather than silently re-enable account creation.
        """
        rows = await repo_query("SELECT VALUE count() FROM user GROUP ALL")
        if not rows:
            return False
        return int(rows[0]["count"]) > 0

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
        """Look up a live session by its raw token, or return None.

        An expired token is treated exactly like an unknown one: the session
        does not exist. Expiry is filtered in the query and re-checked on the
        returned row so the model keeps that invariant on its own.
        """
        rows = await repo_query(
            "SELECT * FROM session WHERE token_hash = $token_hash"
            " AND expires_at > time::now() LIMIT 1",
            {"token_hash": hash_session_token(token)},
        )
        if not rows:
            return None
        session = cls(**rows[0])
        if _as_utc(session.expires_at) <= datetime.now(timezone.utc):
            return None
        return session

    async def touch(self) -> None:
        """Slide the expiry forward at most once per touch interval.

        Bumping on every request would write to the database for every call, so
        a live session touched less than SESSION_TOUCH_INTERVAL_SECONDS ago is
        left alone. An already-expired session is revoked instead of extended:
        the TTL is enforced here, not only at lookup time.
        """
        if self.id is None:
            return

        now = datetime.now(timezone.utc)
        if _as_utc(self.expires_at) <= now:
            await self.revoke()
            return

        if self.last_seen_at is not None:
            last_seen_at = _as_utc(self.last_seen_at)
            if (now - last_seen_at).total_seconds() < SESSION_TOUCH_INTERVAL_SECONDS:
                return

        expires_at = now + timedelta(days=SESSION_TTL_DAYS)
        # ``UPDATE ONLY`` never creates the target: a session deleted between
        # lookup and touch would otherwise leave a skeleton row behind.
        await repo_query(
            "UPDATE ONLY $id SET last_seen_at = time::now(), expires_at = $expires_at;",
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
