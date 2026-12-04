"""Web research endpoints (deep research, spec §4.3).

Both POST endpoints submit a worker command and answer immediately with the
job id (fire-and-forget); the client polls ``GET /api/research/candidates/{job_id}``
for the persisted candidates. Candidate URLs are displayed, never fetched here:
the orchestrator remains the only fetcher of web content.
"""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from surreal_commands import CommandStatus

from api.auth import get_current_user
from api.command_service import CommandService
from api.models import (
    ResearchCandidateResponse,
    ResearchCandidatesResponse,
    ResearchImportRequest,
    ResearchJobResponse,
    ResearchSearchRequest,
)
from api.ownership import assert_job_access, get_owned_or_404
from open_notebook.domain.integrations import get_mcp_orchestrator_config
from open_notebook.domain.notebook import Notebook
from open_notebook.domain.research import ResearchCandidate, fetch_status
from open_notebook.domain.user import User
from open_notebook.exceptions import OpenNotebookError

router = APIRouter()


@router.post(
    "/research/search",
    response_model=ResearchJobResponse,
    status_code=201,
)
async def start_research_search(
    payload: ResearchSearchRequest,
    current_user: User = Depends(get_current_user),
) -> ResearchJobResponse:
    """Queue a web search; poll the candidates endpoint with the returned job id."""
    # The notebook is resolved by the worker and candidates are stamped from
    # it: a foreign or missing notebook is the same 404 and no job is queued.
    await get_owned_or_404(Notebook, payload.notebook_id, current_user)

    url, key = await get_mcp_orchestrator_config()
    if not url or not key:
        # Fail before queueing: a job without an orchestrator only dies in the
        # background, where the user cannot see or fix it.
        raise HTTPException(
            status_code=400,
            detail=(
                "The web research MCP orchestrator is not configured. Set its "
                "URL and key in Settings → Integrations."
            ),
        )

    command_args = payload.model_dump()
    # The owner always comes from the session, never from the request body.
    command_args["user_id"] = current_user.id
    job_id = await CommandService.submit_command_job(
        "open_notebook",
        "research_search",
        command_args,
    )
    logger.info(
        "Research search queued: job {} for notebook {}", job_id, payload.notebook_id
    )
    return ResearchJobResponse(job_id=job_id, status=CommandStatus.NEW.value)


@router.post(
    "/research/import",
    response_model=ResearchJobResponse,
    status_code=202,
)
async def start_research_import(
    payload: ResearchImportRequest,
    current_user: User = Depends(get_current_user),
) -> ResearchJobResponse:
    """Queue the import of selected candidates into sources."""
    # Import writes sources into the notebook: a notebook the caller cannot
    # see is a 404 exactly like a missing one, and no job is queued.
    await get_owned_or_404(Notebook, payload.notebook_id, current_user)

    command_args = payload.model_dump()
    command_args["user_id"] = current_user.id
    job_id = await CommandService.submit_command_job(
        "open_notebook",
        "research_import",
        command_args,
    )
    logger.info(
        "Research import queued: job {} ({} candidates)",
        job_id,
        len(payload.candidate_ids),
    )
    return ResearchJobResponse(job_id=job_id, status=CommandStatus.NEW.value)


@router.get(
    "/research/candidates/{job_id}",
    response_model=ResearchCandidatesResponse,
)
async def get_research_candidates(
    job_id: str,
    current_user: User = Depends(get_current_user),
) -> ResearchCandidatesResponse:
    """Poll the candidates of a research job the caller owns."""
    try:
        # A foreign, missing or legacy ownerless job is the canonical 404
        # before any candidate id or result is read.
        await assert_job_access(job_id, current_user)
        job = await CommandService.get_command_status(job_id)
        if job["status"] == "unknown":
            raise HTTPException(
                status_code=404, detail=f"Research job {job_id} not found"
            )
        result: Dict[str, Any] = job.get("result") or {}
        candidate_ids = result.get("candidate_ids") or []
        # Candidates are owned by the job's user; ownerless legacy candidates
        # stay invisible even to an admin reading an ownerless legacy job.
        rows = await ResearchCandidate.get_by_ids(
            candidate_ids, owner_id=current_user.id
        )
    except HTTPException:
        raise
    except OpenNotebookError:
        # Typed domain errors reach the global handlers (e.g. DatabaseOperationError).
        raise
    except Exception as e:
        logger.error(f"Error fetching research candidates for job {job_id}: {e}")
        raise HTTPException(
            status_code=500, detail="Failed to fetch research candidates"
        )

    candidates = [
        ResearchCandidateResponse(
            id=str(row.id),
            url=row.url,
            title=row.title,
            domain=row.domain,
            excerpt=row.excerpt,
            already_imported=row.already_imported,
            fetch_status=fetch_status(row.full_text),
        )
        for row in rows
    ]
    # CommandStatus is a str-Enum: str() yields "CommandStatus.COMPLETED".
    # The API contract (and the frontend polling set) wants the bare value.
    raw_status = job["status"]
    status = (
        raw_status.value if isinstance(raw_status, CommandStatus) else str(raw_status)
    )
    return ResearchCandidatesResponse(
        query=result.get("query"),
        status=status,
        candidates=candidates,
        skipped_count=result.get("skipped_count", 0),
    )
