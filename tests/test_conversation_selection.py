from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from api.conversation_runtime import explain_selection
from open_notebook.domain.notebook import ChatSession
from open_notebook.exceptions import NotFoundError


class AnswerModel:
    def __init__(self, answer: str):
        self.answer = answer
        self.prompts: list[str] = []

    async def ainvoke(self, prompt):
        self.prompts.append(prompt)
        return SimpleNamespace(content=self.answer)


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.mark.asyncio
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_explain_selection_asks_for_an_explanation(mock_provision, default_user):
    model = AnswerModel("It is a measure of X.")
    mock_provision.return_value = model
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    answer = await explain_selection(
        default_user, session, "the excerpt", "the full answer"
    )

    assert answer == "It is a measure of X."
    assert "the excerpt" in model.prompts[0]
    assert "the full answer" in model.prompts[0]


@pytest.mark.asyncio
@patch("api.conversation_runtime.build_rag_context", new_callable=AsyncMock)
@patch("api.conversation_runtime._notebook_id_for_session", new_callable=AsyncMock)
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_explain_selection_uses_the_notebook_context(
    mock_provision, mock_notebook_id, mock_rag, default_user
):
    model = AnswerModel("Explained with sources.")
    mock_provision.return_value = model
    mock_notebook_id.return_value = "notebook:1"
    mock_rag.return_value = SimpleNamespace(context="CONTEXT-SNIPPET")
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="rag", owner=default_user.id
    )

    answer = await explain_selection(default_user, session, "the excerpt")

    assert answer == "Explained with sources."
    assert "CONTEXT-SNIPPET" in model.prompts[0]


@pytest.mark.asyncio
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_explain_selection_rejects_an_empty_answer(mock_provision, default_user):
    mock_provision.return_value = AnswerModel("   ")
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    with pytest.raises(ValueError):
        await explain_selection(default_user, session, "the excerpt")


@pytest.mark.asyncio
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_explain_selection_joins_structured_model_content(
    mock_provision, default_user
):
    mock_provision.return_value = AnswerModel(
        [{"type": "text", "text": "Structured answer"}]
    )
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    answer = await explain_selection(default_user, session, "the excerpt")

    assert answer == "Structured answer"


@pytest.mark.asyncio
@patch("api.conversation_runtime.provision_langchain_model", new_callable=AsyncMock)
async def test_explain_selection_rejects_a_none_content(mock_provision, default_user):
    mock_provision.return_value = AnswerModel(None)
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner=default_user.id
    )

    with pytest.raises(ValueError):
        await explain_selection(default_user, session, "the excerpt")


def test_explain_selection_endpoint_returns_the_answer(client):
    session = ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner="user:test"
    )
    with (
        patch(
            "api.routers.conversations.require_owner",
            new=AsyncMock(return_value=("chat_session:1", session)),
        ),
        patch(
            "api.routers.conversations.explain_selection",
            new=AsyncMock(return_value="Answer"),
        ),
    ):
        response = client.post(
            "/api/conversations/chat_session:1/selection",
            json={"selection": "excerpt", "message": "full answer"},
        )

    assert response.status_code == 200
    assert response.json() == {"answer": "Answer"}


def test_explain_selection_endpoint_404s_for_a_foreign_conversation(client):
    with patch(
        "api.routers.conversations.require_owner",
        new=AsyncMock(side_effect=NotFoundError("Chat session not found")),
    ):
        response = client.post(
            "/api/conversations/chat_session:other/selection",
            json={"selection": "excerpt"},
        )

    assert response.status_code == 404
