from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from api.conversation_runtime import stream_turn
from open_notebook.domain.notebook import ChatSession, Notebook
from open_notebook.exceptions import NotFoundError
from open_notebook.utils.rag_context import RagContext, build_rag_context


@pytest.mark.asyncio
@patch("open_notebook.utils.rag_context.build_notebook_context", new_callable=AsyncMock)
@patch("open_notebook.utils.rag_context.vector_search", new_callable=AsyncMock)
@patch("open_notebook.utils.rag_context.Notebook.get", new_callable=AsyncMock)
async def test_rag_context_merges_retrieval_and_citations(
    mock_notebook, mock_search, mock_build, default_user
):
    mock_notebook.return_value = Notebook(
        id="notebook:1", name="Research", description="", owner=default_user.id
    )
    mock_search.return_value = [
        {
            "id": "source:1",
            "title": "Doc",
            "content": "relevant text",
            "similarity": 0.9,
        }
    ]
    mock_build.return_value = ({"sources": [], "notes": []}, "")

    rag = await build_rag_context(default_user, "notebook:1", "question")

    assert "relevant text" in rag.context
    assert [c.id for c in rag.citations] == ["source:1"]
    assert rag.token_count > 0
    mock_search.assert_awaited_once()


@pytest.mark.asyncio
@patch("open_notebook.utils.rag_context.Notebook.get", new_callable=AsyncMock)
async def test_rag_context_rejects_foreign_notebook(mock_notebook, default_user):
    mock_notebook.return_value = Notebook(
        id="notebook:1", name="Other", description="", owner="user:other"
    )
    with pytest.raises(NotFoundError):
        await build_rag_context(default_user, "notebook:1", "question")


@pytest.mark.asyncio
@patch("open_notebook.utils.rag_context._resolve_manual", new_callable=AsyncMock)
@patch("open_notebook.utils.rag_context.build_notebook_context", new_callable=AsyncMock)
@patch("open_notebook.utils.rag_context.vector_search", new_callable=AsyncMock)
@patch("open_notebook.utils.rag_context.Notebook.get", new_callable=AsyncMock)
async def test_rag_context_includes_manual_selection(
    mock_notebook, mock_search, mock_build, mock_resolve, default_user
):
    mock_notebook.return_value = Notebook(
        id="notebook:1", name="Research", description="", owner=default_user.id
    )
    mock_search.return_value = []
    mock_resolve.return_value = ({}, {})
    mock_build.return_value = (
        {"sources": [{"id": "source:2", "title": "Manual"}], "notes": []},
        "manual text",
    )

    rag = await build_rag_context(
        default_user,
        "notebook:1",
        "question",
        {"sources": {"source:2": "full content"}, "notes": {}},
    )

    assert "manual text" in rag.context
    assert any(c.id == "source:2" for c in rag.citations)


class FakeModel:
    async def astream(self, messages):
        yield SimpleNamespace(content="answer")


@pytest.mark.asyncio
@patch("api.conversation_runtime._notebook_id_for_session", new_callable=AsyncMock)
@patch("api.conversation_runtime.build_rag_context", new_callable=AsyncMock)
@patch("api.conversation_runtime.ConversationMessage.save", new_callable=AsyncMock)
@patch("api.conversation_runtime.list_messages", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_rag_turn_emits_citations(
    mock_provision,
    mock_messages,
    mock_save,
    mock_rag,
    mock_notebook,
    default_user,
):
    mock_messages.return_value = []
    mock_provision.return_value = FakeModel()
    mock_notebook.return_value = "notebook:1"
    mock_rag.return_value = RagContext(
        notebook_id="notebook:1",
        notebook_name="Research",
        context="context",
        citations=[{"id": "source:1", "title": "Doc", "kind": "source"}],
    )
    session = ChatSession(
        id="chat_session:1", title="RAG", mode="rag", owner=default_user.id
    )

    events = [
        event
        async for event in stream_turn(default_user, session, "question")
    ]

    assert any(event["type"] == "citations" for event in events)
    assert any(event["type"] == "message_complete" for event in events)
