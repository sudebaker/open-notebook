"""Deep research worker commands: web search → candidates, import → sources.

Both build on :class:`open_notebook.mcp_client.McpClient`, the single owner of
all MCP traffic toward the configured orchestrator. The search command fetches
every hit with bounded concurrency, persists one ``research_candidate`` row per
unique (normalized) URL and stamps ``already_imported`` from the existing
duplicate lookup. The import command turns candidates into ``Source`` records;
it deliberately never runs ``process_source`` — the text was already extracted
by the MCP (spec §4.5), so importing is a pure database operation plus an
optional, reuse-only vectorize submission.
"""

import asyncio
import uuid
from typing import List, Optional, Tuple

from loguru import logger
from surreal_commands import CommandOutput, command

from api.routers.sources import find_duplicate_sources
from commands.base import OpenNotebookCommandInput
from open_notebook.database.repository import ensure_record_id
from open_notebook.domain.integrations import get_mcp_orchestrator_config
from open_notebook.domain.notebook import (
    Asset,
    Notebook,
    Source,
    fallback_source_title,
)
from open_notebook.domain.notebook_url import (
    EMPTY,
    FAILED,
    FETCHED,
    load_notebook_urls,
    record_notebook_urls,
)
from open_notebook.domain.research import ResearchCandidate, domain_of
from open_notebook.exceptions import (
    ConfigurationError,
    ExternalServiceError,
    NotFoundError,
)
from open_notebook.mcp_client import (
    CandidateDraft,
    FetchedText,
    McpClient,
    McpToolError,
)
from open_notebook.utils.url_normalization import normalize_source_url
from open_notebook.utils.url_validation import validate_url

#: Cap on the scrape fan-out so one search cannot hammer the orchestrator
#: (spec §7 bounds; each page is also capped by MAX_CHARS per page).
FETCH_CONCURRENCY = 3


class ResearchSearchInput(OpenNotebookCommandInput):
    query: str
    notebook_id: str
    count: int = 20
    language: Optional[str] = None
    time_range: Optional[str] = None


class ResearchSearchOutput(CommandOutput):
    """Pollable result: GET /api/research/candidates/{job_id} reads it back."""

    success: bool
    query: str
    session_id: str
    candidate_ids: List[str] = []
    candidate_count: int = 0
    failed_count: int = 0
    skipped_count: int = 0


class ResearchImportInput(OpenNotebookCommandInput):
    notebook_id: str
    candidate_ids: List[str]
    embed: bool = False


class ResearchImportOutput(CommandOutput):
    success: bool
    created: int = 0
    failed: int = 0


async def _build_mcp_client() -> McpClient:
    """Single construction point from configuration; tests patch this factory.

    The configuration is resolved per job (Settings → Integrations first, then
    the MCP_ORCHESTRATOR_* environment), so a change applies to the next job
    without restarting the worker.
    """
    url, key = await get_mcp_orchestrator_config()
    if not url or not key:
        raise ConfigurationError(
            "MCP orchestrator is not configured. Set it in Settings → "
            "Integrations or with MCP_ORCHESTRATOR_URL / MCP_ORCHESTRATOR_KEY."
        )
    return McpClient(url, key)


@command(
    "research_search",
    app="open_notebook",
    retry={
        "max_attempts": 3,
        "wait_strategy": "exponential_jitter",
        "wait_min": 2,
        "wait_max": 30,
        "stop_on": [ValueError, ConfigurationError],
        "retry_log_level": "debug",
    },
)
async def research_search_command(
    input_data: ResearchSearchInput,
) -> ResearchSearchOutput:
    """Search the web and persist one research_candidate per unique hit.

    Retry semantics per spec §5: a failed ``search`` (transport down, auth,
    session loss) propagates so the job retries, never lingering queued; a
    fetch that fails for isolated pages leaves those candidates as
    ``fetch_status=failed`` and the job completes.
    """
    query = input_data.query.strip()
    if not query:
        raise ValueError("Research query is empty")

    # A job without an owner has no account to attribute candidates to and no
    # notebook it may legitimately read: create nothing (legacy fail-closed).
    if not input_data.user_id:
        logger.warning(
            "Research search job for notebook {} has no user; refusing to search",
            input_data.notebook_id,
        )
        return ResearchSearchOutput(
            success=True,
            query=query,
            session_id=str(uuid.uuid4()),
            candidate_ids=[],
            candidate_count=0,
            failed_count=0,
        )

    # Fail fast on a missing or foreign notebook: NotFoundError is a
    # permanent error, so the job ends without retrying a doomed input and
    # without reading another account's notebook.
    notebook = await Notebook.get(input_data.notebook_id)
    if str(notebook.owner or "") != str(input_data.user_id):
        raise NotFoundError("Notebook not found")

    client = await _build_mcp_client()
    try:
        hits = await client.search(
            query,
            count=input_data.count,
            language=input_data.language,
            time_range=input_data.time_range,
        )
        persisted = await _persist_candidates(
            query,
            hits,
            client,
            owner_id=input_data.user_id,
            notebook_id=input_data.notebook_id,
        )
    finally:
        await client.aclose()

    logger.info(
        "Research search completed: {} hits, {} fetched, {} failed, {} already seen",
        len(hits),
        persisted.candidate_count - persisted.failed_count,
        persisted.failed_count,
        persisted.skipped_count,
    )
    return persisted


