# Multi-user Phase 1 (Private Multi-User) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver Phase 1 of the multi-user design: local accounts, server-side sessions, an admin role, per-user ownership and scoping of all private content, admin-only infrastructure writes, and a frontend login/setup/admin-users experience.

**Architecture:** `user` and `session` tables replace the shared password. A FastAPI `get_current_user` dependency validates an opaque Bearer token (hashed at rest) through a short-lived in-process cache and is attached at router level; every content query filters by the six (seven, including `episode`) `owner` fields. First-run setup creates the first admin and backfills ownerless rows in one transaction. Admin writes are guarded by `require_admin`; reads needed by members stay open.

**Tech Stack:** Python 3.11/3.12, FastAPI, SurrealDB 2.x, Pydantic, `surreal-commands` 1.3.x, Next.js 16 / React 19 / TypeScript / Zustand / TanStack Query, Vitest.

**Spec:** `docs/7-DEVELOPMENT/multi-user-design.md` (Phase 1 is §7, owner decisions are §9); `docs/7-DEVELOPMENT/decisions/PDR-0XX-multi-user.md`.

## Global Constraints

- Python is pinned to `>=3.11.5,<3.13`; run backend commands through `uv run`.
- Backend gate: `uv run pytest tests/` and `uv run ruff check .` must pass; add `uv run ruff format --check .` and `uv run python -m mypy .` when the change touches Python types.
- Frontend gate inside `frontend/`: `npm run lint`, `npm run test`, `npm run build`.
- Conventional Commits for every commit and PR title (`feat(auth): …`, `fix(sources): …`, `docs: …`).
- English in code, identifiers, comments, commit messages, docs and PR bodies. Spanish only in product strings the user sees or when explicitly requested.
- Secrets never travel in chat, commits, READMEs or shared documents; `.env` stays out of git.
- One migration per PR, numbered in merge order, with a matching `_down.surrealql` file; never consolidate after a migration has touched `main` (ADR-006). Next free numbers are **30** and **31** when this work starts from `main` (verified against `open_notebook/database/migrations/`). Open PR #18 (Integrations settings) already claims **30**; if it lands first, use **31** and **32** (and re-check the list before writing the files).
- SurrealDB tables are mostly `SCHEMAFULL`; `ObjectModel.save()` skips `None` fields, so a field that may be `None` must be in `nullable_fields`; omitted `option` fields are absent keys in raw rows, so read with `row.get(...)`.
- Password hashes: PBKDF2-HMAC-SHA256, per-user random salt, **600_000** iterations, encoded as `pbkdf2v1$<iterations>$<salt_hex>$<hash_hex>`.
- Session token: opaque random **32 bytes** (`secrets.token_urlsafe(32)`), returned once, stored only as a SHA-256 hex digest. Sliding expiry **30 days**, `last_seen_at` touched at most **once per minute**, concurrent sessions allowed.
- Session cache TTL: **30 seconds** (builder call), invalidated on logout and on any revocation.
- Setup token: `secrets.token_urlsafe(48)` (builder call), printed to the API log while no user exists, valid for the process lifetime until a user exists.
- Login rate limit: per normalised username + client IP, token bucket capacity **5**, refill **1 token every 30 seconds** (builder call); excess gets HTTP **429** with `Retry-After`.
- Username normalisation (builder call): trim, lowercase, `^[a-z0-9_.-]{3,64}$`; password length **8–1024** characters.
- Public paths only: `GET /api/auth/status`, `POST /api/auth/setup`, `POST /api/auth/login`, `GET /api/config`, `GET /health`. Every other `/api` route requires a session. FastAPI's generated `/docs`, `/openapi.json` and `/redoc` remain reachable because they expose no data (see Review Focus); `GET /` requires a session.
- **404, never 403**, for a record the caller cannot see. 403 is reserved for admin-only writes and for filesystem containment failures.
- Admin-only writes: models, provider credentials, app settings, transformations, episode profiles, speaker profiles and `rebuild_embeddings`. Reads the UI needs stay open to members: models, transformations, capabilities and languages.
- An admin gets no extra content visibility; admin routes manage users and infrastructure only.
- All 14 locales must receive every new frontend string: `bn-IN`, `ca-ES`, `de-DE`, `en-US`, `es-ES`, `fr-FR`, `it-IT`, `ja-JP`, `pl-PL`, `pt-BR`, `ru-RU`, `tr-TR`, `zh-CN`, `zh-TW`.
- Any new frontend styling uses the existing design tokens and `components/ui` primitives; no hard-coded colours.
- Every user-visible change adds one entry under `## [Unreleased]` in the one matching CHANGELOG section (`### Added`, `### Changed`, `### Security`, …); never create a duplicate section.
- Do not plan or implement groups, `notebook_share`, or any Phase 2 sharing behaviour.

## Review Focus

1. **Cross-user id guessing.** A second user requests another user's notebook, source, note, insight, chat session, podcast episode, download, duplicate probe, search result or job id; a reasonable person expects **404** and no body data on every such endpoint, never 403 or a partial record. Tests live in Tasks 8–12, 14 and 17.
2. **First-run setup.** Two clients hit setup at once, setup is called when a user already exists, or the setup token is wrong; a reasonable person expects exactly one admin, no second admin, no ownerless pre-existing content, and a clear 401/403/409 instead of a half-claimed database. Tests live in Task 5.
3. **Session lifecycle.** An expired token, a token revoked by logout, a token belonging to a disabled user, or a cached token after revocation; a reasonable person expects **401** immediately, no stale access from the 30-second cache, and `last_seen_at` sliding without a write on every request. Tests live in Task 7.
4. **Admin boundary.** A member calls a write endpoint for models, credentials, settings, transformations, profiles or rebuild, and an admin opens another user's notebook; a reasonable person expects **403 for the member write** and **404 for the admin content read**, while member reads of models/transformations/capabilities/languages keep working. Tests live in Tasks 15 and 17.
5. **Legacy and empty data.** A job queued before the upgrade has no `user_id`, and a fresh user has no notebooks for Search/Ask; a reasonable person expects legacy jobs not to be claimable by a member, no job to assign an owner when `user_id` is absent, the first admin to own pre-existing content, and an empty search scope to return no corpus instead of the whole database. Tests live in Tasks 5, 13, 14 and 17.

## File Structure

| Area | Files |
|---|---|
| Schema | `open_notebook/database/migrations/30*.surrealql`, `31*.surrealql`, `open_notebook/database/async_migrate.py` |
| Auth domain | `open_notebook/utils/passwords.py`, `open_notebook/domain/user.py` |
| Auth API | `api/auth.py`, `api/ownership.py`, `api/setup_service.py`, `api/rate_limit.py`, `api/routers/auth.py`, `api/routers/users.py` |
| Ownership | `open_notebook/domain/base.py`, `open_notebook/domain/notebook.py`, `open_notebook/domain/research.py`, `open_notebook/podcasts/models.py` |
| Scoping | `api/routers/notebooks.py`, `sources.py`, `notes.py`, `insights.py`, `chat.py`, `source_chat.py`, `_chat_shared.py`, `podcasts.py`, `search.py`, `commands.py`, `research.py`, `embedding.py`, `models.py`, `transformations.py` |
| Jobs | `commands/base.py`, all `commands/*_commands.py` input classes, `api/command_service.py`, `api/podcast_service.py` |
| Frontend | `frontend/src/lib/stores/auth-store.ts`, `frontend/src/lib/hooks/use-auth.ts`, `frontend/src/components/auth/*`, `frontend/src/components/settings/UsersManager.tsx`, `frontend/src/lib/api/users.ts`, dashboard pages, 14 locale files |
| Docs | `docs/7-DEVELOPMENT/decisions/*`, `docs/7-DEVELOPMENT/{multi-user-design,architecture,development-setup,security}.md`, `CHANGELOG.md`, `.env.example`, compose files |

---

### Task 1: Migration 30 — `user` and `session` tables

**Files:**
- Create: `open_notebook/database/migrations/30.surrealql`
- Create: `open_notebook/database/migrations/30_down.surrealql`
- Modify: `open_notebook/database/async_migrate.py:98-217` (append entries 30 to both lists)
- Test: `tests/test_migration_30_user_session.py`

**Interfaces:**
- Consumes: existing `AsyncMigration.from_file` / `AsyncMigrationManager` contract.
- Produces: tables `user` (`username`, `password_hash`, `role`, `status`, `created`, `updated`) and `session` (`token_hash`, `user`, `created`, `expires_at`, `last_seen_at`, `user_agent`); unique indexes on `user.username` and `session.token_hash`.

- [ ] **Step 1: Write the failing test**

```python
from pathlib import Path

from open_notebook.database.async_migrate import AsyncMigrationManager

MIGRATION = Path("open_notebook/database/migrations/30.surrealql")


def test_migration_30_defines_user_and_session():
    sql = MIGRATION.read_text()
    assert "DEFINE TABLE IF NOT EXISTS user SCHEMAFULL;" in sql
    assert "DEFINE FIELD IF NOT EXISTS username ON TABLE user TYPE string;" in sql
    assert "DEFINE FIELD IF NOT EXISTS password_hash ON TABLE user TYPE string;" in sql
    assert "DEFINE INDEX IF NOT EXISTS idx_user_username ON TABLE user COLUMNS username UNIQUE CONCURRENTLY;" in sql
    assert "DEFINE TABLE IF NOT EXISTS session SCHEMAFULL;" in sql
    assert "DEFINE FIELD IF NOT EXISTS token_hash ON TABLE session TYPE string;" in sql
    assert "DEFINE FIELD IF NOT EXISTS user ON TABLE session TYPE record<user>;" in sql
    assert "DEFINE FIELD IF NOT EXISTS expires_at ON TABLE session TYPE datetime;" in sql
    assert "DEFINE INDEX IF NOT EXISTS idx_session_token_hash ON TABLE session COLUMNS token_hash UNIQUE CONCURRENTLY;" in sql


def test_migration_30_is_registered_with_a_down_file():
    manager = AsyncMigrationManager()
    assert len(manager.up_migrations) == 30
    assert len(manager.down_migrations) == 30
    assert "DEFINE TABLE IF NOT EXISTS user SCHEMAFULL;" in manager.up_migrations[29].sql
    assert Path("open_notebook/database/migrations/30_down.surrealql").exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_migration_30_user_session.py -v`
Expected: FAIL — `30.surrealql` does not exist / manager still has 29 migrations.

- [ ] **Step 3: Write `30.surrealql`, `30_down.surrealql` and register migration 30**

`30.surrealql` must contain exactly these definitions (plus comments):

```surql
DEFINE TABLE IF NOT EXISTS user SCHEMAFULL;
DEFINE FIELD IF NOT EXISTS username ON TABLE user TYPE string;
DEFINE FIELD IF NOT EXISTS password_hash ON TABLE user TYPE string;
DEFINE FIELD IF NOT EXISTS role ON TABLE user TYPE string DEFAULT "member" ASSERT $value IN ["admin", "member"];
DEFINE FIELD IF NOT EXISTS status ON TABLE user TYPE string DEFAULT "active" ASSERT $value IN ["active", "disabled"];
DEFINE FIELD IF NOT EXISTS created ON user DEFAULT time::now() VALUE $before OR time::now();
DEFINE FIELD IF NOT EXISTS updated ON user DEFAULT time::now() VALUE time::now();
DEFINE INDEX IF NOT EXISTS idx_user_username ON TABLE user COLUMNS username UNIQUE CONCURRENTLY;

DEFINE TABLE IF NOT EXISTS session SCHEMAFULL;
DEFINE FIELD IF NOT EXISTS token_hash ON TABLE session TYPE string;
DEFINE FIELD IF NOT EXISTS user ON TABLE session TYPE record<user>;
DEFINE FIELD IF NOT EXISTS created ON session DEFAULT time::now() VALUE $before OR time::now();
DEFINE FIELD IF NOT EXISTS updated ON session DEFAULT time::now() VALUE time::now();
DEFINE FIELD IF NOT EXISTS expires_at ON TABLE session TYPE datetime;
DEFINE FIELD IF NOT EXISTS last_seen_at ON TABLE session TYPE datetime;
DEFINE FIELD IF NOT EXISTS user_agent ON TABLE session TYPE option<string>;
DEFINE INDEX IF NOT EXISTS idx_session_token_hash ON TABLE session COLUMNS token_hash UNIQUE CONCURRENTLY;
DEFINE INDEX IF NOT EXISTS idx_session_user ON TABLE session COLUMNS user CONCURRENTLY;
DEFINE INDEX IF NOT EXISTS idx_session_expires ON TABLE session COLUMNS expires_at CONCURRENTLY;
```

`30_down.surrealql`:

```surql
REMOVE TABLE IF EXISTS session;
REMOVE TABLE IF EXISTS user;
```

Append `AsyncMigration.from_file("open_notebook/database/migrations/30.surrealql")` and its `_down` counterpart to the two lists in `AsyncMigrationManager.__init__`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_migration_30_user_session.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add open_notebook/database/migrations/30.surrealql open_notebook/database/migrations/30_down.surrealql open_notebook/database/async_migrate.py tests/test_migration_30_user_session.py
git commit -m "feat(auth): add user and session schema (migration 30)"
```

---

### Task 2: Password hashing

**Files:**
- Create: `open_notebook/utils/passwords.py`
- Test: `tests/test_password_hashing.py`

**Interfaces:**
- Produces:
  - `PASSWORD_HASH_SCHEME: str = "pbkdf2v1"`
  - `PASSWORD_HASH_ITERATIONS: int = 600_000`
  - `hash_password(password: str, *, iterations: int = PASSWORD_HASH_ITERATIONS) -> str`
  - `verify_password(password: str, encoded: str) -> bool`

- [ ] **Step 1: Write the failing test**

```python
import pytest

