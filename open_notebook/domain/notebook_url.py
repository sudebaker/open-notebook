"""Per-notebook seen-URL cache (deep research, design §Schema).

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
    """Insert or update ``(url, status, source_id)`` rows; never raises.

    ``known`` is the map from :func:`load_notebook_urls` when the caller already
    loaded it; passing it avoids one read per entry and keeps the map in sync.
    """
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
