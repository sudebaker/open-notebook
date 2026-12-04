# Research URL cache and wider result pool — design

Date: 2026-12-03
Status: approved in conversation
Companion spec: [deep-research-spec.md](deep-research-spec.md)

## Problem

A research search asks SearXNG for 10 hits, scrapes every one and persists a
candidate. That has three costs the product now feels:

- Web pages routinely answer the scraper with a 401 or no extractable text, so
  10 requested hits do not yield 10 usable candidates.
- Repeated or similar searches over the same notebook re-scrape URLs the
  notebook has already seen (imported, fetched-but-not-imported, or failed).
  Imported sources are caught later by the duplicate lookup, after the scrape.
- Nothing remembers a failed URL, so a permanently blocked page is retried on
  every search.

## Goals

- Ask the search tool for its maximum (20) so failures leave a useful pool.
- Remember, per notebook, every URL the notebook has seen, with its outcome.
- Skip the scrape for those URLs on later searches and report how many were
  skipped, so a smaller result list is explained.
- Delete that memory with the notebook; no other lifetime, no TTL.
- Never let the cache break a search, an import or a link.

## Non-goals

- Re-offering previously fetched-but-unimported candidates from cache (it would
  require storing page text; left as a follow-up, option C in the discussion).
- Changing duplicate detection for manual source creation (it stays owner-wide
  over existing sources).
- Retrying failed URLs automatically, or a per-notebook "clear cache" action.
- Cross-notebook memoisation: the cache is per notebook by design.

## Approaches considered

**A. Dedicated `notebook_url` table (chosen).** One lightweight row per
(notebook, URL) with an outcome. Explicit writes from research and from linking
a link-source, explicit delete in `Notebook.delete()`. Read cost is one query
per search; rows stay small.

**B. Add `notebook_id` to `research_candidate` and query across sessions.**
Rejected: candidates carry up to 20k characters of `full_text`, have no
notebook link today, are never pruned, and manual link sources are not
candidates at all.

**C. Derive "already seen" from existing sources only.** Rejected: it cannot
remember a 401 or a page that was fetched but never imported, which is the
main gap this feature closes.

## Design

### Schema (migration 34)

`notebook_url` is `SCHEMAFULL`:

| field | type | notes |
|---|---|---|
| `notebook` | `record<notebook>` | indexed; the cache's lifetime owner |
| `url` | `string` | original URL, as fetched/added |
| `status` | `string` | `fetched` \| `empty` \| `failed` \| `imported` |
| `source` | `option<record<source>>` | set when imported/linked |
| `created` / `updated` | `datetime` | defaults, as in other tables |

No `normalized_url` column: URL normalization lives in Python
(`normalize_source_url`) and the cache normalizes both the stored rows and the
incoming hit before comparing. That keeps one implementation and lets the
backfill stay plain SurrealQL.

The backfill inserts one `imported` row per `reference` edge whose source has
an `asset.url`, so existing notebooks start protected. It is idempotent (an
existence check before each `CREATE`) and was verified against an in-memory
SurrealDB with a URL shared by two notebooks and one source without a URL.

### Lifecycle

- **Search** (`research_search_command`): load the notebook's rows once, skip
  hits whose normalized URL is known (count them), scrape only the rest, then
  record each attempt:
  - text returned -> `fetched`
  - empty text -> `empty`
  - `McpToolError` (the page itself failed, e.g. 401) -> `failed`
  - transport/parse error -> **not recorded**, because a retry of the job must
    be able to try the page again instead of finding it "seen".
  If every page failed at the transport level the command still raises before
  writing anything.
- **Import / manual link**: `Source.add_to_notebook()` records the source's
  `asset.url` as `imported` with its source id in every target notebook. This
  is best-effort: a cache failure is logged and never blocks the link.
- **Notebook deletion**: `Notebook.delete()` runs
  `DELETE notebook_url WHERE notebook = $id` before deleting the record. This
  one is not best-effort: an orphan row would outlive its notebook.
- **Unlinking** a source from a notebook keeps its URL cached: the stated
  lifetime is the notebook, not the source.

### UI

`ResearchSearchOutput` and `ResearchCandidatesResponse` gain
`skipped_count`. The hook exposes `skippedCount`; the dialog renders
`research.skippedCount` ("Already seen in this notebook: {{count}}") when it
is non-zero, next to the existing results/empty states. One new i18n key in
all 14 locales.

### Result pool

The three defaults that carry the value (`ResearchSearchRequest.count`,
`ResearchSearchInput.count`, `MCP DEFAULT_SEARCH_COUNT`) move from 10 to 20,
the tool's schema maximum. `MAX_SEARCH_COUNT = 20` already clamps the client,
so no other bound changes. With the cache, the first search of a notebook gets
the full pool; later searches deliberately return fewer new hits and say how
many were skipped.

## Failure and edge policy

- Cache read failure -> treated as an empty cache (fail open, search proceeds).
- Cache write failure -> logged; search/import/link still succeed.
- Concurrent searches for one notebook may scrape the same new URL twice; the
  writes dedupe and nothing corrupts.
- A URL seen in notebook A is unknown to notebook B; each notebook has its own
  rows.
- A transport outage never writes rows; a per-page 401 always does.
- The existing owner-wide duplicate lookup is unchanged and still catches a
  source created in another notebook of the same account.

## Tests and gate

Migration test on `mem://` (schema, backfill, idempotence, down), domain
helper tests with a fake `repo_query`, command tests for skip/record/transport
policy, API tests for the default count and `skipped_count`, frontend hook and
dialog tests, i18n parity. Full backend gate (`pytest`, `ruff check`,
`ruff format --check`, `mypy`) and frontend gate (`lint`, `test`, `build`).