from open_notebook.utils.passwords import (
    PASSWORD_HASH_ITERATIONS,
    hash_password,
    verify_password,
)


def test_hash_uses_documented_format_and_default_iterations():
    encoded = hash_password("correct horse battery staple")
    scheme, iterations, salt, digest = encoded.split("$")
    assert scheme == "pbkdf2v1"
    assert int(iterations) == PASSWORD_HASH_ITERATIONS == 600_000
    assert len(bytes.fromhex(salt)) == 16
    assert len(bytes.fromhex(digest)) == 32


def test_verify_accepts_only_the_original_password():
    encoded = hash_password("s3cret", iterations=1)
    assert verify_password("s3cret", encoded) is True
    assert verify_password("S3cret", encoded) is False
    assert verify_password("", encoded) is False


def test_two_hashes_of_the_same_password_use_different_salts():
    first = hash_password("same", iterations=1)
    second = hash_password("same", iterations=1)
    assert first != second
    assert verify_password("same", first)
    assert verify_password("same", second)


@pytest.mark.parametrize("encoded", ["", "plain", "pbkdf2v1$1$zz$00", "pbkdf2v1$x$00$00", "pbkdf2v1$1$00"])
def test_malformed_hash_returns_false_instead_of_raising(encoded):
    assert verify_password("anything", encoded) is False


def test_unicode_password_round_trips():
    encoded = hash_password("pässwörd-中文", iterations=1)
    assert verify_password("pässwörd-中文", encoded)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_password_hashing.py -v`
Expected: FAIL — `ModuleNotFoundError: open_notebook.utils.passwords`.

- [ ] **Step 3: Implement `open_notebook/utils/passwords.py`**

Use `secrets.token_bytes(16)` for the salt and `hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)`. Encode both as lowercase hex. `verify_password` parses the four `$`-separated parts, returns `False` on any parse error, re-derives with the stored iteration count, and compares with `hmac.compare_digest`. Reject iteration counts outside `1..10_000_000` and non-UTF-8 input defensively.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_password_hashing.py -v`
Expected: PASS (all 7 tests).

- [ ] **Step 5: Commit**

```bash
git add open_notebook/utils/passwords.py tests/test_password_hashing.py
git commit -m "feat(auth): add PBKDF2 password hashing"
```

---

### Task 3: `User` and `Session` domain models

**Files:**
- Create: `open_notebook/domain/user.py`
- Test: `tests/test_user_session_domain.py`

**Interfaces:**
- Consumes: `ObjectModel`, `repo_query`, `hash_password` / `verify_password`.
- Produces:
  - `class User(ObjectModel)`: fields `username: str`, `password_hash: str`, `role: Literal["admin", "member"] = "member"`, `status: Literal["active", "disabled"] = "active"`; classmethods `get_by_username(cls, username: str) -> Optional[User]`, `has_any(cls) -> bool`; method `check_password(self, password: str) -> bool`.
  - `normalize_username(value: str) -> str`
  - `class Session(ObjectModel)`: fields `token_hash: str`, `user: str`, `expires_at: datetime`, `last_seen_at: datetime`, `user_agent: Optional[str]`; `create_for_user(cls, user_id: str, *, user_agent: Optional[str] = None) -> tuple[Session, str]`, `get_by_token(cls, token: str) -> Optional[Session]`, `touch(self) -> None`, `revoke(self) -> None`, `revoke_for_user(cls, user_id: str) -> int`.
  - `hash_session_token(token: str) -> str`
  - `SESSION_TTL_DAYS: int = 30`, `SESSION_TOUCH_INTERVAL_SECONDS: int = 60`.

- [ ] **Step 1: Write the failing test**

```python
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
    assert hash_session_token("raw-token") == (
        "2bb80d537b1da3e38bd30361aa855686bde0eacd7162fef6a25fe97bf527a25b"
    )


def test_user_check_password_uses_verify_password():
    user = User(username="alice", password_hash="encoded")
    with patch("open_notebook.domain.user.verify_password", return_value=True) as verify:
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
    with patch(
        "open_notebook.domain.user.repo_query", new_callable=AsyncMock
    ) as query:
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

    stale = fresh.model_copy(
        update={"last_seen_at": now - timedelta(seconds=61)}
    )
    with patch("open_notebook.domain.user.repo_query", new_callable=AsyncMock) as query:
        await stale.touch()
    query.assert_awaited_once()
    assert "expires_at" in query.await_args.args[0]


@pytest.mark.asyncio
async def test_revoke_for_user_deletes_all_their_sessions():
    with patch(
        "open_notebook.domain.user.repo_query", new_callable=AsyncMock
    ) as query:
        query.return_value = [{"id": "session:1"}, {"id": "session:2"}]
        assert await Session.revoke_for_user("user:1") == 2
    assert "DELETE session WHERE user = $user_id" in query.await_args.args[0]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_user_session_domain.py -v`
Expected: FAIL — `open_notebook.domain.user` does not exist.

- [ ] **Step 3: Implement the models**

`User.get_by_username` lowercases with `normalize_username`, queries `SELECT * FROM user WHERE username = $username LIMIT 1`, and returns `cls(**rows[0])` or `None`. `User.has_any` runs `SELECT VALUE count() FROM user GROUP ALL` and returns `bool(count)`. Set `table_name: ClassVar[str] = "user"` and `nullable_fields: ClassVar[set[str]] = set()`.

`Session` sets `table_name = "session"` and `nullable_fields = {"user_agent"}`. `create_for_user` builds `secrets.token_urlsafe(32)`, hashes it, sets `expires_at = now + 30 days`, `last_seen_at = now`, saves with `await session.save()`, and returns `(session, raw_token)`. `get_by_token` queries by `token_hash`; return `None` when the row is missing. `touch()` does nothing when `last_seen_at` is newer than 60 seconds; otherwise it runs one `UPDATE $id SET last_seen_at = time::now(), expires_at = $expires_at;` with a fresh 30-day expiry, and updates the instance. `revoke()` runs `DELETE $id`; `revoke_for_user` runs `DELETE session WHERE user = $user_id` and returns the number of deleted rows.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_user_session_domain.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add open_notebook/domain/user.py tests/test_user_session_domain.py
git commit -m "feat(auth): add user and session domain models"
```

---

### Task 4: Migration 31 — `owner` fields and owned models

**Files:**
- Create: `open_notebook/database/migrations/31.surrealql`
- Create: `open_notebook/database/migrations/31_down.surrealql`
- Modify: `open_notebook/database/async_migrate.py` (append migration 31)
- Modify: `open_notebook/domain/base.py` (add `OwnedObjectModel` and `get_all_for_owner`)
- Modify: `open_notebook/domain/notebook.py` (`Notebook`, `Source`, `Note`, `SourceInsight`, `ChatSession`)
- Modify: `open_notebook/domain/research.py` (`ResearchCandidate`)
- Modify: `open_notebook/podcasts/models.py` (`PodcastEpisode`)
- Test: `tests/test_migration_31_owner.py`

**Interfaces:**
- Consumes: `ensure_record_id`, `ObjectModel`.
- Produces:
  - `class OwnedObjectModel(ObjectModel)`: `owner: Optional[Union[str, RecordID]] = None`; `nullable_fields` includes `"owner"`; validator converts a non-empty string to `RecordID`.
  - `ObjectModel.get_all_for_owner(cls, owner_id: str, order_by: Optional[str] = None) -> List[ObjectModel]`.
  - `owner` present on `Notebook`, `Source`, `Note`, `SourceInsight`, `ChatSession`, `ResearchCandidate`, `PodcastEpisode`.

- [ ] **Step 1: Write the failing test**

```python
from pathlib import Path

import pytest

from open_notebook.database.async_migrate import AsyncMigrationManager
from open_notebook.domain.base import ObjectModel, OwnedObjectModel
from open_notebook.domain.notebook import (
    ChatSession,
    Note,
    Notebook,
    Source,
    SourceInsight,
)
from open_notebook.domain.research import ResearchCandidate
from open_notebook.podcasts.models import PodcastEpisode

TABLES = (
    "notebook",
    "source",
    "note",
    "source_insight",
    "chat_session",
    "research_candidate",
    "episode",
)


def test_migration_31_adds_owner_to_every_content_table():
    sql = Path("open_notebook/database/migrations/31.surrealql").read_text()
    for table in TABLES:
        assert f"DEFINE FIELD IF NOT EXISTS owner ON TABLE {table} TYPE option<record<user>>;" in sql
        assert f"DEFINE INDEX IF NOT EXISTS idx_{table}_owner ON TABLE {table} COLUMNS owner CONCURRENTLY;" in sql


def test_migration_31_is_registered():
    manager = AsyncMigrationManager()
    assert len(manager.up_migrations) == 31
    assert "DEFINE FIELD IF NOT EXISTS owner ON TABLE notebook" in manager.up_migrations[30].sql
    assert Path("open_notebook/database/migrations/31_down.surrealql").exists()


@pytest.mark.parametrize(
    "model",
    [Notebook, Source, Note, SourceInsight, ChatSession, ResearchCandidate, PodcastEpisode],
)
def test_content_models_expose_owner(model):
    assert issubclass(model, OwnedObjectModel)
    assert "owner" in model.model_fields
    assert "owner" in model.nullable_fields


