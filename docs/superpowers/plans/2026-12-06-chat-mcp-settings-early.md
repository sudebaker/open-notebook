# Early MCP Settings and Mode-Aware Chat Copy — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the conversation-settings gear (with MCP tool selection) available before the first message in the global model chat, apply those choices when the conversation is created, and stop the global chat from borrowing notebook/source copy.

**Architecture:** Keep pre-conversation choices in `ConversationWorkspace` state. `ConversationSettingsDialog` gets a pending mode that saves locally instead of calling the API. The first conversation-creation call merges the pending values into its payload. `ChatPanel` gets a third `contextType` variant plus two new locale keys.

**Tech Stack:** Next.js (custom version in this repo), React, TanStack Query, Vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-12-06-chat-mcp-settings-early-design.md`

## Global Constraints

- Every UI string goes through `t('section.key')` and exists in all 14 locales under `frontend/src/lib/locales/`.
- Styling uses semantic tokens only; no raw Tailwind palette classes.
- Frontend gate inside `frontend/`: `npm run lint`, `npm run test`, `npm run build`.
- Conventional Commits. Add a `### Changed` (and `### Fixed` where it applies) entry under `## [Unreleased]` in `CHANGELOG.md`.
- Work on branch `fix/chat-mcp-settings-early` in the worktree.
- No backend changes.

## Review Focus

- A pending setting must reach the first conversation created by the first message send (the primary entry point; the session-manager create path uses the same payload spread).
- A shared read-only conversation must never show the gear.
- Notebook (RAG) chat must not expose MCP or show the gear before a conversation exists.
- An unavailable MCP orchestrator (empty tool list) must not block opening or saving the pending dialog.
- Global model chat copy must not mention sources in the empty state or the composer placeholder.

---

### Task 1: Mode-aware global chat copy

**Files:**
- Modify: `frontend/src/components/sources/ChatPanel.tsx`
- Modify: `frontend/src/components/conversations/ConversationWorkspace.tsx` (the `contextType` prop around line 467)
- Modify: all 14 `frontend/src/lib/locales/*/index.ts`
- Test: `frontend/src/components/sources/ChatPanel.test.tsx`

**Interfaces:**
- Consumes: `useTranslation()` from `@/lib/hooks/use-translation`.
- Produces: `ChatPanelProps['contextType']` becomes `'source' | 'notebook' | 'model'`; new locale keys `chat.startConversationModel` and `chat.sendPlaceholderModel`.

- [ ] **Step 1: Write the failing test**

Append to `frontend/src/components/sources/ChatPanel.test.tsx`:

```tsx
it('uses mode-neutral copy for the global model chat', () => {
  render(
    <ChatPanel
      messages={[]}
      isStreaming={false}
      contextIndicators={null}
      onSendMessage={vi.fn()}
      contextType="model"
    />
  )

  expect(screen.getByText('chat.startConversationModel')).toBeInTheDocument()
  expect(screen.getByPlaceholderText(/chat.sendPlaceholderModel/)).toBeInTheDocument()
  expect(screen.queryByText('chat.startConversationSource')).not.toBeInTheDocument()
})
```

- [ ] **Step 2: Run the test to verify it fails**

Run (inside `frontend/`): `npm run test -- src/components/sources/ChatPanel.test.tsx`
Expected: FAIL — `chat.startConversationModel` is rendered as the source key or the new key is missing.

- [ ] **Step 3: Add `contextType: 'model'` handling in `ChatPanel`**

Change the prop type to `'source' | 'notebook' | 'model'`. Derive two values:

- Empty state: source → `chat.startConversationSource`, notebook → `chat.startConversationNotebook`, model → `chat.startConversationModel`.
- Placeholder: model → `chat.sendPlaceholderModel`, otherwise `chat.sendPlaceholder`.
- Title fallback: model → `t('navigation.chat')`, notebook → `t('chat.chatWith', { name: t('common.notebook') })`, source → the existing `navigation.sources` fallback.

- [ ] **Step 4: Pass `contextType="model"` from the workspace**

In `ConversationWorkspace.tsx`, change `contextType={mode === 'rag' ? 'notebook' : 'source'}` to `contextType={mode === 'rag' ? 'notebook' : 'model'}`.

- [ ] **Step 5: Add the two keys to all 14 locales**

Insert next to the existing `sendPlaceholder` and `startConversationSource` entries (keep the per-file indentation):

