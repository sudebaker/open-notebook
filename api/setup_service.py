"""First-run setup: one-time token, env bootstrap and owner backfill.

The very first account created in an installation is the admin. It can be
created unattended from ``OPEN_NOTEBOOK_ADMIN_USER`` /
``OPEN_NOTEBOOK_ADMIN_PASSWORD``, or interactively through
``POST /api/auth/setup`` with a one-time token printed to the API log while no
account exists. Both paths create the admin and claim every ownerless content
row in a single SurrealDB transaction, so a second concurrent setup cannot
create a second admin or claim only part of the content.

A persistent ``setup_guard:first_admin`` record makes that one-admin invariant
hold even when the concurrent setups use different usernames. The guard
outlives the account table on purpose: deleting every user by hand does not
reopen first-run setup. An operator recovering from that state must also delete
the guard (``DELETE setup_guard:first_admin``), and the migration-31 rollback
drops the whole guard table.
"""

import os
import re
import secrets
from typing import Any, Optional

from loguru import logger

from open_notebook.database.repository import (
    db_connection,
    ensure_record_id,
    parse_record_ids,
)
from open_notebook.domain.user import User, normalize_username
from open_notebook.exceptions import ConflictError, InvalidInputError
from open_notebook.utils.passwords import hash_password

SETUP_TOKEN_BYTES: int = 48

# Tables that hold user-authored content and must be claimed by the first admin.
# Kept as a tuple so the setup transaction and the standalone re-claim path
# cannot drift apart.
OWNERLESS_TABLES: tuple[str, ...] = (
    "notebook",
    "source",
    "note",
    "source_insight",
    "chat_session",
    "research_candidate",
    "episode",
)

# Template for one owner claim. ``owner`` is ``$admin.id`` inside the setup
# transaction and ``$admin_id`` in the standalone re-claim path.
_OWNER_CLAIM_UPDATE = "UPDATE {table} SET owner = {owner} WHERE owner = NONE;"

# Fixed record created inside the setup transaction. Its id makes "first admin"
# a database-wide singleton: a second concurrent transaction cannot create the
# same record, so it fails and rolls back before creating a user or claiming
# content. The guard is separate from `user` because `has_any()` must only count
# real accounts.
_SETUP_GUARD_ID = "setup_guard:first_admin"

# SurrealDB reports a rejected unique index / duplicate guard as a result string
# rather than a driver exception; an overlapping transaction surfaces a
# retriable commit conflict instead. All of them mean a competing setup won.
_SETUP_CONFLICT_MARKERS = (
    "already contains",
    "already exists",
    "read or write conflict",
    "transaction conflict",
)

# Username policy from the multi-user design: trimmed, lowercased, 3-64 chars.
_USERNAME_PATTERN = re.compile(r"^[a-z0-9_.-]{3,64}$")
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 1024

_setup_token: Optional[str] = None


def _is_setup_conflict(message: str) -> bool:
    """Whether a SurrealDB error means another setup transaction won."""
    return any(marker in message for marker in _SETUP_CONFLICT_MARKERS)


def _owner_claim_updates(owner_expression: str) -> str:
    """Build one ``UPDATE`` per ownerless-content table."""
    return "\n".join(
        _OWNER_CLAIM_UPDATE.format(table=table, owner=owner_expression)
        for table in OWNERLESS_TABLES
    )


def _setup_transaction_sql() -> str:
    """SQL that creates the admin and claims every ownerless row atomically.

    ``RETURN $admin`` is the last statement that produces a value, which is
    what the SurrealDB driver exposes for a multi-statement query.
    """
    return "\n".join(
        (
            "BEGIN TRANSACTION;",
            f"LET $guard = (CREATE ONLY {_SETUP_GUARD_ID} CONTENT "
            "{ created_at: time::now() });",
            "LET $admin = (CREATE ONLY user CONTENT {",
            "  username: $username,",
            "  password_hash: $password_hash,",
            '  role: "admin",',
            '  status: "active"',
            "});",
            _owner_claim_updates("$admin.id"),
            "RETURN $admin;",
            "COMMIT TRANSACTION;",
        )
    )


def _claim_only_transaction_sql() -> str:
    """SQL used by :func:`claim_ownerless_content` to claim rows for an admin."""
    return "\n".join(
        (
            "BEGIN TRANSACTION;",
            _owner_claim_updates("$admin_id"),
            "COMMIT TRANSACTION;",
        )
    )