@pytest.mark.asyncio
async def test_get_all_for_owner_filters_by_owner():
    from unittest.mock import AsyncMock, patch

    with patch("open_notebook.domain.base.repo_query", new_callable=AsyncMock) as query:
        query.return_value = []
        await Notebook.get_all_for_owner("user:1", order_by="name asc")

    sql, params = query.await_args.args
    assert "WHERE owner = $owner_id" in sql
    assert "ORDER BY name asc" in sql
    assert params == {"owner_id": "user:1"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_migration_31_owner.py -v`
Expected: FAIL — migration 31 missing and models have no `owner`.

- [ ] **Step 3: Implement migration 31 and the owned-model base**

`31.surrealql` adds, for each table in `TABLES`, the field and index lines asserted above. `31_down.surrealql` removes the indexes then the fields for the same seven tables.

In `base.py`, add `OwnedObjectModel` after `ObjectModel` (same module, so `ObjectModel` subclasses can import it). The validator must reuse `ensure_record_id`; empty/`None` stays `None`. `get_all_for_owner` validates `order_by` through `_validate_order_by`, builds `SELECT * FROM {table_name} WHERE owner = $owner_id` plus an optional `ORDER BY`, and instantiates `cls(**row)` exactly like `get_all`.

Change the seven models to extend `OwnedObjectModel`; keep existing `nullable_fields` and add `"owner"` where a subclass already overrides it (`ChatSession` becomes `{"model_override", "owner"}`).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_migration_31_owner.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add open_notebook/database/migrations/31.surrealql open_notebook/database/migrations/31_down.surrealql open_notebook/database/async_migrate.py open_notebook/domain/base.py open_notebook/domain/notebook.py open_notebook/domain/research.py open_notebook/podcasts/models.py tests/test_migration_31_owner.py
git commit -m "feat(ownership): add owner fields and owned model base (migration 31)"
```

---

### Task 5: First-run setup token, env bootstrap and owner backfill

**Files:**
- Create: `api/setup_service.py`
- Modify: `api/routers/auth.py` (`GET /auth/status`, `POST /auth/setup`)
- Modify: `api/models.py` (`UserResponse`, `SetupRequest`, `AuthResponse`)
- Modify: `api/main.py` (call `initialize_first_run()` in `lifespan` after migrations)
- Test: `tests/test_setup_flow.py`

**Interfaces:**
- Consumes: `User`, `Session`, `hash_password`, `db_connection`.
- Produces:
  - `UserResponse {id, username, role, status, created}`, `SetupRequest {token, username, password}`, `AuthResponse {token: str, user: UserResponse}` in `api/models.py`.
  - `SETUP_TOKEN_BYTES: int = 48`
  - `initialize_first_run() -> None`
  - `get_setup_token() -> Optional[str]`
  - `clear_setup_token() -> None`
  - `create_first_admin(username: str, password: str) -> User` (atomic; raises `ConflictError` if a user already exists)
  - `claim_ownerless_content(admin_id: str) -> None` (public wrapper used by tests/ops; `create_first_admin` embeds the same update statements in its single setup transaction)
  - `GET /api/auth/status -> {"needs_setup": bool}`
  - `POST /api/auth/setup` body `{"token": str, "username": str, "password": str}` -> `201 {"token": str, "user": UserResponse}`

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.user import User


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.mark.asyncio
async def test_initialize_first_run_logs_token_when_no_users(monkeypatch):
    from api import setup_service

    monkeypatch.setattr(User, "has_any", AsyncMock(return_value=False))
    monkeypatch.delenv("OPEN_NOTEBOOK_ADMIN_USER", raising=False)
    monkeypatch.delenv("OPEN_NOTEBOOK_ADMIN_PASSWORD", raising=False)
    setup_service.clear_setup_token()

    with patch.object(setup_service.logger, "warning") as warning:
        await setup_service.initialize_first_run()

    token = setup_service.get_setup_token()
    assert token and len(token) >= 48
    assert token in warning.call_args.args[0]


@pytest.mark.asyncio
async def test_initialize_first_run_creates_env_admin_when_configured(monkeypatch):
    from api import setup_service

    monkeypatch.setattr(User, "has_any", AsyncMock(return_value=False))
    monkeypatch.setenv("OPEN_NOTEBOOK_ADMIN_USER", "admin")
    monkeypatch.setenv("OPEN_NOTEBOOK_ADMIN_PASSWORD", "secret-pass")
    created = User(id="user:1", username="admin", password_hash="h", role="admin")
    with patch.object(setup_service, "create_first_admin", AsyncMock(return_value=created)) as make:
        await setup_service.initialize_first_run()
    make.assert_awaited_once_with("admin", "secret-pass")


def test_status_reports_needs_setup(client):
    with patch("api.routers.auth.User.has_any", AsyncMock(return_value=True)):
        assert client.get("/api/auth/status").json() == {"needs_setup": False}
    with patch("api.routers.auth.User.has_any", AsyncMock(return_value=False)):
        assert client.get("/api/auth/status").json() == {"needs_setup": True}


def test_setup_rejects_wrong_token(client):
    with patch("api.routers.auth.get_setup_token", return_value="right"):
        response = client.post(
            "/api/auth/setup",
            json={"token": "wrong", "username": "admin", "password": "secret-pass"},
        )
    assert response.status_code == 403


def test_setup_conflicts_when_a_user_exists(client):
    with patch("api.routers.auth.User.has_any", AsyncMock(return_value=True)):
        response = client.post(
            "/api/auth/setup",
            json={"token": "any", "username": "admin", "password": "secret-pass"},
        )
    assert response.status_code == 409


def test_setup_returns_auth_response(client):
    user = User(id="user:1", username="admin", password_hash="h", role="admin")
    with patch("api.routers.auth.get_setup_token", return_value="tok"), patch(
        "api.routers.auth.create_first_admin", AsyncMock(return_value=user)
    ), patch(
        "api.routers.auth.Session.create_for_user",
        AsyncMock(return_value=(MagicMock(), "raw-token")),
    ):
        response = client.post(
            "/api/auth/setup",
            json={"token": "tok", "username": "admin", "password": "secret-pass"},
        )
    assert response.status_code == 201
    assert response.json()["token"] == "raw-token"
    assert response.json()["user"]["role"] == "admin"


@pytest.mark.asyncio
async def test_claim_ownerless_content_updates_all_content_tables():
    from api import setup_service

    connection = MagicMock()
    connection.query = AsyncMock()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=connection)
    cm.__aexit__ = AsyncMock(return_value=None)

    with patch.object(setup_service, "db_connection", return_value=cm):
        await setup_service.claim_ownerless_content("user:1")

    sql = connection.query.await_args.args[0]
    assert sql.startswith("BEGIN TRANSACTION;")
    for table in (
        "notebook",
        "source",
        "note",
        "source_insight",
        "chat_session",
        "research_candidate",
        "episode",
    ):
        assert f"UPDATE {table} SET owner = $admin_id WHERE owner = NONE;" in sql
    assert sql.rstrip().endswith("COMMIT TRANSACTION;")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_setup_flow.py -v`
Expected: FAIL — `api.setup_service` and the new auth routes do not exist.

- [ ] **Step 3: Implement the setup service and endpoints**

`initialize_first_run` returns immediately if `await User.has_any()`. If both `OPEN_NOTEBOOK_ADMIN_USER` and `OPEN_NOTEBOOK_ADMIN_PASSWORD` are set, call `create_first_admin` and log success. If only one is set, log a warning and fall through to the token. Otherwise generate `secrets.token_urlsafe(48)`, store it in module global `_setup_token`, and log at WARNING level: `FIRST-RUN SETUP REQUIRED. Enter this one-time setup token in the UI: {token}`.

`create_first_admin` hashes the password before opening the transaction, then uses one `db_connection()` query. `claim_ownerless_content` opens the same transaction envelope but starts from the `UPDATE` block (used by tests and by any future re-claim operation); keep the update lines in one module-level tuple so the two paths cannot drift.

```surql
BEGIN TRANSACTION;
LET $admin = (CREATE ONLY user CONTENT {
  username: $username,
  password_hash: $password_hash,
  role: "admin",
  status: "active"
});
UPDATE notebook SET owner = $admin.id WHERE owner = NONE;
UPDATE source SET owner = $admin.id WHERE owner = NONE;
UPDATE note SET owner = $admin.id WHERE owner = NONE;
UPDATE source_insight SET owner = $admin.id WHERE owner = NONE;
UPDATE chat_session SET owner = $admin.id WHERE owner = NONE;
UPDATE research_candidate SET owner = $admin.id WHERE owner = NONE;
UPDATE episode SET owner = $admin.id WHERE owner = NONE;
COMMIT TRANSACTION;
```

Check `User.has_any()` before the transaction and translate a unique-index failure into `ConflictError("Setup already completed")`. `clear_setup_token()` sets `_setup_token = None` after a successful setup.

`POST /auth/setup`: 409 if `await User.has_any()`, 403 if `not secrets.compare_digest(token, get_setup_token() or "")`, 400 for username/password validation errors, otherwise `create_first_admin`, `clear_setup_token()`, create a session, and return `AuthResponse`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_setup_flow.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/setup_service.py api/routers/auth.py api/main.py tests/test_setup_flow.py
git commit -m "feat(auth): add first-run setup token and admin bootstrap"
```

---

### Task 6: Login, logout, me, password change and login rate limiting

**Files:**
- Modify: `api/routers/auth.py`
- Modify: `api/models.py` (add auth request/response models)
- Modify: `api/auth.py` (create the minimal `get_current_user`; Task 7 adds the cache and router-level protection)
- Create: `api/rate_limit.py`
- Test: `tests/test_auth_endpoints.py`

**Interfaces:**
- Consumes: `User`, `Session`, `hash_password`, `verify_password`, `UserResponse`, `SetupRequest`, `AuthResponse` (Task 5).
- Produces:
  - `async def get_current_user(request: Request) -> User` (non-cached here; Task 7 adds the cache)
  - `LoginRequest {username, password}`, `PasswordChangeRequest {current_password, new_password}` in `api/models.py`.
  - `TokenBucket` and `LoginRateLimiter`; module singleton `login_rate_limiter`; `LOGIN_RATE_LIMIT_CAPACITY = 5`, `LOGIN_RATE_LIMIT_REFILL_SECONDS = 30`.
  - `POST /api/auth/login` -> `AuthResponse`
  - `POST /api/auth/logout` (Bearer required) -> `{"message": "Logged out"}`
  - `GET /api/auth/me` (Bearer required) -> `UserResponse`
  - `POST /api/auth/password` (Bearer required) body `{current_password, new_password}` -> `{"message": "Password changed"}`

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.user import User
from open_notebook.utils.passwords import hash_password


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.fixture
def default_user():
    return User(
        id="user:test",
        username="test-user",
        password_hash="pbkdf2v1$1$00$00",
        role="admin",
        status="active",
    )


@pytest.fixture(autouse=True)
def auth_override(default_user):
    from api.auth import get_current_user
    from api.main import app

    app.dependency_overrides[get_current_user] = lambda: default_user
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture(autouse=True)
def reset_login_limiter():
    from api.rate_limit import login_rate_limiter

    login_rate_limiter.clear()
    yield
    login_rate_limiter.clear()


def _user(password="pw") -> User:
    return User(
        id="user:1",
        username="alice",
        password_hash=hash_password(password, iterations=1),
        role="admin",
        status="active",
    )


def test_login_returns_token_and_user(client):
    with patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=_user())), patch(
        "api.routers.auth.Session.create_for_user",
        AsyncMock(return_value=(MagicMock(), "raw-token")),
    ):
        response = client.post(
            "/api/auth/login", json={"username": " ALICE ", "password": "pw"}
        )
    assert response.status_code == 200
    assert response.json()["token"] == "raw-token"
    assert response.json()["user"] == {
        "id": "user:1",
        "username": "alice",
        "role": "admin",
        "status": "active",
        "created": None,
    }


def test_login_rejects_wrong_password_with_401(client):
    with patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=_user())):
        response = client.post(
            "/api/auth/login", json={"username": "alice", "password": "wrong"}
        )
    assert response.status_code == 401


def test_login_rejects_disabled_user_with_403(client):
    user = _user()
    user.status = "disabled"
    with patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=user)):
        response = client.post(
            "/api/auth/login", json={"username": "alice", "password": "pw"}
        )
    assert response.status_code == 403


def test_login_rate_limits_after_five_failures(client):
    with patch("api.routers.auth.User.get_by_username", AsyncMock(return_value=_user())):
        for _ in range(5):
            assert client.post(
                "/api/auth/login", json={"username": "alice", "password": "wrong"}
            ).status_code == 401
        response = client.post(
            "/api/auth/login", json={"username": "alice", "password": "wrong"}
        )
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) >= 1


def test_logout_revokes_the_session(client, default_user):
    session = MagicMock(id="session:1")
    session.revoke = AsyncMock()
    with patch("api.routers.auth.Session.get_by_token", AsyncMock(return_value=session)):
        response = client.post(
            "/api/auth/logout", headers={"Authorization": "Bearer raw-token"}
        )
    assert response.status_code == 200
    session.revoke.assert_awaited_once()


def test_me_returns_the_current_user(client, default_user):
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json()["username"] == default_user.username


def test_password_change_verifies_current_and_saves_new_hash(client, default_user):
    default_user.password_hash = hash_password("old", iterations=1)
    with patch.object(User, "save", AsyncMock()) as save:
        response = client.post(
            "/api/auth/password",
            json={"current_password": "old", "new_password": "new-secret"},
        )
    assert response.status_code == 200
    assert default_user.password_hash.startswith("pbkdf2v1$")
    save.assert_awaited_once()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_auth_endpoints.py -v`
Expected: FAIL — endpoints and `api.rate_limit` missing.

- [ ] **Step 3: Implement the endpoints and token bucket**

`api/rate_limit.py`: a `TokenBucket` keyed by `(normalised_username, client_ip)` storing `tokens` and `updated_at` (monotonic). `consume(key) -> tuple[bool, int]` refills `elapsed / 30` tokens up to 5, returns `(allowed, retry_after_seconds)`; `clear()` empties the dict. Guard mutations with `threading.Lock` and prune entries untouched for 10 minutes.

Login: normalise the username, look it up, verify the password, reject `status != "active"` with 403, then create a session with `request.headers.get("user-agent")`. A failed lookup and a failed password both return the same 401 detail (`Invalid username or password`) and consume a token. Success clears that key's bucket. When the bucket is empty, raise `HTTPException(status_code=429, detail="Too many login attempts. Try again later.", headers={"Retry-After": str(retry_after)})` so the response carries the header the test asserts. Serialise `UserResponse.created` as `str(user.created)` when set and `None` otherwise.

Logout: parse the Bearer token, `Session.get_by_token`, `await session.revoke()`, `invalidate_session(raw_token)`, return the message. `me`: return `UserResponse` from `get_current_user`. Password change: 400 when the current password is wrong, 400 for a too-short new password, rewrite `user.password_hash = hash_password(new_password)`, `await user.save()`, and keep the current session valid. Other sessions are **not** revoked by self-service change (builder call); an admin reset in Task 16 revokes every session for that user.

Create `api/auth.py` with a non-cached `get_current_user` (HTTPBearer, session lookup, expiry/status checks, `User.get`) and delete `PasswordAuthMiddleware`; Task 7 adds the 30-second cache, `require_admin`, router-wide protection and the rewritten auth/CORS tests.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_auth_endpoints.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/routers/auth.py api/models.py api/rate_limit.py tests/test_auth_endpoints.py
git commit -m "feat(auth): add login, logout, me, password change and rate limiting"
```

---

### Task 7: `get_current_user`, router protection, test-suite migration and CORS ADR

**Files:**
- Modify: `api/auth.py` (replace `PasswordAuthMiddleware` with dependency/cache helpers)
- Modify: `api/main.py` (remove password middleware, attach `get_current_user`, change CORS predicate)
- Modify: `tests/conftest.py` (remove password env, add auth fixtures)
- Modify: `tests/test_auth.py`
- Modify: `tests/test_cors_credentials.py`
- Create: `tests/test_auth_dependency.py`

**Interfaces:**
- Consumes: `Session`, `User`, `Session.get_by_token`.
- Produces:
  - `SESSION_CACHE_TTL_SECONDS: int = 30`
  - `async def get_current_user(request: Request) -> User`
  - `async def require_admin(user: User = Depends(get_current_user)) -> User`
  - `def invalidate_session(token: str) -> None`
  - `def invalidate_user_sessions(user_id: str) -> None`
  - `def clear_session_cache() -> None`
  - `_uses_same_host_cors(cors_origins_raw: str | None) -> bool`

- [ ] **Step 1: Write the failing test**