| Locale | `startConversationModel` | `sendPlaceholderModel` |
|---|---|---|
| en-US | Start a conversation | Ask anything... |
| es-ES | Inicia una conversación | Pregunta lo que quieras... |
| ca-ES | Inicia una conversa | Pregunta qualsevol cosa... |
| de-DE | Starte eine Unterhaltung | Frage alles... |
| fr-FR | Commencez une conversation | Posez toutes vos questions... |
| it-IT | Inizia una conversazione | Chiedi qualsiasi cosa... |
| pt-BR | Inicie uma conversa | Pergunte qualquer coisa... |
| pl-PL | Rozpocznij rozmowę | Zapytaj o cokolwiek... |
| ru-RU | Начните разговор | Спросите что угодно... |
| tr-TR | Bir sohbet başlatın | Herhangi bir şey sorun... |
| ja-JP | 会話を始めましょう | 何でも質問してください... |
| zh-CN | 开始对话 | 随便问点什么... |
| zh-TW | 開始對話 | 隨便問點什麼... |
| bn-IN | একটি কথোপকথন শুরু করুন | যেকোনো কিছু জিজ্ঞাসা করুন... |

- [ ] **Step 6: Run the test and the locale parity test**

Run (inside `frontend/`): `npm run test -- src/components/sources/ChatPanel.test.tsx src/lib/locales/index.test.ts`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/components/sources/ChatPanel.tsx frontend/src/components/conversations/ConversationWorkspace.tsx frontend/src/lib/locales frontend/src/components/sources/ChatPanel.test.tsx
git commit -m "fix(chat): use mode-aware copy in the global chat"
```

---

### Task 2: Pending mode for the conversation settings dialog

**Files:**
- Modify: `frontend/src/components/conversations/ConversationSettingsDialog.tsx`
- Test: `frontend/src/components/conversations/ConversationDialogs.test.tsx`

**Interfaces:**
- Consumes: `Conversation` and `ConversationMode` from `@/lib/types/api`; `useMcpTools`.
- Produces:
  ```ts
  export interface PendingConversationSettings {
    system_prompt: string | null
    mcp_enabled: boolean
    mcp_tools: string[]
  }
  ```
  New props on `ConversationSettingsDialog`: `mode: ConversationMode`, `pendingSettings?: PendingConversationSettings | null`, `onSavePendingSettings?: (settings: PendingConversationSettings) => void`.

- [ ] **Step 1: Write the failing tests**

Add to `frontend/src/components/conversations/ConversationDialogs.test.tsx` (inside the settings describe block):

```tsx
it('saves MCP choices as pending settings when no conversation exists yet', async () => {
  const onSavePendingSettings = vi.fn()
  const update = mutation()
  vi.mocked(useUpdateConversation).mockReturnValue(
    update as unknown as ReturnType<typeof useUpdateConversation>
  )

  render(
    <ConversationSettingsDialog
      conversation={null}
      mode="model"
      pendingSettings={null}
      onSavePendingSettings={onSavePendingSettings}
      open
      onOpenChange={vi.fn()}
    />
  )

  fireEvent.click(screen.getByLabelText('chat.mcpTools'))
  fireEvent.click(screen.getByText('web_scraper'))
  fireEvent.change(screen.getByLabelText('chat.systemPrompt'), {
    target: { value: 'Answer briefly' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'common.saveChanges' }))

  await waitFor(() =>
    expect(onSavePendingSettings).toHaveBeenCalledWith({
      system_prompt: 'Answer briefly',
      mcp_enabled: true,
      mcp_tools: ['web_scraper'],
    })
  )
  expect(update.mutateAsync).not.toHaveBeenCalled()
  expect(screen.queryByLabelText('common.title')).not.toBeInTheDocument()
})

it('does not offer MCP tools for a RAG conversation', () => {
  render(
    <ConversationSettingsDialog
      conversation={{ ...conversation, mode: 'rag' }}
      mode="rag"
      open
      onOpenChange={vi.fn()}
    />
  )

  expect(screen.queryByLabelText('chat.mcpTools')).not.toBeInTheDocument()
})
```

The MCP tools mock must return `web_scraper`; reuse the existing `useMcpTools` mock shape already used in that file.

- [ ] **Step 2: Run the tests to verify they fail**

Run (inside `frontend/`): `npm run test -- src/components/conversations/ConversationDialogs.test.tsx`
Expected: FAIL — the new props are ignored and saving needs a conversation.

- [ ] **Step 3: Implement pending mode in the dialog**

- Export `PendingConversationSettings`.
- Seed `systemPrompt`, `mcpEnabled` and `selectedTools` from `conversation ?? pendingSettings`.
- `const resolvedMode = conversation?.mode ?? mode`.
- `useMcpTools(conversation?.id, open)` (no longer requires a conversation).
- Render title/folder/pin only when `conversation` exists.
- Keep the system prompt block and the MCP block behind `resolvedMode !== 'rag'`.
- In `handleSave`, when `conversation` is null: call `onSavePendingSettings?.({ system_prompt: systemPrompt.trim() || null, mcp_enabled: mcpEnabled, mcp_tools: selectedTools })`, show `toast.success(t('common.success'))`, close, and return without calling `update.mutateAsync`.
- Use `resolvedMode` in the header description.

- [ ] **Step 4: Run the dialog tests**

Run (inside `frontend/`): `npm run test -- src/components/conversations/ConversationDialogs.test.tsx`
Expected: PASS, including the existing update-path tests.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/conversations/ConversationSettingsDialog.tsx frontend/src/components/conversations/ConversationDialogs.test.tsx
git commit -m "feat(chat): allow saving conversation settings before a conversation exists"
```