async def _persist_candidates(
    query: str,
    hits: List[CandidateDraft],
    client: McpClient,
    owner_id: Optional[str] = None,
    notebook_id: Optional[str] = None,
) -> ResearchSearchOutput:
    """Fetch every new unique hit (capped concurrency) and persist the candidates.

    URLs the notebook already saw are skipped without a scrape and reported in
    ``skipped_count``. Every attempted page updates the notebook cache with its
    outcome, except transport-level failures: those are an orchestrator outage,
    and caching them would make the job retry find everything "seen".
    """
    session_id = str(uuid.uuid4())

    known = await load_notebook_urls(notebook_id) if notebook_id else {}

    # Within-session dedupe by normalized URL: trivially different spellings
    # of the same link produce a single candidate. Cross-job duplicates are
    # handled by the notebook cache above and at import time (spec §5 /
    # acceptance #3).
    unique_by_url: dict[str, CandidateDraft] = {}
    skipped_keys: set[str] = set()
    for hit in hits:
        if not hit.url:
            continue  # defensive: a draft without a URL cannot be fetched
        key = normalize_source_url(hit.url)
        if key in known:
            logger.debug("URL already seen by this notebook, skipping: {}", hit.url)
            skipped_keys.add(key)
            continue
        if key in unique_by_url:
            logger.debug("Duplicate URL within session, skipping: {}", hit.url)
            continue
        unique_by_url[key] = hit

    semaphore = asyncio.Semaphore(FETCH_CONCURRENCY)
    transport_failures: List[ExternalServiceError] = []

    async def fetch_one(
        hit: CandidateDraft,
    ) -> Tuple[CandidateDraft, Optional[FetchedText], bool]:
        """Return the hit, its fetched text and whether the outcome is cacheable."""
        async with semaphore:
            try:
                return hit, await client.fetch_text(hit.url), True
            except McpToolError as exc:
                # The tool ran and could not load that page: per-candidate
                # failure, not a server outage. The page was seen, so cache it.
                logger.warning("Page fetch failed for {}: {}", hit.url, exc)
                return hit, None, True
            except ExternalServiceError as exc:
                # Transport-level: remember it — a total outage escalates below.
                logger.warning("Fetch transport failure for {}: {}", hit.url, exc)
                transport_failures.append(exc)
                return hit, None, False
            except Exception as exc:  # unexpected; never lose the candidate
                logger.warning("Unexpected fetch failure for {}: {}", hit.url, exc)
                return hit, None, False

    fetched_pairs = await asyncio.gather(
        *(fetch_one(hit) for hit in unique_by_url.values())
    )

    got_text = any(text for _, text, _ in fetched_pairs if text is not None)
    if not got_text and transport_failures:
        # Every page (possibly zero pages) failed at the transport level: the
        # orchestrator itself is broken/down. Propagate so the command retry
        # policy kicks in (spec §5: never a job stuck queued or quietly empty).
        # No cache write happens before this: a retry must re-fetch.
        raise transport_failures[0]

    candidate_ids: List[str] = []
    failed_count = 0
    for hit, fetched, _ in fetched_pairs:
        full_text = fetched.text if fetched is not None else None
        if full_text is None:
            failed_count += 1
        title = (fetched.title if fetched else None) or hit.title
        excerpt = hit.snippet or (full_text[:200] if full_text else None)
        candidate = ResearchCandidate(
            session_id=session_id,
            url=hit.url,
            domain=domain_of(hit.url),
            title=title,
            # Spec §4.4: the search snippet first, else the first ~200 chars
            # of the fetched text.
            excerpt=excerpt,
            full_text=full_text,
            # Candidate ownership follows the job, so the poll and import
            # endpoints can scope by the requesting account.
            owner=owner_id,
            # Duplicate check against existing sources at search time (§4.5);
            # import still re-checks fresh state. Scoped to the job's user so
            # another account's source never marks this candidate imported.
            already_imported=bool(
                await find_duplicate_sources(
                    source_type="link", url=hit.url, owner_id=owner_id
                )
            ),
        )
        await candidate.save()
        candidate_ids.append(str(candidate.id))

    # Cache only after every candidate was persisted: if this job fails before
    # that (a save error, a worker restart, a cancellation), the retry must find
    # the URLs unseen and scrape them again rather than silently returning
    # nothing because the cache already claimed them.
    if notebook_id:
        cache_entries: List[Tuple[str, str, Optional[str]]] = []
        for hit, fetched, cacheable in fetched_pairs:
            if not cacheable:
                continue
            if fetched is None:
                cache_entries.append((hit.url, FAILED, None))
            elif fetched.text.strip():
                cache_entries.append((hit.url, FETCHED, None))
            else:
                cache_entries.append((hit.url, EMPTY, None))
        if cache_entries:
            await record_notebook_urls(notebook_id, cache_entries, known=known)

    return ResearchSearchOutput(
        success=True,
        query=query,
        session_id=session_id,
        candidate_ids=candidate_ids,
        candidate_count=len(candidate_ids),
        failed_count=failed_count,
        skipped_count=len(skipped_keys),
    )


