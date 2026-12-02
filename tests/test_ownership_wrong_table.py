"""Wrong-table record ids are missing rows, never another table's row.

``ObjectModel.get`` is polymorphic: ``Note.get("source:abc")`` loads a
``Source``. Before the fix, ``get_owned_or_404(Note, "source:abc", user)``
returned that source and a route could read, mutate or delete it. The same bug
also leaked a cross-table existence oracle: a foreign source id answered
"Source not found" while a missing note answered "Note not found".

These proofs run against a real SurrealDB (skipped without ``SURREAL_URL``) so
they also show that the row behind the wrong-table id survives the attempt.
"""

import os
import uuid

import pytest
from fastapi.testclient import TestClient

from api.ownership import get_owned_or_404
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.notebook import (
    ChatSession,
    Note,
    Notebook,
    Source,
    SourceInsight,
)
from open_notebook.domain.research import ResearchCandidate
from open_notebook.exceptions import NotFoundError
from open_notebook.podcasts.models import PodcastEpisode

_REQUIRES_REAL_DB = pytest.mark.skipif(
    not os.getenv("SURREAL_URL"),
    reason="requires a real SurrealDB (SURREAL_URL)",
)

OWNED_MODELS = [
    Notebook,
    Source,
    Note,
    SourceInsight,
    ChatSession,
    PodcastEpisode,
    ResearchCandidate,
]


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


async def _row_exists(model_cls, record_id) -> bool:
    rows = await repo_query(
        f"SELECT * FROM {model_cls.table_name} WHERE id = $id;",
        {"id": ensure_record_id(str(record_id))},
    )
    return bool(rows)


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
@pytest.mark.parametrize("model_cls", OWNED_MODELS)
async def test_wrong_table_id_is_404_and_keeps_the_other_row(model_cls, default_user):
    """Every owned family rejects another table's id exactly like a missing one."""
    notebook = Notebook(
        name="wrong-table notebook", description="", owner=default_user.id
    )
    source = Source(title="wrong-table source", owner=default_user.id)
    await notebook.save()
    await source.save()

    try:
        # Give every family a different table's id: source for all but Source,
        # which uses the notebook so the lookup cannot accidentally match.
        wrong_record = notebook if model_cls is Source else source

        with pytest.raises(NotFoundError) as wrong:
            await get_owned_or_404(model_cls, str(wrong_record.id), default_user)

        missing_id = f"{model_cls.table_name}:missing-{uuid.uuid4().hex}"
        with pytest.raises(NotFoundError) as missing:
            await get_owned_or_404(model_cls, missing_id, default_user)

        expected = f"{model_cls.table_name.capitalize()} not found"
        assert str(wrong.value) == str(missing.value) == expected

        assert await _row_exists(Notebook, notebook.id)
        assert await _row_exists(Source, source.id)
    finally:
        await notebook.delete()
        await source.delete()


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_get_note_with_a_source_id_is_404_not_500(client, default_user):
    source = Source(title="keep-me", owner=default_user.id)
    await source.save()
    try:
        response = client.get(f"/api/notes/{source.id}")
        assert response.status_code == 404
        assert response.json()["detail"] == "Note not found"
        assert await _row_exists(Source, source.id)
    finally:
        await source.delete()


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_delete_note_with_a_source_id_does_not_delete_the_source(
    client, default_user
):
    """Mirror of ``test_delete_non_user_id_does_not_delete_source_row``."""
    source = Source(title="keep-me", owner=default_user.id)
    await source.save()
    try:
        response = client.delete(f"/api/notes/{source.id}")
        assert response.status_code == 404
        assert response.json()["detail"] == "Note not found"
        assert await _row_exists(Source, source.id)
    finally:
        await source.delete()
