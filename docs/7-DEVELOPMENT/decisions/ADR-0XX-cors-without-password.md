# ADR-0XX: Same-host CORS default without the password predicate

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: supersedes [ADR-014](ADR-014-same-host-cors-without-password.md)

## Context

[ADR-014](ADR-014-same-host-cors-without-password.md) chose the same-host CORS default because the API was unauthenticated while `OPEN_NOTEBOOK_PASSWORD` was unset, so any web page the user visited could read its answers. Multi-user Phase 1 replaces that shared password with per-user sessions: every data route now requires a valid session, and the password middleware and its environment variable are gone. The same-host default is still useful as defence in depth - the first-run window and future public endpoints should not be readable from arbitrary sites - but it can no longer be conditioned on whether a password is set.

## Decision

**While `CORS_ORIGINS` is unset (or blank), the API only accepts browser cross-origin requests from `localhost`, `127.0.0.1` and `[::1]`, and from origins whose host name equals the host name in the request's `Host` header (any port, http or https), regardless of authentication state.** An explicit `CORS_ORIGINS`, including `*`, always wins. Credentials are not allowed for the same-host default. The API logs which default is in effect at startup.

## Alternatives considered

- **Keep the password predicate**: rejected; `OPEN_NOTEBOOK_PASSWORD` no longer exists, so the condition would always take the "no password" branch and mislead readers.
- **Return to a `*` default now that sessions exist**: rejected; the browser would again let any site reach any endpoint that is accidentally left public, and the no-auth first-run window would be exposed.
- **Localhost-only default**: rejected for the same reason as in ADR-014; the default UI on port 8502 calls the API on port 5055 of the host it was opened from, including over a LAN or VPS.

## Consequences

- The default UI keeps working from this machine, the LAN or a VPS without configuring CORS.
- Deployments whose UI and API are served from different host names still need `CORS_ORIGINS`; the startup log and the docs say so.
- The rule no longer changes when an operator adds or removes authentication. Explicit origins remain the only way to widen it.
