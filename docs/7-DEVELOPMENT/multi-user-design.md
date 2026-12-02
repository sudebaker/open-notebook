# Multi-user design

- **Status**: Phase 1 implemented (2026-12); Phase 2 (groups and sharing) pending. Direction recorded in [PDR-004](decisions/PDR-004-multi-user.md), which is Accepted and supersedes [PDR-001](decisions/PDR-001-single-user-first.md). The authentication and CORS choices are recorded in [ADR-015](decisions/ADR-015-multi-user-session-auth.md).
- **Related**: [Architecture](architecture.md), [Security](security.md), [ADR-006 migrations](decisions/ADR-006-migration-granularity.md), [ADR-009 PBKDF2](decisions/ADR-009-pbkdf2-credential-encryption.md), [ADR-014 same-host CORS](decisions/ADR-014-same-host-cors-without-password.md), [ADR-015 session auth](decisions/ADR-015-multi-user-session-auth.md), [Integrations settings design](integrations-settings-design.md).

## 1. Intent

Before Phase 1, Open Notebook was single-user: one shared password (`OPEN_NOTEBOOK_PASSWORD`) checked by a zero-I/O middleware, no user model, and notebooks, sources, notes, insights and chat sessions with no owner. Provider credentials, models, transformations and settings were global.

The owner wants a multi-user app where each person's work is private, groups exist to share notebooks within them, and an administrator manages the people and the AI infrastructure. The platform call PDR-001 deliberately left open is now made: multi-user is built, in phases.

## 2. Goals

- Local accounts with per-user login; an `admin` role.
- Full privacy per user: a user sees only their own notebooks, sources, notes, insights and chat sessions.
- Groups and notebook sharing inside your own group, with read and edit permissions.
- An admin who manages users, groups, models, provider credentials and app settings — and who cannot read users' private content.
- Existing installations migrate without losing data: pre-existing content belongs to the first admin.

## 3. Non-goals

- SaaS-style tenants, organisations, or several workspaces per instance.
- OAuth/OIDC/LDAP/SAML (a future provider can plug into the same session contract).
- Sharing individual sources, notes or insights.
- Per-user encryption keys or per-user storage backends.
- Fine-grained per-item ACLs beyond notebook shares.

## 4. Anti-goals

- An admin who can read user content. "Admin" means platform management, not surveillance.
- Unauthenticated access to data endpoints.
- A "profiles" layer on top of the shared password: it would look like multi-user without isolating anything.

## 5. State before Phase 1 (constraints that shaped the build)

> This section keeps the starting point the design was written against. Phase 1 has since replaced it; see section 7 for what shipped.

- `PasswordAuthMiddleware` ([api/auth.py](../../api/auth.py)) was an env check with no I/O. `/api/auth/status` and `/api/config` were public. The CORS default depended on whether the password env was set ([ADR-014](decisions/ADR-014-same-host-cors-without-password.md), now superseded by [ADR-015](decisions/ADR-015-multi-user-session-auth.md)).
- No user model; nothing owns notebooks, sources, notes, `source_insight`, `chat_session`. Chat messages live in one shared SQLite file (`LANGGRAPH_CHECKPOINT_FILE`) keyed by session id; only the session metadata is in SurrealDB.
- Migrations are numbered `.surrealql` files registered in a hand-edited list ([ADR-006](decisions/ADR-006-migration-granularity.md)); tables are SCHEMAFULL; `ObjectModel.save()` skips `None` fields, so new fields must be in `nullable_fields`; omitted `option` fields are absent keys in raw rows — read with `row.get(...)`.
- Worker jobs are submitted through `api/command_service.py`; the `surreal-commands` `submit_command` context parameter is unused, and the library writes the job rows.
- There is no rate limiting.
- The provider credentials are already encrypted at rest ([ADR-009](decisions/ADR-009-pbkdf2-credential-encryption.md)); passwords reuse the algorithm, not its fixed-salt rationale.

## 6. Approaches

