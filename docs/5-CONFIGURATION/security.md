# Security Configuration

Accounts and sessions, credential encryption and production hardening.

Open Notebook uses local accounts with per-user sessions. Each person sees only their own content, an admin manages accounts and installation infrastructure, and CORS defaults to localhost and the API's own host. Treat it as a solid self-hosted baseline, not as enterprise security. For anything reachable from the internet, put it behind HTTPS and a firewall (see [Production hardening](#production-hardening)).

With the shipped compose file, put `OPEN_NOTEBOOK_ENCRYPTION_KEY`, `SURREAL_USER` and `SURREAL_PASSWORD` in a `.env` file next to `docker-compose.yml`. Everything else goes in the `open_notebook` service's `environment:` block. Editing the compose file is a valid alternative. Apply changes with `docker compose up -d`. From source, put them in `.env`. Full list: [Environment Reference](environment-reference.md#security-and-access).

---

## API Key Encryption

AI provider keys saved in **Manage → Models** are encrypted before they are stored in SurrealDB, using Fernet (AES-128-CBC with HMAC-SHA256). The Fernet key is derived from `OPEN_NOTEBOOK_ENCRYPTION_KEY` with PBKDF2-HMAC-SHA256 (600,000 iterations).

Generate a unique value for each installation. With Docker Compose, put it in `.env` in place of `<generated-key>`:

```bash
openssl rand -hex 32                                   # macOS, Linux
```

```powershell
[guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")   # Windows PowerShell
```

```text
OPEN_NOTEBOOK_ENCRYPTION_KEY=<generated-key>
```

Editing the same line in `docker-compose.yml` is a valid alternative.

Don't copy an example value from any guide, including this one.

- **The key has no default.** Without it you can't save credentials: **Manage → Models** shows "Encryption key not configured" and the API logs `OPEN_NOTEBOOK_ENCRYPTION_KEY not set. API key encryption will fail until this is configured.`
- **Use a generated value.** Any string is accepted, but PBKDF2 only slows down guessing; it can't save a short, common or published passphrase.
- **Replace the placeholder.** The shipped `docker-compose.yml` sets `change-me-to-a-secret-string`. That value is public. While it is in use the API logs a warning at startup and **Manage → Models** shows a banner.
- **Don't change it once credentials are saved.** Keys encrypted with the old value can't be decrypted with the new one. Each affected credential shows **Decryption Error** in Manage → Models; delete and re-create it. There is no key-rotation command.
- **Keep it apart from your backups.** A database backup plus the key gives access to every stored provider key.

### Docker secrets

The encryption key can be read from a file. The `_FILE` variant is checked first:

```yaml
environment:
  - OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE=/run/secrets/encryption_key
```

`OPEN_NOTEBOOK_ADMIN_USER` / `OPEN_NOTEBOOK_ADMIN_PASSWORD` are read as plain environment variables; they are only used while no account exists, so remove them after setup if you prefer.

### Upgrading to PBKDF2 (v1.15.0)

Before v1.15.0 the Fernet key was derived with a single unsalted SHA-256 hash. Since v1.15.0:

- New and edited credentials are written in the PBKDF2 format (values prefixed with `pbkdf2v1:`).
- Credentials written by older versions keep working; they are decrypted with the old derivation.
- A one-time call rewrites the old values into the new format:

```bash
# Back up the database first (see below)
curl -X POST http://localhost:5055/api/credentials/migrate-encryption \
  -H "Authorization: Bearer <admin-session-token>"   # see Accounts and Sessions
```

The response lists the credentials that were `migrated`, `skipped` (already in the new format) and any `errors`. Running it again changes nothing. A credential that can't be decrypted (for example because the key changed) is left untouched and reported as an error. There is no button for this in the UI.

