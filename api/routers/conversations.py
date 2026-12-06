"""Conversation API: global model chat and notebook-scoped RAG."""

import asyncio
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse, StreamingResponse
from loguru import logger
from pydantic import BaseModel, Field

from api.auth import get_current_user
from api.conversation_runtime import (
    explain_selection,
    stream_regeneration,
    stream_tool_decision,
    stream_turn,
)
from api.conversation_service import (
    ConversationMessageView,
    ConversationSummary,
    _notebook_id_for_session,
    create_conversation,
    delete_conversation,
    export_markdown,
    get_conversation,
    get_conversation_summary,
    list_conversations,
    list_messages,
    require_owner,
    revoke_share,
    share_conversation,
    update_conversation,
)
from api.ownership import get_owned_or_404
from api.routers.sources import save_uploaded_file
from open_notebook.domain.conversation import ConversationAttachment
from open_notebook.domain.integrations import get_mcp_orchestrator_config
from open_notebook.domain.notebook import Asset, Source
from open_notebook.domain.user import User
from open_notebook.exceptions import InvalidInputError, NotFoundError, OpenNotebookError
from open_notebook.mcp_client import McpClient

router = APIRouter(prefix="/conversations", tags=["conversations"])


class CreateConversationRequest(BaseModel):
    mode: str = Field(..., pattern="^(model|rag)$")
    notebook_id: Optional[str] = None
    title: Optional[str] = None
    model_override: Optional[str] = None
    system_prompt: Optional[str] = None
    folder: Optional[str] = None
    pinned: bool = False
    mcp_enabled: bool = False
    mcp_tools: List[str] = Field(default_factory=list)


class UpdateConversationRequest(BaseModel):
    title: Optional[str] = None
    model_override: Optional[str] = None
    system_prompt: Optional[str] = None
    folder: Optional[str] = None
    pinned: Optional[bool] = None
    mcp_enabled: Optional[bool] = None
    mcp_tools: Optional[List[str]] = None


class SendMessageRequest(BaseModel):
    content: str = Field(..., min_length=1)
    attachment_ids: List[str] = Field(default_factory=list)
    context_config: Optional[Dict[str, Any]] = None


class ExplainSelectionRequest(BaseModel):
    selection: str = Field(..., min_length=1, max_length=8000)
    message: Optional[str] = Field(default=None, max_length=40000)


class RegenerateRequest(BaseModel):
    message_id: str
    content: Optional[str] = None


class ShareRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)


class ToolDecisionRequest(BaseModel):
    approved: bool


def _sse(event: Dict[str, Any]) -> str:
    return f"data: {json.dumps(event)}\n\n"


def _streaming(events) -> StreamingResponse:
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("", response_model=List[ConversationSummary])
async def get_conversations(
    mode: Optional[str] = Query(None),
    notebook_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    folder: Optional[str] = Query(None),
    pinned: Optional[bool] = Query(None),
    shared: bool = Query(False),
    current_user: User = Depends(get_current_user),
):
    return await list_conversations(
        current_user,
        mode=mode,
        notebook_id=notebook_id,
        query=q,
        folder=folder,
        pinned=pinned,
        shared=shared,
    )


@router.get("/shared", response_model=List[ConversationSummary])
async def get_shared_conversations(current_user: User = Depends(get_current_user)):
    return await list_conversations(current_user, shared=True)


@router.get("/mcp/tools")
async def get_mcp_tools(
    session_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
):
    url, key = await get_mcp_orchestrator_config()
    if not url or not key:
        return {"tools": []}
    client = McpClient(url, key)
    try:
        tools = await client.list_tools()
        return {
            "tools": [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                }
                for tool in tools
            ]
        }
    finally:
        await client.aclose()