```python
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from api.auth import (
    clear_session_cache,
    get_current_user,
    invalidate_session,
    require_admin,
)
from open_notebook.domain.user import Session, User


def _request(token: str | None = "raw-token") -> Request:
    headers = [(b"authorization", f"Bearer {token}".encode())] if token else []
    return Request({"type": "http", "method": "GET", "path": "/api/notebooks", "headers": headers})


def _user(status="active") -> User:
    return User(id="user:1", username="alice", password_hash="h", role="member", status=status)


@pytest.fixture(autouse=True)
def clear_cache():
    clear_session_cache()
    yield
    clear_session_cache()


@pytest.mark.asyncio
async def test_missing_bearer_raises_401():
    with pytest.raises(HTTPException) as exc:
        await get_current_user(_request(None))
    assert exc.value.status_code == 401
    assert exc.value.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.asyncio
async def test_valid_token_returns_user_and_caches_lookup():
    session = Session(
        id="session:1", user="user:1", token_hash="h",
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        last_seen_at=datetime.now(timezone.utc),
    )
    with patch("api.auth.Session.get_by_token", AsyncMock(return_value=session)) as lookup, patch(
        "api.auth.User.get", AsyncMock(return_value=_user())
    ):
        first = await get_current_user(_request())
        second = await get_current_user(_request())
    assert first.id == second.id == "user:1"
    lookup.assert_awaited_once()


@pytest.mark.asyncio
async def test_expired_session_raises_401():
    session = Session(
        id="session:1", user="user:1", token_hash="h",
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        last_seen_at=datetime.now(timezone.utc),
    )
    with patch("api.auth.Session.get_by_token", AsyncMock(return_value=session)):
        with pytest.raises(HTTPException) as exc:
            await get_current_user(_request())
    assert exc.value.status_code == 401


@pytest.mark.asyncio
async def test_disabled_user_raises_401():
    session = Session(
        id="session:1", user="user:1", token_hash="h",
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        last_seen_at=datetime.now(timezone.utc),
    )
    with patch("api.auth.Session.get_by_token", AsyncMock(return_value=session)), patch(
        "api.auth.User.get", AsyncMock(return_value=_user("disabled"))
    ):
        with pytest.raises(HTTPException) as exc:
            await get_current_user(_request())
    assert exc.value.status_code == 401


def test_logout_invalidation_clears_cached_token():
    import api.auth as auth_module

    with patch.object(auth_module, "_session_cache", {"raw-token": ("user:1", 10**12)}):
        auth_module.invalidate_session("raw-token")
        assert "raw-token" not in auth_module._session_cache


@pytest.mark.asyncio
async def test_require_admin_rejects_member():
    with pytest.raises(HTTPException) as exc:
        await require_admin(_user())
    assert exc.value.status_code == 403


def test_protected_router_requires_a_session(no_auth_override):
    from fastapi.testclient import TestClient
    from api.main import app

    assert TestClient(app).get("/api/notebooks").status_code == 401
```

Add to `tests/conftest.py`:

```python
import pytest
from open_notebook.domain.user import User


@pytest.fixture
def default_user() -> User:
    return User(
        id="user:test",
        username="test-user",
        password_hash="pbkdf2v1$1$00$00",
        role="admin",
        status="active",
    )


@pytest.fixture(autouse=True)
def authenticate_default_user(default_user):
    from api.auth import clear_session_cache, get_current_user
    from api.main import app

    clear_session_cache()
    app.dependency_overrides[get_current_user] = lambda: default_user
    yield
    app.dependency_overrides.pop(get_current_user, None)
    clear_session_cache()


@pytest.fixture
def no_auth_override():
    from api.auth import get_current_user
    from api.main import app

    previous = app.dependency_overrides.pop(get_current_user, None)
    yield
    if previous is not None:
        app.dependency_overrides[get_current_user] = previous


@pytest.fixture
def auth_as():
    from api.auth import get_current_user
    from api.main import app

    def _as(user):
        app.dependency_overrides[get_current_user] = lambda: user
    return _as
```

Remove `os.environ["OPEN_NOTEBOOK_PASSWORD"] = ""` and its comment from `tests/conftest.py`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_auth_dependency.py tests/test_auth.py -v`
Expected: FAIL — `get_current_user` does not exist; current tests still test `PasswordAuthMiddleware`.

- [ ] **Step 3: Implement the dependency and wire the app**

`api/auth.py` keeps the dependency from Task 6 and adds the cache/helpers around it (do not reintroduce `PasswordAuthMiddleware`). Parse with `HTTPBearer(auto_error=False)`; missing/malformed token -> 401 with `WWW-Authenticate: Bearer`. Look up `hash_session_token(token)` via `Session.get_by_token`; reject missing, `expires_at <= now`, or user `status != "active"` with 401. Load the user with `User.get(session.user)`; a missing user is 401. Cache `token -> (user_id, monotonic_expiry)` for 30 seconds. On a cache miss, call `session.touch()` (it is a no-op inside the one-minute window), then cache. Return the `User`.

`require_admin`: if `user.role != "admin"`, raise 403 `Admin access required`; return the user.

In `api/main.py`:
- remove the `PasswordAuthMiddleware` import and `app.add_middleware(...)`;
- remove the startup warning that checks `OPEN_NOTEBOOK_PASSWORD` and update the CORS startup warning so it no longer mentions a password (it should say `CORS_ORIGINS` is unset and the same-host default is in effect);
- add `Depends(get_current_user)` to the `include_router` calls for every router except `auth` and `config` (for example `app.include_router(notebooks.router, prefix="/api", tags=["notebooks"], dependencies=[Depends(get_current_user)])`); the `auth` router is included without a router-level dependency because `/status`, `/setup` and `/login` are public, so `/logout`, `/me` and `/password` declare `Depends(get_current_user)` on their own signatures;
- add `Depends(get_current_user)` to `GET /`; leave `GET /health` public;
- change `_uses_same_host_cors` to take only `cors_origins_raw` and return `not (cors_origins_raw or "").strip()`; set `CORS_SAME_HOST_ONLY = _uses_same_host_cors(_cors_origins_raw)`.

Rewrite `tests/test_auth.py` to cover the new dependency instead of the deleted middleware: `test_missing_header_401`, `test_invalid_scheme_401`, `test_valid_bearer_200` (using a mocked `Session.get_by_token`), `test_revoked_token_401`. Delete the old `_request`/`PasswordAuthMiddleware` helper.

Rewrite `tests/test_cors_credentials.py` only where it references the password argument: replace `_uses_same_host_cors("  ", password_set=False)` with `_uses_same_host_cors("  ")`, `_uses_same_host_cors(None, password_set=False)` with `_uses_same_host_cors(None)`, delete `test_password_keeps_the_wildcard_default`, and keep the same-host/wildcard/credentials assertions.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_auth_dependency.py tests/test_auth.py tests/test_cors_credentials.py -v`
Expected: PASS.

Then run the whole backend suite to catch tests that relied on unauthenticated requests:

Run: `uv run pytest tests/ -q`
Expected: PASS (the autouse `authenticate_default_user` fixture keeps existing API tests working).

- [ ] **Step 5: Commit**

```bash
git add api/auth.py api/main.py tests/conftest.py tests/test_auth.py tests/test_cors_credentials.py tests/test_auth_dependency.py
git commit -m "feat(auth): replace password middleware with session dependency"
```

---

### Task 8: Notebook ownership and scoping

**Files:**
- Modify: `api/routers/notebooks.py`
- Test: `tests/test_notebook_ownership.py`

**Interfaces:**
- Consumes: `get_current_user`, `Notebook.owner`; creates `api/ownership.py` with `get_owned_or_404` / `assert_owner`.
- Produces: all notebook routes require `current_user: User = Depends(get_current_user)`; list/recently-viewed queries include `owner = $owner_id`; create sets `owner=current_user.id`.

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import Notebook
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_list_notebooks_filters_by_owner(client, default_user):
    with patch("api.routers.notebooks.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/notebooks").status_code == 200
    sql, params = query.await_args.args
    assert "WHERE owner = $owner_id" in sql
    assert params["owner_id"] == default_user.id


def test_get_foreign_notebook_returns_404(client):
    foreign = Notebook(id="notebook:other", name="Other", description="", owner="user:other")
    with patch("api.routers.notebooks.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Notebook not found"))):
        response = client.get("/api/notebooks/notebook:other")
    assert response.status_code == 404


def test_create_notebook_sets_owner(client, default_user):
    saved = {}

    async def fake_save(self):
        saved["owner"] = self.owner
        self.id = "notebook:1"

    with patch.object(Notebook, "save", fake_save):
        response = client.post("/api/notebooks", json={"name": "Mine", "description": ""})
    assert response.status_code == 200
    assert str(saved["owner"]) == default_user.id


def test_recently_viewed_is_scoped(client, default_user):
    with patch("api.routers.notebooks.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/recently-viewed").status_code == 200
    for call in query.await_args_list:
        assert "owner = $owner_id" in call.args[0]
        assert call.args[1]["owner_id"] == default_user.id


def test_add_source_to_notebook_checks_both_owners(client):
    from open_notebook.exceptions import NotFoundError

    with patch("api.routers.notebooks.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Source not found"))):
        response = client.post("/api/notebooks/notebook:1/sources/source:2")
    assert response.status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_notebook_ownership.py -v`
Expected: FAIL — queries have no owner filter and foreign notebooks are returned.

- [ ] **Step 3: Implement notebook scoping**

Add `from api.auth import get_current_user`, `from api.ownership import get_owned_or_404`, `from open_notebook.domain.user import User`.

Every route gains `current_user: User = Depends(get_current_user)`. Replace direct `Notebook.get(...)` with `await get_owned_or_404(Notebook, notebook_id, current_user)`; on `NotFoundError`, the existing 404 mapping applies. `create_notebook` passes `owner=current_user.id`. `get_notebooks` query becomes `... FROM notebook WHERE owner = $owner_id ORDER BY ...` with `params={"owner_id": current_user.id}`; the archived filter stays in Python. `get_recently_viewed` adds `AND owner = $owner_id` to both queries and passes the owner param. `add_source_to_notebook` checks the notebook **and** the source with `get_owned_or_404`; `remove_source_from_notebook` checks the notebook only. `get_notebook_delete_preview` and `delete_notebook` use `get_owned_or_404`.

`api/ownership.py` (created here if Task 7 did not need it):

```python
async def get_owned_or_404(model_cls, record_id: str, user: User):
    record = await model_cls.get(record_id)
    if record is None or str(getattr(record, "owner", "") or "") != str(user.id):
        raise NotFoundError(f"{model_cls.table_name.capitalize()} not found")
    return record


def assert_owner(record, user: User) -> None:
    if str(getattr(record, "owner", "") or "") != str(user.id):
        raise NotFoundError("Record not found")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_notebook_ownership.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/routers/notebooks.py api/ownership.py tests/test_notebook_ownership.py
git commit -m "feat(notebooks): scope notebooks, views and delete previews to their owner"
```

---

### Task 9: Source ownership, downloads and per-user duplicate detection

**Files:**
- Modify: `api/routers/sources.py`
- Test: `tests/test_source_ownership.py`

**Interfaces:**
- Consumes: `get_current_user`, `get_owned_or_404`, `Source.owner`.
- Produces:
  - `find_duplicate_sources(..., owner_id: Optional[str] = None) -> List[DuplicateSourceInfo]` (new keyword; required from every API/worker caller, optional only so existing unit tests can call it without a DB owner).
  - `_resolve_source_file(source_id: str, current_user: User) -> tuple[str, str]`.
  - `_create_source_async_path(..., current_user: User)` and `_create_source_sync_path(..., current_user: User)` set `owner=current_user.id` on new `Source` records.

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import Source
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_list_sources_filters_by_owner(client, default_user):
    with patch("api.routers.sources.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/sources").status_code == 200
    sql, params = query.await_args.args
    assert "WHERE owner = $owner_id" in sql
    assert params["owner_id"] == default_user.id


def test_get_foreign_source_returns_404(client):
    with patch("api.routers.sources.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Source not found"))):
        assert client.get("/api/sources/source:other").status_code == 404


def test_download_foreign_source_returns_404(client):
    with patch("api.routers.sources.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Source not found"))):
        assert client.get("/api/sources/source:other/download").status_code == 404
        assert client.head("/api/sources/source:other/download").status_code == 404


def test_duplicate_check_is_scoped_to_the_caller(client, default_user):
    with patch("api.routers.sources.find_duplicate_sources", AsyncMock(return_value=[])) as find:
        response = client.post(
            "/api/sources/check-duplicates",
            json={"type": "text", "content": "hello", "title": "Hello"},
        )
    assert response.status_code == 200
    assert find.await_args.kwargs["owner_id"] == default_user.id


def test_create_source_sets_owner(client, default_user):
    saved = []

    async def fake_save(self):
        saved.append(self)
        self.id = "source:1"

    with patch("api.routers.sources._build_content_state", AsyncMock(return_value={"content": "hi"})), patch.object(
        Source, "save", fake_save
    ), patch("api.routers.sources.Source.add_to_notebook", AsyncMock()), patch(
        "api.routers.sources.CommandService.submit_command_job", AsyncMock(return_value="command:1")
    ):
        response = client.post(
            "/api/sources",
            data={"type": "text", "content": "hi", "async_processing": "true"},
        )
    assert response.status_code == 200
    assert str(saved[0].owner) == default_user.id


def test_retry_and_update_foreign_source_return_404(client):
    with patch("api.routers.sources.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Source not found"))):
        assert client.post("/api/sources/source:other/retry").status_code == 404
        assert client.put("/api/sources/source:other", json={"title": "x"}).status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_source_ownership.py -v`
Expected: FAIL — no owner filter; foreign sources are readable.

- [ ] **Step 3: Implement source scoping**

Add the dependency to every route. `get_sources`: when `notebook_id` is present, `await get_owned_or_404(Notebook, notebook_id, current_user)` and keep the `reference` subquery, adding `WHERE owner = $owner_id` to the outer source select; when absent, `FROM source WHERE owner = $owner_id`. Both paths pass `owner_id`.

