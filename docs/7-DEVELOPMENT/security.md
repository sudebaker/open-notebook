# Security Guidelines

This document outlines security practices for Open Notebook development. It is informed by real vulnerabilities discovered through coordinated disclosure with [CERT-EU](https://cert.europa.eu) and should be treated as mandatory reading for all contributors.

## Reporting Vulnerabilities

If you discover a security vulnerability, **do not open a public GitHub issue**. Instead:

1. Use [GitHub Security Advisories](https://github.com/lfnovo/open-notebook/security/advisories/new) to report privately
2. Or email the maintainers directly

We follow coordinated vulnerability disclosure and will work with you on a fix before any public announcement.

---

## Database Queries (SurrealQL Injection)

**Rule: Never interpolate user input into SurrealQL queries via f-strings.**

SurrealQL injection is the equivalent of SQL injection. User-controlled values must be passed as parameterized bind variables using `$variable` syntax.

### Parameterized queries (safe)

```python
# Good: parameterized query
result = await repo_query(
    "SELECT * FROM source WHERE id = $id",
    {"id": ensure_record_id(source_id)}
)
```

### F-string interpolation (vulnerable)

```python
# Bad: user input in f-string
result = await repo_query(f"SELECT * FROM source WHERE id = {source_id}")
```

### ORDER BY and other clauses that can't be parameterized

`ORDER BY`, `LIMIT`, and similar clauses typically cannot accept bind variables in SurrealDB. Use **allowlist validation** instead:

```python
# Good: validate against allowlist, then interpolate
allowed_fields = {"name", "created", "updated"}
allowed_directions = {"asc", "desc"}

parts = order_by.strip().lower().split()
if parts[0] not in allowed_fields:
    raise HTTPException(status_code=400, detail="Invalid sort field")
if len(parts) > 1 and parts[1] not in allowed_directions:
    raise HTTPException(status_code=400, detail="Invalid sort direction")

query = f"SELECT * FROM notebook ORDER BY {validated_order_by}"
```

See `api/routers/sources.py` for the reference implementation of sort parameter validation.

### Checklist

- [ ] All user-provided values use `$variable` binding
- [ ] Any f-string in a query only contains validated/hardcoded values
- [ ] `ORDER BY`, `LIMIT`, etc. use allowlist validation
- [ ] Database values used in subsequent queries are also parameterized (prevents second-order injection)

---

## Template Rendering (Server-Side Template Injection)

**Rule: Always use `SandboxedEnvironment` when rendering Jinja2 templates that contain user-provided content.**

The [ai-prompter](https://github.com/lfnovo/ai-prompter) library (>= 0.4.0) uses `SandboxedEnvironment` by default, which blocks access to dangerous Python attributes like `__globals__`, `__subclasses__`, and `__init__`.

### What SandboxedEnvironment prevents

```jinja2
{# These are blocked and raise SecurityError #}
{{ cycler.__init__.__globals__.os.popen('id').read() }}
{{ ''.__class__.__mro__[1].__subclasses__() }}
```

### Guidelines

- Never downgrade ai-prompter below 0.4.0
- If using Jinja2 directly (outside ai-prompter), always use `jinja2.sandbox.SandboxedEnvironment`
- Never pass user-provided strings to `jinja2.Environment` or `jinja2.Template` directly

### Third-party libraries with the same shape

The `podcast_creator` library's `configure("templates", {...})` compiles the given string directly as Jinja2 template source (`Prompter(template_text=...)` in its `config.py`) - the identical pattern to the vulnerability above. `commands/podcast_commands.py` never calls it (confirmed: podcast generation always uses the file-based `prompts/podcast/*.jinja` templates in this repo), so this is currently dormant, not exploitable. If a "custom podcast template" feature is ever added, route user/profile text through a fixed, developer-authored template with the text passed in as a plain variable - do not wire it into `configure("templates", ...)`.

---

## File Handling (Path Traversal and Local File Inclusion)

### File uploads

**Rule: Always sanitize filenames and validate resolved paths.**

```python
import os
from pathlib import Path

# 1. Strip directory components
safe_filename = os.path.basename(original_filename)

# 2. Validate resolved path stays within target directory
resolved = (Path(upload_folder) / safe_filename).resolve()
if not str(resolved).startswith(str(Path(upload_folder).resolve()) + os.sep):
    raise ValueError("Path traversal detected")
```

Key points:

- Use `os.path.basename()` to strip directory components from user-provided filenames
- Use `Path.resolve()` to resolve symlinks and `..` components
- Use `startswith()` with a **trailing `os.sep`** to prevent sibling directory bypass (e.g., `/uploads_evil/` matching `/uploads`)

### File path inputs

**Rule: Validate that any user-provided file path is within the expected directory.**

```python
uploads_resolved = Path(UPLOADS_FOLDER).resolve()
file_resolved = Path(user_provided_path).resolve()
if not str(file_resolved).startswith(str(uploads_resolved) + os.sep):
    raise HTTPException(status_code=400, detail="Invalid file path")
```

Never pass user-provided file paths directly to file reading or content extraction functions without validation.

### Checklist

- [ ] Filenames from uploads are sanitized with `os.path.basename()`
- [ ] Resolved paths are validated with `startswith(directory + os.sep)`
- [ ] User-provided `file_path` values are validated before use
- [ ] No directory creation from user input (`mkdir` with traversal paths)

---

## Authentication and CORS

### Authentication

Open Notebook uses local accounts and server-side sessions ([ADR-015](decisions/ADR-015-multi-user-session-auth.md)). Every data route declares `get_current_user` (`api/auth.py`); only `/api/auth/status`, `/api/auth/setup`, `/api/auth/login`, `/api/config` and `/health` are public. `/docs`, `/redoc` and `/openapi.json` are also unauthenticated so client generators can read the schema, but they expose no application data.

- **Passwords** are PBKDF2-HMAC-SHA256 with a per-user random salt and 600k iterations (`open_notebook/utils/passwords.py`). Users change their own password after proving the current one; an admin reset revokes the user's sessions.
- **Session tokens** are 32 random bytes, returned once and sent as `Authorization: Bearer <token>`. The database stores only the SHA-256 digest (`session.token_hash`), so a database leak cannot be replayed. Sessions slide on a 30-day expiry (`last_seen_at` written at most once a minute). Logout and admin revocation delete the row and drop the in-process cache immediately; an isolated process may trust a cached lookup for up to 30 seconds.
- **Login rate limiting** uses two in-memory token buckets: five attempts per (normalised username, client IP) refilled every 30 seconds, and twenty attempts per client IP refilled every 10 seconds. The IP bucket is checked first and is never cleared on success; the per-account bucket is cleared by a successful login. Both answer `429` with `Retry-After`. The wider IP allowance survives shared NAT addresses, while the smaller per-account allowance still slows targeted guesses. PBKDF2 at 600k iterations costs roughly 0.31 s per attempt, so without the IP bucket rotating usernames would hand out unlimited fresh per-username buckets and turn login into CPU amplification. Restarting the API clears the counters, and a multi-process deployment limits per process.
- **Disabled accounts** fail with the same `401` as an unknown or expired session, so the response does not reveal which condition applied.
- **First-run setup** is gated by a one-time token printed to the API log while no user exists (or `OPEN_NOTEBOOK_ADMIN_USER` / `OPEN_NOTEBOOK_ADMIN_PASSWORD` for unattended installs), and a `setup_guard:first_admin` transaction makes the first admin unique. Whoever reaches the port first cannot claim the instance.
- Set a strong encryption key (`OPEN_NOTEBOOK_ENCRYPTION_KEY`). There is no default: credential storage is unavailable until it is set.
- For external identity, put an authenticating proxy in front; OAuth/OIDC providers can plug into the same session contract later.

### Authorisation

- Every list/get/mutate endpoint filters by the current user's `owner`; the repository helpers take the user id, and no endpoint defaults to "all records".
- Records the caller cannot see answer `404`, never `403`, so ids are not existence oracles.
- **Admins manage the platform, not content.** User management and installation infrastructure (credentials, models, settings, transformations, episode/speaker profiles, embedding rebuilds) require the `admin` role. Content endpoints scope by owner for admins exactly as for members; there is no "view as user" path.
- Jobs carry the submitting `user_id`; job status, cancellation and research-candidate endpoints check it. Rows created before the upgrade have no owner until the first admin setup claims them.

### CORS

With `CORS_ORIGINS` unset, only localhost origins and origins whose host name equals the request's `Host` are allowed (`SameHostCORSMiddleware` in `api/cors.py`), regardless of authentication state. This keeps the default UI working from the same machine, the LAN or a VPS while pages from other sites visited in the same browser cannot read the API. Other pages on the same host name (any port) are allowed, and DNS rebinding is not covered. This is not authentication: simple cross-site requests still reach the API ([ADR-015](decisions/ADR-015-multi-user-session-auth.md)). `allow_credentials` is `False` for the default and becomes `True` only once `CORS_ORIGINS` is explicitly scoped to specific origins. An explicit `CORS_ORIGINS`, including `*`, always wins. For production deployments, still restrict `CORS_ORIGINS` to only the frontend URL.

### Upgrading from the shared password

`OPEN_NOTEBOOK_PASSWORD` and `OPEN_NOTEBOOK_PASSWORD_FILE` are removed. This is a breaking change:

1. Back up SurrealDB and `./notebook_data` before upgrading.
2. Remove the password variables from `.env` and the compose file; the API ignores them.
3. Start the new version. The API logs the first-run setup token (or creates the admin from `OPEN_NOTEBOOK_ADMIN_USER` / `OPEN_NOTEBOOK_ADMIN_PASSWORD`).
4. Sign in as the new admin. Existing notebooks, sources, notes, insights, chat sessions, research candidates and podcast episodes are assigned to that admin.
5. Old password-derived credentials stop working: scripts and API clients must call `POST /api/auth/login` and send the returned session token. Existing browser sessions and tokens are invalid.

---

## Secrets Management

### Encryption key

`OPEN_NOTEBOOK_ENCRYPTION_KEY` is used to encrypt API keys stored in SurrealDB. In production:

- Set a strong, unique, high-entropy key (not a short word, a reused password, or the `change-me-to-a-secret-string` placeholder from the example compose file). The key is stretched with PBKDF2-HMAC-SHA256 (600k iterations), which slows brute force but cannot save a guessable passphrase — entropy is the actual security.
- Use Docker secrets via `OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE` when possible
- Never log or expose this value
- After upgrading, run the one-shot `POST /api/credentials/migrate-encryption` pass to rewrite pre-existing keys into the versioned format. Back up the database first: the new format is forward-breaking — versions predating the migration cannot read it (see CHANGELOG).

### Environment variables

- Sensitive values (API keys, passwords, encryption keys) should never appear in logs
- Use `loguru` with caution — avoid logging full request bodies or environment dumps
- The Docker container runs as root by default; consider running as a non-root user

---

## Code Review Security Checklist

When reviewing PRs, check for:

1. **Query injection**: Any f-string containing user input in a SurrealQL query
2. **Template injection**: User-provided strings passed to Jinja2 without sandboxing
3. **Path traversal**: User-provided filenames or paths used without sanitization
4. **Information disclosure**: Error messages that expose internal paths, stack traces, or configuration
5. **SSRF**: User-provided URLs passed to server-side HTTP requests without validation
6. **Secrets in logs**: Sensitive values logged at any level

---

## Past Vulnerabilities

These vulnerabilities were reported by CERT-EU and are documented here as learning examples:

| Version | Vulnerability | Severity | Advisory |
|---------|--------------|----------|----------|
| <= 1.8.2 | SurrealDB injection via `order_by` parameter | High (8.7) | [GHSA-5wj9-f8q5-8f9c](https://github.com/lfnovo/open-notebook/security/advisories/GHSA-5wj9-f8q5-8f9c) |
| <= 1.8.3 | RCE via Jinja2 SSTI in transformations | Critical (9.2) | [GHSA-f35w-wx37-26q7](https://github.com/lfnovo/open-notebook/security/advisories/GHSA-f35w-wx37-26q7) |
| <= 1.8.3 | Arbitrary file write via path traversal | High (7.0) | [GHSA-x4q2-89g5-594v](https://github.com/lfnovo/open-notebook/security/advisories/GHSA-x4q2-89g5-594v) |
| <= 1.8.3 | Arbitrary file read via LFI | High (8.2) | [GHSA-842v-h4cj-r646](https://github.com/lfnovo/open-notebook/security/advisories/GHSA-842v-h4cj-r646) |