---

### Task 3: Wire pending settings and the always-visible gear

**Files:**
- Modify: `frontend/src/components/conversations/ConversationWorkspace.tsx`
- Test: `frontend/src/components/conversations/ConversationWorkspace.test.tsx`
- Modify: `CHANGELOG.md`

**Interfaces:**
- Consumes: `PendingConversationSettings` and the new dialog props from Task 2.
- Produces: nothing exported.

- [ ] **Step 1: Write the failing tests**

Add to `frontend/src/components/conversations/ConversationWorkspace.test.tsx`:

```tsx
it('shows the settings gear before any conversation exists in model mode', () => {
  vi.mocked(useConversations).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useConversations>)
  vi.mocked(useConversation).mockReturnValue(
    conversationHook({ conversation: null })
  )

  render(<ConversationWorkspace mode="model" />)

  expect(
    screen.getByRole('button', { name: 'navigation.settings' })
  ).toBeInTheDocument()
})

it('applies pending MCP settings when the first message creates the conversation', async () => {
  vi.mocked(useConversations).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useConversations>)
  vi.mocked(useConversation).mockReturnValue(
    conversationHook({ conversation: null })
  )
  vi.mocked(useMcpTools).mockReturnValue({
    data: {
      tools: [
        {
          name: 'web_scraper',
          description: 'Fetch a page',
          input_schema: { type: 'object' },
        },
      ],
    },
    isLoading: false,
  } as unknown as ReturnType<typeof useMcpTools>)
  const create = mutation()
  vi.mocked(useCreateConversation).mockReturnValue(
    create as unknown as ReturnType<typeof useCreateConversation>
  )

  render(<ConversationWorkspace mode="model" />)

  fireEvent.click(screen.getByRole('button', { name: 'navigation.settings' }))
  fireEvent.click(screen.getByLabelText('chat.mcpTools'))
  fireEvent.click(screen.getByText('web_scraper'))
  fireEvent.click(screen.getByRole('button', { name: 'common.saveChanges' }))

  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'hello' } })
  fireEvent.click(screen.getByRole('button', { name: 'chat.send' }))

  await waitFor(() =>
    expect(create.mutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        mode: 'model',
        mcp_enabled: true,
        mcp_tools: ['web_scraper'],
      })
    )
  )
})

it('keeps the settings gear hidden before a conversation in RAG mode', () => {
  vi.mocked(useConversations).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useConversations>)
  vi.mocked(useConversation).mockReturnValue(
    conversationHook({ conversation: null })
  )

  render(<ConversationWorkspace mode="rag" notebookId="notebook:1" />)

  expect(
    screen.queryByRole('button', { name: 'navigation.settings' })
  ).toBeNull()
})
```

- [ ] **Step 2: Run the tests to verify they fail**

Run (inside `frontend/`): `npm run test -- src/components/conversations/ConversationWorkspace.test.tsx`
Expected: FAIL — the gear is still gated by `activeId`.

- [ ] **Step 3: Implement the workspace wiring**

- Add state: `const [pendingSettings, setPendingSettings] = useState<PendingConversationSettings | null>(null)`.
- Show the gear when `!isReadOnly && (mode === 'model' || activeId)`; keep export/share under `activeId`.
- Pass `mode={mode}`, `pendingSettings={pendingSettings}` and `onSavePendingSettings={setPendingSettings}` to the dialog.
- In both `handleCreateSession` and `handleSend`, spread the pending values into the create payload when present:
  ```ts
  ...(pendingSettings
    ? {
        system_prompt: pendingSettings.system_prompt,
        mcp_enabled: pendingSettings.mcp_enabled,
        mcp_tools: pendingSettings.mcp_tools,
      }
    : {}),
  ```
- Clear `pendingSettings` after a successful create in both paths.

- [ ] **Step 4: Run the workspace tests**

Run (inside `frontend/`): `npm run test -- src/components/conversations/ConversationWorkspace.test.tsx`
Expected: PASS.

- [ ] **Step 5: Add the CHANGELOG entry**

Under `## [Unreleased]`, add one `### Changed` line for the early settings/MCP availability and one `### Fixed` line for the mode-aware copy. Do not create duplicate sections.

- [ ] **Step 6: Run the full frontend gate**

Run (inside `frontend/`): `npm run lint && npm run test && npm run build`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/components/conversations/ConversationWorkspace.tsx frontend/src/components/conversations/ConversationWorkspace.test.tsx CHANGELOG.md
git commit -m "feat(chat): make conversation settings available before the first message"
```