`find_duplicate_sources` gains `owner_id: Optional[str] = None` and adds `owner = $owner` to the generated `WHERE` when `owner_id` is provided. Every API caller passes `current_user.id`; the worker caller is updated in Task 14. `check_duplicates` passes `current_user.id`. `create_source`, `create_source_json`, `_create_source_async_path`, `_create_source_sync_path` accept the current user and instantiate `Source(..., owner=current_user.id)`. `_resolve_source_file` takes the user, uses `get_owned_or_404` before path checks, and both download endpoints pass `current_user`; ownership failures become 404, path-containment failures keep 403. `get_source`, `get_source_status`, `update_source`, `retry_source_processing`, `delete_source` use `get_owned_or_404`. `get_source_insights`/`create_source_insight` stay for Task 10 but already receive the dependency.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_source_ownership.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/routers/sources.py tests/test_source_ownership.py
git commit -m "feat(sources): scope sources, downloads and duplicate checks to their owner"
```

---

### Task 10: Notes, insights and embedding ownership

**Files:**
- Modify: `api/routers/notes.py`
- Modify: `api/routers/insights.py`
- Modify: `api/routers/embedding.py`
- Modify: `api/routers/sources.py` (insight routes)
- Modify: `open_notebook/domain/notebook.py` (`Source.get_insights`, `Source.add_insight`, `SourceInsight.get_for_sources`, `SourceInsight.save_as_note`)
- Modify: `commands/embedding_commands.py` (`create_insight` stamps `owner`)
- Test: `tests/test_notes_insights_ownership.py`

**Interfaces:**
- Consumes: `get_current_user`, `get_owned_or_404`, `ObjectModel.get_all_for_owner`, `Source.owner`.
- Produces:
  - `SourceInsight.get_for_sources(source_ids: List[str], owner_id: Optional[str] = None) -> Dict[str, List[SourceInsight]]`
  - `Source.get_insights(self, owner_id: Optional[str] = None) -> List[SourceInsight]`
  - `Source.add_insight(self, insight_type: str, content: str, user_id: Optional[str] = None) -> str`
  - `SourceInsight.save_as_note(self, notebook_id: Optional[str] = None) -> Note` copies `owner` onto the note.
  - `CreateInsightInput.user_id: Optional[str] = None`.

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import Note, SourceInsight
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_list_notes_uses_owned_query(client, default_user):
    with patch("open_notebook.domain.base.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/notes").status_code == 200
    assert "WHERE owner = $owner_id" in query.await_args.args[0]


def test_get_update_delete_foreign_note_return_404(client):
    with patch("api.routers.notes.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Note not found"))):
        assert client.get("/api/notes/note:other").status_code == 404
        assert client.put("/api/notes/note:other", json={"title": "x"}).status_code == 404
        assert client.delete("/api/notes/note:other").status_code == 404


def test_create_note_sets_owner(client, default_user):
    saved = {}

    async def fake_save(self):
        saved["note"] = self
        self.id = "note:1"
        return None

    with patch.object(Note, "save", fake_save):
        response = client.post("/api/notes", json={"content": "hello", "note_type": "human"})
    assert response.status_code == 200
    assert str(saved["note"].owner) == default_user.id


def test_foreign_insight_and_source_insights_return_404(client):
    with patch("api.routers.insights.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Insight not found"))):
        assert client.get("/api/insights/insight:other").status_code == 404
        assert client.delete("/api/insights/insight:other").status_code == 404
    with patch("api.routers.sources.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Source not found"))):
        assert client.get("/api/sources/source:other/insights").status_code == 404


def test_create_insight_command_inherits_source_owner():
    from commands.embedding_commands import CreateInsightInput, create_insight_command

    source = type("S", (), {"owner": "user:1", "id": "source:1"})()
    with patch("commands.embedding_commands.Source.get", AsyncMock(return_value=source)), patch(
        "commands.embedding_commands.repo_query", AsyncMock(return_value=[{"id": "source_insight:1"}])
    ) as query, patch("commands.embedding_commands.submit_command"):
        input_data = CreateInsightInput(
            source_id="source:1", insight_type="summary", content="x", user_id=None
        )
        import asyncio
        asyncio.run(create_insight_command(input_data))
    assert query.await_args.args[1]["owner"] == "user:1"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_notes_insights_ownership.py -v`
Expected: FAIL — notes/insights are global and the create-insight command has no `owner`.

- [ ] **Step 3: Implement note and insight ownership**

`api/routers/notes.py`: add the dependency; `get_notes` uses `Note.get_all_for_owner(current_user.id, order_by="updated desc")` when no notebook, and `get_owned_or_404(Notebook, notebook_id, current_user).get_notes()` when filtered. `create_note` sets `owner=current_user.id`, checks a provided notebook with `get_owned_or_404`, and passes the owner to the model. `get_note`/`update_note`/`delete_note` use `get_owned_or_404`.

`api/routers/insights.py`: use `get_owned_or_404(SourceInsight, ...)`; `save_insight_as_note` checks the target notebook is owned and copies `owner` in `save_as_note`.

`api/routers/sources.py` insight routes: `get_source_insights` uses `get_owned_or_404(Source, ...)` and `source.get_insights(owner_id=current_user.id)`; `create_source_insight` uses the owned source, requires `source.full_text`, and submits `{"source_id", "transformation_id", "user_id": current_user.id}` through `submit_command`.

`SourceInsight.get_for_sources` adds `AND owner = $owner_id` when `owner_id` is provided. `Source.get_insights` forwards `owner_id`. `Source.add_insight` adds `user_id` to the command args. `CreateInsightInput` gets `user_id: Optional[str] = None`; `create_insight_command` resolves `owner = input_data.user_id` and falls back to `(await Source.get(input_data.source_id)).owner`, then includes `"owner": owner` in the `CREATE source_insight CONTENT {...}`; pass `user_id` to the child `embed_insight` command.

`api/routers/embedding.py`: before any work, resolve the target item with `get_owned_or_404(Source` or `Note`, item_id, current_user)`; include `"user_id": current_user.id` in both async command inputs and use the owned item for the domain path.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_notes_insights_ownership.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/routers/notes.py api/routers/insights.py api/routers/embedding.py api/routers/sources.py open_notebook/domain/notebook.py commands/embedding_commands.py tests/test_notes_insights_ownership.py
git commit -m "feat(notes): scope notes, insights and embedding jobs to their owner"
```

---

### Task 11: Chat session ownership (notebook and source chat)

**Files:**
- Modify: `api/routers/_chat_shared.py` (`get_source_or_404`, `get_session_or_404`, `get_verified_source_session` accept a user)
- Modify: `api/routers/chat.py`
- Modify: `api/routers/source_chat.py`
- Test: `tests/test_chat_ownership.py`

**Interfaces:**
- Consumes: `get_current_user`, `get_owned_or_404`, `ChatSession.owner`.
- Produces:
  - `get_source_or_404(source_id: str, user: User) -> Tuple[str, Source]`
  - `get_session_or_404(session_id: str, user: User) -> Tuple[str, ChatSession]`
  - `get_verified_source_session(source_id: str, session_id: str, user: User) -> Tuple[str, Source, str, ChatSession]`

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import ChatSession
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_create_notebook_chat_session_sets_owner(client, default_user):
    saved = {}

    async def fake_save(self):
        saved["session"] = self
        self.id = "chat_session:1"

    with patch("api.routers.chat.get_owned_or_404", AsyncMock(return_value=MagicMock(id="notebook:1"))), patch.object(
        ChatSession, "save", fake_save
    ), patch.object(ChatSession, "relate_to_notebook", AsyncMock()):
        response = client.post("/api/chat/sessions", json={"notebook_id": "notebook:1"})
    assert response.status_code == 200
    assert str(saved["session"].owner) == default_user.id


def test_foreign_chat_session_returns_404(client):
    with patch("api.routers.chat.get_session_or_404", AsyncMock(side_effect=NotFoundError("Session not found"))):
        assert client.get("/api/chat/sessions/chat_session:other").status_code == 404
        assert client.delete("/api/chat/sessions/chat_session:other").status_code == 404


def test_foreign_notebook_chat_list_returns_404(client):
    with patch("api.routers.chat.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Notebook not found"))):
        assert client.get("/api/chat/sessions?notebook_id=notebook:other").status_code == 404


def test_foreign_source_chat_returns_404(client):
    with patch("api.routers.source_chat.get_source_or_404", AsyncMock(side_effect=NotFoundError("Source not found"))):
        assert client.get("/api/sources/source:other/chat/sessions").status_code == 404


def test_source_chat_create_sets_owner(client, default_user):
    saved = {}

    async def fake_save(self):
        saved["session"] = self
        self.id = "chat_session:1"

    with patch("api.routers.source_chat.get_source_or_404", AsyncMock(return_value=("source:1", MagicMock()))), patch.object(
        ChatSession, "save", fake_save
    ), patch.object(ChatSession, "relate", AsyncMock()):
        response = client.post("/api/sources/source:1/chat/sessions", json={})
    assert response.status_code == 200
    assert str(saved["session"].owner) == default_user.id
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_chat_ownership.py -v`
Expected: FAIL — chat sessions have no owner and the helpers ignore the user.

- [ ] **Step 3: Implement chat scoping**

`_chat_shared.get_source_or_404` calls `get_owned_or_404(Source, ...)`; `get_session_or_404` calls `get_owned_or_404(ChatSession, ...)`; `get_verified_source_session` forwards the user to both and keeps the `refers_to` check.

`chat.py`: add the dependency to every route; `get_sessions` checks the notebook with `get_owned_or_404`; `create_session` sets `owner=current_user.id`; `get/update/delete/execute` use the owned session helper; `build_context` checks the notebook. `source_chat.py`: add the dependency and forward it to every helper; `create_source_chat_session` sets `owner=current_user.id`; `get_source_chat_sessions` checks the owned source before listing.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_chat_ownership.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/routers/_chat_shared.py api/routers/chat.py api/routers/source_chat.py tests/test_chat_ownership.py
git commit -m "feat(chat): scope notebook and source chat sessions to their owner"
```

---

### Task 12: Podcast episode ownership

**Files:**
- Modify: `api/routers/podcasts.py`
- Modify: `api/podcast_service.py`
- Modify: `commands/podcast_commands.py` (`PodcastGenerationInput.user_id`, `PodcastEpisode(owner=...)`)
- Test: `tests/test_podcast_ownership.py`

**Interfaces:**
- Consumes: `get_current_user`, `get_owned_or_404`, `PodcastEpisode.owner`, `EpisodeProfile`, `SpeakerProfile`.
- Produces:
  - `PodcastService.list_episodes(owner_id: str) -> list[PodcastEpisode]`
  - `PodcastService.submit_generation_job(..., user_id: Optional[str] = None) -> str`
  - `PodcastGenerationInput.user_id: Optional[str] = None`
  - `_episode_from_input(input_data: PodcastGenerationInput, episode_profile, speaker_profile, briefing: str, command_id: Optional[str]) -> PodcastEpisode` (pure constructor used by `generate_podcast_command`)

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.exceptions import NotFoundError
from open_notebook.podcasts.models import PodcastEpisode


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def test_list_episodes_filters_by_owner(client, default_user):
    with patch("api.podcast_service.PodcastEpisode.get_all_for_owner", AsyncMock(return_value=[])) as list_owned:
        assert client.get("/api/podcasts/episodes").status_code == 200
    list_owned.assert_awaited_once_with(default_user.id, order_by="created desc")


def test_foreign_episode_endpoints_return_404(client):
    with patch("api.routers.podcasts.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Episode not found"))):
        assert client.get("/api/podcasts/episodes/episode:other").status_code == 404
        assert client.get("/api/podcasts/episodes/episode:other/audio").status_code == 404
        assert client.delete("/api/podcasts/episodes/episode:other").status_code == 404
        assert client.post("/api/podcasts/episodes/episode:other/retry").status_code == 404


def test_generate_passes_user_id_to_the_job(client, default_user):
    with patch("api.podcast_service.PodcastService.submit_generation_job", AsyncMock(return_value="command:1")) as submit:
        response = client.post(
            "/api/podcasts/generate",
            json={
                "episode_profile": "default",
                "speaker_profile": "default",
                "episode_name": "Episode",
                "content": "text",
            },
        )
    assert response.status_code == 200
    assert submit.await_args.kwargs["user_id"] == default_user.id


def test_podcast_episode_constructor_stamps_the_job_user():
    from commands.podcast_commands import (
        PodcastGenerationInput,
        _episode_from_input,
    )

    input_data = PodcastGenerationInput(
        episode_profile="p",
        speaker_profile="s",
        episode_name="E",
        content="text",
        user_id="user:1",
    )
    episode = _episode_from_input(
        input_data,
        episode_profile=MagicMock(model_dump=lambda: {"name": "p"}),
        speaker_profile=MagicMock(model_dump=lambda: {"name": "s"}),
        briefing="briefing",
        command_id=None,
    )
    assert str(episode.owner) == "user:1"


def test_podcast_episode_constructor_leaves_owner_none_for_legacy_jobs():
    from commands.podcast_commands import (
        PodcastGenerationInput,
        _episode_from_input,
    )

    input_data = PodcastGenerationInput(
        episode_profile="p",
        speaker_profile="s",
        episode_name="E",
        content="text",
        user_id=None,
    )
    episode = _episode_from_input(
        input_data,
        episode_profile=MagicMock(model_dump=lambda: {"name": "p"}),
        speaker_profile=MagicMock(model_dump=lambda: {"name": "s"}),
        briefing="briefing",
        command_id=None,
    )
    assert episode.owner is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_podcast_ownership.py -v`
Expected: FAIL — episodes are global; generation has no `user_id`.

- [ ] **Step 3: Implement podcast scoping**

`podcasts.py`: add the dependency to every route. `list_podcast_episodes` calls `PodcastService.list_episodes(current_user.id)`. `get_podcast_episode`, `stream_podcast_episode_audio`, `retry_podcast_episode`, `delete_podcast_episode` use `get_owned_or_404(PodcastEpisode, ...)`. `generate_podcast` passes `user_id=current_user.id`; `get_podcast_job_status` is handled in Task 14. `PodcastService.list_episodes(owner_id)` calls `PodcastEpisode.get_all_for_owner(owner_id, order_by="created desc")`. `submit_generation_job` adds `"user_id": user_id` to `command_args`. `PodcastGenerationInput` gets `user_id: Optional[str] = None` (or inherits Task 14's `OpenNotebookCommandInput`; keep one definition). Extract `_episode_from_input(...)` from `generate_podcast_command` and have the command call it; the constructor sets `owner=input_data.user_id` (a `None` user stays `None`, so legacy jobs never assign an owner).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_podcast_ownership.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/routers/podcasts.py api/podcast_service.py commands/podcast_commands.py tests/test_podcast_ownership.py
git commit -m "feat(podcasts): scope episodes to their owner"
```

