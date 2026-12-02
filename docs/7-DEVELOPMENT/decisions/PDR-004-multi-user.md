# PDR-004: Multi-user with private content, groups for sharing, and an admin role

- **Status**: Accepted
- **Date**: 2026-12
- **Related**: [PDR-001](PDR-001-single-user-first.md) (superseded by this record), [#712](https://github.com/lfnovo/open-notebook/issues/712) (multi-user umbrella), [Multi-user design](../multi-user-design.md), [ADR-009](ADR-009-pbkdf2-credential-encryption.md), [ADR-015](ADR-015-multi-user-session-auth.md)

## Context

Open Notebook shipped single-user on purpose: PDR-001 kept the door open for multi-user without committing to it, because the product call (household/team vs. SaaS-style) had not been made. The owner has now made it. The request is a self-hosted app where several people use one instance and nobody reads anybody else's work, with groups to share specific notebooks.

## Decision

The app becomes multi-user, in phases:

- **Everything is private per user**: each account sees only its own notebooks, sources, notes, insights and chat sessions.
- **Groups exist to share**: a user belongs to one group (admin-managed) and can share a notebook with that group or with members of it, with read or edit permission. Sharing is never global and never crosses group boundaries.
- **An admin manages the platform, not the content**: users, groups, models, provider credentials and app settings. The admin has no extra visibility into private content.
- **Existing installations keep their data**: pre-existing content belongs to the first admin created by the setup flow.
- **Phase 1** delivers private multi-user (accounts, sessions, ownership, scoping, admin UI); **Phase 2** adds groups and notebook sharing.

This record supersedes PDR-001. That record's directional rule ("do not gratuitously preclude multi-user") is now a built invariant, not a constraint on future features.

## Alternatives considered

- **SaaS-style tenancy (organisations, workspaces)** — a different product for a different deployment model; it would push the self-hosted, privacy-first posture toward hosted multi-tenancy.
- **Shared password plus "profiles"** — looks like multi-user without isolating anything; rejected as an anti-goal for a privacy-first tool.
- **Physical isolation per user (namespace/database each)** — stronger isolation, but it breaks the shared admin infrastructure (models, credentials) and multiplies migrations and job plumbing.

## Consequences

- Auth, data model (an owner on user content), every listing/search/job endpoint and much of the UI change; this is a platform phase, not a feature.
- `OPEN_NOTEBOOK_PASSWORD` is removed; upgrades need a backend backup and the first-run setup token, and existing sessions stop working.
- Provider models and credentials stay global and encrypted; per-user AI credentials remain out of scope.
- The door stays open for external identity providers (OAuth/OIDC/LDAP) behind the same session contract, and for finer sharing later without changing the ownership model.
