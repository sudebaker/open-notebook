"""Notebook-scoped RAG context: automatic retrieval plus manual selections."""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from api.ownership import get_owned_many_or_404
from open_notebook.domain.notebook import Note, Notebook, Source, vector_search
from open_notebook.utils import token_count
from open_notebook.utils.context_builder import build_notebook_context


class Citation(BaseModel):
    id: str
    title: Optional[str] = None
    kind: str = "source"


class RagContext(BaseModel):
    notebook_id: str
    notebook_name: str = ""
    context: str = ""
    citations: List[Citation] = Field(default_factory=list)
    token_count: int = 0
    char_count: int = 0


def _source_line(result: Dict[str, Any]) -> str:
    title = result.get("title") or "Untitled"
    content = result.get("content") or ""
    return f"[{result.get('id')}] {title}\n{content}"


async def build_rag_context(
    user,
    notebook_id: str,
    query: str,
    context_config: Optional[Dict[str, Any]] = None,
) -> RagContext:
    notebook = await Notebook.get(notebook_id)
    if str(notebook.owner or "") != str(user.id):
        from open_notebook.exceptions import NotFoundError

        raise NotFoundError("Notebook not found")

    results = await vector_search(
        query,
        10,
        True,
        True,
        notebook_ids=[notebook_id],
    )
    parts = ["# AUTOMATIC RETRIEVAL"]
    citations: List[Citation] = []
    for result in results:
        result_id = str(result.get("id") or "")
        if not result_id:
            continue
        parts.append(_source_line(result))
        citations.append(
            Citation(
                id=result_id,
                title=result.get("title"),
                kind="note" if result_id.startswith("note:") else "source",
            )
        )

    if context_config:
        resolved_sources, resolved_notes = await _resolve_manual(
            user, context_config
        )
        context_data, manual = await build_notebook_context(
            notebook,
            context_config,
            resolved_sources=resolved_sources,
            resolved_notes=resolved_notes,
        )
        if manual:
            parts.append("# SELECTED CONTEXT")
            parts.append(manual)
        for source in context_data.get("sources", []):
            source_id = str(source.get("id") or "")
            if source_id:
                citations.append(
                    Citation(id=source_id, title=source.get("title"), kind="source")
                )
        for note in context_data.get("notes", []):
            note_id = str(note.get("id") or "")
            if note_id:
                citations.append(
                    Citation(id=note_id, title=note.get("title"), kind="note")
                )

    # Keep one citation per id.
    unique: Dict[str, Citation] = {citation.id: citation for citation in citations}
    context = "\n\n".join(part for part in parts if part.strip())
    return RagContext(
        notebook_id=notebook_id,
        notebook_name=notebook.name or "",
        context=context,
        citations=list(unique.values()),
        token_count=token_count(context) if context else 0,
        char_count=len(context),
    )


async def _resolve_manual(user, context_config: Dict[str, Any]):
    sources = await get_owned_many_or_404(
        Source, list(context_config.get("sources", {})), user
    )
    notes = await get_owned_many_or_404(
        Note, list(context_config.get("notes", {})), user
    )
    return sources, notes
