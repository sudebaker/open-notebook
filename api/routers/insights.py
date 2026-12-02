from fastapi import APIRouter, Depends, HTTPException
from loguru import logger

from api.auth import get_current_user
from api.models import NoteResponse, SaveAsNoteRequest, SourceInsightResponse
from api.ownership import get_owned_or_404
from open_notebook.domain.notebook import Notebook, SourceInsight
from open_notebook.domain.user import User
from open_notebook.exceptions import (
    InvalidInputError,
    OpenNotebookError,
)

router = APIRouter()


@router.get("/insights/{insight_id}", response_model=SourceInsightResponse)
async def get_insight(insight_id: str, current_user: User = Depends(get_current_user)):
    """Get a specific insight if the caller owns it."""
    try:
        insight = await get_owned_or_404(SourceInsight, insight_id, current_user)

        # Get source ID from the insight relationship
        source = await insight.get_source()

        return SourceInsightResponse(
            id=insight.id or "",
            source_id=source.id or "",
            insight_type=insight.insight_type,
            content=insight.content,
            created=insight.created.isoformat() if insight.created else None,
            updated=insight.updated.isoformat() if insight.updated else None,
        )
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error fetching insight {insight_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Error fetching insight")


@router.delete("/insights/{insight_id}")
async def delete_insight(
    insight_id: str, current_user: User = Depends(get_current_user)
):
    """Delete a specific insight owned by the caller."""
    try:
        insight = await get_owned_or_404(SourceInsight, insight_id, current_user)

        await insight.delete()

        return {"message": "Insight deleted successfully"}
    except HTTPException:
        raise
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error deleting insight {insight_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Error deleting insight")


@router.post("/insights/{insight_id}/save-as-note", response_model=NoteResponse)
async def save_insight_as_note(
    insight_id: str,
    request: SaveAsNoteRequest,
    current_user: User = Depends(get_current_user),
):
    """Convert an insight the caller owns into a note they own as well."""
    try:
        insight = await get_owned_or_404(SourceInsight, insight_id, current_user)

        # A notebook the caller cannot see is a 404, exactly like a missing one;
        # the note is also never linked into another account's notebook.
        if request.notebook_id:
            await get_owned_or_404(Notebook, request.notebook_id, current_user)

        # Use the existing save_as_note method from the domain model
        note = await insight.save_as_note(request.notebook_id)

        return NoteResponse(
            id=note.id or "",
            title=note.title,
            content=note.content,
            note_type=note.note_type,
            created=str(note.created),
            updated=str(note.updated),
        )
    except HTTPException:
        raise
    except InvalidInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error saving insight {insight_id} as note: {str(e)}")
        raise HTTPException(status_code=500, detail="Error saving insight as note")
