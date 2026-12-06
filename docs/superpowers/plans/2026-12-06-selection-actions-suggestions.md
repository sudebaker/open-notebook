# Selection Actions and Suggested Follow-ups — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Let users select text in an assistant answer to ask the model for an explanation in a modal or start a new chat, and show three clickable follow-up questions after each answer (global chat and notebooks).

**Architecture:** A new `POST /conversations/{id}/selection` returns a non-streamed explanation. The conversation SSE stream gains a `suggestions` event generated after `message_complete`. On the frontend, a floating selection toolbar and an explanation dialog live in `ChatPanel`; `useConversation` owns the transient suggestions; `ConversationWorkspace` creates the new conversation and seeds the composer.

**Tech Stack:** FastAPI + LangChain + Jinja prompts (backend); Next.js/React + TanStack Query + Vitest (frontend).

**Spec:** `docs/superpowers/specs/2026-12-06-selection-actions-suggestions-design.md`

## Global Constraints

- Every UI string goes through `t()` and exists in all 14 locales.
- Semantic design tokens only; no raw Tailwind palette classes.
- Backend gate: `uv run pytest tests/` + `uv run ruff check .` (via the container wrappers).
- Frontend gate: `npm run lint && npm run test && npm run build` (node:22 container).
- Conventional Commits; CHANGELOG under `## [Unreleased]`.

## Review Focus

- Selecting text in a user message must not open the toolbar.
- Read-only shared conversations must not show selection actions or suggestion chips.
- A failed suggestion call must not turn a completed answer into an error.
- The explanation modal must not add messages to the conversation.
- "New chat" must prefill the new conversation, and in a notebook it must create a session in that notebook.

---

### Task 1: Explain-selection endpoint

**Files:** create `prompts/conversation/selection_explanation.jinja`, `tests/test_conversation_selection.py`; modify `api/conversation_runtime.py`, `api/routers/conversations.py`.

**Interfaces:**
- `async def explain_selection(user: User, session: ChatSession, selection: str, message: Optional[str] = None) -> str`
- `POST /api/conversations/{session_id}/selection` body `{"selection": str, "message": str | null}` → `{"answer": str}`.

Steps: failing runtime test (model prompt includes selection; RAG context included) → failing route test (200/404) → prompt + function + route → tests green → commit.

### Task 2: Follow-up suggestions in the SSE stream

**Files:** create `prompts/conversation/followups.jinja`; modify `api/conversation_runtime.py`, `tests/test_conversation_runtime.py`.

**Interfaces:**
- `async def _suggest_followups(model: Any, answer: str, rag: Optional[RagContext] = None) -> List[str]` returns at most 3 cleaned lines.
- `_stream_response` yields `{"type": "suggestions", "suggestions": [...]}` after `message_complete`; failures are logged and skipped.

Steps: failing test (fake model with `ainvoke` returning four lines → three suggestions after `message_complete`) and failure test (no suggestions, no error) → prompt + helper + wiring → existing sequence tests still green → commit.

### Task 3: Suggestions on the frontend

**Files:** modify `frontend/src/lib/types/api.ts`, `frontend/src/lib/hooks/use-conversation.ts`, `frontend/src/components/conversations/ConversationWorkspace.tsx`, `frontend/src/components/sources/ChatPanel.tsx`; tests in `use-conversation.test.tsx`, `ChatPanel.test.tsx`.

**Interfaces:** `ConversationStreamEvent` gains `{ type: 'suggestions'; suggestions: string[] }`. `useConversation` returns `suggestions: string[]`, reset on send/regenerate and on session change. `ChatPanel` gains `suggestions?: string[]`, renders `chat.suggestedQuestions` chips that call `onSendMessage(question)`.

Steps: failing hook test, failing ChatPanel chip test → implement → green → commit.

### Task 4: Selection toolbar and explanation modal

**Files:** create `frontend/src/components/conversations/SelectionToolbar.tsx`, `SelectionExplanationDialog.tsx`, tests; modify `ChatPanel.tsx`, `frontend/src/lib/api/conversations.ts`, locale files.

**Interfaces:**
- `conversationsApi.explainSelection(id, { selection, message })`.
- `ChatPanel` props `onNewChatFromSelection?: (text: string) => void`; renders the dialog for `{selection, message}` with `currentSessionId`.
- `ChatMessage` wraps assistant Markdown and mounts `SelectionToolbar` when callbacks exist.

Steps: failing dialog test (loading → answer; error → retry), failing toolbar test (selection shows two actions) → components + i18n keys → green → commit.

### Task 5: New chat from the selection

**Files:** modify `ConversationWorkspace.tsx`, `ChatPanel.tsx`, tests.

**Interfaces:** `ChatPanel` gains `draftVersion?: number`; `ChatComposer` re-applies `initialInput` when `draftVersion` changes. Workspace creates a conversation with title from the excerpt, sets it active, and seeds the composer with a Markdown quote (`> line`).

Steps: failing workspace test (creating from a selection passes the quote to the composer / creates the conversation) → implement → green → commit.

### Task 6: Documentation and gates

Add the CHANGELOG entry; run both full gates; commit; merge to `main`, push, rebuild the `8503/5056/8011` stack, verify the toolbar, the modal and the chips in the browser.
