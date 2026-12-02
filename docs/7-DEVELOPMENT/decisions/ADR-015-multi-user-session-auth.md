# ADR-015: Per-user session authentication and a password-independent CORS default

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: Supersedes ADR-014 ([same-host CORS](ADR-014-same-host-cors-without-password.md)), implements [PDR-004](PDR-004-multi-user.md), [Multi-user design](../multi-user-design.md)

## Context

[ADR-014](ADR-014-same-host-cors-without-password.md) chose the same-host CORS default because the API was unauthenticated while `OPEN_NOTEBOOK_PASSWORD` was unset, so any web page the user visited could read its answers. Multi-user Phase 1 replaces that shared password with per-user accounts and sessions: every data route now requires a valid session, and the password middleware and its environment variable are gone. Authentication therefore has to answer questions the shared password never did — who the caller is, whether an account is disabled, how a session ends, and what an administrator may see.

## Decision

**Authentication.** Accounts are local rows (`user`): a slow password hash, a role (`admin` | `member`) and a status (`active` | `disabled`). `POST /api/auth/login` exchanges username and password for an opaque 32-byte session token; the token is returned once and sent as `Authorization: Bearer <token>`. Only its SHA-256 digest is stored in the `session` table, so a leaked database row cannot be replayed. Sessions expire after 30 days of inactivity (sliding, `last_seen_at` written at most once a minute), and a successful lookup is cached in-process for 30 seconds; logout and admin revocation invalidate the cache immediately. Unknown, expired, revoked and disabled-account sessions all answer the same `401`, and login failures are rate-limited per normalised username and client address (`429` with `Retry-After`).

**Authorisation.** Requests to records the caller cannot see answer `404`, not `403`, so ids are not existence oracles. The admin role manages users and installation-wide infrastructure (provider credentials, models, settings, episode/speaker profiles, embedding rebuilds) but has no access to private content: content endpoints scope by owner exactly as they do for a member.

**CORS.** While `CORS_ORIGINS` is unset (or blank), the API accepts browser cross-origin requests only from `localhost`, `127.0.0.1` and `[::1]`, and from origins whose host name equals the host name in the request's `Host` header (any port, http or https), regardless of authentication state. An explicit `CORS_ORIGINS`, including `*`, always wins. Credentials are not allowed for the same-host default. The API logs which default is in effect at startup. This record supersedes ADR-014: the same-host rule survives as defence in depth, but it no longer depends on whether a password is set.

## Alternatives considered

- **Keep the shared password alongside accounts**: rejected; it is a second, weaker way in that bypasses roles and ownership.
- **JWT access tokens**: rejected for Phase 1; server-side sessions make logout and admin revocation immediate without a second store or key rotation.
- **Condition the CORS default on authentication state**: rejected; there is no longer a password to test, and the rule should not change when an operator signs in.
- **Return `403` for another owner's record**: rejected; it confirms the record exists.
- **Let admins read content to "support" users**: rejected; it contradicts PDR-004's anti-goal and the privacy promise.

## Consequences

- Existing installs must create the first admin at first start (setup token in the API log, or `OPEN_NOTEBOOK_ADMIN_USER` / `OPEN_NOTEBOOK_ADMIN_PASSWORD`) and every old password-derived client credential stops working.
- An isolated API process trusts a session for up to 30 seconds after another process revokes it; logout and revocation are immediate in the process that performs them.
- Rate-limit counters are process-local; a restart clears them, and a multi-process deployment would enforce the limit per process.
- Any new data route must declare `get_current_user` and filter by owner; forgetting either is a privacy bug, not a missing feature.
- Deployments whose UI and API are served from different host names still need `CORS_ORIGINS`; the startup log and the docs say so.
