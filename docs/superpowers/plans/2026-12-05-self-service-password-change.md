# Self-service password change — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every signed-in account, member or administrator, can change its own password from the sidebar user menu.

**Architecture:** A new `ChangePasswordDialog` calls the existing `POST /api/auth/password` endpoint through a small `changePassword` API helper. The sidebar footer becomes a `UserMenu` dropdown with "Change password" and "Sign out"; the collapsed sidebar uses a user-icon trigger. No backend, Compose, `.env` or session-policy change.

**Tech Stack:** Next.js 16 / React 19 / TypeScript / TanStack-free local state / Radix Dropdown Menu / Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-05-self-service-password-change-design.md` (local, gitignored; the approved design is summarized below).

## Global Constraints

- English in code, identifiers, comments, commits and docs; product strings go through i18n.
- No backend changes: `POST /api/auth/password` already verifies the current password, enforces 8–1024 characters and keeps the current session valid.
- No changes to `.env`, `docker.env`, `docker-compose.yml` or admin bootstrap variables.
- Every new UI string exists in all 14 locales: `bn-IN`, `ca-ES`, `de-DE`, `en-US`, `es-ES`, `fr-FR`, `it-IT`, `ja-JP`, `pl-PL`, `pt-BR`, `ru-RU`, `tr-TR`, `zh-CN`, `zh-TW`.
- Use the existing `components/ui` primitives and design tokens; no raw Tailwind palette classes and no hand-written dark-mode twins.
- Frontend gate inside `frontend/`: `npm run lint`, `npm run test`, `npm run build`. The host Node is 20, so run the gate in a `node:22-slim` container.
- Every user-visible change gets one `### Added` entry under `## [Unreleased]` in `CHANGELOG.md`.
- Work on branch `feat/change-password`; do not merge.

## Review Focus

1. A wrong current password must keep the dialog open, preserve the typed values, and show a specific message instead of a generic failure. Task 1 tests the 400 branch.
2. A `member` (not admin) must be able to open and submit the dialog; it must not depend on the admin-only Settings page. Task 2 tests the menu for a member.
3. The collapsed/mobile sidebar must keep the account menu reachable; the dialog is portalled and must not be clipped by the sidebar. Task 2 covers the collapsed trigger and the dialog.
4. i18n parity: every new key exists in all 14 locales, and the `TranslationShape` type plus the parity test fail if one is missing. Task 3.
5. The change keeps the current session valid and does not log the user out; this is the backend contract, so the frontend must not clear the auth store. Task 1 asserts `onOpenChange(false)` on success and no logout call.

## File Structure

| Area | Files |
|---|---|
| API helper | `frontend/src/lib/api/auth.ts` |
| Dialog | `frontend/src/components/auth/ChangePasswordDialog.tsx`, test beside it |
| Sidebar | `frontend/src/components/layout/UserMenu.tsx` (+ test), `AppSidebar.tsx` |
| i18n | `frontend/src/lib/locales/*/index.ts` (14 files) |
| Docs | `CHANGELOG.md`, `docs/5-CONFIGURATION/security.md` |

---

### Task 1: API helper and change-password dialog

**Files:**
- Create: `frontend/src/lib/api/auth.ts`
- Create: `frontend/src/components/auth/ChangePasswordDialog.tsx`
- Test: `frontend/src/components/auth/ChangePasswordDialog.test.tsx`

**Interfaces:**
- Produces:
  - `export interface ChangePasswordPayload { current_password: string; new_password: string }`
  - `export async function changePassword(payload: ChangePasswordPayload): Promise<void>` — posts to `/auth/password` through `apiClient`.
  - `export function ChangePasswordDialog(props: { open: boolean; onOpenChange: (open: boolean) => void })`.

- [ ] **Step 1: Write the failing dialog test**

In `ChangePasswordDialog.test.tsx`, mock the API and the toast:

```tsx
const changePasswordMock = vi.hoisted(() => vi.fn())
const toastMock = vi.hoisted(() => vi.fn())

vi.mock('@/lib/api/auth', () => ({ changePassword: changePasswordMock }))
vi.mock('@/lib/hooks/use-toast', () => ({ useToast: () => ({ toast: toastMock }) }))
```