- **A. Everything at once** — auth, ownership, scoping, groups, sharing and admin UI in one release. One deployment, but a platform-wide change reviewed as a single piece, with every API router and the UI changing together. Rejected.
- **B. Phased, each phase shippable** — Phase 1 private multi-user (users, sessions, ownership, scoping, admin), Phase 2 groups and sharing. **Chosen.** Phase 1 already delivers "multi-user with separated notebooks"; each phase is reviewed and verified against the stack on its own.
- **C. Physical isolation per user** — a SurrealDB namespace/database per user instead of `owner` + query scoping. Stronger isolation, but it breaks the shared admin infrastructure (models, credentials), multiplies migrations and complicates jobs. Rejected.

Chosen isolation mechanism: an `owner` field on user content plus scoping in the API layer, never relying on the UI to hide records.

## 7. Phase 1 — Private multi-user

### 7.1 Data model

- **`user`**: `username` (unique, case-insensitive), `password_hash` (`pbkdf2v1$<iterations>$<salt>$<hex>`), `role` (`admin` | `member`), `status` (`active` | `disabled`), `created`, `updated`, `group` (added in Phase 2).
- **`session`**: the token is stored **hashed**; row keeps `user`, `created`, `expires_at`, `last_seen_at`, `user_agent`.
- **`owner`** (`option<record<user>>`) on `notebook`, `source`, `note`, `source_insight`, `chat_session`, `research_candidate` and podcast `episode`. Every domain model adds it to `nullable_fields`.
- Global, admin-managed records stay ownerless: models, provider credentials, transformations, episode/speaker profiles, app settings.
- Ownership of pre-existing rows is set by the app during first-run setup (see 7.2), not by the SQL migration — migrations run at API startup, before any user exists.

### 7.2 Authentication and first run

- With no users, `GET /api/auth/status` answers `needs_setup: true` and the UI shows the setup screen.
- **Setup safety**: the API prints a one-time setup token to its log at startup while no user exists; creating the admin requires it. `OPEN_NOTEBOOK_ADMIN_USER` / `OPEN_NOTEBOOK_ADMIN_PASSWORD` can pre-create the admin unattended (compose). This replaces "whoever opens the port first becomes admin".
- **Login**: `POST /api/auth/login {username, password}` → opaque random session token (32 bytes), returned once and stored by the frontend in the existing `auth-storage`, sent as Bearer. `POST /api/auth/logout` revokes it server-side; `GET /api/auth/me` returns the current user.
- **Validation** moves from the middleware to a `get_current_user` dependency backed by a short-lived in-process cache (invalidated on logout/revocation) to avoid a DB roundtrip per request, including on SSE streams.
- **Sessions**: 30-day sliding expiry (`last_seen_at` touched at most once a minute), concurrent sessions allowed, admin can revoke a user's sessions.
- **Passwords**: PBKDF2-HMAC-SHA256, per-user random salt, 600k iterations (algorithm/iteration precedent from ADR-009; the salt is per user because passwords are low-entropy). Self-service change; admin reset. Login attempts are rate-limited per username + IP (token bucket, 429 on excess).
- **Public paths**: `/api/auth/status`, `/api/auth/setup`, `/api/auth/login`, `/api/config`, `/health`. Everything else requires a session.
- **404, never 403**, for records the caller cannot see, so ids are not existence oracles.
- **CORS**: removing the password env kills ADR-014's premise. The same-host default stays, no longer conditioned on a password; `CORS_ORIGINS` remains the explicit override. [ADR-015](decisions/ADR-015-multi-user-session-auth.md) supersedes ADR-014.
- `OPEN_NOTEBOOK_PASSWORD` is removed (breaking change, documented in CHANGELOG and the upgrade notes; old tokens stop working).

### 7.3 Scoping the surface

