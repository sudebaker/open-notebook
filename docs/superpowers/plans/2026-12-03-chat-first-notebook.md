# Chat-first notebook workspace — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the notebook chat the primary surface: full-width chat, readable answers, dismissible Sources/Notes drawers, and notebook actions out of the header.

**Architecture:** A new `ChatWorkspace` owns the chat-first layout and the `sources | notes | null` panel state; `WorkspacePanel` wraps the existing columns in an accessible Radix dialog drawer. The three-column desktop branch and the collapse store disappear. `ChatPanel` gains a readable message measure, plain assistant messages, scrollable code blocks and a compact composer. The header becomes a compact title row plus a `⋯` actions menu. Mobile keeps its existing tabs.

**Tech Stack:** Next.js 16, React 19, TypeScript, Tailwind v4, Radix UI (`dialog`, `dropdown-menu`), Zustand (removed from this flow), Vitest + Testing Library.

**Spec:** `docs/7-DEVELOPMENT/chat-first-notebook-design.md`

## Global Constraints

- Frontend only; no API, data-model, chat-streaming or context-selection changes.
- Reuse the existing tokens (`fern`, `teal`, `gold`, `bg-card`, `border-border`, `text-muted-foreground`) and fonts; no new dependencies.
- Desktop chat default: `sources` and `notes` closed, chat full width. Panels open one at a time as 380 px overlays (`max-w-[90vw]`), Sources left, Notes right; the chat never reflows.
- Notebook header target ≤ 110 px; actions live in a `⋯` menu (Archive/Unarchive + Delete).
- Message measure `max-w-[72ch]`; body 15 px; code blocks scroll horizontally; nothing clips.
- Composer is pinned and compact: model selector + context chip + hint + send in the footer row.
- Mobile tabs unchanged.
- Reuse existing i18n keys (`navigation.sources`, `common.notes`, `common.actions`, `common.close`, `notebooks.archive`, `notebooks.unarchive`, `common.delete`, `chat.sourcesCount`, `chat.tokens`, `chat.model`, `chat.send`). Add a key only if none exists, in all 14 locales.
- Gate: `npm run lint`, `npm run test`, `npm run build`; manual at 1500×700 and 390×844.
- Work in a git worktree/branch; conventional commits; CHANGELOG entry under `[Unreleased] → Changed`.

## Review Focus

1. A very long unbroken code block or URL in an assistant answer must scroll or break inside the message; it must never widen the message or be clipped by the card.
2. At 1500×700 with a drawer open, the chat keeps its width, the composer stays visible, and messages still scroll.
3. Keyboard-only use: toggles announce expanded/collapsed, Radix traps focus in the drawer, Escape/backdrop close it, and focus returns to the toggle.
4. Panels with zero items and with many items: counts, empty states and internal scrolling still work inside the drawer.
5. A missing chat model still disables send and explains why; the new composer must not hide that state.

---

### Task 1: Chat workspace and drawer

**Files:**
- Create: `frontend/src/app/(dashboard)/notebooks/components/WorkspacePanel.tsx`
- Create: `frontend/src/app/(dashboard)/notebooks/components/ChatWorkspace.tsx`
- Test: `frontend/src/app/(dashboard)/notebooks/components/ChatWorkspace.test.tsx`

**Interfaces:**
- `WorkspacePanel({ id, open, side, title, count, onClose, children }: { id: string; open: boolean; side: 'left' | 'right'; title: string; count: number; onClose: () => void; children: React.ReactNode })`
- `ChatWorkspace({ sourcesCount, notesCount, chat, sourcesPanel, notesPanel }: { sourcesCount: number; notesCount: number; chat: React.ReactNode; sourcesPanel: React.ReactNode; notesPanel: React.ReactNode })`
- `ChatWorkspace` exposes the panel buttons by accessible name: `navigation.sources`, `common.notes` (translation mock returns the key).

- [ ] **Step 1: Write the failing test**

```tsx
// ChatWorkspace.test.tsx
render(
  <ChatWorkspace
    sourcesCount={9}
    notesCount={3}
    chat={<div>chat-area</div>}
    sourcesPanel={<div>sources-panel</div>}
    notesPanel={<div>notes-panel</div>}
  />
)
expect(screen.getByText('chat-area')).toBeInTheDocument()
expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

fireEvent.click(screen.getByRole('button', { name: /navigation.sources/ }))
expect(screen.getByRole('dialog')).toHaveTextContent('sources-panel')
expect(screen.getByRole('button', { name: /navigation.sources/ })).toHaveAttribute('aria-expanded', 'true')

fireEvent.click(screen.getByRole('button', { name: /common.notes/ }))
expect(screen.getByRole('dialog')).toHaveTextContent('notes-panel')
expect(screen.queryByText('sources-panel')).not.toBeInTheDocument()
```