@router.post("", response_model=ConversationSummary)
async def post_conversation(
    request: CreateConversationRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        return await create_conversation(current_user, request.model_dump())
    except InvalidInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.get("/{session_id}", response_model=ConversationSummary)
async def get_conversation_by_id(
    session_id: str, current_user: User = Depends(get_current_user)
):
    try:
        return await get_conversation_summary(current_user, session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.patch("/{session_id}", response_model=ConversationSummary)
async def patch_conversation(
    session_id: str,
    request: UpdateConversationRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        return await update_conversation(
            current_user, session_id, request.model_dump(exclude_unset=True)
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.delete("/{session_id}")
async def remove_conversation(
    session_id: str, current_user: User = Depends(get_current_user)
):
    try:
        await delete_conversation(current_user, session_id)
        return {"success": True}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.get("/{session_id}/messages", response_model=List[ConversationMessageView])
async def get_conversation_messages(
    session_id: str, current_user: User = Depends(get_current_user)
):
    try:
        return await list_messages(current_user, session_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.post("/{session_id}/messages")
async def send_conversation_message(
    session_id: str,
    request: SendMessageRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        _full_id, session = await get_conversation(current_user, session_id)
        events = stream_turn(
            current_user,
            session,
            request.content,
            attachment_ids=request.attachment_ids,
            context_config=request.context_config,
        )

        async def event_stream():
            async for event in events:
                yield _sse(event)

        return _streaming(event_stream())
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.post("/{session_id}/regenerate")
async def regenerate_conversation_message(
    session_id: str,
    request: RegenerateRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        _full_id, session = await get_conversation(current_user, session_id)
        events = stream_regeneration(
            current_user, session, request.message_id, content=request.content
        )

        async def event_stream():
            async for event in events:
                yield _sse(event)

        return _streaming(event_stream())
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.post("/{session_id}/selection")
async def explain_conversation_selection(
    session_id: str,
    request: ExplainSelectionRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        _full_id, session = await require_owner(current_user, session_id)
        answer = await explain_selection(
            current_user, session, request.selection, request.message
        )
        return {"answer": answer}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{session_id}/attachments")
async def attach_source(
    session_id: str,
    source_id: str = Query(...),
    current_user: User = Depends(get_current_user),
):
    try:
        full_id, session = await require_owner(current_user, session_id)
        source = await get_owned_or_404(Source, source_id, current_user)
        asset = getattr(source, "asset", None)
        file_path = getattr(asset, "file_path", None) if asset else None
        extension = os.path.splitext(str(file_path or ""))[1].lower()
        kind = (
            "image"
            if extension in {".png", ".jpg", ".jpeg", ".gif", ".webp"}
            else "file"
        )
        attachment = ConversationAttachment(
            session=full_id,
            source=str(source.id),
            kind=kind,
            mode="vision" if kind == "image" else "text",
        )
        await attachment.save()
        if session.mode == "rag":
            notebook_id = await _notebook_id_for_session(full_id)
            if notebook_id:
                await source.add_to_notebook(notebook_id)
        return {
            "id": str(attachment.id),
            "source_id": str(source.id),
            "kind": kind,
            "mode": attachment.mode,
        }
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.post("/{session_id}/attachments/upload")
async def upload_attachment(
    session_id: str,
    file: UploadFile = File(...),
    notebook_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
):
    """Store an image or CSV directly without content-core extraction.

    Images are used as native vision blocks by the runtime; CSV is stored as
    text. Documents supported by content-core (PDF, DOCX, PPTX, XLSX, text…)
    continue to go through POST /api/sources.
    """
    try:
        full_id, _session = await require_owner(current_user, session_id)
        filename = file.filename or "attachment"
        extension = Path(filename).suffix.lower()
        image_extensions = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
        is_image = extension in image_extensions
        is_csv = extension == ".csv"
        if not is_image and not is_csv:
            raise InvalidInputError(
                "This attachment endpoint accepts images and CSV only; "
                "use /api/sources for documents, spreadsheets and presentations"
            )

        file_path = await save_uploaded_file(file)
        full_text: Optional[str] = None
        if is_csv:
            full_text = await asyncio.to_thread(
                Path(file_path).read_text, encoding="utf-8", errors="replace"
            )

        source = Source(
            title=filename,
            topics=[],
            asset=Asset(file_path=file_path),
            full_text=full_text,
            owner=current_user.id,
        )
        await source.save()

        target_notebook = notebook_id or await _notebook_id_for_session(full_id)
        if target_notebook:
            await source.add_to_notebook(target_notebook)

        attachment = ConversationAttachment(
            session=full_id,
            source=str(source.id),
            kind="image" if is_image else "file",
            mode="vision" if is_image else "text",
        )
        await attachment.save()
        return {
            "id": str(attachment.id),
            "source_id": str(source.id),
            "kind": attachment.kind,
            "mode": attachment.mode,
            "title": filename,
            "status": "completed",
        }
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OpenNotebookError:
        raise
    except Exception as exc:
        logger.error(f"Error uploading conversation attachment: {exc}")
        raise HTTPException(status_code=500, detail="Error uploading attachment")


@router.delete("/{session_id}/attachments/{attachment_id}")
async def detach_source(
    session_id: str,
    attachment_id: str,
    current_user: User = Depends(get_current_user),
):
    try:
        full_id, _session = await require_owner(current_user, session_id)
        attachment = await ConversationAttachment.get(attachment_id)
        if str(attachment.session) != full_id:
            raise NotFoundError("Attachment not found")
        await attachment.delete()
        return {"success": True}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.get("/{session_id}/export", response_class=PlainTextResponse)
async def export_conversation(
    session_id: str, current_user: User = Depends(get_current_user)
):
    try:
        markdown = await export_markdown(current_user, session_id)
        return PlainTextResponse(
            markdown,
            media_type="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="conversation-{session_id}.md"'
            },
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.post("/{session_id}/share")
async def share(
    session_id: str,
    request: ShareRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        result = await share_conversation(current_user, session_id, request.username)
        return {"shared_with": str(result.shared_with)}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.delete("/{session_id}/share/{username}")
async def unshare(
    session_id: str, username: str, current_user: User = Depends(get_current_user)
):
    try:
        await revoke_share(current_user, session_id, username)
        return {"success": True}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OpenNotebookError:
        raise


@router.post("/{session_id}/tool-calls/{call_id}/decision")
async def decide_tool_call(
    session_id: str,
    call_id: str,
    request: ToolDecisionRequest,
    current_user: User = Depends(get_current_user),
):
    try:
        _full_id, session = await require_owner(current_user, session_id)
        events = stream_tool_decision(current_user, session, call_id, request.approved)

        async def event_stream():
            async for event in events:
                yield _sse(event)

        return _streaming(event_stream())
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InvalidInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OpenNotebookError:
        raise
