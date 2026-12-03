# Research URL cache and wider result pool — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ask SearXNG for 20 hits, remember every URL a notebook has seen (with its outcome), skip known URLs on later searches, and delete that memory with the notebook.

**Architecture:** A new `notebook_url` table (migration 34) holds one lightweight row per notebook URL. `commands/research_commands.py` loads it before scraping, skips known hits, records each attempt, and reports `skipped_count`; `Source.add_to_notebook()` records imported links; `Notebook.delete()` removes the rows. The response carries `skipped_count` to a line in the research dialog.

**Tech Stack:** Python 3.12 / FastAPI / SurrealDB / surreal-commands / pytest; Next.js 16 / React 19 / TypeScript / TanStack Query / Vitest.

**Spec:** `docs/7-DEVELOPMENT/research-url-cache-design.md` (companion: `docs/7-DEVELOPMENT/deep-research-spec.md`)

## Global Constraints

- English everywhere: code, comments, commits, docs. Spanish only in product strings.
- No new runtime dependencies.
- Backend gate: `uv run pytest tests/`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run python -m mypy .`.
- Frontend gate (inside `frontend/`): `npm run lint`, `npm run test`, `npm run build`.
- Async-first: every DB call is awaited.
- Migration 34: both up and down files, registered by hand in `AsyncMigrationManager`; the table is `SCHEMAFULL`.
- Cache reads and writes are best-effort (never break a search, import or link); the notebook-delete cleanup is not.
- Cache lifetime is the notebook only: no TTL, and unlinking a source does not remove its URL.
- New i18n key in all 14 locales (en-US is the reference).
- Every user-visible change gets a CHANGELOG entry under `[Unreleased]`.
- Work on `feat/research-url-cache`; do not merge.

## Review Focus

1. A search whose hits are all already cached returns zero candidates but a non-zero `skipped_count`, and the dialog explains it instead of looking broken.
2. A transport failure is never written to the cache: retrying the job must re-fetch those pages, not silently return nothing.
3. The same URL seen in notebook A is still fetched in notebook B (per-notebook scope).
4. A cache write failure never blocks importing or linking a source; notebook deletion does remove the rows.
5. The migration backfill handles a source shared by two notebooks, a source without a URL, and a second application without duplicating rows.

---

### Task 1: Ask for 20 results

**Files:**
- Modify: `open_notebook/mcp_client.py:87`
- Modify: `commands/research_commands.py:52`
- Modify: `api/models.py:1003-1005`
- Modify: `frontend/src/lib/types/api.ts:324`
- Modify: `docs/7-DEVELOPMENT/deep-research-spec.md` (client signature and example request only; the tool table keeps its own default of 10)
- Test: `tests/test_research_api.py`
- Test: `tests/test_mcp_client.py:249,306`

**Interfaces:**
- Produces: `ResearchSearchRequest.count` defaults to `20` (bounds stay `1..20`); `ResearchSearchInput.count` defaults to `20`; `DEFAULT_SEARCH_COUNT = 20`.

- [ ] **Step 1: Write the failing test**

In `tests/test_research_api.py`, in `TestSubmitSearch`:

```python
def test_defaults_count_to_the_tool_maximum(self, client, submitted):
    response = client.post(
        "/api/research/search",
        json={"query": "rag pipelines", "notebook_id": "notebook:1"},
    )
    assert response.status_code == 201
    assert submitted.await_args.args[2]["count"] == 20
```

- [ ] **Step 2: Run it and watch it fail**

Run: `uv run pytest tests/test_research_api.py::TestSubmitSearch::test_defaults_count_to_the_tool_maximum -q`
Expected: FAIL — the queued `count` is 10.

- [ ] **Step 3: Change the three defaults**

In `api/models.py`:

```python
count: int = Field(
    20, ge=1, le=20, description="Maximum number of search results (tool cap is 20)"
)
```

In `commands/research_commands.py`: `count: int = 20`.

In `open_notebook/mcp_client.py`:

```python
#: Product default: ask for the tool maximum so per-page failures and duplicate
#: URLs still leave a useful pool. The tool's own default answer size is 10.
DEFAULT_SEARCH_COUNT = 20
```

Update the two `"count": 10` assertions in `tests/test_mcp_client.py` (lines 249 and 306) to `20`, the `FakeMcpClient.search` default in `tests/test_research_commands.py:55` to `20`, the frontend comment in `frontend/src/lib/types/api.ts` to "default 20", and in `docs/7-DEVELOPMENT/deep-research-spec.md` the `search(... count=10 ...)` signature and the example request body.

- [ ] **Step 4: Run the affected tests**

Run: `uv run pytest tests/test_research_api.py tests/test_mcp_client.py tests/test_research_commands.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add open_notebook/mcp_client.py commands/research_commands.py api/models.py \
  frontend/src/lib/types/api.ts docs/7-DEVELOPMENT/deep-research-spec.md \
  tests/test_research_api.py tests/test_mcp_client.py tests/test_research_commands.py