def _validate_query_result(result: Any, *, conflict_on_duplicate: bool = False) -> None:
    """Turn a SurrealDB result-string error into the right exception type."""
    if not isinstance(result, str):
        return
    if conflict_on_duplicate and _is_setup_conflict(result):
        raise ConflictError("Setup already completed")
    raise RuntimeError(result)


def validate_credentials(username: str, password: str) -> str:
    """Validate a new account's credentials and return the canonical username.

    Raises :class:`InvalidInputError` when the username does not match the
    design's policy or the password length is outside the accepted range.
    """
    normalized = normalize_username(username or "")
    if not _USERNAME_PATTERN.match(normalized):
        raise InvalidInputError(
            "Username must be 3-64 characters and may contain lowercase "
            "letters, digits, dots, underscores and hyphens."
        )
    if not isinstance(password, str) or not (
        PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH
    ):
        raise InvalidInputError(
            f"Password must be between {PASSWORD_MIN_LENGTH} and "
            f"{PASSWORD_MAX_LENGTH} characters."
        )
    return normalized


def get_setup_token() -> Optional[str]:
    """Return the current process's one-time setup token, if any."""
    return _setup_token


def clear_setup_token() -> None:
    """Discard the one-time setup token after a successful setup."""
    global _setup_token
    _setup_token = None


async def initialize_first_run() -> None:
    """Prepare first-run setup after database migrations.

    Returns immediately when an account already exists. Otherwise it either
    creates the admin from the environment or prints a fresh one-time setup
    token at WARNING level. The token is never printed once an account exists,
    and it is rotated on every process start.
    """
    global _setup_token

    if await User.has_any():
        clear_setup_token()
        return

    env_username = os.getenv("OPEN_NOTEBOOK_ADMIN_USER")
    env_password = os.getenv("OPEN_NOTEBOOK_ADMIN_PASSWORD")

    if env_username and env_password:
        try:
            admin = await create_first_admin(env_username, env_password)
        except ConflictError:
            # Another process won the first-run race; nothing left to do.
            logger.info("First-run admin was already created by another process.")
            clear_setup_token()
            return
        except InvalidInputError as exc:
            logger.warning(
                "OPEN_NOTEBOOK_ADMIN_USER/OPEN_NOTEBOOK_ADMIN_PASSWORD are "
                f"invalid ({exc}); falling back to the one-time setup token."
            )
        else:
            clear_setup_token()
            logger.success(
                "Created the first-run admin account "
                f"'{admin.username}' from OPEN_NOTEBOOK_ADMIN_USER/"
                "OPEN_NOTEBOOK_ADMIN_PASSWORD."
            )
            return
    elif env_username or env_password:
        logger.warning(
            "Only one of OPEN_NOTEBOOK_ADMIN_USER and "
            "OPEN_NOTEBOOK_ADMIN_PASSWORD is set; both are required to "
            "bootstrap the first admin. Falling back to the one-time setup "
            "token."
        )

    _setup_token = secrets.token_urlsafe(SETUP_TOKEN_BYTES)
    logger.warning(
        "FIRST-RUN SETUP REQUIRED. Enter this one-time setup token in the UI: "
        f"{_setup_token}"
    )


async def create_first_admin(username: str, password: str) -> User:
    """Create the first admin and claim ownerless content in one transaction.

    Raises :class:`ConflictError` when an account already exists (including a
    concurrent setup that won the race).
    """
    if await User.has_any():
        raise ConflictError("Setup already completed")

    normalized_username = validate_credentials(username, password)

    password_hash = hash_password(password)
    params = {"username": normalized_username, "password_hash": password_hash}

    try:
        async with db_connection() as connection:
            result = await connection.query(_setup_transaction_sql(), params)
    except Exception as exc:
        if _is_setup_conflict(str(exc)):
            raise ConflictError("Setup already completed") from exc
        raise

    _validate_query_result(result, conflict_on_duplicate=True)

    row = parse_record_ids(result)
    if not isinstance(row, dict):
        raise RuntimeError("Setup transaction did not return the created admin")

    return User(**row)


async def claim_ownerless_content(admin_id: str) -> None:
    """Backfill every ownerless content row to ``admin_id`` atomically.

    Public wrapper used by tests and by future re-claim operations; the
    first-run path embeds the same update statements in its own transaction.
    """
    async with db_connection() as connection:
        result = await connection.query(
            _claim_only_transaction_sql(),
            {"admin_id": ensure_record_id(admin_id)},
        )

    _validate_query_result(result)