Add a second test: clicking the close button (`common.close`) calls `onClose`/hides the dialog; pressing Escape hides it.

- [ ] **Step 2: Run test to verify it fails**

Run: `npm run test -- --run src/app/\(dashboard\)/notebooks/components/ChatWorkspace.test.tsx`
Expected: FAIL — modules do not exist.

- [ ] **Step 3: Implement `WorkspacePanel`**

Use `Dialog`/`DialogContent`/`DialogTitle`/`DialogClose` from `@/components/ui/dialog`; `DialogContent` gets `showCloseButton={false}` and `className` with `flex h-dvh max-h-dvh w-[380px] max-w-[90vw] flex-col gap-0 overflow-hidden rounded-none border-y-0 p-0` plus left/right positioning (`left-0 ... border-r` or `left-auto right-0 ... border-l`) and `translate-x-0 translate-y-0 top-0`. Header: title + count `Badge` + `DialogClose` button (`aria-label={t('common.close')}`). Body: `<div className="min-h-0 flex-1 overflow-hidden">{children}</div>`. `DialogTitle` can be the visible title (text-sm font-semibold) inside the header.

- [ ] **Step 4: Implement `ChatWorkspace`**

`'use client'`; `useState<'sources' | 'notes' | null>(null)`; toggle switches/clears. Toolbar: two `Button`s with the existing labels and `Badge` counts, `aria-expanded`, `aria-controls` (`notebook-sources-panel` / `notebook-notes-panel`). Layout: `<div className="flex min-h-0 flex-1 flex-col gap-3">` with a `shrink-0` toolbar and a `relative min-h-0 flex-1` containing `{chat}` and both `WorkspacePanel`s.

- [ ] **Step 5: Run tests and confirm pass**

Run: `npm run test -- --run src/app/\(dashboard\)/notebooks/components/ChatWorkspace.test.tsx`
Expected: PASS.

- [ ] **Step 6: Commit**

`git commit -m "feat(notebook): add chat-first workspace and overlay panels"`

---

### Task 2: Compact notebook header with actions menu

**Files:**
- Modify: `frontend/src/app/(dashboard)/notebooks/components/NotebookHeader.tsx`
- Modify: `frontend/src/app/(dashboard)/notebooks/components/NotebookHeader.test.tsx`

**Interfaces:**
- No prop changes. `NotebookHeader({ notebook })` keeps the inline name/description editing and existing delete dialog.

- [ ] **Step 1: Write the failing test**

```tsx
it('offers archive and delete from the actions menu', async () => {
  render(<NotebookHeader notebook={notebook} />)
  fireEvent.click(screen.getByRole('button', { name: 'common.actions' }))
  expect(await screen.findByText('notebooks.archive')).toBeInTheDocument()
  expect(screen.getByText('common.delete')).toBeInTheDocument()
  fireEvent.click(screen.getByText('notebooks.archive'))
  expect(mutate).toHaveBeenCalledWith({ id: 'notebook:n1', data: { archived: true } })
})
```

Update the `NotebookDeleteDialog` mock to render `<div>delete-dialog</div>` when `open`, then click Delete and assert it appears.

- [ ] **Step 2: Run test to verify it fails**

Run: `npm run test -- --run src/app/\(dashboard\)/notebooks/components/NotebookHeader.test.tsx`
Expected: FAIL — no actions menu.

- [ ] **Step 3: Implement**

Replace the Archive/Delete buttons with a `DropdownMenu` (`MoreHorizontal` icon, `aria-label={t('common.actions')}`, `align="end"`) containing Archive/Unarchive (`Archive` / `ArchiveRestore`) and Delete (`Trash2`, destructive class). Keep the existing `NotebookDeleteDialog` and `handleArchiveToggle`. Reduce spacing: `pb-4`, description `line-clamp-2`, metadata one 12 px line; keep the fern underline.

- [ ] **Step 4: Run tests**

Run: `npm run test -- --run src/app/\(dashboard\)/notebooks/components/NotebookHeader.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "feat(notebook): move notebook actions into a compact menu"`

---