Tests:
1. Submit is disabled with an empty current password, a short new password, or a mismatched confirmation.
2. On success, `changePassword` is called once with `{ current_password: 'old-secret', new_password: 'new-secret' }`, the toast fires with `auth.passwordChanged`, and `onOpenChange(false)` is called.
3. When the mock rejects with `{ response: { status: 400, data: { detail: 'Current password is incorrect' } } }`, the dialog shows `auth.currentPasswordIncorrect` and does **not** close.
4. When the mock rejects with any other error, the dialog shows `auth.passwordChangeFailed`.

- [ ] **Step 2: Run the test and watch it fail**

Run (in `frontend/`): `npx vitest run src/components/auth/ChangePasswordDialog.test.tsx`
Expected: FAIL because the component and helper do not exist.

- [ ] **Step 3: Implement the API helper**

`frontend/src/lib/api/auth.ts`:

```ts
import apiClient from './client'

export interface ChangePasswordPayload {
  current_password: string
  new_password: string
}

export async function changePassword(payload: ChangePasswordPayload): Promise<void> {
  await apiClient.post('/auth/password', payload)
}
```

- [ ] **Step 4: Implement `ChangePasswordDialog`**

Use `Dialog`, `DialogContent`, `DialogHeader`, `DialogTitle`, `DialogDescription`, `DialogFooter`, `Input`, `Label`, `Button`, `Alert`, `AlertDescription`, `Loader2`, `useToast` and `useTranslation`.

- Title: `t('auth.changePassword')`; description: `t('auth.changePasswordDesc')`.
- Fields (ids `current-password`, `new-password`, `confirm-password`) with `autoComplete` values `current-password` and `new-password`.
- `MIN_PASSWORD_LENGTH = 8`.
- Inline validation before the request: show `auth.passwordTooShort` or `auth.passwordsDoNotMatch`; keep the dialog open.
- On submit: call `changePassword`, toast `t('auth.passwordChanged')`, reset the fields and call `onOpenChange(false)`.
- On error: if `response.status === 400` and the detail matches `/current password/i`, show `auth.currentPasswordIncorrect`; otherwise show `auth.passwordChangeFailed`.
- Disable the submit button while pending or while current/new/confirm is empty or invalid.
- Reset fields and error when the parent closes the dialog.

- [ ] **Step 5: Run the dialog test to verify it passes**

Run: `npx vitest run src/components/auth/ChangePasswordDialog.test.tsx`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/lib/api/auth.ts frontend/src/components/auth/ChangePasswordDialog.tsx frontend/src/components/auth/ChangePasswordDialog.test.tsx
git commit -m "feat(auth): add self-service change-password dialog"
```

---

### Task 2: Sidebar user menu

**Files:**
- Create: `frontend/src/components/layout/UserMenu.tsx`
- Test: `frontend/src/components/layout/UserMenu.test.tsx`
- Modify: `frontend/src/components/layout/AppSidebar.tsx:360-425` (replace the static username and sign-out blocks)

**Interfaces:**
- Consumes: `ChangePasswordDialog` from Task 1; `useAuth().logout`; `useAuthStore().user`.
- Produces: `export function UserMenu(props: { collapsed?: boolean; onNavigate?: () => void })`.

- [ ] **Step 1: Write the failing menu test**

Mock `useAuth` and the auth store (the global setup already mocks `use-translation`):

```tsx
const logoutMock = vi.hoisted(() => vi.fn())
vi.mock('@/lib/hooks/use-auth', () => ({ useAuth: () => ({ logout: logoutMock }) }))
vi.mock('@/lib/stores/auth-store', () => ({
  useAuthStore: (selector: (s: unknown) => unknown) =>
    selector({ user: { id: '1', username: 'alice', role: 'member', status: 'active' } }),
}))
```

Tests:
1. Render `UserMenu`; the trigger has `aria-label` `auth.account`.
2. Click the trigger, click `auth.changePassword`, and assert a `dialog` with the title `auth.changePassword` appears.
3. Click the trigger, click `common.signOut`, and assert `logout()` was called.

If Radix needs browser APIs in jsdom, add the standard `ResizeObserver` / pointer-capture mocks in this test file (not in production code).

- [ ] **Step 2: Run the test and watch it fail**

Run: `npx vitest run src/components/layout/UserMenu.test.tsx`
Expected: FAIL because `UserMenu` does not exist.

- [ ] **Step 3: Implement `UserMenu`**

- Use `DropdownMenu`, `DropdownMenuTrigger`, `DropdownMenuContent`, `DropdownMenuLabel`, `DropdownMenuSeparator`, `DropdownMenuItem`.
- Trigger: a `Button variant="outline"` showing the username plus a chevron when not collapsed; when collapsed show a `User` icon and keep `aria-label={t('auth.account')}`.
- Content: the username label, a separator, "Change password" (`KeyRound`) and "Sign out" (`LogOut`).
- "Change password" opens local `changeOpen` state and renders `<ChangePasswordDialog open={changeOpen} onOpenChange={setChangeOpen} />`.
- "Sign out" calls `onNavigate?.()` then `void logout()`.
- Return `null` when there is no user.

- [ ] **Step 4: Wire it into `AppSidebar`**

- Import `UserMenu`; remove the `useAuth` import and `const { logout } = useAuth()` if they become unused.
- Remove the static `!isCollapsed && user && <div className="truncate ...">` username block.
- Replace both the collapsed sign-out tooltip/button and the expanded sign-out button with `<UserMenu collapsed={isCollapsed} onNavigate={onNavigate} />`.
- Remove the now-unused `LogOut` lucide import.

- [ ] **Step 5: Run the menu test and the dialog test**

Run: `npx vitest run src/components/layout/UserMenu.test.tsx src/components/auth/ChangePasswordDialog.test.tsx`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/layout/UserMenu.tsx frontend/src/components/layout/UserMenu.test.tsx frontend/src/components/layout/AppSidebar.tsx
git commit -m "feat(layout): open password change from the user menu"
```

