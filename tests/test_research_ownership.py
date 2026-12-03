"""Research ownership: candidates and imported sources follow the job user.

The search worker stamps the job's user on every candidate and scopes the
duplicate lookup to that account. The import worker only accepts candidates
owned by the job's user and stamps that user on the source it creates. The
poll endpoint passes the authenticated account to ``get_by_ids`` and gates the
job first; ownerless legacy candidates stay invisible.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from commands import research_commands
from commands.research_commands import (
    ResearchImportInput,
    ResearchSearchInput,
    research_import_command,
    research_search_command,
)
from open_notebook.domain.notebook import Notebook
from open_notebook.domain.research import ResearchCandidate
from open_notebook.exceptions import NotFoundError
from open_notebook.mcp_client import CandidateDraft, FetchedText

USER_ID = "user:test"


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


class FakeMcpClient:
    async def search(self, query, **kwargs):
        return [CandidateDraft(url="https://docs.example.com/a", title="A")]

    async def fetch_text(self, url, **kwargs):
        return FetchedText(title="Fetched", text="Full page text")

    async def aclose(self):
        pass


class FakeNotebook:
    @staticmethod
    async def get(notebook_id):
        return SimpleNamespace(id=notebook_id, owner=USER_ID)


class RecordingCandidate:
    saved = []
    existing = {}

    def __init__(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)
        self.owner = kwargs.get("owner")
        self.selected = False
        self.already_imported = False
        self.source_id = None

    async def save(self):
        if getattr(self, "id", None) is None:
            self.id = f"research_candidate:{len(self.saved) + 1}"
        self.saved.append(self)

    @classmethod
    async def get(cls, candidate_id):
        if candidate_id not in cls.existing:
            raise NotFoundError(f"{candidate_id} not found")
        return cls.existing[candidate_id]


class RecordingSource:
    created = []

    def __init__(self, title=None, asset=None, full_text=None, owner=None):
        self.title = title
        self.asset = asset
        self.full_text = full_text
        self.owner = owner
        self.id = None
        self.vectorized_as = None
        self.related_notebook = None

    async def save(self):
        self.id = f"source:{len(self.created) + 1}"
        self.created.append(self)

    async def add_to_notebook(self, notebook_id):
        self.related_notebook = notebook_id

    async def vectorize(self, user_id=None):
        self.vectorized_as = user_id
        return "command:embed"


@pytest.fixture
def backend(monkeypatch):
    state = {"duplicate_owner": None}

    async def fake_find_duplicates(url="", owner_id=None, **kwargs):
        state["duplicate_owner"] = owner_id
        return []

    async def fake_build_mcp_client():
        return FakeMcpClient()

    RecordingCandidate.saved = []
    RecordingCandidate.existing = {}
    RecordingSource.created = []

    monkeypatch.setattr(research_commands, "_build_mcp_client", fake_build_mcp_client)
    monkeypatch.setattr(
        research_commands, "find_duplicate_sources", fake_find_duplicates
    )
    monkeypatch.setattr(research_commands, "Notebook", FakeNotebook)
    monkeypatch.setattr(research_commands, "ResearchCandidate", RecordingCandidate)
    monkeypatch.setattr(research_commands, "Source", RecordingSource)
    monkeypatch.setattr(research_commands, "validate_url", AsyncMock())
    return state


@pytest.mark.asyncio
async def test_search_stamps_the_job_user_and_scopes_duplicates(backend):
    output = await research_search_command(
        ResearchSearchInput(
            query="rag",
            notebook_id="notebook:1",
            user_id=USER_ID,
        )
    )

    assert output.candidate_count == 1
    assert RecordingCandidate.saved[0].owner == USER_ID
    assert backend["duplicate_owner"] == USER_ID


def _seed_candidate(candidate_id="research_candidate:1", owner=USER_ID):
    candidate = RecordingCandidate(
        id=candidate_id,
        url="https://docs.example.com/a",
        title=None,
        full_text="Full page text",
        owner=owner,
    )
    RecordingCandidate.existing[candidate_id] = candidate
    return candidate


@pytest.mark.asyncio
async def test_import_creates_a_source_owned_by_the_job_user(backend):
    candidate = _seed_candidate()

    output = await research_import_command(
        ResearchImportInput(
            notebook_id="notebook:1",
            candidate_ids=[candidate.id],
            embed=True,
            user_id=USER_ID,
        )
    )

    assert output.created == 1
    source = RecordingSource.created[0]
    assert source.owner == USER_ID
    assert source.vectorized_as == USER_ID
    assert candidate.already_imported is True


@pytest.mark.asyncio
async def test_import_refuses_a_foreign_candidate(backend):
    candidate = _seed_candidate(owner="user:other")

    output = await research_import_command(
        ResearchImportInput(
            notebook_id="notebook:1",
            candidate_ids=[candidate.id],
            user_id=USER_ID,
        )
    )

    assert output.created == 0
    assert output.failed == 1
    assert RecordingSource.created == []


@pytest.mark.asyncio
async def test_import_refuses_an_ownerless_legacy_candidate(backend):
    candidate = _seed_candidate(owner=None)

    output = await research_import_command(
        ResearchImportInput(
            notebook_id="notebook:1",
            candidate_ids=[candidate.id],
            user_id=USER_ID,
        )
    )

    assert output.created == 0
    assert output.failed == 1
    assert RecordingSource.created == []


@pytest.mark.asyncio
async def test_get_by_ids_filters_by_owner():
    with patch(
        "open_notebook.domain.research.repo_query", AsyncMock(return_value=[])
    ) as query:
        await ResearchCandidate.get_by_ids(["research_candidate:1"], owner_id=USER_ID)
    sql, params = query.await_args.args
    assert "AND owner = $owner_id" in sql
    assert str(params["owner_id"]) == USER_ID


@pytest.mark.asyncio
async def test_get_by_ids_without_owner_keeps_the_old_query():
    with patch(
        "open_notebook.domain.research.repo_query", AsyncMock(return_value=[])
    ) as query:
        await ResearchCandidate.get_by_ids(["research_candidate:1"])
    sql, params = query.await_args.args
    assert "owner" not in sql
    assert "owner_id" not in params


def test_candidates_endpoint_passes_the_caller_as_owner(client, default_user):
    with (
        patch("api.routers.research.assert_job_access", AsyncMock()),
        patch(
            "api.routers.research.CommandService.get_command_status",
            AsyncMock(
                return_value={
                    "status": "completed",
                    "result": {"candidate_ids": ["research_candidate:1"]},
                }
            ),
        ),
        patch.object(
            ResearchCandidate, "get_by_ids", AsyncMock(return_value=[])
        ) as get_by_ids,
    ):
        response = client.get("/api/research/candidates/command:1")

    assert response.status_code == 200
    assert get_by_ids.await_args.args[0] == ["research_candidate:1"]
    assert get_by_ids.await_args.kwargs["owner_id"] == default_user.id


def test_search_route_passes_the_session_user(client, default_user):
    with (
        patch(
            "api.routers.research.get_owned_or_404", AsyncMock(return_value=object())
        ),
        patch(
            "api.routers.research.get_mcp_orchestrator_config",
            AsyncMock(return_value=("http://mcp.test", "test-key")),
        ),
        patch(
            "api.command_service.CommandService.submit_command_job",
            AsyncMock(return_value="command:1"),
        ) as submit,
    ):
        response = client.post(
            "/api/research/search",
            json={"query": "rag", "notebook_id": "notebook:1"},
        )

    assert response.status_code == 201
    assert submit.await_args.args[2]["user_id"] == default_user.id


def test_import_route_rejects_a_foreign_notebook(client):
    with (
        patch(
            "api.routers.research.get_owned_or_404",
            AsyncMock(side_effect=NotFoundError("Notebook not found")),
        ),
        patch(
            "api.command_service.CommandService.submit_command_job", AsyncMock()
        ) as submit,
    ):
        response = client.post(
            "/api/research/import",
            json={
                "notebook_id": "notebook:other",
                "candidate_ids": ["research_candidate:1"],
            },
        )

    assert response.status_code == 404
    submit.assert_not_awaited()


class _ForeignNotebook:
    @staticmethod
    async def get(notebook_id):
        return SimpleNamespace(id=notebook_id, owner="user:other")


def _notebook(notebook_id, owner):
    return Notebook(id=notebook_id, name="Notebook", description="", owner=owner)


def test_search_rejects_a_foreign_notebook_exactly_like_a_missing_one(
    client, default_user
):
    with (
        patch.object(
            Notebook,
            "get",
            AsyncMock(return_value=_notebook("notebook:a", "user:other")),
        ),
        patch(
            "api.command_service.CommandService.submit_command_job", AsyncMock()
        ) as foreign_submit,
    ):
        foreign = client.post(
            "/api/research/search",
            json={"query": "rag", "notebook_id": "notebook:a"},
        )

    with (
        patch.object(
            Notebook,
            "get",
            AsyncMock(side_effect=NotFoundError("notebook with id x not found")),
        ),
        patch(
            "api.command_service.CommandService.submit_command_job", AsyncMock()
        ) as missing_submit,
    ):
        missing = client.post(
            "/api/research/search",
            json={"query": "rag", "notebook_id": "notebook:missing"},
        )

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"] == "Notebook not found"
    foreign_submit.assert_not_awaited()
    missing_submit.assert_not_awaited()


def test_import_rejects_a_foreign_notebook_exactly_like_a_missing_one(
    client, default_user
):
    body = {
        "notebook_id": "notebook:a",
        "candidate_ids": ["research_candidate:1"],
    }
    with (
        patch.object(
            Notebook,
            "get",
            AsyncMock(return_value=_notebook("notebook:a", "user:other")),
        ),
        patch(
            "api.command_service.CommandService.submit_command_job", AsyncMock()
        ) as foreign_submit,
    ):
        foreign = client.post("/api/research/import", json=body)

    body["notebook_id"] = "notebook:missing"
    with (
        patch.object(
            Notebook,
            "get",
            AsyncMock(side_effect=NotFoundError("notebook with id x not found")),
        ),
        patch(
            "api.command_service.CommandService.submit_command_job", AsyncMock()
        ) as missing_submit,
    ):
        missing = client.post("/api/research/import", json=body)

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"] == "Notebook not found"
    foreign_submit.assert_not_awaited()
    missing_submit.assert_not_awaited()


@pytest.mark.asyncio
async def test_search_worker_refuses_a_foreign_notebook(backend, monkeypatch):
    monkeypatch.setattr(research_commands, "Notebook", _ForeignNotebook)

    with pytest.raises(NotFoundError):
        await research_search_command(
            ResearchSearchInput(
                query="rag",
                notebook_id="notebook:1",
                user_id=USER_ID,
            )
        )

    assert RecordingCandidate.saved == []


@pytest.mark.asyncio
async def test_search_worker_without_a_user_creates_nothing(backend):
    output = await research_search_command(
        ResearchSearchInput(query="rag", notebook_id="notebook:1")
    )

    assert output.candidate_count == 0
    assert RecordingCandidate.saved == []


@pytest.mark.asyncio
async def test_import_worker_refuses_a_foreign_notebook(backend, monkeypatch):
    candidate = _seed_candidate()
    monkeypatch.setattr(research_commands, "Notebook", _ForeignNotebook)

    with pytest.raises(NotFoundError):
        await research_import_command(
            ResearchImportInput(
                notebook_id="notebook:1",
                candidate_ids=[candidate.id],
                user_id=USER_ID,
            )
        )

    assert RecordingSource.created == []
    assert candidate.selected is False
    assert candidate.source_id is None


@pytest.mark.asyncio
async def test_import_worker_without_a_user_creates_and_relates_nothing(backend):
    candidate = _seed_candidate()

    output = await research_import_command(
        ResearchImportInput(
            notebook_id="notebook:1",
            candidate_ids=[candidate.id],
        )
    )

    assert output.created == 0
    assert output.failed == 1
    assert RecordingSource.created == []
    assert candidate.selected is False
    assert candidate.source_id is None