> **Back up the database before migrating, and don't downgrade afterwards.** Versions older than 1.15.0 can't read `pbkdf2v1:` values. This already applies to any credential you add or edit on 1.15.0, migrated or not. To go back to an older version, restore a backup taken before the upgrade. Backup steps: [Advanced → Backup & Restore](advanced.md#backup--restore).

Run the migration as an admin, while nobody is editing credentials. The endpoint requires an admin session like the other infrastructure routes; a member gets `403`.

### Plaintext keys from very old versions

Values that are not encrypted at all (from versions before credential encryption existed) are still read as-is. Saving the credential again encrypts it.

---

## Accounts and Sessions

Every installation has local accounts. There is no shared password and no anonymous access to data.

### First run

A fresh database has no users. On startup the API prints a one-time setup token at WARNING level:

```
FIRST-RUN SETUP REQUIRED. Enter this one-time setup token in the UI: <token>
```

Open the UI, choose the admin username and password, and paste the token. `POST /api/auth/setup` creates the admin and assigns every pre-existing notebook, source, note, insight, chat session, research candidate and podcast episode to it in one transaction. The token is rotated on each start while no account exists and stops working once setup succeeds.

For an unattended install, set both variables on the `open_notebook` service instead:

```yaml
environment:
  - OPEN_NOTEBOOK_ADMIN_USER=admin
  - OPEN_NOTEBOOK_ADMIN_PASSWORD=<generated-password>
```

The username is 3–64 characters from `a-z`, `0-9`, `.`, `_` and `-` and is stored lowercased; the password is at least 8 characters. Set both or neither: an invalid or incomplete pair logs a warning and falls back to the setup token.

**Back up the database before the first start of an upgraded installation.** The first admin claims the existing rows; without a backup there is no way back.

### Sign-in and sessions

1. **Log in** with username and password. `POST /api/auth/login` returns an opaque 32-byte session token exactly once; the browser stores it in `localStorage` (key `auth-storage`) and sends it as `Authorization: Bearer <token>`.
2. **The database stores only the SHA-256 digest** of the token (`session.token_hash`), so a leaked database row cannot be replayed.
3. **Sessions slide on a 30-day expiry.** Activity moves `expires_at` forward, but `last_seen_at` is written at most once a minute so ordinary requests do not write to the database.
4. **Concurrent sessions are allowed.** Logout revokes only the presented session; an admin can revoke every session of an account. Revocation deletes the row and drops the in-process lookup cache immediately.
5. **Unknown, expired, revoked and disabled-account sessions all answer the same `401`**, so the response does not reveal which condition applied.

Login attempts are rate-limited in memory per (lowercased username, client IP): five attempts, then one refill every 30 seconds. Excess attempts return `429` with `Retry-After`. The counters reset when the API restarts and are per process.

### Changing your password

Any signed-in user can change their own password from the sidebar user menu. The dialog asks for the current password, the new password and a confirmation; `POST /api/auth/password` verifies the current one, enforces 8–1024 characters and keeps the current session valid. Administrators can reset another account's password from **Settings → Users**; a reset revokes that account's sessions.

### Roles and administrator limits

- **Members** see and modify only their own content. Pages that configure the installation show an explanatory card instead of the controls.
- **Admins** create, disable, re-enable, reset the password of and delete other accounts, and manage installation-wide infrastructure: provider credentials, models, settings, transformations, podcast episode/speaker profiles and embedding rebuilds.
- **Admins have no access to private content.** Notebooks, sources, notes, insights, chats, research candidates and podcast episodes follow the same owner scoping for an admin as for a member. There is no "view as user" or content search across accounts.

Infrastructure writes answer `403` for a member even if the UI is bypassed. Records the caller cannot see answer `404`, never `403`.

### Shared conversations and MCP approvals

- **Sharing is read-only and per conversation.** `POST /api/conversations/{id}/share` grants one named account access to the conversation's messages and metadata. A recipient can read and export that conversation, but cannot send, edit, regenerate, rename, delete or re-share it, and the grant never exposes the owner's notebook, sources, notes or attachments.
- **Sharing by exact username.** There is no user directory endpoint; the owner must type the recipient's exact username. Unknown usernames answer `404`, self-sharing and duplicate grants are rejected without creating a second row.
- **MCP follows the owner boundary.** A pending `chat_tool_call` is visible and decidable only by the conversation owner. A different user, a shared recipient, a non-pending call or a call that belongs to another session answers `404`/`400`, and no tool runs without an explicit approval. RAG conversations never invoke MCP tools.
- **Attachments are ownership-checked.** Attaching a foreign or missing source answers `404` and creates no row. Detaching a conversation attachment removes only the link, never the source.

### Upgrading from the shared password

`OPEN_NOTEBOOK_PASSWORD` and `OPEN_NOTEBOOK_PASSWORD_FILE` are removed. This is a **breaking change**:

1. Back up SurrealDB (`./surreal_data`) and `./notebook_data`.
2. Remove the password variables from `.env` and from the compose file. The new API ignores them.
3. Start the new version. If `OPEN_NOTEBOOK_ADMIN_USER` / `OPEN_NOTEBOOK_ADMIN_PASSWORD` are unset, read the setup token from the API log.
4. Create the admin and sign in. Existing rows are assigned to that admin.
5. Old browser sessions, password-derived API headers and scripts stop working. API clients must call `POST /api/auth/login` and send the returned session token.

### API client examples

```bash
# Exchange credentials for a session token
TOKEN=$(curl -s http://localhost:5055/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "your-password"}' | jq -r '.token')

# Create a notebook
curl -X POST http://localhost:5055/api/notebooks \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name": "My Notebook", "description": "Research notes"}'

# Upload a file as a source (multipart form)
curl -X POST http://localhost:5055/api/sources \
  -H "Authorization: Bearer $TOKEN" \
  -F "type=upload" \
  -F "file=@document.pdf"

# Revoke the session when done
curl -X POST http://localhost:5055/api/auth/logout -H "Authorization: Bearer $TOKEN"
```

```python
import requests

base = "http://localhost:5055"
token = requests.post(
    f"{base}/api/auth/login",
    json={"username": "admin", "password": "your-password"},
).json()["token"]
notebooks = requests.get(
    f"{base}/api/notebooks", headers={"Authorization": f"Bearer {token}"}
).json()
```

Full API documentation: `http://localhost:5055/docs` on your instance, or [API Reference](../7-DEVELOPMENT/api-reference.md).

## Production Hardening

### Network exposure

- **Don't publish SurrealDB.** The shipped compose file binds it to `127.0.0.1:8000`. It uses `root`/`root` unless you set `SURREAL_USER` and `SURREAL_PASSWORD` (in `.env`, which the compose file passes to both services).
- **Put a reverse proxy with HTTPS in front** and bind the app ports to localhost so only the proxy can reach them. The session token travels in a header on every request, so plain HTTP exposes it. See [Reverse Proxy](reverse-proxy.md).

```yaml
services:
  open_notebook:
    ports:
      - "127.0.0.1:8502:8502"
      - "127.0.0.1:5055:5055"
```

```bash
# UFW example: allow only SSH and the reverse proxy
sudo ufw allow ssh
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

Docker publishes ports by editing iptables directly, which can bypass UFW rules. Binding to `127.0.0.1` as above is the reliable way to keep a port private.

### CORS Origins

While `CORS_ORIGINS` is unset, the API accepts browser cross-origin requests only from `localhost`, `127.0.0.1` and `[::1]`, and from pages on the same host name the browser used to reach the API (any port). This does not depend on authentication: the same rule applies before and after sign-in. The default UI on port 8502 calls the API on port 5055 of that same host, so it keeps working from this machine, the LAN or a VPS, while pages from other sites visited in the same browser cannot read the API. Other pages served from the same host name are allowed, and DNS rebinding is not covered. CORS is not authentication: simple cross-site requests (a form POST, for example) still reach the API, so keep sessions strong and the instance behind a trusted network or HTTPS.

An explicit `CORS_ORIGINS` replaces the default entirely. The API logs which policy is in effect at startup. For internet-facing deployments, list the exact origins that load the UI:

```bash
CORS_ORIGINS=https://notebook.example.com
# Several origins, comma-separated
CORS_ORIGINS=https://notebook.example.com,http://192.168.1.10:8502
```

Include the scheme and any non-default port. Restart the API after changing it (`docker compose up -d`). The default does not allow credentialed cross-origin requests; once you list specific origins, it does, for those origins only. Error responses carry CORS headers only for allowed origins.

By default the UI calls the API on port 5055 of the host you opened it from, which is a different origin from port 8502, so CORS applies to every install. The default above allows that case. If the UI starts failing with CORS errors, the origin you are browsing from is not allowed. That happens when the UI and the API are served from different host names (for example `notebook.example.com` and `api.example.com` behind a reverse proxy): add the UI origin to `CORS_ORIGINS`.

### Other measures

```yaml
services:
  open_notebook:
    security_opt:
      - no-new-privileges:true
    deploy:
      resources:
        limits:
          memory: 4G
```

- Keep the image current: `docker compose pull && docker compose up -d`.
- Back up `./notebook_data` and `./surreal_data`, and encrypt the backups if your sources are sensitive.

---

## Limitations

| Area | Current behavior |
|------|------------------|
| Users | Local accounts with `admin` and `member` roles; content is scoped by owner |
| Administrator content access | None: admins manage users and infrastructure, not private content |
| Session in transit | A plain bearer token: use HTTPS |
| Session in the browser | Stored in `localStorage` until Sign Out |
| Sessions | 30-day sliding expiry, concurrent sessions, server-side logout and admin revocation |
| Rate limiting, lockout | Login attempts only, per username and IP, in memory. No general API rate limit |
| Audit log | None |
| Single sign-on | Not built; put an authenticating proxy in front if you need OAuth/OIDC/LDAP |

For enterprise identity, audit logging or a global request rate limit, put an authenticating proxy or API gateway in front of Open Notebook.

---

## Troubleshooting

### The login keeps failing

```bash
# Does the installation have an account yet?
curl -s http://localhost:5055/api/auth/status

# Try the credentials directly (prints the session token on success)
curl -i http://localhost:5055/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username": "admin", "password": "your-password"}'
```

- `needs_setup: true` means no account exists: use the setup token from the API log (or restart the API to print a fresh one). Setup is refused once any account exists.
- `401` with `Invalid username or password` covers both a wrong password and an unknown username; the message is deliberately the same.
- `429` means too many attempts for that username and address: wait for `Retry-After` seconds.
- `403 Account is disabled` means an admin disabled the account.

An admin can reset another account's password or revoke its sessions under **Manage → Users**. If no admin can sign in, restore the database backup taken before the upgrade; the one-time setup flow does not reopen while any account exists.

### "Unable to connect to server. Please check if the API is running."

This is the login page failing to reach the API, not a wrong password. See [Connection Issues](../6-TROUBLESHOOTING/connection-issues.md).

### Credential problems

"Encryption key not configured", "Decryption Error" and related messages are covered in [AI & Chat Issues → Credentials and encryption](../6-TROUBLESHOOTING/ai-chat-issues.md#credentials-and-encryption).

---

## Reporting Security Issues

Don't open a public issue. Use GitHub's private vulnerability reporting, as described in [SECURITY.md](../../SECURITY.md).

---

## Related

- [Reverse Proxy](reverse-proxy.md) — HTTPS setup
- [Environment Reference](environment-reference.md) — all variables
- [Developer security notes](../7-DEVELOPMENT/security.md) — threat model and implementation details