git commit -m "feat(research): request the tool maximum of 20 results"
```

---

### Task 2: Share the URL normalizer with the domain

**Files:**
- Create: `open_notebook/utils/url_normalization.py`
- Modify: `api/routers/sources.py` (remove the local helpers, import and re-export)
- Modify: `commands/research_commands.py:20`
- Test: `tests/test_source_duplicates.py` (unchanged; it imports from `api.routers.sources` on purpose)

**Interfaces:**
- Produces: `normalize_source_url(url: str) -> str` in `open_notebook.utils.url_normalization`; `api.routers.sources.normalize_source_url` remains an alias.

- [ ] **Step 1: Move the code, keep the public name**

Move `_PERCENT_ESCAPE_RE`, `_UNRESERVED_CHARS`, `_decode_unreserved()` and `normalize_source_url()` from `api/routers/sources.py` (lines ~124-184) into the new module unchanged. In `api/routers/sources.py` replace the definitions with:

```python
from open_notebook.utils.url_normalization import normalize_source_url  # noqa: F401
```

The `noqa` keeps the re-export explicit for `tests/test_source_duplicates.py`. In `commands/research_commands.py`, import the function from the new module instead of from `api.routers.sources`.

- [ ] **Step 2: Prove the move changed nothing**

Run: `uv run pytest tests/test_source_duplicates.py tests/test_research_commands.py -q`
Expected: PASS (no test edits).

- [ ] **Step 3: Commit**

```bash
git add open_notebook/utils/url_normalization.py api/routers/sources.py commands/research_commands.py
git commit -m "refactor(sources): share the URL normalizer with the domain"
```

---

### Task 3: Migration 34 and the cache helpers

**Files:**
- Create: `open_notebook/database/migrations/34.surrealql`
- Create: `open_notebook/database/migrations/34_down.surrealql`
- Modify: `open_notebook/database/async_migrate.py` (append to both lists)
- Create: `open_notebook/domain/notebook_url.py`
- Test: `tests/test_migration_34_notebook_url.py`
- Test: `tests/test_notebook_url_cache.py`

**Interfaces:**
- Produces: `load_notebook_urls(notebook_id: str) -> Dict[str, Dict[str, Any]]` (normalized URL -> `{"id": str, "url": str, "status": str}`; `{}` on DB failure).
- Produces: `record_notebook_urls(notebook_id: str, entries: List[Tuple[str, str, Optional[str]]], *, known: Optional[Dict[str, Dict[str, Any]]] = None) -> None` (`(url, status, source_id)`; never raises).
- Produces: `delete_notebook_urls(notebook_id: str) -> None` (raises on DB failure).
- Produces: `FETCHED = "fetched"`, `EMPTY = "empty"`, `FAILED = "failed"`, `IMPORTED = "imported"`.

- [ ] **Step 1: Write the failing migration test**

`tests/test_migration_34_notebook_url.py`:

```python
def migration_34() -> tuple[Any, Any]:
    manager = AsyncMigrationManager()
    indexes = [
        i for i, m in enumerate(manager.up_migrations)
        if "DEFINE TABLE IF NOT EXISTS notebook_url SCHEMAFULL;" in m.sql
    ]
    assert len(indexes) == 1
    assert len(manager.up_migrations) == len(manager.down_migrations)
    index = indexes[0]
    return manager.up_migrations[index], manager.down_migrations[index]


