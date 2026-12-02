"""Job ownership: a job belongs to the user in its args (multi-user Phase 1).

Every job status/list/cancel surface answers a job that belongs to somebody
else exactly like one that does not exist (404, "Job not found"), and jobs
queued before ownership existed carry no owner: they are visible to admins
only and can never be claimed by a member.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.user import User
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def _job(user_id):
    return {"id": "command:1", "args": {"user_id": user_id}, "status": "completed"}


def test_job_status_is_404_for_another_users_job(client, default_user):
    with patch(
        "api.command_service.repo_query", AsyncMock(return_value=[_job("user:other")])
    ):
        assert client.get("/api/commands/jobs/command:1").status_code == 404


def test_job_status_is_visible_to_its_owner(client, default_user):
    with (
        patch(
            "api.command_service.repo_query",
            AsyncMock(return_value=[_job(default_user.id)]),
        ),
        patch("api.command_service.get_command_status", AsyncMock(return_value=None)),
    ):
        assert client.get("/api/commands/jobs/command:1").status_code == 200


def test_legacy_job_without_user_is_admin_only(client, auth_as, member_user):
    auth_as(member_user)
    with patch("api.command_service.repo_query", AsyncMock(return_value=[_job(None)])):
        assert client.get("/api/commands/jobs/command:1").status_code == 404


def test_admin_can_see_a_legacy_job_without_user(client, default_user):
    with (
        patch("api.command_service.repo_query", AsyncMock(return_value=[_job(None)])),
        patch("api.command_service.get_command_status", AsyncMock(return_value=None)),
    ):
        assert client.get("/api/commands/jobs/command:1").status_code == 200


def test_list_jobs_filters_by_user(client, default_user):
    with patch("api.command_service.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/commands/jobs").status_code == 200
    sql, params = query.await_args.args
    assert "args.user_id = $user_id" in sql
    assert params["user_id"] == default_user.id


@pytest.mark.parametrize("job_id", ["not-a-job", "command:", "source:1", "command:1:2"])
def test_malformed_job_ids_answer_the_canonical_404(client, job_id):
    response = client.get(f"/api/commands/jobs/{job_id}")
    assert response.status_code == 404
    assert response.json()["detail"] == "Job not found"


def test_research_candidates_check_the_job_owner(client, default_user):
    with patch(
        "api.command_service.repo_query", AsyncMock(return_value=[_job("user:other")])
    ):
        assert client.get("/api/research/candidates/command:1").status_code == 404


def test_research_import_passes_user_id(client, default_user):
    with (
        patch(
            "api.routers.research.get_owned_or_404", AsyncMock(return_value=MagicMock())
        ),
        patch(
            "api.command_service.CommandService.submit_command_job",
            AsyncMock(return_value="command:2"),
        ) as submit,
    ):
        response = client.post(
            "/api/research/import",
            json={
                "notebook_id": "notebook:1",
                "candidate_ids": ["research_candidate:1"],
                "embed": False,
            },
        )
    assert response.status_code == 202
    assert submit.await_args.args[2]["user_id"] == default_user.id


def test_cancel_job_is_404_for_another_users_job(client, default_user):
    with patch(
        "api.command_service.repo_query", AsyncMock(return_value=[_job("user:other")])
    ):
        assert client.delete("/api/commands/jobs/command:1").status_code == 404


def test_podcast_job_status_is_404_for_another_users_job(client, default_user):
    with patch(
        "api.command_service.repo_query", AsyncMock(return_value=[_job("user:other")])
    ):
        assert client.get("/api/podcasts/jobs/command:1").status_code == 404


def test_rebuild_status_is_404_for_another_users_job(client, default_user):
    with patch(
        "api.command_service.repo_query", AsyncMock(return_value=[_job("user:other")])
    ):
        assert client.get("/api/embeddings/rebuild/command:1/status").status_code == 404


@pytest.mark.asyncio
async def test_assert_job_access_rejects_missing_user_for_member():
    from api.ownership import assert_job_access

    member = User(id="user:1", username="m", password_hash="h", role="member")
    with patch(
        "api.ownership.CommandService.get_job_user_id", AsyncMock(return_value=None)
    ):
        with pytest.raises(NotFoundError):
            await assert_job_access("command:1", member)
