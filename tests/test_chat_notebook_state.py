"""Notebook chat must checkpoint plain data, not the domain model.

LangGraph's SQLite checkpointer serializes the turn input with msgpack, which
cannot encode a ``Notebook`` instance. The router used to pass the model object
in ``state["notebook"]``, so any chat in a notebook failed with
``TypeError: Type is not msgpack serializable: Notebook``.
"""

import sqlite3
from typing import Annotated
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from api.main import app
from open_notebook.domain.notebook import Notebook


@pytest.fixture
def client():
    return TestClient(app)


class _State(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    notebook: object
    context: str
    context_config: dict
    model_override: str


def _checkpointed_graph(seen: list):
    """Real SqliteSaver, so the input state is actually msgpack-encoded."""

    def node(state):
        seen.append(state.get("notebook"))
        return {"messages": AIMessage(content="ok")}

    builder = StateGraph(_State)
    builder.add_node("agent", node)
    builder.add_edge(START, "agent")
    builder.add_edge("agent", END)
    saver = SqliteSaver(sqlite3.connect(":memory:", check_same_thread=False))
    return builder.compile(checkpointer=saver)


def test_execute_chat_checkpoints_notebook_metadata(client):
    seen: list = []
    graph = _checkpointed_graph(seen)
    session = MagicMock(id="chat_session:1", owner="user:test", model_override=None)
    session.save = AsyncMock()
    notebook = Notebook(
        id="notebook:1",
        name="OpenShift",
        description="Notes about OpenShift",
        owner="user:test",
    )

    with (
        patch("api.routers.chat.chat_graph", graph),
        patch(
            "api.routers.chat.get_session_or_404",
            AsyncMock(return_value=("chat_session:1", session)),
        ),
        patch(
            "api.routers.chat.repo_query",
            AsyncMock(return_value=[{"out": "notebook:1"}]),
        ),
        patch("api.routers.chat.Notebook.get", AsyncMock(return_value=notebook)),
    ):
        response = client.post(
            "/api/chat/execute",
            json={"session_id": "chat_session:1", "message": "hola", "context": {}},
        )

    assert response.status_code == 200, response.text
    assert seen == [{"name": "OpenShift", "description": "Notes about OpenShift"}]