@command(
    "research_import",
    app="open_notebook",
    retry={
        "max_attempts": 2,
        "wait_strategy": "exponential_jitter",
        "wait_min": 2,
        "wait_max": 15,
        "stop_on": [ValueError, ConfigurationError, NotFoundError],
        "retry_log_level": "debug",
    },
)
async def research_import_command(
    input_data: ResearchImportInput,
) -> ResearchImportOutput:
    """Turn selected candidates into sources; never create an empty source.

    A candidate whose text is empty/missing is refused (marked in the failed
    count) rather than saved blank; a candidate the job's user does not own is
    treated the same way, so a forged id can never import another account's
    research (ownerless pre-ownership candidates stay invisible). An
    already-imported URL is skipped via the fresh duplicate lookup. A candidate
    deleted between search and import is permanent (NotFoundError in stop_on):
    the job fails without retrying the whole batch (spec §5).
    ``process_source`` is intentionally never used — ``full_text`` already
    holds the extracted text.
    """
    created = 0
    failed = 0

    # Legacy jobs have no owner: import nothing rather than writing into a
    # notebook (or creating sources) that no caller can own.
    if not input_data.user_id:
        logger.warning(
            "Research import job for notebook {} has no user; refusing to import",
            input_data.notebook_id,
        )
        return ResearchImportOutput(
            success=True,
            created=0,
            failed=len(input_data.candidate_ids),
        )

    # Fail fast on a missing notebook, and refuse a foreign one: a job queued
    # by a bug or before this check existed must never write into another
    # account's notebook.
    notebook = await Notebook.get(input_data.notebook_id)
    if str(notebook.owner or "") != str(input_data.user_id):
        raise NotFoundError("Notebook not found")

    for candidate_id in input_data.candidate_ids:
        # NotFoundError here is permanent per §5 (deleted while queued).
        candidate = await ResearchCandidate.get(candidate_id)
        # Only the job's user may import a candidate. A foreign or ownerless
        # candidate is indistinguishable from a missing one (counted as
        # refused, never turned into a source).
        if not input_data.user_id or str(candidate.owner or "") != str(
            input_data.user_id
        ):
            logger.warning(
                "Candidate {} is not owned by the job user; refusing import",
                candidate_id,
            )
            failed += 1
            continue
        if not candidate.full_text or not candidate.full_text.strip():
            failed += 1
            continue
        try:
            # Same guard as the link-source path (§7). Private/localhost URLs
            # are intentionally allowed (validate_url is not a hard SSRF block).
            await validate_url(candidate.url, "source")
        except ValueError as exc:
            logger.warning(
                "Candidate {} rejected by URL validation: {}", candidate_id, exc
            )
            failed += 1
            continue

        duplicates = await find_duplicate_sources(
            source_type="link",
            url=candidate.url,
            owner_id=input_data.user_id,
        )
        if duplicates:
            # Fresh state, so a source imported elsewhere since the search is
            # honoured even if the stored already_imported flag is stale.
            candidate.already_imported = True
            await candidate.save()
            failed += 1
            continue

        source = Source(
            title=candidate.title or fallback_source_title(url=candidate.url),
            asset=Asset(url=candidate.url),
            full_text=candidate.full_text,
            owner=input_data.user_id,
        )
        await source.save()
        await source.add_to_notebook(input_data.notebook_id)
        if input_data.embed:
            # Reuse of the existing pipeline: vectorize submits embed_source,
            # forwarding the job's user to the child job.
            job_id = await source.vectorize(user_id=input_data.user_id)
            logger.info("Embed job submitted for source {}: {}", source.id, job_id)

        candidate.selected = True
        # The DB column is option<record<source>>; assigning a string skips the
        # model's field validator (validate_assignment is off) and SurrealDB
        # rejects the update, so convert explicitly.
        candidate.source_id = ensure_record_id(str(source.id))
        candidate.already_imported = True
        await candidate.save()
        created += 1
        logger.info(
            "Imported candidate {} as source {} (embed={})",
            candidate_id,
            source.id,
            input_data.embed,
        )

    if failed:
        logger.warning(
            "Research import finished with {} created and {} refused candidates",
            created,
            failed,
        )
    return ResearchImportOutput(success=True, created=created, failed=failed)