@pytest.mark.asyncio
async def test_migration_34_creates_the_table_and_backfills_links():
    up, down = migration_34()
    async with AsyncSurreal("mem://") as db:
        await db.use("notebook_url_34", "backfill")
        await db.query("""
            DEFINE TABLE notebook;
            DEFINE TABLE source;
            DEFINE TABLE reference TYPE RELATION FROM source TO notebook;
            CREATE notebook:1; CREATE notebook:2;
            CREATE source:1 SET asset = { url: "https://a.example/x" };
            CREATE source:2 SET asset = { url: NONE };
            CREATE source:3 SET asset = { url: "https://b.example/y" };
            RELATE source:1->reference->notebook:1;
            RELATE source:2->reference->notebook:1;
            RELATE source:1->reference->notebook:2;
            RELATE source:3->reference->notebook:2;
        """)
        await db.query(up.sql)
        rows = await db.query("SELECT notebook, url, status, source FROM notebook_url;")
        assert len(rows) == 3
        assert {r["url"] for r in rows} == {"https://a.example/x", "https://b.example/y"}
        assert all(r["status"] == "imported" for r in rows)
        # Idempotent: a second run adds nothing.
        await db.query(up.sql)
        assert len(await db.query("SELECT * FROM notebook_url;")) == 3
        # The status assert rejects an unknown value.
        with pytest.raises(RuntimeError):
            await db.query(
                "CREATE notebook_url SET notebook = notebook:1,"
                " url = 'https://x', status = 'bogus';"
            )
        await db.query(down.sql)
        assert await db.query("SELECT * FROM notebook_url;") == []
```

- [ ] **Step 2: Run it and watch it fail**

Run: `uv run pytest tests/test_migration_34_notebook_url.py -q`
Expected: FAIL — the migration does not exist.

- [ ] **Step 3: Write the migration**

`34.surrealql` (verified against an in-memory SurrealDB, including the idempotent backfill and a URL shared by two notebooks):

```sql
-- Migration 34: per-notebook seen-URL cache (deep research).
-- One lightweight row per URL a notebook has seen, so later searches skip the
-- scrape and remember pages that failed (e.g. 401). Rows live only as long as
-- the notebook: Notebook.delete() removes them explicitly.

DEFINE TABLE IF NOT EXISTS notebook_url SCHEMAFULL;

DEFINE FIELD IF NOT EXISTS notebook ON TABLE notebook_url TYPE record<notebook>;
DEFINE FIELD IF NOT EXISTS url ON TABLE notebook_url TYPE string;
DEFINE FIELD IF NOT EXISTS status ON TABLE notebook_url TYPE string
  ASSERT $value IN ['fetched', 'empty', 'failed', 'imported'];
DEFINE FIELD IF NOT EXISTS source ON TABLE notebook_url TYPE option<record<source>>;
DEFINE FIELD IF NOT EXISTS created ON notebook_url DEFAULT time::now() VALUE $before OR time::now();
DEFINE FIELD IF NOT EXISTS updated ON notebook_url DEFAULT time::now() VALUE time::now();

DEFINE INDEX IF NOT EXISTS idx_notebook_url_notebook ON TABLE notebook_url COLUMNS notebook;

-- Backfill existing link sources so current notebooks start protected.
FOR $ref IN (SELECT * FROM reference) {
  LET $u = (SELECT VALUE asset.url FROM ONLY $ref.in);
  IF $u != NONE AND $u != NULL
     AND count((SELECT * FROM notebook_url WHERE notebook = $ref.out AND url = $u)) == 0 {
    CREATE notebook_url SET
      notebook = $ref.out, url = $u, status = "imported", source = $ref.in;
  };
};
```

`34_down.surrealql`:

```sql
-- Migration 34 rollback: drop the per-notebook URL cache.
REMOVE TABLE IF EXISTS notebook_url;
```

Append both files to `AsyncMigrationManager.__init__` in `open_notebook/database/async_migrate.py`, after migration 33.

- [ ] **Step 4: Write the cache helpers**

`open_notebook/domain/notebook_url.py`:

```python
"""Per-notebook seen-URL cache (deep research, design §Design/Schema).

A row means "this notebook already saw this URL"; the status records what
happened so a future policy can retry selectively. Reads and writes are
best-effort: the cache accelerates research but must never break a search,
an import or a link. Deletion is strict, because a row must not outlive its
notebook.
"""

from typing import Any, Dict, List, Optional, Tuple

from loguru import logger

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.utils.url_normalization import normalize_source_url

FETCHED = "fetched"
EMPTY = "empty"
FAILED = "failed"
IMPORTED = "imported"


async def load_notebook_urls(notebook_id: str) -> Dict[str, Dict[str, Any]]:
    """Map normalized URL -> {id, url, status}; {} when the lookup fails."""
    if not notebook_id:
        return {}
    try:
        rows = await repo_query(
            "SELECT id, url, status FROM notebook_url WHERE notebook = $notebook",
            {"notebook": ensure_record_id(notebook_id)},
        )
    except Exception as exc:  # fail open: a search must still run
        logger.warning("Notebook URL cache read skipped: {}", exc)
        return {}
    cached: Dict[str, Dict[str, Any]] = {}
    for row in rows or []:
        url = str(row.get("url") or "")
        if not url:
            continue
        cached[normalize_source_url(url)] = {
            "id": str(row.get("id")),
            "url": url,
            "status": row.get("status"),
        }
    return cached