### Task 3: Decouple columns from the collapse store

**Files:**
- Modify: `frontend/src/app/(dashboard)/notebooks/components/SourcesColumn.tsx`
- Modify: `frontend/src/app/(dashboard)/notebooks/components/NotesColumn.tsx`
- Modify: `frontend/src/app/(dashboard)/notebooks/components/NotesColumn.test.tsx`
- Delete: `frontend/src/components/notebooks/CollapsibleColumn.tsx`
- Delete: `frontend/src/lib/stores/notebook-columns-store.ts`

**Interfaces:**
- `SourcesColumn` / `NotesColumn` keep their current props; they no longer read the sidebar store and no longer render a collapse button/rail. They render their `Card` at `h-full min-h-0` for the drawer.

- [ ] **Step 1: Write the failing test**

In `NotesColumn.test.tsx`, replace the store mock with an assertion that the column renders its content and has no collapse control:

```tsx
render(<NotesColumn notes={[]} isLoading={false} notebookId="notebook:1" />)
expect(screen.queryByRole('button', { name: /Collapse/ })).not.toBeInTheDocument()
expect(screen.getByText('notebooks.noNotesYet')).toBeInTheDocument()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npm run test -- --run src/app/\(dashboard\)/notebooks/components/NotesColumn.test.tsx`
Expected: FAIL — the collapse button is rendered.

- [ ] **Step 3: Implement**

Remove `useNotebookColumnsStore`, `CollapsibleColumn`, `createCollapseButton`, and the collapse `Button` from both columns. Replace the `<CollapsibleColumn>…</CollapsibleColumn>` wrapper with the `Card` directly (`className="h-full min-h-0 flex flex-col overflow-hidden"`). Delete the now-unused store and component files. Keep the bulk-context and add-source menus.

- [ ] **Step 4: Run column tests**

Run: `npm run test -- --run src/app/\(dashboard\)/notebooks/components/NotesColumn.test.tsx src/app/\(dashboard\)/notebooks/components/SourcesColumn.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

`git commit -m "refactor(notebook): render columns without the collapse store"`

---

### Task 4: Wire the chat-first page

**Files:**
- Modify: `frontend/src/app/(dashboard)/notebooks/[id]/page.tsx`
- Modify: `frontend/src/app/(dashboard)/notebooks/components/ChatColumn.tsx` (only if the card needs `h-full min-h-0`)

**Interfaces:**
- `ChatWorkspace` from Task 1; `SourcesColumn` / `NotesColumn` from Task 3; existing context-selection handlers unchanged.

- [ ] **Step 1: Replace the desktop branch**

Remove `useNotebookColumnsStore` and the three-column markup. Render:

```tsx
<div className="flex min-h-0 flex-1 flex-col">
  <div className="shrink-0 px-6 pt-4"><NotebookHeader notebook={notebook} /></div>
  <div className="min-h-0 flex-1 px-6 pb-4 pt-3">
    {!isDesktop ? (/* existing mobile tabs unchanged */) : (
      <ChatWorkspace
        sourcesCount={sources.length}
        notesCount={notes.length}
        chat={<ChatColumn notebookId={notebookId} contextSelections={contextSelections} sources={sources} sourcesLoading={sourcesLoading} />}
        sourcesPanel={<SourcesColumn /* existing props */ />}
        notesPanel={<NotesColumn /* existing props */ />}
      />
    )}
  </div>
</div>
```

Remove `overflow-x-auto` from the content wrapper; every flex level gets `min-h-0`; the mobile branch keeps its `flex-1 overflow-hidden`.

- [ ] **Step 2: Run the frontend tests**

Run: `npm run test -- --run src/app/\(dashboard\)/notebooks`
Expected: PASS (page composition is covered by the component tests; fix any test that imported the removed store).

- [ ] **Step 3: Build**

Run: `npm run build`
Expected: exit 0.

- [ ] **Step 4: Commit**

`git commit -m "feat(notebook): make the chat the default workspace"`

---

### Task 5: Readable chat and compact composer

**Files:**
- Modify: `frontend/src/components/sources/ChatPanel.tsx`
- Modify: `frontend/src/components/ui/markdown-renderer.tsx`
- Modify: `frontend/src/components/sources/ChatPanel.test.tsx`

**Interfaces:**
- `ChatComposer` gains `contextStats?: NotebookContextStats`; `ChatPanel` passes `notebookContextStats` and stops rendering `<ContextIndicator>`. The send button keeps `aria-label={t('chat.send')}`; tests target it by name.

- [ ] **Step 1: Write the failing tests**

```tsx
it('renders the answer in a readable column with scrollable code', () => {
  render(<ChatPanel messages={[aiMessageWithLongCode]} isStreaming={false} contextIndicators={null} onSendMessage={vi.fn()} />)
  const column = document.querySelector('[data-testid="chat-message-column"]')
  expect(column).toHaveClass('max-w-[72ch]')
  const code = document.querySelector('[data-testid="chat-code-block"]')
  expect(code?.className).toContain('overflow-x-auto')
})

