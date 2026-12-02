from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.exceptions import NotFoundError


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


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
