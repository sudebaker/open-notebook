# Chat-first notebook workspace — design

- **Date**: 2026-12-03
- **Status**: Approved (2026-12-03)
- **Scope**: Frontend only (`frontend/`). No API, data-model or chat-logic changes.
- **Skills applied**: `frontend-design` (visual direction) and `refactoring-ui` (hierarchy, spacing, readability).

## Intent

The notebook screen must make the chat and its answers the primary surface. Today the
chat gets the smallest slice of the workspace and long answers are hard to read; the
notebook actions compete with the title, and the side panels cannot be dismissed
cleanly.

Measured on the real app at 1500×700 (both side columns open):

- chat card **351 px wide**, message viewport **196 px tall**;
- one code block widened the assistant bubble to **613 px** inside a **317 px**
  viewport, so the text was clipped on the right;
- notebook header consumed **164 px** with Archive/Delete visible;
- both collapse controls existed, but were 28 px chevrons buried in the column
  headers, so they read as "only Notes can be hidden".

## Goals

- Chat occupies the full workspace width by default; opening Sources or Notes never
  shrinks it.
- Answers are comfortable to read: ~72-character measure, generous line height,
  code blocks scroll horizontally instead of widening the message.
- The message area grows to fill the viewport; the composer stays compact and pinned.
- Archive/Delete leave the title row and live in a `⋯` menu.
- Sources **and** Notes are explicit, labelled toggles with counts.
- Existing mobile tabs keep working unchanged.

## Non-goals

- Reworking the mobile tab layout.
- Changing chat behaviour, context selection or the API.
- New dependencies or a new visual identity: reuse the existing fern/teal/gold system,
  display font and Radix primitives.
- A resizable multi-pane layout (approach B).

## Anti-goals

- A layout that keeps the chat narrow to preserve three visible columns.
- Hiding Sources behind an unlabelled icon again.
- Making the reader scroll a 613 px message sideways because a code block is wide.
- Adding decorative chrome that costs vertical space.

## Approaches considered

- **A. Chat-first with overlay panels (chosen).** Both side panels start closed. A
  compact toggle row opens one panel at a time as a 380 px drawer over the chat; the
  chat width never changes. Notebook actions move to a `⋯` menu. This directly serves
  "the chat and the answers are the point".
- **B. Resizable three-pane.** Drag handles and persisted widths. Keeps context
  side-by-side, but the chat still competes for width on laptops and adds controls.
- **C. Single-pane tabs.** Sources / Notes / Chat as tabs. Spacious and simple, but
  loses the ability to read a source while chatting.

A was chosen because it prioritises the chat without removing the panels.

## Design

### Desktop layout

```
┌ OpenShift                                                    ⋯ ┐
│ Investigación sobre Red Hat OpenShift…                         │
│ Creado hace 1 h · Actualizado hace 1 h                         │
├────────────────────────────────────────────────────────────────┤
│ [Fuentes 9] [Notas 3]                                          │
│ ┌────────────────────────────────────────────────────────────┐ │
│ │ Chat con cuaderno                              Sesiones     │ │
│ │                                                            │ │
│ │   ●  assistant answer, max ~72ch, code scrolls…            │ │
│ │                                                            │ │
│ │                                    [ user message ]        │ │
│ │                                                            │ │
│ │ ┌────────────────────────────────────────────────────────┐ │ │
│ │ │ Modelo ▾ · Contexto 9 · 5.0K     Pregunta…      Ctrl+↵ ↑ │ │ │
│ │ └────────────────────────────────────────────────────────┘ │ │
│ └────────────────────────────────────────────────────────────┘ │
│  ┌───────────────┐                                             │
│  │ Fuentes (9) × │  ← overlay drawer, 380 px, chat keeps width │
│  └───────────────┘                                             │
└────────────────────────────────────────────────────────────────┘
```

- The workspace is a single column: a 48 px control row above the chat, then the chat
  card filling the remaining height (`min-h-0` at every flex level).
- **Control row**: `Fuentes` and `Notas` toggle buttons with counts, left. The
  context chip lives in the composer footer (where the data is available), not in
  this row. Toggles are `aria-expanded`/`aria-controls`, show an active state, and
  open at most one panel at a time.
- **Panels** are drawers over the chat: Sources from the left, Notes from the right,
  380 px (max `90vw`), `shadow-xl`, backdrop `bg-black/30`. The chat never reflows.
  Close via `×`, backdrop or Escape. Use an accessible dialog (Radix `Dialog` or a
  custom `role="dialog"` with focus trap) and restore focus to the toggle.
- **Panel contents** are the existing `SourcesColumn` / `NotesColumn`, without their
  internal collapse rail or collapse chevron. The drawer header repeats the panel name
  and count plus the close button.
- **Mobile**: keep the existing three tabs; only the header compaction and menu apply.

### Notebook header

- Title row: 24 px display title + `⋯` menu (Archive/Unarchive, Delete). Delete keeps
  the existing confirmation dialog and destructive styling; the menu trigger uses the
  existing `common.actions` label.
- Description: one line, clamped, muted. Metadata (`Creado · Actualizado`) on one
  12 px line. The fern underline stays but sits under the title row without adding a
  separate block.
- Target height: **≤ 110 px** at desktop.