async def record_notebook_urls(
    notebook_id: str,
    entries: List[Tuple[str, str, Optional[str]]],
    *,
    known: Optional[Dict[str, Dict[str, Any]]] = None,
) -> None:
    """Insert or update ``(url, status, source_id)`` rows; never raises."""
    if not notebook_id or not entries:
        return
    try:
        cache = known if known is not None else await load_notebook_urls(notebook_id)
        for url, status, source_id in entries:
            key = normalize_source_url(url)
            existing = cache.get(key)
            if existing:
                await repo_query(
                    "UPDATE $id SET status = $status, source = $source",
                    {
                        "id": ensure_record_id(existing["id"]),
                        "status": status,
                        "source": ensure_record_id(source_id) if source_id else None,
                    },
                )
                existing["status"] = status
            else:
                created = await repo_query(
                    "CREATE notebook_url SET notebook = $notebook, url = $url,"
                    " status = $status, source = $source",
                    {
                        "notebook": ensure_record_id(notebook_id),
                        "url": url,
                        "status": status,
                        "source": ensure_record_id(source_id) if source_id else None,
                    },
                )
                row = created[0] if created else {}
                cache[key] = {
                    "id": str(row.get("id", "")),
                    "url": url,
                    "status": status,
                }
    except Exception as exc:  # fail open: linking/importing must not break
        logger.warning("Notebook URL cache write skipped: {}", exc)


async def delete_notebook_urls(notebook_id: str) -> None:
    """Drop every row of a notebook. Strict: an orphan row outlives its owner."""
    if not notebook_id:
        return
    await repo_query(
        "DELETE notebook_url WHERE notebook = $notebook",
        {"notebook": ensure_record_id(notebook_id)},
    )
```

- [ ] **Step 5: Write the helper tests**

`tests/test_notebook_url_cache.py` with a fake `repo_query` (monkeypatched on `open_notebook.domain.notebook_url`):

```python
@pytest.mark.asyncio
async def test_load_normalizes_rows(monkeypatch):
    async def fake_query(sql, params):
        assert "FROM notebook_url" in sql
        return [{"id": "notebook_url:1", "url": "https://A.example/x/", "status": "fetched"}]

    monkeypatch.setattr(notebook_url, "repo_query", fake_query)
    rows = await notebook_url.load_notebook_urls("notebook:1")
    assert list(rows) == ["https://a.example/x"]
    assert rows["https://a.example/x"]["status"] == "fetched"