- Every list/get/mutate endpoint filters by the current user's `owner`; repository helpers take the user id. No endpoint may default to "all records".
- **Search/Ask**: the scope is the notebooks the user can see; an empty scope no longer means the whole corpus. The search functions need the scoping either at call time or as an owner parameter ([ADR-008](decisions/ADR-008-notebook-scoped-search.md) is extended, not broken).
- **Per-user**: `GET /notebooks` (and its counts), recently viewed, `GET /sources`, `GET /notes`, podcast episodes, chat sessions, source download (uploads are shared on disk — check ownership before serving), duplicate detection and "already imported" checks.
- **Jobs**: `CommandInput` carries `user_id` (Optional, because jobs queued before the upgrade have none; a missing user never assigns an owner). Job status/cancel and research-candidate endpoints check the job's user. Research imports create sources owned by the requesting user.
- **Admin-only writes**: models, credentials, settings, transformations, episode/speaker profiles, and `rebuild_embeddings` (which is global by nature and stays an admin operation, with its side effects documented). Reads that the UI needs stay open to members (models, transformations, capabilities, languages).
- **Admin content access**: none. Admin routes manage users and infrastructure; content endpoints scope by owner like anyone else's.

### 7.4 Frontend

- Login rewritten for username/password + session token; setup screen; user menu with logout; Manage → Users (admin); models/credentials/settings pages restricted with a clear message for members; the 401 interceptor already handles revocation.
- Every new string in all 14 locales via `t()` (the parity test enforces it); design tokens for anything styled.

### 7.5 Tests and dev experience

- `tests/conftest.py` stops disabling auth through the env: a fixture creates a user and an authenticated client; the auth/CORS/body-size tests are rewritten against the new contract.
- Isolation tests: two users, each blind to the other's notebooks, sources, notes, jobs, searches and downloads.
- `make api` on a fresh database needs the setup token (documented in development setup); dev can seed the admin with the env vars.

## 8. Phase 2 — Groups and sharing

- **`group`**: `name`. A user has at most **one** group (`user.group`), managed by the admin.
- **`notebook_share`**: `notebook`, `grantee` (`group` | `user`) + id, `permission` (`read` | `edit`), `created`. A share may only target your own group or a member of it.
- **Access**: owner, or a share (read/edit). Read sees the notebook, its notes/insights/sources and can chat privately; edit can add sources, notes and insights to the notebook.
- **Ownership inside a shared notebook**: a source added by an editor belongs to the **editor** (it stays in their library and appears in the shared notebook). Notes and insights are notebook artifacts: owned by their creator, but they die with the notebook. Deleting the notebook never destroys sources owned by others — they are detached from it.
- **Revocation** is composed: remove the grant. A direct member share survives removal from the group; a group share stops applying immediately.
- **UI**: share dialog on the notebook (whole group or selected members, read/edit), and a "Shared with me" section.

## 9. Owner decisions (2026-12-02)

1. Editor-created sources belong to the editor; notes/insights are notebook artifacts and die with the notebook; the notebook owner's deletion detaches (never destroys) other people's sources.
2. Models: readable by all, writable only by the admin.
3. Duplicate detection is per user.
4. Search/Ask scope: every notebook the user owns or has been shared, for everyone including the admin.
5. Accounts: username (no email), self-service password change, admin reset, deactivation instead of deletion; hard deletion reassigns the content to the admin.
6. First-run safety: one-time setup token in the API log, plus optional admin env vars for unattended installs.
7. Sessions: 30-day sliding expiry, concurrent sessions, server-side logout, admin revocation.
8. Share revocation is composed; direct member shares survive group membership changes.

## 10. Rollout

- Phase 1 ships its own PR(s) with migration, auth, ownership and admin UI; Phase 2 follows. Each phase is verified against a running stack and reviewed before merge.
- The password removal is a **breaking change**: backup the database first, old sessions/tokens stop working, and the first start requires the setup token.
- [PDR-004](decisions/PDR-004-multi-user.md) supersedes PDR-001 in the same change that lands this design; VISION.md's "Current Posture" is updated then.
- Verification matrix: API isolation tests, frontend tests/build, a manual pass on a two-user + admin stack (login, privacy, admin pages), and the phase's CHANGELOG entry.

## 11. Left to the builder

- Session cache TTL and cache invalidation details; rate-limit numbers; setup-token format and lifetime.
- Username normalisation rules (case, allowed characters).
- Migration numbers and field names.
- Whether `research_candidate` visibility follows the job or the owner (the owner is the requesting user; both must agree).