---

### Task 13: Search and Ask scope to the user's notebooks

**Files:**
- Modify: `open_notebook/domain/notebook.py` (`resolve_notebook_scope`)
- Modify: `api/routers/search.py`
- Test: `tests/test_search_scope.py`

**Interfaces:**
- Consumes: `get_current_user`, `Notebook.owner`, `text_search`, `vector_search`.
- Produces:
  - `async def resolve_notebook_scope(notebook_ids: List[str], owner_id: str) -> List[str]`
  - `search_knowledge_base(..., current_user)` and both Ask endpoints require a user; an empty resolved scope means "the user's notebooks", never "all data".

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import resolve_notebook_scope
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.mark.asyncio
async def test_empty_scope_resolves_to_owned_notebooks():
    with patch("open_notebook.domain.notebook.repo_query", AsyncMock(return_value=["notebook:1"])) as query:
        ids = await resolve_notebook_scope([], "user:1")
    assert ids == ["notebook:1"]
    assert "owner = $owner_id" in query.await_args.args[0]


@pytest.mark.asyncio
async def test_explicit_foreign_scope_is_not_found():
    with patch("open_notebook.domain.notebook.repo_query", AsyncMock(return_value=[])):
        with pytest.raises(NotFoundError):
            await resolve_notebook_scope(["notebook:other"], "user:1")


def test_search_with_no_notebooks_returns_empty_without_searching(client):
    with patch("api.routers.search.resolve_notebook_scope", AsyncMock(return_value=[])), patch(
        "api.routers.search.text_search", AsyncMock()
    ) as search:
        response = client.post("/api/search", json={"query": "hello", "type": "text"})
    assert response.status_code == 200
    assert response.json() == {"results": [], "total_count": 0, "search_type": "text"}
    search.assert_not_awaited()


def test_ask_with_no_notebooks_returns_400(client):
    with patch("api.routers.search.resolve_notebook_scope", AsyncMock(return_value=[])):
        response = client.post(
            "/api/search/ask/simple",
            json={"question": "hello", "strategy_model": "model:1", "answer_model": "model:1", "final_answer_model": "model:1"},
        )
    assert response.status_code == 400
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_search_scope.py -v`
Expected: FAIL — empty scope means global and the resolver has no owner.

- [ ] **Step 3: Implement owner-scoped resolution**

`resolve_notebook_scope(notebook_ids, owner_id)`: for an empty list, `SELECT VALUE id FROM notebook WHERE owner = $owner_id`; normalise to strings. For an explicit list, keep the existing malformed-id checks and query `SELECT id FROM notebook WHERE id IN $ids AND owner = $owner_id`; missing ids raise `NotFoundError` exactly as today.

`search_knowledge_base`: `notebook_ids = await resolve_notebook_scope(request.scope_notebook_ids, current_user.id)`. If the result is empty, return an empty `SearchResponse` **before** checking models or searching. `ask_knowledge_base` and `ask_knowledge_base_simple`: if the resolved scope is empty, raise `InvalidInputError("No notebooks available to search")` so the global handler returns 400.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_search_scope.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add open_notebook/domain/notebook.py api/routers/search.py tests/test_search_scope.py
git commit -m "feat(search): scope search and ask to the user's notebooks"
```

---

### Task 14: Job user propagation, job access and research ownership

**Files:**
- Create: `commands/base.py`
- Modify: `commands/source_commands.py`, `commands/podcast_commands.py`, `commands/research_commands.py`, `commands/embedding_commands.py` (input classes inherit `OpenNotebookCommandInput`)
- Modify: `api/command_service.py`
- Modify: `api/routers/commands.py`
- Modify: `api/routers/research.py`
- Modify: `api/routers/embedding_rebuild.py` (admin guard added in Task 15; submit `user_id`)
- Modify: `api/routers/sources.py`, `api/podcast_service.py`, `api/routers/embedding.py` (callers pass `user_id`)
- Test: `tests/test_job_ownership.py`, `tests/test_research_ownership.py`

**Interfaces:**
- Consumes: `User`, `repo_query`, `ensure_record_id`, `CommandService`.
- Produces:
  - `class OpenNotebookCommandInput(CommandInput): user_id: Optional[str] = None`
  - `CommandService.get_job_user_id(job_id: str) -> Optional[str]`
  - `assert_job_access(job_id: str, user: User) -> None` in `api/ownership.py`
  - `CommandService.list_command_jobs(user_id: str, command_filter, status_filter, limit)` filters `args.user_id`
  - `CommandService.cancel_command_job(job_id: str, user: User) -> bool` checks access before the existing best-effort cancel
  - `ResearchCandidate.get_by_ids(ids: List[str], owner_id: Optional[str] = None)`

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.user import User
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def _job(user_id):
    return {"id": "command:1", "args": {"user_id": user_id}, "status": "completed"}


def test_job_status_is_404_for_another_users_job(client, default_user):
    with patch("api.command_service.repo_query", AsyncMock(return_value=[_job("user:other")])):
        assert client.get("/api/commands/jobs/command:1").status_code == 404


def test_job_status_is_visible_to_its_owner(client, default_user):
    with patch("api.command_service.repo_query", AsyncMock(return_value=[_job(default_user.id)])), patch(
        "api.command_service.get_command_status", AsyncMock(return_value=None)
    ):
        assert client.get("/api/commands/jobs/command:1").status_code == 200


def test_legacy_job_without_user_is_admin_only(client, auth_as, member_user):
    auth_as(member_user)
    with patch("api.command_service.repo_query", AsyncMock(return_value=[_job(None)])):
        assert client.get("/api/commands/jobs/command:1").status_code == 404


def test_admin_can_see_a_legacy_job_without_user(client, default_user):
    with patch("api.command_service.repo_query", AsyncMock(return_value=[_job(None)])), patch(
        "api.command_service.get_command_status", AsyncMock(return_value=None)
    ):
        assert client.get("/api/commands/jobs/command:1").status_code == 200


def test_list_jobs_filters_by_user(client, default_user):
    with patch("api.command_service.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/commands/jobs").status_code == 200
    sql, params = query.await_args.args
    assert "args.user_id = $user_id" in sql
    assert params["user_id"] == default_user.id


def test_research_candidates_check_the_job_owner(client, default_user):
    with patch("api.command_service.repo_query", AsyncMock(return_value=[_job("user:other")])):
        assert client.get("/api/research/candidates/command:1").status_code == 404


def test_research_import_passes_user_id(client, default_user):
    with patch("api.routers.research.get_owned_or_404", AsyncMock(return_value=MagicMock())), patch(
        "api.command_service.CommandService.submit_command_job", AsyncMock(return_value="command:2")
    ) as submit:
        response = client.post(
            "/api/research/import",
            json={"notebook_id": "notebook:1", "candidate_ids": ["research_candidate:1"], "embed": False},
        )
    assert response.status_code == 202
    assert submit.await_args.args[2]["user_id"] == default_user.id


@pytest.mark.asyncio
async def test_assert_job_access_rejects_missing_user_for_member():
    from api.ownership import assert_job_access

    member = User(id="user:1", username="m", password_hash="h", role="member")
    with patch("api.ownership.CommandService.get_job_user_id", AsyncMock(return_value=None)):
        with pytest.raises(NotFoundError):
            await assert_job_access("command:1", member)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_job_ownership.py tests/test_research_ownership.py -v`
Expected: FAIL — jobs have no user, status endpoints do not check ownership, research inputs have no `user_id`.

- [ ] **Step 3: Implement job ownership and propagation**

`commands/base.py` defines `OpenNotebookCommandInput(CommandInput)` with `user_id: Optional[str] = None`; change all ten input classes to inherit it. Add `user_id` to every `command_args` submitted from an API route: `process_source`, `run_transformation`, `embed_source`, `embed_note`, `generate_podcast`, `research_search`, `research_import`, `rebuild_embeddings`, `create_insight`. For child jobs submitted by commands, forward `input_data.user_id`.

`CommandService.get_job_user_id` runs `SELECT args.user_id AS user_id FROM $job_id;` with `ensure_record_id(job_id)` and returns `rows[0].get("user_id")` (string or `None`). `assert_job_access(job_id, user)` in `api/ownership.py`: call `get_job_user_id`; missing job -> `NotFoundError`; `job_user is None` -> allow only `user.role == "admin"`; otherwise require `job_user == user.id`. `GET /commands/jobs/{job_id}`, `DELETE /commands/jobs/{job_id}`, `GET /commands/jobs`, `GET /podcasts/jobs/{job_id}`, and `GET /research/candidates/{job_id}` call it (or pass the user id) before returning data. `list_command_jobs` queries `SELECT * FROM command WHERE args.user_id = $user_id` plus optional filters, `ORDER BY created DESC LIMIT $limit`. `cancel_command_job` keeps the existing best-effort behavior but checks access first.

`research.py`: `start_research_search` and `start_research_import` add `"user_id": current_user.id` to `payload.model_dump()`; import also validates the notebook is owned. `ResearchSearchInput.user_id` / `ResearchImportInput.user_id`; `research_search_command` sets `owner=input_data.user_id` on each `ResearchCandidate` and passes `owner_id=input_data.user_id` to `find_duplicate_sources`; `research_import_command` sets `owner=input_data.user_id` on each created `Source`. `ResearchCandidate.get_by_ids` adds `AND owner = $owner_id` when provided; the candidates endpoint passes the job user. `embedding_rebuild.py` adds `"user_id": current_user.id` to the rebuild command args (admin guard in Task 15).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_job_ownership.py tests/test_research_ownership.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add commands/base.py commands/source_commands.py commands/podcast_commands.py commands/research_commands.py commands/embedding_commands.py api/command_service.py api/routers/commands.py api/routers/research.py api/routers/embedding_rebuild.py api/ownership.py tests/test_job_ownership.py tests/test_research_ownership.py
git commit -m "feat(jobs): propagate users and scope job and research access"
```

---

### Task 15: Admin-only infrastructure writes

**Files:**
- Modify: `api/routers/models.py`
- Modify: `api/routers/transformations.py`
- Modify: `api/routers/settings.py`
- Modify: `api/main.py` (router-level admin dependencies for credentials, episode profiles, speaker profiles, embedding rebuild)
- Test: `tests/test_admin_guards.py`

**Interfaces:**
- Consumes: `require_admin`, `get_current_user`.
- Produces: write endpoints get `user: User = Depends(require_admin)`; open reads keep `Depends(get_current_user)` from Task 7.

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("post", "/api/models", {"name": "m", "provider": "openai", "type": "language"}),
        ("delete", "/api/models/model:1", None),
        ("put", "/api/models/defaults", {}),
        ("post", "/api/models/auto-assign", None),
        ("post", "/api/transformations", {"name": "t", "title": "T", "prompt": "p"}),
        ("delete", "/api/transformations/transformation:1", None),
        ("put", "/api/settings", {"auto_delete_files": "no"}),
        ("post", "/api/credentials", {"name": "c", "provider": "openai", "api_key": "k"}),
        ("post", "/api/episode-profiles", {"name": "p"}),
        ("post", "/api/speaker-profiles", {"name": "s"}),
        ("post", "/api/embeddings/rebuild", {"mode": "existing"}),
    ],
)
def test_member_cannot_write_infrastructure(client, auth_as, member_user, method, path, payload):
    auth_as(member_user)
    response = getattr(client, method)(path, json=payload) if payload is not None else getattr(client, method)(path)
    assert response.status_code == 403


def test_member_can_read_models_and_transformations(client, auth_as, member_user):
    auth_as(member_user)
    assert client.get("/api/models").status_code == 200
    assert client.get("/api/transformations").status_code == 200
    assert client.get("/api/capabilities").status_code == 200
    assert client.get("/api/languages").status_code == 200


def test_admin_can_write_models(client, default_user):
    with patch("api.routers.models.repo_query", AsyncMock(return_value=[])), patch(
        "api.routers.models.Model.save", AsyncMock()
    ):
        response = client.post(
            "/api/models",
            json={"name": "m", "provider": "openai", "type": "language"},
        )
    assert response.status_code == 200
```

Add `member_user` to `tests/conftest.py`:

```python
@pytest.fixture
def member_user() -> User:
    return User(
        id="user:member",
        username="member",
        password_hash="pbkdf2v1$1$00$00",
        role="member",
        status="active",
    )
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_admin_guards.py -v`
Expected: FAIL — members can write infrastructure.

- [ ] **Step 3: Add the admin dependency**

`models.py`: add `user: User = Depends(require_admin)` to `create_model`, `delete_model`, `update_default_models`, `sync_models`, `sync_all_models`, `auto_assign_defaults`, `test_model`. Leave every `GET` on `get_current_user`.

`transformations.py`: admin on `create_transformation`, `update_transformation`, `delete_transformation`, `update_default_prompt`; leave every `GET` open to members.

`settings.py`: admin on both `GET /settings` and `PUT /settings` (settings are admin-managed; the member UI does not need them). `api/main.py` replaces the existing `dependencies=[Depends(get_current_user)]` on the `credentials`, `episode_profiles`, `speaker_profiles` and `embedding_rebuild` inclusions with `dependencies=[Depends(require_admin)]` (`require_admin` itself depends on `get_current_user`); `embedding_rebuild.start_rebuild` also gets `current_user: User = Depends(require_admin)` to pass `user_id`.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_admin_guards.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/routers/models.py api/routers/transformations.py api/routers/settings.py api/main.py tests/test_admin_guards.py tests/conftest.py
git commit -m "feat(admin): restrict infrastructure writes to administrators"
```

