from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import Notebook
from open_notebook.domain.user import User
from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


USER_A = User(id="user:a", username="user-a", password_hash="pbkdf2v1$1$00$00")
USER_B = User(id="user:b", username="user-b", password_hash="pbkdf2v1$1$00$00")

GENERATE_PAYLOAD = {
    "episode_profile": "default",
    "speaker_profile": "default",
    "episode_name": "Episode",
    "content": "text",
}


def test_list_episodes_filters_by_owner(client, default_user):
    with patch(
        "api.podcast_service.PodcastEpisode.get_all_for_owner",
        AsyncMock(return_value=[]),
    ) as list_owned:
        assert client.get("/api/podcasts/episodes").status_code == 200
    list_owned.assert_awaited_once_with(default_user.id, order_by="created desc")


def test_foreign_episode_endpoints_return_404(client):
    with patch(
        "api.routers.podcasts.get_owned_or_404",
        AsyncMock(side_effect=NotFoundError("Episode not found")),
    ):
        assert client.get("/api/podcasts/episodes/episode:other").status_code == 404
        assert (
            client.get("/api/podcasts/episodes/episode:other/audio").status_code == 404
        )
        assert client.delete("/api/podcasts/episodes/episode:other").status_code == 404
        assert (
            client.post("/api/podcasts/episodes/episode:other/retry").status_code == 404
        )


def test_generate_passes_user_id_to_the_job(client, default_user):
    with patch(
        "api.podcast_service.PodcastService.submit_generation_job",
        AsyncMock(return_value="command:1"),
    ) as submit:
        response = client.post(
            "/api/podcasts/generate",
            json={
                "episode_profile": "default",
                "speaker_profile": "default",
                "episode_name": "Episode",
                "content": "text",
            },
        )
    assert response.status_code == 200
    assert submit.await_args.kwargs["user_id"] == default_user.id


def test_podcast_episode_constructor_stamps_the_job_user():
    from commands.podcast_commands import (
        PodcastGenerationInput,
        _episode_from_input,
    )

    input_data = PodcastGenerationInput(
        episode_profile="p",
        speaker_profile="s",
        episode_name="E",
        content="text",
        user_id="user:1",
    )
    episode = _episode_from_input(
        input_data,
        episode_profile=MagicMock(model_dump=lambda: {"name": "p"}),
        speaker_profile=MagicMock(model_dump=lambda: {"name": "s"}),
        briefing="briefing",
        command_id=None,
    )
    assert str(episode.owner) == "user:1"


def test_podcast_episode_constructor_leaves_owner_none_for_legacy_jobs():
    from commands.podcast_commands import (
        PodcastGenerationInput,
        _episode_from_input,
    )

    input_data = PodcastGenerationInput(
        episode_profile="p",
        speaker_profile="s",
        episode_name="E",
        content="text",
        user_id=None,
    )
    episode = _episode_from_input(
        input_data,
        episode_profile=MagicMock(model_dump=lambda: {"name": "p"}),
        speaker_profile=MagicMock(model_dump=lambda: {"name": "s"}),
        briefing="briefing",
        command_id=None,
    )
    assert episode.owner is None


def test_generate_with_foreign_notebook_is_a_404_like_a_missing_one(client, auth_as):
    """User B cannot build an episode from user A's notebook content.

    The foreign notebook and a nonexistent one answer the same 404, and no
    generation job is queued either time.
    """
    auth_as(USER_B)
    foreign_notebook = Notebook(
        id="notebook:a", name="A", description="", owner=USER_A.id
    )

    async def fake_get(notebook_id):
        if notebook_id == "notebook:a":
            return foreign_notebook
        raise NotFoundError(f"notebook with id {notebook_id} not found")

    submit = AsyncMock(return_value="command:1")
    with (
        patch.object(Notebook, "get", new=AsyncMock(side_effect=fake_get)),
        patch(
            "api.routers.podcasts.PodcastService.submit_generation_job",
            submit,
        ),
    ):
        foreign_response = client.post(
            "/api/podcasts/generate",
            json={**GENERATE_PAYLOAD, "notebook_id": "notebook:a"},
        )
        missing_response = client.post(
            "/api/podcasts/generate",
            json={**GENERATE_PAYLOAD, "notebook_id": "notebook:missing"},
        )

    assert foreign_response.status_code == 404
    assert missing_response.status_code == 404
    assert (
        foreign_response.json()["detail"]
        == missing_response.json()["detail"]
        == "Notebook not found"
    )
    submit.assert_not_awaited()


def test_generate_with_own_notebook_queues_the_job(client, auth_as):
    auth_as(USER_B)
    own_notebook = Notebook(id="notebook:b", name="B", description="", owner=USER_B.id)

    with (
        patch.object(Notebook, "get", new=AsyncMock(return_value=own_notebook)),
        patch(
            "api.routers.podcasts.PodcastService.submit_generation_job",
            AsyncMock(return_value="command:1"),
        ) as submit,
    ):
        response = client.post(
            "/api/podcasts/generate",
            json={**GENERATE_PAYLOAD, "notebook_id": "notebook:b"},
        )

    assert response.status_code == 200
    submit.assert_awaited_once()
    assert submit.await_args.kwargs["notebook_id"] == "notebook:b"
    assert submit.await_args.kwargs["user_id"] == USER_B.id
