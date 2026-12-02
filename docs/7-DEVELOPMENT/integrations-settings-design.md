# Integrations settings — MCP orchestrator (design)

- **Status**: Design approved by the owner (2026-12-02); implementation pending.
- **Related**: [PDR-003](decisions/PDR-003-mcp-client-in-backend.md), [Deep Research spec](deep-research-spec.md), `open_notebook/mcp_client.py`, `commands/research_commands.py`.

## Intent

The web-research MCP orchestrator is configured only through the `MCP_ORCHESTRATOR_URL` and `MCP_ORCHESTRATOR_KEY` environment variables (`open_notebook/config.py`). Changing it means editing `.env` and restarting the worker, and there is no way to see from the app whether the configuration works. Goal: configure it from Settings, keep the key encrypted, and test the connection.

## Decisions

- A new Settings section named **Integrations** (generic, so future integrations share it). The MCP orchestrator is its first entry.
- **URL** is a normal setting (`mcp_orchestrator_url`) saved through `GET/PUT /api/settings`, following the Docling vision endpoint added in migration 28. It is validated like every user-supplied URL, and an empty value falls back to `MCP_ORCHESTRATOR_URL`.
- **Key** is an encrypted **credential**: a `credential` record with `provider="mcp_orchestrator"`, reusing the PBKDF2 storage of [ADR-009](decisions/ADR-009-pbkdf2-credential-encryption.md); `api_key` is never returned. The section shows a write-only field and a configured/not-configured state. An empty value falls back to `MCP_ORCHESTRATOR_KEY`.
- **Precedence**: database over environment.
- **Test connection**: a button runs an MCP `initialize` over Streamable HTTP against the URL and key and shows the outcome (server name/version, or a typed failure), like the provider Test.
- **Guard**: `POST /api/research/search` answers a clear 400 when nothing is configured, before queueing, and the research dialog shows "not configured" instead of starting a job that dies in the background.
- **Worker**: `commands/research_commands.py` resolves URL and key per job instead of importing module constants, so a settings change applies to the next job without a restart.

## Non-goals

- Several orchestrators or provider switching.
- Changing the research flow, the MCP client contract or its parsers.
- Moving other environment-only settings.

## Constraints

- Settings are stored unencrypted, so only the URL lives there.
- Every new string in all 14 locales; design tokens; CHANGELOG entry under Unreleased.
- The test endpoint and its logs must never print the key.

## Left to the builder

- Migration number and exact setting field names.
- Endpoint shape for the test (e.g. `POST /api/integrations/mcp/test`) and its typed errors.
- Tests: settings round-trip, credential write-only, database→environment resolution order, the 400 guard, and the connection test against a fake MCP server.