@pytest.mark.asyncio
async def test_load_fails_open(monkeypatch):
    async def broken_query(*args, **kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr(notebook_url, "repo_query", broken_query)
    assert await notebook_url.load_notebook_urls("notebook:1") == {}


@pytest.mark.asyncio
async def test_record_updates_a_normalized_match(monkeypatch):
    calls = []

    async def fake_query(sql, params):
        calls.append((sql, params))
        return []

    monkeypatch.setattr(notebook_url, "repo_query", fake_query)
    known = {"https://a.example/x": {"id": "notebook_url:1", "url": "https://a.example/x", "status": "fetched"}}
    await notebook_url.record_notebook_urls(
        "notebook:1", [("https://A.example/x/", "imported", "source:1")], known=known
    )
    assert calls[0][0].startswith("UPDATE $id")
    assert calls[0][1]["status"] == "imported"


@pytest.mark.asyncio
async def test_record_creates_an_unknown_url_and_swallows_errors(monkeypatch):
    calls = []

    async def fake_query(sql, params):
        calls.append(sql)
        if sql.startswith("CREATE"):
            raise RuntimeError("write down")

    monkeypatch.setattr(notebook_url, "repo_query", fake_query)
    await notebook_url.record_notebook_urls("notebook:1", [("https://new.example/x", "failed", None)])
    assert calls[0].startswith("CREATE notebook_url")


@pytest.mark.asyncio
async def test_delete_is_strict(monkeypatch):
    calls = []

    async def fake_query(sql, params):
        calls.append((sql, params))

    monkeypatch.setattr(notebook_url, "repo_query", fake_query)
    await notebook_url.delete_notebook_urls("notebook:1")
    assert calls[0][0].startswith("DELETE notebook_url WHERE notebook")
```

- [ ] **Step 6: Run the new tests**

Run: `uv run pytest tests/test_migration_34_notebook_url.py tests/test_notebook_url_cache.py -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add open_notebook/database/migrations/34.surrealql \
  open_notebook/database/migrations/34_down.surrealql \
  open_notebook/database/async_migrate.py open_notebook/domain/notebook_url.py \
  tests/test_migration_34_notebook_url.py tests/test_notebook_url_cache.py
git commit -m "feat(research): add the per-notebook seen-URL cache table"
```

---

### Task 4: Skip cached URLs and record outcomes

**Files:**
- Modify: `commands/research_commands.py` (`_persist_candidates`, `research_search_command`)
- Test: `tests/test_research_commands.py` (`backend` fixture + new cases)

**Interfaces:**
- Consumes: `load_notebook_urls`, `record_notebook_urls`, `FETCHED`, `EMPTY`, `FAILED` from Task 3.
- Produces: `ResearchSearchOutput.skipped_count: int = 0`.

- [ ] **Step 1: Extend the fixture and write failing tests**

In the `backend` fixture add:

```python
state.seen_by_notebook = {}
state.cache_writes = []

async def fake_load(notebook_id):
    return dict(state.seen_by_notebook.get(notebook_id, {}))

async def fake_record(notebook_id, entries, *, known=None):
    state.cache_writes.append((notebook_id, list(entries)))

monkeypatch.setattr(research_commands, "load_notebook_urls", fake_load)
monkeypatch.setattr(research_commands, "record_notebook_urls", fake_record)
```

New tests:

```python
@pytest.mark.asyncio
async def test_search_skips_a_url_the_notebook_already_saw(backend):
    backend.client.search_results = [hit("https://docs.example.com/a"), hit("https://docs.example.com/b")]
    backend.client.fetch_texts = {"https://docs.example.com/b": "Text B"}
    backend.seen_by_notebook["notebook:1"] = {"https://docs.example.com/a": {"id": "notebook_url:1", "url": "https://docs.example.com/a", "status": "fetched"}}

    output = await research_search_command(
        ResearchSearchInput(query="q", notebook_id="notebook:1", user_id=USER_ID)
    )

    assert backend.client.fetch_calls == ["https://docs.example.com/b"]
    assert output.skipped_count == 1
    assert output.candidate_count == 1
    assert backend.cache_writes == [("notebook:1", [("https://docs.example.com/b", "fetched", None)])]


@pytest.mark.asyncio
async def test_cache_scope_is_the_notebook(backend):
    backend.client.search_results = [hit("https://docs.example.com/a")]
    backend.client.fetch_texts = {"https://docs.example.com/a": "Text A"}
    backend.seen_by_notebook["notebook:1"] = {"https://docs.example.com/a": {"id": "notebook_url:1", "url": "https://docs.example.com/a", "status": "imported"}}

    output = await research_search_command(
        ResearchSearchInput(query="q", notebook_id="notebook:2", user_id=USER_ID)
    )

    assert backend.client.fetch_calls == ["https://docs.example.com/a"]
    assert output.skipped_count == 0


@pytest.mark.asyncio
async def test_search_records_a_tool_failure_but_not_a_transport_failure(backend):
    backend.client.search_results = [hit("https://docs.example.com/a"), hit("https://docs.example.com/b")]
    backend.client.fetch_texts = {"https://docs.example.com/a": "Text A"}
    backend.client.fetch_errors = {
        "https://docs.example.com/b": McpToolError("web_scraper", "HTTP 401"),
    }

    await research_search_command(
        ResearchSearchInput(query="q", notebook_id="notebook:1", user_id=USER_ID)
    )

    assert backend.cache_writes == [("notebook:1", [("https://docs.example.com/a", "fetched", None)])]


@pytest.mark.asyncio
async def test_transport_failure_is_not_cached_while_other_pages_succeed(backend):
    backend.client.search_results = [hit("https://docs.example.com/a"), hit("https://docs.example.com/b")]
    backend.client.fetch_texts = {"https://docs.example.com/a": "Text A"}
    backend.client.fetch_errors = {"https://docs.example.com/b": ExternalServiceError("down")}

    await research_search_command(
        ResearchSearchInput(query="q", notebook_id="notebook:1", user_id=USER_ID)
    )

    assert backend.cache_writes == [("notebook:1", [("https://docs.example.com/a", "fetched", None)])]


@pytest.mark.asyncio
async def test_search_records_an_empty_page(backend):
    backend.client.search_results = [hit("https://docs.example.com/a")]
    backend.client.fetch_texts = {"https://docs.example.com/a": ""}

    await research_search_command(
        ResearchSearchInput(query="q", notebook_id="notebook:1", user_id=USER_ID)
    )

    assert backend.cache_writes == [("notebook:1", [("https://docs.example.com/a", "empty", None)])]


@pytest.mark.asyncio
async def test_total_transport_outage_writes_nothing(backend):
    backend.client.search_results = [hit("https://docs.example.com/a")]
    backend.client.fetch_errors = {"https://docs.example.com/a": ExternalServiceError("down")}

    with pytest.raises(ExternalServiceError):
        await research_search_command(
            ResearchSearchInput(query="q", notebook_id="notebook:1", user_id=USER_ID)
        )

    assert backend.cache_writes == []
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest tests/test_research_commands.py -q`
Expected: FAIL — `skipped_count` does not exist and no cache functions are called.

- [ ] **Step 3: Implement**

In `research_search_command`, pass `notebook_id=input_data.notebook_id` to `_persist_candidates`. The returned `ResearchSearchOutput` carries the new field.

In `_persist_candidates(query, hits, client, owner_id=None, notebook_id=None)`:

1. Load once: `known = await load_notebook_urls(notebook_id) if notebook_id else {}`.
2. While building `unique_by_url`, skip a hit whose `normalize_source_url(hit.url)` is in `known` and increment `skipped_count`.
3. Change `fetch_one` to return `(hit, fetched, cacheable)`: `True` for a normal answer and for `McpToolError`, `False` for `ExternalServiceError` and unexpected exceptions.
4. After `asyncio.gather`, keep the existing all-transport-failure raise **before** any cache write.
5. Build `cache_entries` from `cacheable` results:
   - `FetchedText` with `full_text.strip()` -> `FETCHED`
   - `FetchedText` with empty text -> `EMPTY`
   - `None` -> `FAILED`
   Then `await record_notebook_urls(notebook_id, cache_entries, known=known)` when `notebook_id` and the list is non-empty.
6. Add `skipped_count=skipped_count` to the returned `ResearchSearchOutput`.

- [ ] **Step 4: Run the command tests**

Run: `uv run pytest tests/test_research_commands.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add commands/research_commands.py tests/test_research_commands.py
git commit -m "feat(research): skip cached URLs and record fetch outcomes"
```

---

### Task 5: Record linked sources and delete the cache with the notebook

**Files:**
- Modify: `open_notebook/domain/notebook.py` (`Source.add_to_notebook` ~594, `Notebook.delete` ~231)
- Test: `tests/test_notebook_url_cache.py` (add cases)

**Interfaces:**
- Consumes: `record_notebook_urls`, `delete_notebook_urls`, `IMPORTED` from Task 3.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_notebook_url_cache.py`:

```python
@pytest.mark.asyncio
async def test_linking_a_link_source_records_it(monkeypatch):
    recorded = []

    async def fake_record(notebook_id, entries, *, known=None):
        recorded.append((notebook_id, entries))

    monkeypatch.setattr("open_notebook.domain.notebook.record_notebook_urls", fake_record)
    monkeypatch.setattr(Notebook, "get", AsyncMock(return_value=object()))
    monkeypatch.setattr(Source, "relate", AsyncMock(return_value="reference:1"))
    source = Source(id="source:1", title="t", asset=Asset(url="https://a.example/x"), owner="user:1")

    await source.add_to_notebook("notebook:1")

    assert recorded == [("notebook:1", [("https://a.example/x", "imported", "source:1")])]


@pytest.mark.asyncio
async def test_notebook_delete_drops_its_url_cache(monkeypatch):
    deleted = []

    async def fake_delete(notebook_id):
        deleted.append(notebook_id)

    monkeypatch.setattr("open_notebook.domain.notebook.delete_notebook_urls", fake_delete)
    monkeypatch.setattr(Notebook, "get_notes", AsyncMock(return_value=[]))
    monkeypatch.setattr(Notebook, "get_chat_sessions", AsyncMock(return_value=[]))
    monkeypatch.setattr("open_notebook.domain.notebook.repo_query", AsyncMock(return_value=[]))
    monkeypatch.setattr(ObjectModel, "delete", AsyncMock(return_value=True))

    await Notebook(id="notebook:1", name="n").delete()

    assert deleted == ["notebook:1"]
```

- [ ] **Step 2: Run them and watch them fail**

Run: `uv run pytest tests/test_notebook_url_cache.py -q`
Expected: FAIL — neither hook exists.

- [ ] **Step 3: Implement the hooks**

In `Source.add_to_notebook`:

```python
        related = await self.relate("reference", notebook_id)
        if self.asset and self.asset.url:
            await record_notebook_urls(
                notebook_id,
                [(self.asset.url, IMPORTED, str(self.id))],
            )
        return related
```

Import `record_notebook_urls` and `IMPORTED` at the top of `notebook.py`, and `delete_notebook_urls` too. In `Notebook.delete`, before deleting the record (after the sources block), add:

```python
            # The URL cache belongs to this notebook: no row may outlive it.
            await delete_notebook_urls(str(self.id))
```

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_notebook_url_cache.py tests/test_source_delete_conflict.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add open_notebook/domain/notebook.py tests/test_notebook_url_cache.py
git commit -m "feat(notebook): register link sources and drop the URL cache on delete"
```

---

### Task 6: Surface `skipped_count` in the API and the dialog

**Files:**
- Modify: `api/models.py` (`ResearchCandidatesResponse` ~1035)
- Modify: `api/routers/research.py` (~121, ~157)
- Modify: `frontend/src/lib/types/api.ts` (`ResearchCandidatesResponse`)
- Modify: `frontend/src/lib/hooks/use-research.ts`
- Modify: `frontend/src/components/research/ResearchDialog.tsx`
- Modify: all 14 locale files under `frontend/src/lib/locales/`
- Test: `tests/test_research_api.py`
- Test: `frontend/src/lib/hooks/use-research.test.tsx`
- Test: `frontend/src/components/research/ResearchDialog.test.tsx` (new)

**Interfaces:**
- Produces: `ResearchCandidatesResponse.skipped_count: int` (default 0); hook field `skippedCount: number`; i18n key `research.skippedCount`.

- [ ] **Step 1: Write the failing API test**

In `TestCandidatesPoll`:

```python
def test_reports_how_many_hits_were_already_seen(self, client, monkeypatch):
    monkeypatch.setattr(
        "api.command_service.CommandService.get_command_status",
        self._status_for(
            "completed",
            {"query": "q", "candidate_ids": [], "skipped_count": 3},
        ),
    )
    monkeypatch.setattr(
        ResearchCandidate, "get_by_ids", staticmethod(AsyncMock(return_value=[]))
    )

    response = client.get("/api/research/candidates/command:job-1")

    assert response.json()["skipped_count"] == 3
```

Also update the exact JSON assertion in `test_polls_a_running_job_with_no_candidates_yet` to include `"skipped_count": 0`.

- [ ] **Step 2: Run it and watch it fail**

Run: `uv run pytest "tests/test_research_api.py::TestCandidatesPoll::test_reports_how_many_hits_were_already_seen" -q`
Expected: FAIL — the key is missing.

- [ ] **Step 3: Implement the API side**

In `api/models.py`:

```python
class ResearchCandidatesResponse(BaseModel):
    query: Optional[str] = None
    status: str
    candidates: List[ResearchCandidateResponse] = Field(default_factory=list)
    skipped_count: int = 0
```

In `api/routers/research.py`, pass `skipped_count=result.get("skipped_count", 0)` to the response.

- [ ] **Step 4: Write the failing frontend tests**

In `use-research.test.tsx`: add `skipped_count: 0` to every `ResearchCandidatesResponse` fixture (six occurrences), then add:

```tsx
it('exposes how many hits were already seen', async () => {
  const { result } = setup([
    { query: 'q', status: 'completed', candidates: [], skipped_count: 4 },
  ])
  await act(async () => {
    result.current.startSearch({ query: 'q' })
    await Promise.resolve()
  })
  await waitFor(() => expect(result.current.jobStatus).toBe('completed'))
  expect(result.current.skippedCount).toBe(4)
})
```

New `ResearchDialog.test.tsx`:

```tsx
const { researchMock } = vi.hoisted(() => ({
  researchMock: {
    candidates: [], jobStatus: 'completed', isPolling: false,
    isSubmittingSearch: false, isImporting: false, selectedIds: [],
    skippedCount: 7,
    startSearch: vi.fn(), importCandidates: vi.fn(), toggleCandidate: vi.fn(),
    toggleMany: vi.fn(), reset: vi.fn(),
  },
}))

vi.mock('@/lib/hooks/use-research', () => ({ useResearch: () => researchMock }))
vi.mock('@/lib/hooks/use-integrations', () => ({
  useMcpIntegration: () => ({ data: { ready: true } }),
}))
vi.mock('@/lib/hooks/use-translation', () => ({
  useTranslation: () => ({
    t: (key: string, vars?: { count?: number }) =>
      vars?.count === undefined ? key : `${key}:${vars.count}`,
  }),
}))

it('reports hits already seen in the notebook', () => {
  render(<ResearchDialog open onOpenChange={vi.fn()} notebookId="notebook:1" />)
  expect(screen.getByText('research.skippedCount:7')).toBeInTheDocument()
})
```

- [ ] **Step 5: Run them and watch them fail**

Run (inside `frontend/`): `npm run test -- --run src/lib/hooks/use-research.test.tsx src/components/research/ResearchDialog.test.tsx`
Expected: FAIL — the field and the line do not exist.

- [ ] **Step 6: Implement the frontend**

- Add `skipped_count: number` to the `ResearchCandidatesResponse` interface.
- In `use-research.ts`, return `skippedCount: data?.skipped_count ?? 0`.
- In `ResearchDialog.tsx`, after `ResearchSearchBox`:

```tsx
{research.skippedCount > 0 && (
  <p className="text-xs text-muted-foreground">
    {t('research.skippedCount', { count: research.skippedCount })}
  </p>
)}
```

- Add `skippedCount: "Already seen in this notebook: {{count}}"` to the `research` object in `en-US` and a translation to each of the other 13 locales (bn-IN, ca-ES, de-DE, es-ES, fr-FR, it-IT, ja-JP, pl-PL, pt-BR, ru-RU, tr-TR, zh-CN, zh-TW). Keep the `{{count}}` placeholder everywhere.

- [ ] **Step 7: Run the frontend tests and the locale parity test**

Run: `npm run test -- --run src/lib/hooks/use-research.test.tsx src/components/research/ResearchDialog.test.tsx src/lib/locales/index.test.ts`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add api/models.py api/routers/research.py frontend/src/lib/types/api.ts \
  frontend/src/lib/hooks/use-research.ts frontend/src/lib/hooks/use-research.test.tsx \
  frontend/src/components/research/ResearchDialog.tsx \
  frontend/src/components/research/ResearchDialog.test.tsx \
  frontend/src/lib/locales tests/test_research_api.py
git commit -m "feat(research): report hits already seen in the notebook"
```

---

### Task 7: Document, changelog and full gate

**Files:**
- Modify: `docs/7-DEVELOPMENT/deep-research-spec.md`
- Modify: `docs/7-DEVELOPMENT/architecture.md` (data model paragraph)
- Modify: `CHANGELOG.md`

- [ ] **Step 1: Document the cache**

In `deep-research-spec.md`, add a §4.6 "Per-notebook URL cache": the table
fields, the four statuses, the transport-failure exception, the per-notebook
scope, the delete-with-notebook lifetime, and `skipped_count`. Update §5 so the
search flow says known URLs are skipped without a scrape and their attempts are
recorded. In `architecture.md`, add `notebook_url` to the data-model paragraph
as a notebook-owned cache (no `owner` column; access follows its notebook).

- [ ] **Step 2: Changelog**

Under `## [Unreleased]`:

- `### Added`: "Web research remembers the URLs each notebook has already seen (imported, fetched, empty or failed) and skips re-scraping them; the research dialog reports how many hits were already seen. The cache is deleted with the notebook."
- `### Changed`: "Web research asks for up to 20 results per search (was 10, the tool maximum) so failed fetches still leave a useful pool."

- [ ] **Step 3: Run the full gate**

Backend:

```bash
uv run pytest tests/
uv run ruff check .
uv run ruff format --check .
uv run python -m mypy .
```

Frontend (inside `frontend/`):

```bash
npm run lint
npm run test
npm run build
```

Expected: every command exits 0. Fix anything that does not; do not report success without the output.

- [ ] **Step 4: Commit**

```bash
git add docs/7-DEVELOPMENT/deep-research-spec.md docs/7-DEVELOPMENT/architecture.md CHANGELOG.md
git commit -m "docs(research): document the per-notebook URL cache"
```

---

## Execution notes

- Work only in the `feat/research-url-cache` worktree.
- If the frontend gate cannot run on the host Node version, run it on the same Node version the repo requires (>=22.12) rather than declaring it passed.
- Do not merge; open a PR for Fidel to review and Amparo to verify.