### Chat and readability

- Chat card fills the width; the **message column** is `max-w-[72ch]` (centered), so
  lines do not run edge to edge on wide screens. The composer uses the same width.
- Assistant messages render on the surface with the avatar (no heavy bubble); user
  messages keep a muted bubble, right-aligned. This reduces card-in-card noise and
  gives the answer more usable width.
- `min-w-0` on every flex ancestor of a message. Bubbles are `max-w-full`; code blocks
  are `max-w-full overflow-x-auto` with their own horizontal scroll and a 13 px
  monospace size. Long URLs and identifiers break instead of widening the row.
- Body text 15 px, line-height 1.7; headings follow the existing scale; metadata 12 px.
- **Vertical fill**: chat header ~44 px, composer ~96 px, the rest is messages. The
  messages `ScrollArea` is `flex-1 min-h-0`; auto-scroll stays.
- **Composer**: one bordered block: textarea (1–4 rows, auto-grow), footer row with the
  model selector, a compact context chip (`9 fuentes · 5.0K tokens`, chars in a
  tooltip), the `Ctrl+Enter` hint and the send button. Remove the separate
  `ContextIndicator` band between messages and composer.
- **Sessions** stay in the chat header, right-aligned, opening the existing dialog.

### Colour, spacing, motion

- Reuse the existing tokens: `fern` for the notebook signature, `teal` for chat
  accents, `gold` sparingly. Surfaces: `bg-card`; hairlines `border-border`; muted text
  `text-muted-foreground`.
- Spacing scale 4/8/16/24; type scale 12/13/14/16/20/24; no arbitrary pixel values.
- One deliberate motion: a 150 ms slide/fade for the drawer; respect
  `prefers-reduced-motion`. No entrance animations on every message.
- Focus rings visible on toggles, composer, menu and drawer close.

### State

- `activePanel: 'sources' | 'notes' | null`, local to the notebook page, default
  `null`. Not persisted: every visit starts chat-first. The old
  `notebook-columns-store` collapse state is no longer used by this page.
- The chat's context selections and session state are unchanged.

## Implementation notes

- `frontend/src/app/(dashboard)/notebooks/[id]/page.tsx`: replace the three-column
  desktop branch with the single-column workspace, control row and drawers; keep the
  mobile branch.
- New `frontend/src/app/(dashboard)/notebooks/components/WorkspacePanel.tsx` (or
  similar): accessible drawer wrapper, header, close/backdrop/Escape.
- `NotebookHeader.tsx`: compact title/description/metadata; `⋯` dropdown with
  Archive/Delete.
- `ChatPanel.tsx` / `ChatColumn.tsx`: message measure and bubble treatment, code
  overflow, compact composer, context chip, remove the separate indicator band.
- `markdown-renderer.tsx`: code blocks `max-w-full overflow-x-auto`, `min-w-0`; keep
  tables scrollable.
- `SourcesColumn.tsx` / `NotesColumn.tsx`: render expanded inside the drawer; stop
  driving the page layout through `CollapsibleColumn`.
- Reuse existing i18n keys (`navigation.sources`, `common.notes`, `common.actions`,
  `common.close`, `notebooks.archive`, `common.delete`, `chat.*`). Add keys only if a
  new label has no existing translation, in all 14 locales.
- `CHANGELOG.md`: one entry under `[Unreleased] → Changed`.

## Tests

- Notebook page: starts chat-first (no panel, chat full width); `Fuentes` opens the
  sources drawer; `Notas` switches to notes; Escape/backdrop close it; only one open.
- Notebook header: the `⋯` menu contains Archive and Delete; Delete still opens its
  dialog.
- Chat: message column/code-block contract (`max-w-full`, `overflow-x-auto`,
  `min-w-0`); composer stays pinned and the context chip renders the counts.
- Frontend gate: `npm run lint`, `npm run test`, `npm run build`.
- Manual at 1500×700 and 390×844: answer readable, code scrolls inside the message,
  composer reachable, drawers do not shrink the chat, mobile tabs intact.

## Open decisions (builder calls)

- Only one panel open at a time (keeps the chat readable and the state simple).
- Sources from the left, Notes from the right (spatial distinction).
- Assistant messages lose the bubble; user messages keep it.
- Drawer state is not persisted; chat-first is the default every visit.

## Revision — visual pass (2026-12-03)

The first build proved the direction but the vertical budget was still too small.

- The notebook title is a single 28 px bar with the `⋯` actions; description and
  metadata are not shown (the description is the bar's tooltip).
- The Fuentes/Notas toggles live in the chat header, not in a separate control row.
- On desktop the chat header carries the model selector and context chip; the
  composer is one row (textarea + send). On mobile those controls stay in the
  composer below the textarea.
- The messages scroll area always shows its scrollbar; chat Markdown headings are
  capped at 18 px.
- The chat selects the newest session **with messages** on load, so an empty
  session left by a failed send does not hide the conversation.
- Both drawers open from the left and are non-modal, so the composer/send and the
  header toggles stay usable while a panel is open; the chat card width never
  changes.

## Out of scope

- Backend, chat streaming, context selection and API contracts.
- A drag-resizable split layout (approach B) and a tabbed single-pane layout
  (approach C).