---

### Task 3: i18n, docs and changelog

**Files:**
- Modify: all 14 `frontend/src/lib/locales/*/index.ts` (`auth` section)
- Modify: `docs/5-CONFIGURATION/security.md`
- Modify: `CHANGELOG.md`
- Test: `frontend/src/lib/locales/index.test.ts` (existing parity test) and `npm run build` (typecheck)

**Interfaces:**
- Produces new keys under `auth`: `account`, `changePassword`, `changePasswordDesc`, `currentPassword`, `newPassword`, `passwordChanged`, `currentPasswordIncorrect`, `passwordChangeFailed`. Reuse the existing `auth.confirmPassword`, `auth.passwordTooShort` and `auth.passwordsDoNotMatch`.

- [ ] **Step 1: Add the English keys**

In `en-US/index.ts` under `auth`:

```ts
account: "Account",
changePassword: "Change password",
changePasswordDesc: "Update the password for your account.",
currentPassword: "Current password",
newPassword: "New password",
passwordChanged: "Password changed.",
currentPasswordIncorrect: "Current password is incorrect.",
passwordChangeFailed: "Could not change the password.",
```

Add the same keys to the other 13 locales with translations that match each language; keep the existing `auth.confirmPassword`, `auth.passwordTooShort` and `auth.passwordsDoNotMatch`.

- [ ] **Step 2: Run the locale parity test**

Run: `npx vitest run src/lib/locales/index.test.ts`
Expected: PASS.

- [ ] **Step 3: Update the docs**

In `docs/5-CONFIGURATION/security.md`, under the accounts/sessions section, add a short paragraph:

> Any signed-in user can change their own password from the sidebar user menu. Administrators can reset another account's password from **Settings → Users**; a reset revokes that account's sessions.

In `CHANGELOG.md`, under `## [Unreleased]` → `### Added`, add:

> - Self-service password change from the sidebar user menu for members and administrators.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/lib/locales/*/index.ts docs/5-CONFIGURATION/security.md CHANGELOG.md
git commit -m "docs(auth): document self-service password change"
```

---

### Task 4: Full frontend gate

**Files:** none expected; fix only what the gate reports.

- [ ] **Step 1: Run the frontend gate in Node 22**

From the worktree root:

```bash
docker run --rm -v "$PWD/frontend:/app" -v open-notebook-npm-cache:/root/.npm -w /app node:22-slim \
  sh -c "npm ci && npm run test && npm run lint && npm run build"
```

Expected: all three commands pass. If `npm ci` or the build needs the API, the build itself does not; the test suite mocks the API.

- [ ] **Step 2: Fix any failures, re-run the failing command, then re-run all three**

Do not weaken tests or skip lint rules to get green.

- [ ] **Step 3: Commit any final fixes**

```bash
git add -A
git commit -m "test(auth): verify self-service password change"
```

- [ ] **Step 4: Push the branch and open the PR**

```bash
git push -u origin feat/change-password
gh pr create --fill --base main --head feat/change-password
```

Expected: the branch is pushed and a PR is open for review. Do not merge.