it('shows the context chip in the composer', () => {
  render(<ChatPanel … notebookContextStats={{ sourcesInsights: 0, sourcesFull: 9, notesCount: 2, tokenCount: 5000, charCount: 19500 }} />)
  expect(screen.getByText(/9/)).toBeInTheDocument()
})
```

Update the three existing `screen.getByRole('button')` calls to `screen.getByRole('button', { name: 'chat.send' })`; the model selector adds another button.

- [ ] **Step 2: Run tests to verify they fail**

Run: `npm run test -- --run src/components/sources/ChatPanel.test.tsx`
Expected: FAIL — no message column/code marker/context chip.

- [ ] **Step 3: Implement**

- ScrollArea content: `<div data-testid="chat-message-column" className="mx-auto w-full max-w-[72ch] space-y-4 py-4">`.
- `ChatMessage`: outer `w-full min-w-0`; assistant content `min-w-0 max-w-full` with no bubble; human bubble `max-w-[80%] min-w-0 break-words [overflow-wrap:anywhere]`. Add `data-testid="chat-code-block"` to the `SyntaxHighlighter` wrapper (or the MarkdownRenderer code block) with `max-w-full overflow-x-auto`.
- `MarkdownRenderer`: add `min-w-0 max-w-full` to the prose wrapper and ensure the code wrapper never exceeds the bubble.
- Composer: a bordered block with the textarea and a footer row: `ModelSelector`, compact context chip (icons + counts, `chat.sourcesCount`/`chat.tokens`, title with chars), `Ctrl+Enter` hint, send button. Wrap in `mx-auto w-full max-w-[72ch]`; `shrink-0`.
- Remove the `ContextIndicator` block from between messages; keep `contextIndicators` (source chat) unchanged.

- [ ] **Step 4: Run tests and the full suite**

Run: `npm run test -- --run src/components/sources/ChatPanel.test.tsx` then `npm run test`.
Expected: PASS (all).

- [ ] **Step 5: Commit**

`git commit -m "feat(chat): make answers readable and the composer compact"`

---

### Task 6: Polish, verify and document

**Files:**
- Modify: `CHANGELOG.md`
- Possibly adjust classes in the files above after the visual pass.

- [ ] **Step 1: Frontend gate**

Run: `npm run lint && npm run test && npm run build`
Expected: 0 lint errors, all tests pass, build exit 0.

- [ ] **Step 2: Build and run the image**

Build the app image, switch the dev stack to it, and open the notebook as `openshift.user`.

- [ ] **Step 3: Manual verification**

At **1500×700**: chat fills the workspace (≥1000 px), message viewport ≥350 px, the answer line length stops around 72 characters, the long code block scrolls inside the message, the console shows no horizontal overflow on the prose (`scrollWidth <= clientWidth`). Open Fuentes (left) and Notas (right): drawer is 380 px, chat width unchanged, Escape/backdrop/close work, focus returns. The `⋯` menu has Archive and Delete.

At **390×844**: the mobile tabs still switch Fuentes/Notas/Chat; the header and composer are usable.

- [ ] **Step 4: CHANGELOG**

Add under `[Unreleased] → Changed`: the notebook chat is now the full-width primary surface, with Sources/Notes in overlay drawers and notebook actions in a menu; answers use a readable measure and scrollable code blocks.

- [ ] **Step 5: Commit and PR**

Commit the visual adjustments and changelog; push the branch and open a PR with the manual measurements and screenshots saved under `/tmp/opencode/`.

---

## Execution notes

- Create the worktree/branch from `main` before Task 1 (house rule: one branch per task).
- Suggested branch: `fix/notebook-chat-first` (or `feat/notebook-chat-first`).
- Do not merge into `main`; open a PR for review.
- If a step reveals a spec gap (for example, the drawer focus behaviour), stop and update the design doc before continuing.