---

### Task 16: Admin user management and self-service password change

**Files:**
- Create: `api/routers/users.py`
- Modify: `api/main.py` (register users router with `get_current_user`; admin checks inside)
- Modify: `api/routers/auth.py` (password change from Task 6 stays here; add session reissue if not already)
- Modify: `api/models.py` (`UserCreate`, `UserUpdate`, `AdminPasswordResetRequest`)
- Modify: `open_notebook/domain/user.py` (`User.has_username`)
- Test: `tests/test_admin_users_api.py`

**Interfaces:**
- Consumes: `require_admin`, `hash_password`, `Session.revoke_for_user`, `User.normalize_username`, `invalidate_user_sessions`.
- Produces:
  - `GET /api/users` -> `List[UserResponse]`
  - `POST /api/users` body `{username, password, role}` -> `201 UserResponse`
  - `PATCH /api/users/{user_id}` body `{role?, status?}` -> `UserResponse`
  - `DELETE /api/users/{user_id}` -> `{"message": "User deleted successfully", "reassigned_to": str}`
  - `POST /api/users/{user_id}/reset-password` body `{new_password}` -> `{"message": "Password reset successfully"}`
  - `POST /api/users/{user_id}/revoke-sessions` -> `{"message": "Sessions revoked", "revoked": int}`

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.user import User


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def _user(uid="user:1", role="member", status="active"):
    return User(id=uid, username=uid.split(":")[1], password_hash="h", role=role, status=status)


def test_admin_lists_users(client, default_user):
    with patch("api.routers.users.User.get_all", AsyncMock(return_value=[_user()])):
        response = client.get("/api/users")
    assert response.status_code == 200
    assert response.json()[0]["username"] == "1"


def test_member_cannot_list_users(client, auth_as, member_user):
    auth_as(member_user)
    assert client.get("/api/users").status_code == 403


def test_admin_creates_user(client):
    with patch("api.routers.users.User.has_username", AsyncMock(return_value=False)), patch.object(
        User, "save", AsyncMock()
    ):
        response = client.post(
            "/api/users",
            json={"username": "Bob", "password": "secret-pass", "role": "member"},
        )
    assert response.status_code == 201
    assert response.json()["username"] == "bob"


def test_duplicate_username_returns_409(client):
    with patch("api.routers.users.User.has_username", AsyncMock(return_value=True)):
        response = client.post(
            "/api/users",
            json={"username": "bob", "password": "secret-pass", "role": "member"},
        )
    assert response.status_code == 409


def test_admin_disables_and_resets_password(client):
    target = _user()
    with patch("api.routers.users.User.get", AsyncMock(return_value=target)), patch.object(
        User, "save", AsyncMock()
    ), patch(
        "api.routers.users.Session.revoke_for_user", AsyncMock(return_value=1)
    ), patch("api.routers.users.invalidate_user_sessions") as invalidate:
        assert client.patch("/api/users/user:1", json={"status": "disabled"}).status_code == 200
        assert target.status == "disabled"
        assert client.post(
            "/api/users/user:1/reset-password", json={"new_password": "new-secret"}
        ).status_code == 200
    assert target.password_hash.startswith("pbkdf2v1$")
    invalidate.assert_called()


def test_revoke_sessions_returns_count(client):
    with patch("api.routers.users.Session.revoke_for_user", AsyncMock(return_value=3)), patch(
        "api.routers.users.invalidate_user_sessions"
    ):
        response = client.post("/api/users/user:1/revoke-sessions")
    assert response.json() == {"message": "Sessions revoked", "revoked": 3}


def test_delete_user_reassigns_content_and_deletes_sessions(client, default_user):
    target = _user()
    with patch("api.routers.users.User.get", AsyncMock(return_value=target)), patch(
        "api.routers.users.Session.revoke_for_user", AsyncMock(return_value=0)
    ), patch("api.routers.users.invalidate_user_sessions"), patch(
        "api.routers.users.repo_query", AsyncMock()
    ) as query:
        response = client.delete("/api/users/user:1")
    assert response.status_code == 200
    sql = "\n".join(call.args[0] for call in query.await_args_list)
    for table in ("notebook", "source", "note", "source_insight", "chat_session", "research_candidate", "episode"):
        assert f"UPDATE {table} SET owner = $admin_id WHERE owner = $user_id" in sql
    assert "DELETE session WHERE user = $user_id" in sql
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_admin_users_api.py -v`
Expected: FAIL — `/api/users` does not exist.

- [ ] **Step 3: Implement the users router**

Use `router = APIRouter(prefix="/users", tags=["users"])`; each route has `current_user: User = Depends(require_admin)`. `User.has_username` (add to `open_notebook/domain/user.py`) normalises and runs `SELECT id FROM user WHERE username = $username LIMIT 1`. Create: normalise, validate the 3–64 character regex and 8–1024 password, hash, `User(username=..., password_hash=..., role=..., status="active")`, save, return `UserResponse`. Update: reject `role != "admin"` when it would leave zero active admins; when disabling, `invalidate_user_sessions`. Reset password: hash and save; call `Session.revoke_for_user` and `invalidate_user_sessions`. Delete: run one `repo_query` per table updating `owner` to the acting admin, then `DELETE session WHERE user = $user_id`, then `DELETE $user_id`; return the message.

Register in `api/main.py` with `dependencies=[Depends(get_current_user)]` (the router's own `require_admin` handles authorization).

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_admin_users_api.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add api/routers/users.py api/main.py api/models.py open_notebook/domain/user.py tests/test_admin_users_api.py
git commit -m "feat(admin): add user management and password reset"
```

---

### Task 17: Cross-user isolation regression matrix

**Files:**
- Create: `tests/test_multi_user_isolation.py`
- Test: (same file)

**Interfaces:**
- Consumes: `auth_as`, `default_user`, `member_user`, all scoping from Tasks 8–16.
- Produces: a single regression file that proves the privacy contract end to end without a live database (dependency overrides + mocked repositories).

- [ ] **Step 1: Write the failing test**

```python
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import Notebook, Source
from open_notebook.domain.user import User
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.fixture
def user_a() -> User:
    return User(id="user:a", username="a", password_hash="h", role="member")


@pytest.fixture
def user_b() -> User:
    return User(id="user:b", username="b", password_hash="h", role="member")


@pytest.mark.parametrize("path", ["/api/notebooks", "/api/sources", "/api/notes", "/api/podcasts/episodes"])
def test_user_b_list_endpoints_never_include_user_a_rows(client, auth_as, user_b, path):
    auth_as(user_b)
    with patch("open_notebook.domain.base.repo_query", AsyncMock(return_value=[])) as query, patch(
        "api.routers.notebooks.repo_query", AsyncMock(return_value=[])
    ), patch("api.routers.sources.repo_query", AsyncMock(return_value=[])), patch(
        "api.podcast_service.PodcastEpisode.get_all_for_owner", AsyncMock(return_value=[])
    ):
        assert client.get(path).status_code == 200


def test_user_b_cannot_open_user_a_notebook(client, auth_as, user_b):
    auth_as(user_b)
    with patch("api.routers.notebooks.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Notebook not found"))):
        assert client.get("/api/notebooks/notebook:a").status_code == 404


def test_user_b_cannot_download_user_a_source(client, auth_as, user_b):
    auth_as(user_b)
    with patch("api.routers.sources.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Source not found"))):
        assert client.get("/api/sources/source:a/download").status_code == 404


def test_user_b_cannot_read_user_a_job_or_candidates(client, auth_as, user_b):
    auth_as(user_b)
    with patch("api.command_service.repo_query", AsyncMock(return_value=[{"id": "command:1", "args": {"user_id": "user:a"}}])):
        assert client.get("/api/commands/jobs/command:1").status_code == 404
        assert client.get("/api/research/candidates/command:1").status_code == 404


def test_admin_cannot_read_another_users_notebook(client, default_user):
    admin = default_user
    with patch("api.routers.notebooks.get_owned_or_404", AsyncMock(side_effect=NotFoundError("Notebook not found"))):
        assert client.get("/api/notebooks/notebook:a").status_code == 404


def test_user_b_search_scope_excludes_user_a_notebooks(client, auth_as, user_b):
    auth_as(user_b)
    with patch("open_notebook.domain.notebook.repo_query", AsyncMock(return_value=[{"id": "notebook:b"}])):
        from open_notebook.domain.notebook import resolve_notebook_scope
        import asyncio
        assert asyncio.run(resolve_notebook_scope([], "user:b")) == ["notebook:b"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_multi_user_isolation.py -v`
Expected: initially FAIL for any endpoint whose scoping task is incomplete; PASS once Tasks 8–16 are done.

- [ ] **Step 3: Fix any missing scoping uncovered by this matrix**

Do not weaken the test. If a list endpoint still returns all rows, add the `owner` filter and the dependency in that router (same pattern as Task 8/9). If an id endpoint returns 403, change it to 404.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_multi_user_isolation.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add tests/test_multi_user_isolation.py
git commit -m "test(auth): add cross-user isolation regression matrix"
```

---

### Task 18: Frontend login, setup screen, session store and user menu

**Files:**
- Modify: `frontend/src/lib/stores/auth-store.ts`
- Modify: `frontend/src/lib/hooks/use-auth.ts`
- Modify: `frontend/src/components/auth/LoginForm.tsx`
- Create: `frontend/src/components/auth/SetupForm.tsx`
- Modify: `frontend/src/app/(auth)/login/page.tsx`
- Modify: `frontend/src/components/layout/AppSidebar.tsx`
- Modify: all 14 `frontend/src/lib/locales/*/index.ts`
- Test: `frontend/src/lib/stores/auth-store.test.ts`, `frontend/src/components/auth/LoginForm.test.tsx`

**Interfaces:**
- Consumes: `POST /api/auth/login`, `POST /api/auth/setup`, `POST /api/auth/logout`, `GET /api/auth/me`, `GET /api/auth/status`.
- Produces:
  - `interface AuthUser { id: string; username: string; role: 'admin' | 'member'; status: 'active' | 'disabled' }`
  - `useAuthStore` fields `user`, `needsSetup`; actions `checkAuthRequired(): Promise<{ needsSetup: boolean }>`, `login(username: string, password: string): Promise<boolean>`, `setup(token: string, username: string, password: string): Promise<boolean>`, `logout(): Promise<void>`, `checkAuth(): Promise<boolean>`.
  - `getNavigation(t, isAdmin)` adds `{ name: t('navigation.users'), href: '/settings/users', icon: Users }` under Manage only when `isAdmin`.

- [ ] **Step 1: Write the failing test**

```tsx
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useAuthStore } from './auth-store'

const user = { id: 'user:1', username: 'alice', role: 'admin', status: 'active' }

describe('auth store', () => {
  beforeEach(() => {
    useAuthStore.setState({
      isAuthenticated: false,
      token: null,
      user: null,
      needsSetup: false,
      error: null,
      isLoading: false,
    })
    vi.restoreAllMocks()
  })

  it('stores the token and user after login', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ token: 'session-token', user }),
    }))
    expect(await useAuthStore.getState().login('alice', 'pw')).toBe(true)
    expect(useAuthStore.getState().token).toBe('session-token')
    expect(useAuthStore.getState().user).toEqual(user)
    expect(useAuthStore.getState().isAuthenticated).toBe(true)
  })

  it('reports needsSetup from /auth/status', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ needs_setup: true }),
    }))
    expect(await useAuthStore.getState().checkAuthRequired()).toEqual({ needsSetup: true })
    expect(useAuthStore.getState().needsSetup).toBe(true)
  })

  it('clears the session on logout', async () => {
    useAuthStore.setState({ token: 'session-token', user, isAuthenticated: true })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({}) }))
    await useAuthStore.getState().logout()
    expect(useAuthStore.getState().token).toBeNull()
    expect(useAuthStore.getState().user).toBeNull()
    expect(useAuthStore.getState().isAuthenticated).toBe(false)
  })
})
```

`LoginForm.test.tsx`:

```tsx
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { LoginForm } from './LoginForm'

vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({ t: (key: string) => key, language: 'en-US' }),
}))
vi.mock('@/lib/hooks/use-auth', () => ({
  useAuth: () => ({ login: vi.fn(), isLoading: false, error: null }),
}))
vi.mock('@/lib/stores/auth-store', () => ({
  useAuthStore: () => ({
    needsSetup: false,
    authRequired: true,
    hasHydrated: true,
    isAuthenticated: false,
    checkAuthRequired: vi.fn().mockResolvedValue({ needsSetup: false }),
  }),
}))

describe('LoginForm', () => {
  it('asks for a username and a password', () => {
    render(<LoginForm />)
    expect(screen.getByPlaceholderText('auth.usernamePlaceholder')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('auth.passwordPlaceholder')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'auth.signIn' })).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm run test -- src/lib/stores/auth-store.test.ts src/components/auth/LoginForm.test.tsx`
Expected: FAIL — the store still logs in with a password and `LoginForm` has no username field.

- [ ] **Step 3: Rewrite the store, login form, setup form and sidebar**

`auth-store.ts`: use `getApiUrl()` for raw `fetch` calls (`/api/auth/status`, `/api/auth/login`, `/api/auth/setup`, `/api/auth/logout`, `/api/auth/me`). Persist only `token`, `user`, `isAuthenticated` under `auth-storage`. `login` and `setup` accept `AuthResponse`; `logout` sends the Bearer token, ignores network errors, then clears state. `checkAuthRequired` sets `needsSetup`; when `needs_setup` is false and a token exists, `checkAuth` calls `/auth/me` and sets the user, or clears the session on 401.

`use-auth.ts`: `handleLogin(username, password)`, `handleSetup(token, username, password)`, `handleLogout` awaits `logout()`. Keep the `redirectAfterLogin` behaviour.

`LoginForm.tsx`: add a username `Input` before the password; if `needsSetup`, render `<SetupForm />` instead of the login form. Keep the connection-error card and version footer.

`SetupForm.tsx`: token, username, password, confirm password; submit calls `setup(token, username, password)`; show `auth.setupTokenInvalid`/`auth.passwordTooShort`.

`login/page.tsx`: renders `<LoginForm />` (it already does); no change beyond importing the setup form through `LoginForm`.

`AppSidebar.tsx`: read `user` from `useAuthStore`; render `<span>{user?.username}</span>` above the logout button; pass `user?.role === 'admin'` to `getNavigation`; add the `Users` icon import from `lucide-react`.

Add these keys to `en-US` and translate the same keys in the other 13 locales: `auth.username`, `auth.usernamePlaceholder`, `auth.password`, `auth.passwordPlaceholder`, `auth.loginTitle`, `auth.loginDesc`, `auth.signIn`, `auth.signingIn`, `auth.setupTitle`, `auth.setupDesc`, `auth.setupToken`, `auth.setupTokenPlaceholder`, `auth.createAdmin`, `auth.creatingAdmin`, `auth.invalidCredentials`, `auth.setupTokenInvalid`, `auth.passwordTooShort`, `auth.confirmPassword`, `auth.passwordsDoNotMatch`, `navigation.users`.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm run test -- src/lib/stores/auth-store.test.ts src/components/auth/LoginForm.test.tsx src/lib/locales/index.test.ts`
Expected: PASS (locale parity included).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/stores/auth-store.ts frontend/src/lib/hooks/use-auth.ts frontend/src/components/auth/LoginForm.tsx frontend/src/components/auth/SetupForm.tsx frontend/src/app/'(auth)'/login/page.tsx frontend/src/components/layout/AppSidebar.tsx frontend/src/lib/locales frontend/src/lib/stores/auth-store.test.ts frontend/src/components/auth/LoginForm.test.tsx
git commit -m "feat(auth): add username/password login, setup screen and user menu"
```

---

### Task 19: Frontend Manage → Users and member restrictions

**Files:**
- Create: `frontend/src/lib/api/users.ts`
- Create: `frontend/src/components/settings/UsersManager.tsx`
- Create: `frontend/src/app/(dashboard)/settings/users/page.tsx`
- Create: `frontend/src/components/auth/AdminOnly.tsx`
- Modify: `frontend/src/app/(dashboard)/settings/page.tsx`, `settings/models/page.tsx`, `transformations/page.tsx`, `advanced/page.tsx`
- Modify: `frontend/src/components/layout/AppSidebar.tsx` (the `navigation.users` item from Task 18 lands here if not already)
- Modify: all 14 locale files
- Test: `frontend/src/components/settings/UsersManager.test.tsx`, `frontend/src/components/auth/AdminOnly.test.tsx`

**Interfaces:**
- Consumes: `/api/users` endpoints, `useAuthStore.user.role`.
- Produces:
  - `frontend/src/lib/api/users.ts`: `User`, `CreateUserPayload`, `UpdateUserPayload`, `listUsers(): Promise<User[]>`, `createUser(payload): Promise<User>`, `updateUser(userId, payload): Promise<User>`, `deleteUser(userId): Promise<void>`, `resetUserPassword(userId, newPassword): Promise<void>`, `revokeUserSessions(userId): Promise<void>`.
  - `AdminOnly({ children, fallback? }: { children: React.ReactNode; fallback?: React.ReactNode })`.

- [ ] **Step 1: Write the failing test**

```tsx
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AdminOnly } from './AdminOnly'

const state = { user: { id: 'user:1', username: 'alice', role: 'member', status: 'active' } }
vi.mock('@/lib/stores/auth-store', () => ({
  useAuthStore: (selector: (s: typeof state) => unknown) => selector(state),
}))
vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({ t: (key: string) => key, language: 'en-US' }),
}))

describe('AdminOnly', () => {
  it('shows the member message instead of the children', () => {
    render(<AdminOnly><div>secret</div></AdminOnly>)
    expect(screen.queryByText('secret')).not.toBeInTheDocument()
    expect(screen.getByText('users.adminOnly')).toBeInTheDocument()
  })
})
```

`UsersManager.test.tsx`: mock `@/lib/api/users` with two users, render `<UsersManager />`, assert both usernames appear; click `users.addUser`, fill the form, submit, assert `createUser` called with `{username, password, role}`; click `users.revokeSessions` and assert `revokeUserSessions` called. The minimum assertions are:

```tsx
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { UsersManager } from './UsersManager'

vi.mock('@/lib/api/users', () => ({
  listUsers: vi.fn().mockResolvedValue([
    { id: 'user:1', username: 'alice', role: 'admin', status: 'active', created: null },
    { id: 'user:2', username: 'bob', role: 'member', status: 'disabled', created: null },
  ]),
  createUser: vi.fn(),
  updateUser: vi.fn(),
  deleteUser: vi.fn(),
  resetUserPassword: vi.fn(),
  revokeUserSessions: vi.fn(),
}))
vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({ t: (key: string) => key, language: 'en-US' }),
}))

describe('UsersManager', () => {
  it('lists the existing users', async () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <UsersManager />
      </QueryClientProvider>,
    )
    expect(await screen.findByText('alice')).toBeInTheDocument()
    expect(await screen.findByText('bob')).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npm run test -- src/components/auth/AdminOnly.test.tsx src/components/settings/UsersManager.test.tsx`
Expected: FAIL — components do not exist.

- [ ] **Step 3: Implement the API module, users page and guard**

`users.ts` uses `apiClient` (`get`, `post`, `patch`, `delete`) with `/users` paths; types mirror `UserResponse`. `UsersManager.tsx` uses TanStack Query (`useQuery(['users'], listUsers)`, mutations with invalidation), a table of username/role/status/created, a create dialog, role select, disable/enable toggle, reset-password dialog, revoke-sessions button and delete confirmation. `settings/users/page.tsx` renders `<AppShell><UsersManager /></AppShell>`.

`AdminOnly.tsx` reads `useAuthStore((s) => s.user)`; if `role !== 'admin'`, render a card with `t('users.adminOnly')` and `t('users.adminOnlyDesc')`; otherwise render children. Wrap the settings page body, `settings/models/page.tsx`, `transformations/page.tsx` and `advanced/page.tsx` in `<AdminOnly>`.

Add these keys to all 14 locales: `users.title`, `users.description`, `users.addUser`, `users.username`, `users.role`, `users.status`, `users.admin`, `users.member`, `users.active`, `users.disabled`, `users.resetPassword`, `users.revokeSessions`, `users.deleteUser`, `users.deleteConfirm`, `users.created`, `users.newPassword`, `users.actions`, `users.noUsers`, `users.adminOnly`, `users.adminOnlyDesc`.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npm run test -- src/components/auth/AdminOnly.test.tsx src/components/settings/UsersManager.test.tsx src/lib/locales/index.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/lib/api/users.ts frontend/src/components/settings/UsersManager.tsx frontend/src/app/'(dashboard)'/settings/users/page.tsx frontend/src/components/auth/AdminOnly.tsx frontend/src/app/'(dashboard)'/settings frontend/src/app/'(dashboard)'/transformations/page.tsx frontend/src/app/'(dashboard)'/advanced/page.tsx frontend/src/components/layout/AppSidebar.tsx frontend/src/lib/locales frontend/src/components/settings/UsersManager.test.tsx frontend/src/components/auth/AdminOnly.test.tsx
git commit -m "feat(admin): add Manage Users UI and member restrictions"
```

---

### Task 20: ADR/PDR, CHANGELOG, configuration and upgrade docs

**Files:**
- Rename: `docs/7-DEVELOPMENT/decisions/PDR-0XX-multi-user.md` -> `docs/7-DEVELOPMENT/decisions/PDR-004-multi-user.md`
- Create: `docs/7-DEVELOPMENT/decisions/ADR-015-multi-user-session-auth.md`
- Modify: `docs/7-DEVELOPMENT/decisions/ADR-014-same-host-cors-without-password.md` (status: Superseded by ADR-015)
- Modify: `docs/7-DEVELOPMENT/decisions/README.md`
- Modify: `docs/7-DEVELOPMENT/multi-user-design.md` (status: Phase 1 implemented; PDR-004 link)
- Modify: `docs/7-DEVELOPMENT/architecture.md` (request path, data model, auth)
- Modify: `docs/7-DEVELOPMENT/development-setup.md` (first-run setup token, admin env vars)
- Modify: `docs/7-DEVELOPMENT/security.md` (sessions, rate limit, admin no content access)
- Modify: `CHANGELOG.md` under `## [Unreleased]`
- Modify: `.env.example`, `docker-compose.yml`, `docker-compose.override.yml.example`, `README.md`, `CONFIGURATION.md` (remove `OPEN_NOTEBOOK_PASSWORD`; document `OPEN_NOTEBOOK_ADMIN_USER` / `OPEN_NOTEBOOK_ADMIN_PASSWORD`)
- Test: `tests/test_multi_user_docs.py`

**Interfaces:**
- Consumes: the implementation from Tasks 1–19.
- Produces: the written record and operator guidance for Phase 1; no runtime code.

- [ ] **Step 1: Write the failing test**

```python
from pathlib import Path

DECISIONS = Path("docs/7-DEVELOPMENT/decisions")
CHANGELOG = Path("CHANGELOG.md")


def test_pdr_is_renamed_and_the_placeholder_is_gone():
    assert (DECISIONS / "PDR-004-multi-user.md").exists()
    assert not (DECISIONS / "PDR-0XX-multi-user.md").exists()


def test_adr_015_supersedes_adr_014():
    adr_014 = (DECISIONS / "ADR-014-same-host-cors-without-password.md").read_text()
    adr_015 = (DECISIONS / "ADR-015-multi-user-session-auth.md").read_text()
    assert "Superseded by ADR-015" in adr_014
    assert "Supersedes ADR-014" in adr_015


def test_changelog_has_the_breaking_multi_user_entry():
    text = CHANGELOG.read_text().lower()
    assert "multi-user" in text
    assert "open_notebook_password" in text


def test_password_env_is_gone_from_shipped_configuration():
    for path in (".env.example", "docker-compose.yml", "docker-compose.override.yml.example"):
        assert "OPEN_NOTEBOOK_PASSWORD" not in Path(path).read_text()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_multi_user_docs.py -v`
Expected: FAIL — PDR still has the placeholder name; ADR-015 is missing; CHANGELOG and config still mention the password.

- [ ] **Step 3: Write the records and update the docs**

Rename the PDR with `git mv`, keep its content, add `- **Status**: Accepted` and link it from `multi-user-design.md`. `ADR-015` records: opaque session tokens hashed at rest, 30-day sliding expiry, in-process cache, 404-not-403, admin has no content access, and CORS same-host default without the password predicate; it says "Supersedes ADR-014". Update ADR-014's status line to `- **Status**: Superseded by ADR-015` and leave its history intact. Add both to the decision index.

`CHANGELOG.md` under `## [Unreleased]`:
- `### Added`: multi-user accounts, sessions, setup flow, owner scoping, admin users UI, login/setup screens.
- `### Changed`: **breaking** — `OPEN_NOTEBOOK_PASSWORD` removed; existing tokens stop working; first start needs the setup token or `OPEN_NOTEBOOK_ADMIN_USER`/`OPEN_NOTEBOOK_ADMIN_PASSWORD`; backup the database first.
- `### Security`: sessions hashed at rest, login rate limiting, admin-only infrastructure writes, 404 for invisible records.

Update `architecture.md`'s request path to `CORS → MaxBodySize → router (get_current_user)`, the data model table with `user`/`session` and `owner`, and the frontend note. Update `development-setup.md` with the first-run flow and the dev seed env vars. Update `security.md` with the session/threat model and the admin no-content rule. Remove `OPEN_NOTEBOOK_PASSWORD` from `.env.example`, both compose files, `README.md` and `CONFIGURATION.md`; document the new admin env vars and the setup token.

- [ ] **Step 4: Run test to verify it passes**

Run: `uv run pytest tests/test_multi_user_docs.py -v`
Expected: PASS.

Then run the documentation/lint gates:

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add docs/7-DEVELOPMENT/decisions docs/7-DEVELOPMENT/multi-user-design.md docs/7-DEVELOPMENT/architecture.md docs/7-DEVELOPMENT/development-setup.md docs/7-DEVELOPMENT/security.md CHANGELOG.md .env.example docker-compose.yml docker-compose.override.yml.example README.md CONFIGURATION.md tests/test_multi_user_docs.py
git commit -m "docs: record multi-user phase 1 and remove the shared password"
```

---

## Final Gate

After Task 20, run the full gates once and record the exact output in the PR:

```bash
uv run pytest tests/
uv run ruff check .
uv run ruff format --check .
uv run python -m mypy .
cd frontend && npm run lint && npm run test && npm run build
```

Also verify against a real stack (Amparo's pass): fresh database → setup token in the API log → create admin → existing rows belong to the admin; second user cannot see the first user's notebooks, sources, notes, chats, podcast episodes, downloads or jobs; member sees a clear message on admin pages; admin can create/disable/reset/revoke users but cannot open their content.
