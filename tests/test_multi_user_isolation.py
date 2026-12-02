"""Cross-user isolation regression matrix (multi-user Phase 1).

One file that proves the privacy contract for every resource family at once:

* user content answers **404, never 403** — missing and foreign records are
  indistinguishable, including the response detail;
* **401** when there is no session;
* **403** only when a member writes installation-wide infrastructure;
* an administrator gets no extra content visibility;
* the configuration reads a member genuinely needs stay open.

Every case is written so it fails if its scoping is removed. Single-record
cases hand the route a *foreign* record through the mocked domain boundary, so
an endpoint that merely checked "does the row exist?" would answer 200 (or a
non-404 error) instead of the expected 404. List cases assert the owner filter
that reaches the query/call, which a global listing would not contain.

No database, network, timer or background worker is involved.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from api.command_service import CommandService
from api.podcast_service import PodcastService
from api.routers.sources import find_duplicate_sources
from open_notebook.ai.models import Model
from open_notebook.domain.content_settings import ContentSettings
from open_notebook.domain.notebook import (
    Asset,
    ChatSession,
    Note,
    Notebook,
    Source,
    SourceInsight,
)
from open_notebook.domain.transformation import Transformation
from open_notebook.domain.user import User
from open_notebook.exceptions import NotFoundError
from open_notebook.podcasts.models import EpisodeProfile, PodcastEpisode, SpeakerProfile

# The caller of every foreign case is the conftest ``member_user`` fixture.
# These records belong to a different member, so nothing below may be visible.
USER_A = User(
    id="user:a",
    username="user-a",
    password_hash="pbkdf2v1$1$00$00",
    role="member",
    status="active",
)

FOREIGN_NOTEBOOK = Notebook(
    id="notebook:a", name="A notebook", description="secret", owner=USER_A.id
)
FOREIGN_SOURCE = Source(
    id="source:a", title="A source", full_text="secret source", owner=USER_A.id
)
FOREIGN_NOTE = Note(id="note:a", title="A note", content="secret note", owner=USER_A.id)
FOREIGN_INSIGHT = SourceInsight(
    id="source_insight:a",
    insight_type="Summary",
    content="secret insight",
    owner=USER_A.id,
)
FOREIGN_SESSION = ChatSession(id="chat_session:a", title="A session", owner=USER_A.id)
FOREIGN_EPISODE = PodcastEpisode(
    id="episode:a",
    name="A episode",
    episode_profile={},
    speaker_profile={},
    briefing="secret briefing",
    content="secret content",
    owner=USER_A.id,
)

ASK_PAYLOAD = {
    "question": "what is in the notebook?",
    "strategy_model": "model:1",
    "answer_model": "model:1",
    "final_answer_model": "model:1",
}


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def _assert_foreign_matches_missing(client, call, model_cls, foreign_record):
    """Run ``call`` against a foreign record and a missing one.

    Both must answer 404 with the same detail; this is the strongest form of
    the privacy rule (a client cannot tell "not yours" from "not there").
    """
    with patch.object(model_cls, "get", AsyncMock(return_value=foreign_record)):
        foreign = call()
    with patch.object(
        model_cls, "get", AsyncMock(side_effect=NotFoundError("missing"))
    ):
        missing = call()

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"]
    return foreign


def _await_args(mock: AsyncMock):
    """Return the awaited call, narrowing the Optional mypy sees."""
    call = mock.await_args
    assert call is not None
    return call


def _job_row(user_id):
    return {"id": "command:1", "args": {"user_id": user_id}, "status": "completed"}


def _assert_foreign_job_matches_missing(client, call):
    """A job owned by another account is the canonical 404, like a missing one."""
    with patch(
        "api.command_service.repo_query",
        AsyncMock(return_value=[_job_row(USER_A.id)]),
    ):
        foreign = call()
    with patch("api.command_service.repo_query", AsyncMock(return_value=[])):
        missing = call()

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"]
    return foreign


# ---------------------------------------------------------------------------
# Lists and feeds: the owner filter must reach the query/call
# ---------------------------------------------------------------------------


def test_notebook_list_is_scoped_to_the_caller(client, auth_as, member_user):
    auth_as(member_user)
    with patch("api.routers.notebooks.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/notebooks").status_code == 200

    sql, params = _await_args(query).args
    assert "WHERE owner = $owner_id" in sql
    assert str(params["owner_id"]) == member_user.id
    assert str(params["owner_id"]) != USER_A.id


def test_recently_viewed_is_scoped_to_the_caller(client, auth_as, member_user):
    auth_as(member_user)
    with patch("api.routers.notebooks.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/recently-viewed").status_code == 200

    # One query for notebooks, one for sources.
    assert query.await_count == 2
    for call in query.await_args_list:
        sql, params = call.args
        assert "owner = $owner_id" in sql
        assert str(params["owner_id"]) == member_user.id


def test_notebook_counts_query_is_scoped_to_the_caller(client, auth_as, member_user):
    auth_as(member_user)
    own_notebook = Notebook(
        id="notebook:member", name="Mine", description="", owner=member_user.id
    )
    counts = AsyncMock(return_value=[{"source_count": 1, "note_count": 2}])
    with (
        patch.object(Notebook, "get", AsyncMock(return_value=own_notebook)),
        patch("api.routers.notebooks.repo_query", counts),
    ):
        response = client.get("/api/notebooks/notebook:member")

    assert response.status_code == 200
    sql, params = counts.await_args_list[0].args
    assert "owner = $owner_id" in sql
    assert str(params["owner_id"]) == member_user.id


def test_source_list_is_scoped_to_the_caller(client, auth_as, member_user):
    auth_as(member_user)
    with patch("api.routers.sources.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/sources").status_code == 200

    sql, params = _await_args(query).args
    assert "WHERE owner = $owner_id" in sql
    assert str(params["owner_id"]) == member_user.id
    assert str(params["owner_id"]) != USER_A.id


def test_source_list_through_a_foreign_notebook_is_404(client, auth_as, member_user):
    auth_as(member_user)
    with patch.object(Notebook, "get", AsyncMock(return_value=FOREIGN_NOTEBOOK)):
        response = client.get("/api/sources?notebook_id=notebook:a")

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_duplicate_probe_is_scoped_to_the_caller(client, auth_as, member_user):
    auth_as(member_user)
    with patch(
        "api.routers.sources.find_duplicate_sources", AsyncMock(return_value=[])
    ) as find:
        response = client.post(
            "/api/sources/check-duplicates",
            json={"type": "text", "content": "hello", "title": "Hello"},
        )

    assert response.status_code == 200
    assert _await_args(find).kwargs["owner_id"] == member_user.id


@pytest.mark.asyncio
async def test_duplicate_query_has_the_owner_predicate():
    with patch("api.routers.sources.repo_query", AsyncMock(return_value=[])) as query:
        await find_duplicate_sources(
            source_type="link",
            url="https://example.com/article",
            owner_id=USER_A.id,
        )

    sql, params = _await_args(query).args
    # Parenthesised so the owner narrows the OR group instead of being ORed
    # with one of its branches.
    assert "owner = $owner AND (" in sql
    assert str(params["owner"]) == USER_A.id


def test_note_list_is_scoped_to_the_caller(client, auth_as, member_user):
    auth_as(member_user)
    list_notes = AsyncMock(return_value=[])
    with patch.object(Note, "get_all_for_owner", list_notes):
        assert client.get("/api/notes").status_code == 200

    list_notes.assert_awaited_once_with(member_user.id, order_by="updated desc")


def test_podcast_list_is_scoped_to_the_caller(client, auth_as, member_user):
    auth_as(member_user)
    list_episodes = AsyncMock(return_value=[])
    with (
        patch.object(PodcastService, "list_episodes", list_episodes),
        patch.object(
            PodcastEpisode, "get_job_details_for_commands", AsyncMock(return_value={})
        ),
        patch.object(Model, "get_display_info_for_ids", AsyncMock(return_value={})),
    ):
        assert client.get("/api/podcasts/episodes").status_code == 200

    list_episodes.assert_awaited_once_with(member_user.id)


# ---------------------------------------------------------------------------
# Notebooks: get/update/delete are 404 for a foreign row
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/api/notebooks/notebook:a", {}),
        ("put", "/api/notebooks/notebook:a", {"json": {"name": "Renamed"}}),
        ("delete", "/api/notebooks/notebook:a", {}),
    ],
    ids=["get", "update", "delete"],
)
def test_foreign_notebook_routes_are_404(
    client, auth_as, member_user, method, path, kwargs
):
    auth_as(member_user)
    with patch.object(Notebook, "get", AsyncMock(return_value=FOREIGN_NOTEBOOK)):
        response = getattr(client, method)(path, **kwargs)

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_foreign_notebook_is_indistinguishable_from_missing(
    client, auth_as, member_user
):
    auth_as(member_user)
    _assert_foreign_matches_missing(
        client,
        lambda: client.get("/api/notebooks/notebook:a"),
        Notebook,
        FOREIGN_NOTEBOOK,
    )


# ---------------------------------------------------------------------------
# Sources: get/update/delete/retry/status/download are 404 for a foreign row
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/api/sources/source:a", {}),
        ("put", "/api/sources/source:a", {"json": {"title": "Renamed"}}),
        ("delete", "/api/sources/source:a", {}),
        ("post", "/api/sources/source:a/retry", {}),
        ("get", "/api/sources/source:a/status", {}),
    ],
    ids=["get", "update", "delete", "retry", "status"],
)
def test_foreign_source_routes_are_404(
    client, auth_as, member_user, method, path, kwargs
):
    auth_as(member_user)
    with patch.object(Source, "get", AsyncMock(return_value=FOREIGN_SOURCE)):
        response = getattr(client, method)(path, **kwargs)

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_foreign_source_is_indistinguishable_from_missing(client, auth_as, member_user):
    auth_as(member_user)
    _assert_foreign_matches_missing(
        client,
        lambda: client.get("/api/sources/source:a"),
        Source,
        FOREIGN_SOURCE,
    )


def test_foreign_source_download_is_404_even_when_the_file_exists(
    client, auth_as, member_user, tmp_path
):
    """With a real file behind it, only the ownership check can answer 404."""
    auth_as(member_user)
    secret = tmp_path / "secret.txt"
    secret.write_text("user A private file")
    foreign_with_file = Source(
        id="source:a",
        title="A file",
        full_text="secret",
        asset=Asset(file_path=str(secret)),
        owner=USER_A.id,
    )

    with (
        patch("api.routers.sources.UPLOADS_FOLDER", str(tmp_path)),
        patch.object(Source, "get", AsyncMock(return_value=foreign_with_file)),
    ):
        get_response = client.get("/api/sources/source:a/download")
        head_response = client.head("/api/sources/source:a/download")

    with (
        patch("api.routers.sources.UPLOADS_FOLDER", str(tmp_path)),
        patch.object(Source, "get", AsyncMock(side_effect=NotFoundError("missing"))),
    ):
        missing = client.get("/api/sources/source:a/download")

    assert get_response.status_code == 404
    assert head_response.status_code == 404
    assert missing.status_code == 404
    assert get_response.json()["detail"] == missing.json()["detail"]


# ---------------------------------------------------------------------------
# Notes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/api/notes/note:a", {}),
        ("put", "/api/notes/note:a", {"json": {"title": "Renamed"}}),
        ("delete", "/api/notes/note:a", {}),
    ],
    ids=["get", "update", "delete"],
)
def test_foreign_note_routes_are_404(
    client, auth_as, member_user, method, path, kwargs
):
    auth_as(member_user)
    with patch.object(Note, "get", AsyncMock(return_value=FOREIGN_NOTE)):
        response = getattr(client, method)(path, **kwargs)

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_foreign_note_is_indistinguishable_from_missing(client, auth_as, member_user):
    auth_as(member_user)
    _assert_foreign_matches_missing(
        client, lambda: client.get("/api/notes/note:a"), Note, FOREIGN_NOTE
    )


def test_note_creation_in_a_foreign_notebook_is_404(client, auth_as, member_user):
    auth_as(member_user)
    save = AsyncMock()
    with (
        patch.object(Notebook, "get", AsyncMock(return_value=FOREIGN_NOTEBOOK)),
        patch.object(Note, "save", save),
    ):
        response = client.post(
            "/api/notes",
            json={
                "content": "hello",
                "note_type": "human",
                "notebook_id": "notebook:a",
            },
        )

    assert response.status_code == 404
    save.assert_not_awaited()


# ---------------------------------------------------------------------------
# Insights, including source insight read/create
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/api/insights/source_insight:a", {}),
        ("delete", "/api/insights/source_insight:a", {}),
        (
            "post",
            "/api/insights/source_insight:a/save-as-note",
            {"json": {"notebook_id": "notebook:a"}},
        ),
    ],
    ids=["get", "delete", "save-as-note"],
)
def test_foreign_insight_routes_are_404(
    client, auth_as, member_user, method, path, kwargs
):
    auth_as(member_user)
    with patch.object(SourceInsight, "get", AsyncMock(return_value=FOREIGN_INSIGHT)):
        response = getattr(client, method)(path, **kwargs)

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_foreign_insight_is_indistinguishable_from_missing(
    client, auth_as, member_user
):
    auth_as(member_user)
    _assert_foreign_matches_missing(
        client,
        lambda: client.get("/api/insights/source_insight:a"),
        SourceInsight,
        FOREIGN_INSIGHT,
    )


def test_foreign_source_insights_read_is_404(client, auth_as, member_user):
    auth_as(member_user)
    with patch.object(Source, "get", AsyncMock(return_value=FOREIGN_SOURCE)):
        response = client.get("/api/sources/source:a/insights")

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_foreign_source_insight_create_is_404_and_queues_nothing(
    client, auth_as, member_user
):
    auth_as(member_user)
    submit = AsyncMock()
    with (
        patch.object(Source, "get", AsyncMock(return_value=FOREIGN_SOURCE)),
        patch("api.routers.sources.submit_command", submit),
    ):
        response = client.post(
            "/api/sources/source:a/insights",
            json={"transformation_id": "transformation:1"},
        )

    assert response.status_code == 404
    submit.assert_not_called()


# ---------------------------------------------------------------------------
# Notebook chat sessions: list/get/messages/execute/delete
# ---------------------------------------------------------------------------


def test_foreign_notebook_chat_list_is_404(client, auth_as, member_user):
    auth_as(member_user)
    with patch.object(Notebook, "get", AsyncMock(return_value=FOREIGN_NOTEBOOK)):
        response = client.get("/api/chat/sessions?notebook_id=notebook:a")

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_foreign_notebook_chat_create_is_404(client, auth_as, member_user):
    auth_as(member_user)
    save = AsyncMock()
    with (
        patch.object(Notebook, "get", AsyncMock(return_value=FOREIGN_NOTEBOOK)),
        patch.object(ChatSession, "save", save),
    ):
        response = client.post("/api/chat/sessions", json={"notebook_id": "notebook:a"})

    assert response.status_code == 404
    save.assert_not_awaited()


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/api/chat/sessions/chat_session:a", {}),
        ("put", "/api/chat/sessions/chat_session:a", {"json": {"title": "x"}}),
        (
            "post",
            "/api/chat/execute",
            {
                "json": {
                    "session_id": "chat_session:a",
                    "message": "hello",
                    "context": {},
                }
            },
        ),
        ("delete", "/api/chat/sessions/chat_session:a", {}),
    ],
    ids=["get", "update", "execute", "delete"],
)
def test_foreign_notebook_chat_session_routes_are_404(
    client, auth_as, member_user, method, path, kwargs
):
    auth_as(member_user)
    with patch.object(ChatSession, "get", AsyncMock(return_value=FOREIGN_SESSION)):
        response = getattr(client, method)(path, **kwargs)

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_foreign_chat_session_is_indistinguishable_from_missing(
    client, auth_as, member_user
):
    auth_as(member_user)
    _assert_foreign_matches_missing(
        client,
        lambda: client.get("/api/chat/sessions/chat_session:a"),
        ChatSession,
        FOREIGN_SESSION,
    )


# ---------------------------------------------------------------------------
# Source chat sessions: list/get/messages/delete
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/api/sources/source:a/chat/sessions", {}),
        (
            "post",
            "/api/sources/source:a/chat/sessions",
            {"json": {}},
        ),
    ],
    ids=["list", "create"],
)
def test_foreign_source_chat_routes_are_404(
    client, auth_as, member_user, method, path, kwargs
):
    auth_as(member_user)
    with patch.object(Source, "get", AsyncMock(return_value=FOREIGN_SOURCE)):
        response = getattr(client, method)(path, **kwargs)

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


@pytest.mark.parametrize(
    ("method", "suffix", "kwargs"),
    [
        ("get", "", {}),
        ("put", "", {"json": {"title": "x"}}),
        ("post", "/messages", {"json": {"message": "hello"}}),
        ("delete", "", {}),
    ],
    ids=["get", "update", "messages", "delete"],
)
def test_foreign_source_chat_session_routes_are_404(
    client, auth_as, member_user, method, suffix, kwargs
):
    auth_as(member_user)
    own_source = Source(
        id="source:member", title="Mine", full_text="", owner=member_user.id
    )
    with (
        patch.object(Source, "get", AsyncMock(return_value=own_source)),
        patch.object(ChatSession, "get", AsyncMock(return_value=FOREIGN_SESSION)),
    ):
        path = f"/api/sources/source:member/chat/sessions/chat_session:a{suffix}"
        response = getattr(client, method)(path, **kwargs)

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


# ---------------------------------------------------------------------------
# Podcast episodes: list/get/audio/delete/retry/generate
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("get", "/api/podcasts/episodes/episode:a", {}),
        ("delete", "/api/podcasts/episodes/episode:a", {}),
        ("post", "/api/podcasts/episodes/episode:a/retry", {}),
    ],
    ids=["get", "delete", "retry"],
)
def test_foreign_podcast_episode_routes_are_404(
    client, auth_as, member_user, method, path, kwargs
):
    auth_as(member_user)
    with patch.object(PodcastEpisode, "get", AsyncMock(return_value=FOREIGN_EPISODE)):
        response = getattr(client, method)(path, **kwargs)

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_foreign_podcast_episode_is_indistinguishable_from_missing(
    client, auth_as, member_user
):
    auth_as(member_user)
    _assert_foreign_matches_missing(
        client,
        lambda: client.get("/api/podcasts/episodes/episode:a"),
        PodcastEpisode,
        FOREIGN_EPISODE,
    )


def test_foreign_episode_audio_is_404_even_when_the_file_exists(
    client, auth_as, member_user, tmp_path
):
    """With a real audio file behind it, only the ownership check can 404."""
    auth_as(member_user)
    audio = tmp_path / "episode.mp3"
    audio.write_bytes(b"ID3 private audio")
    foreign_with_audio = PodcastEpisode(
        id="episode:a",
        name="A episode",
        episode_profile={},
        speaker_profile={},
        briefing="secret",
        content="secret",
        audio_file="episode.mp3",
        owner=USER_A.id,
    )

    with (
        patch(
            "api.routers.podcasts.resolve_contained_audio_path",
            return_value=audio,
        ),
        patch.object(PodcastEpisode, "get", AsyncMock(return_value=foreign_with_audio)),
    ):
        foreign = client.get("/api/podcasts/episodes/episode:a/audio")

    with (
        patch(
            "api.routers.podcasts.resolve_contained_audio_path",
            return_value=audio,
        ),
        patch.object(
            PodcastEpisode, "get", AsyncMock(side_effect=NotFoundError("missing"))
        ),
    ):
        missing = client.get("/api/podcasts/episodes/episode:a/audio")

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"]


def test_generate_podcast_from_a_foreign_notebook_is_404(client, auth_as, member_user):
    auth_as(member_user)
    submit = AsyncMock(return_value="command:1")
    payload = {
        "episode_profile": "default",
        "speaker_profile": "default",
        "episode_name": "Episode",
        "content": "text",
        "notebook_id": "notebook:a",
    }
    with (
        patch.object(Notebook, "get", AsyncMock(return_value=FOREIGN_NOTEBOOK)),
        patch.object(PodcastService, "submit_generation_job", submit),
    ):
        foreign = client.post("/api/podcasts/generate", json=payload)

    payload["notebook_id"] = "notebook:missing"
    with (
        patch.object(Notebook, "get", AsyncMock(side_effect=NotFoundError("missing"))),
        patch.object(PodcastService, "submit_generation_job", submit),
    ):
        missing = client.post("/api/podcasts/generate", json=payload)

    assert foreign.status_code == 404
    assert missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"]
    submit.assert_not_awaited()


# ---------------------------------------------------------------------------
# Search and Ask: the scope can never widen past the caller's notebooks
# ---------------------------------------------------------------------------


def test_search_with_a_foreign_explicit_scope_is_404(client, auth_as, member_user):
    auth_as(member_user)
    text_search = AsyncMock()
    with (
        patch(
            "open_notebook.domain.notebook.repo_query", AsyncMock(return_value=[])
        ) as query,
        patch("api.routers.search.text_search", text_search),
    ):
        response = client.post(
            "/api/search",
            json={
                "query": "secret",
                "type": "text",
                "notebook_ids": ["notebook:a"],
            },
        )

    assert response.status_code == 404
    text_search.assert_not_awaited()
    sql, params = _await_args(query).args
    assert "owner = $owner_id" in sql
    assert str(params["owner_id"]) == member_user.id


def test_search_with_an_empty_scope_uses_only_the_callers_notebooks(
    client, auth_as, member_user
):
    auth_as(member_user)
    text_search = AsyncMock(return_value=[])
    with (
        patch(
            "open_notebook.domain.notebook.repo_query",
            AsyncMock(return_value=["notebook:member"]),
        ) as query,
        patch("api.routers.search.text_search", text_search),
    ):
        response = client.post("/api/search", json={"query": "hello", "type": "text"})

    assert response.status_code == 200
    sql, params = _await_args(query).args
    assert "owner = $owner_id" in sql
    assert str(params["owner_id"]) == member_user.id
    # Never falls back to the global corpus: the resolved owned ids are used.
    assert _await_args(text_search).kwargs["notebook_ids"] == ["notebook:member"]


@pytest.mark.parametrize("path", ["/api/search/ask", "/api/search/ask/simple"])
def test_ask_with_a_foreign_scope_is_404(client, auth_as, member_user, path):
    auth_as(member_user)
    model_get = AsyncMock()
    with (
        patch("open_notebook.domain.notebook.repo_query", AsyncMock(return_value=[])),
        patch.object(Model, "get", model_get),
    ):
        response = client.post(
            path, json={**ASK_PAYLOAD, "notebook_ids": ["notebook:a"]}
        )

    assert response.status_code == 404
    model_get.assert_not_awaited()


# ---------------------------------------------------------------------------
# Jobs and research candidates
# ---------------------------------------------------------------------------


def test_foreign_job_status_is_indistinguishable_from_missing(
    client, auth_as, member_user
):
    auth_as(member_user)
    _assert_foreign_job_matches_missing(
        client, lambda: client.get("/api/commands/jobs/command:1")
    )


def test_cancelling_a_foreign_job_is_404(client, auth_as, member_user):
    auth_as(member_user)
    _assert_foreign_job_matches_missing(
        client, lambda: client.delete("/api/commands/jobs/command:1")
    )


def test_job_list_is_scoped_to_the_caller(client, auth_as, member_user):
    auth_as(member_user)
    with patch("api.command_service.repo_query", AsyncMock(return_value=[])) as query:
        assert client.get("/api/commands/jobs").status_code == 200

    sql, params = _await_args(query).args
    assert "args.user_id = $user_id" in sql
    assert params["user_id"] == member_user.id


def test_foreign_podcast_job_status_is_404(client, auth_as, member_user):
    auth_as(member_user)
    _assert_foreign_job_matches_missing(
        client, lambda: client.get("/api/podcasts/jobs/command:1")
    )


def test_foreign_research_candidates_are_indistinguishable_from_missing(
    client, auth_as, member_user
):
    auth_as(member_user)
    _assert_foreign_job_matches_missing(
        client, lambda: client.get("/api/research/candidates/command:1")
    )


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/api/research/search", {"query": "rag", "notebook_id": "notebook:a"}),
        (
            "/api/research/import",
            {
                "notebook_id": "notebook:a",
                "candidate_ids": ["research_candidate:1"],
            },
        ),
    ],
    ids=["search", "import"],
)
def test_research_jobs_with_a_foreign_notebook_are_404(
    client, auth_as, member_user, path, payload
):
    auth_as(member_user)
    submit = AsyncMock(return_value="command:1")
    with (
        patch.object(Notebook, "get", AsyncMock(return_value=FOREIGN_NOTEBOOK)),
        patch.object(CommandService, "submit_command_job", submit),
    ):
        response = client.post(path, json=payload)

    assert response.status_code == 404
    submit.assert_not_awaited()


# ---------------------------------------------------------------------------
# Admin user routes: member 403, admin manages accounts but sees no content
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("get", "/api/users", None),
        (
            "post",
            "/api/users",
            {"username": "bob", "password": "secret-pass", "role": "member"},
        ),
        ("patch", "/api/users/user:a", {"status": "disabled"}),
        ("delete", "/api/users/user:a", None),
        (
            "post",
            "/api/users/user:a/reset-password",
            {"new_password": "new-secret"},
        ),
        ("post", "/api/users/user:a/revoke-sessions", None),
    ],
    ids=["list", "create", "update", "delete", "reset-password", "revoke-sessions"],
)
def test_member_cannot_manage_users(
    client, auth_as, member_user, method, path, payload
):
    auth_as(member_user)
    response = (
        getattr(client, method)(path, json=payload)
        if payload is not None
        else getattr(client, method)(path)
    )
    assert response.status_code == 403


def test_admin_can_list_users(client, auth_as, default_user):
    auth_as(default_user)
    with patch("api.routers.users.User.get_all", AsyncMock(return_value=[])):
        response = client.get("/api/users")

    assert response.status_code == 200


@pytest.mark.parametrize(
    ("path", "model_cls", "foreign_record"),
    [
        ("/api/notebooks/notebook:a", Notebook, FOREIGN_NOTEBOOK),
        ("/api/sources/source:a", Source, FOREIGN_SOURCE),
        ("/api/sources/source:a/status", Source, FOREIGN_SOURCE),
        ("/api/sources/source:a/insights", Source, FOREIGN_SOURCE),
        ("/api/notes/note:a", Note, FOREIGN_NOTE),
        ("/api/insights/source_insight:a", SourceInsight, FOREIGN_INSIGHT),
        ("/api/chat/sessions/chat_session:a", ChatSession, FOREIGN_SESSION),
        ("/api/podcasts/episodes/episode:a", PodcastEpisode, FOREIGN_EPISODE),
    ],
    ids=[
        "notebook",
        "source",
        "source-status",
        "source-insights",
        "note",
        "insight",
        "chat-session",
        "podcast-episode",
    ],
)
def test_admin_gets_no_extra_content_visibility(
    client, auth_as, default_user, path, model_cls, foreign_record
):
    auth_as(default_user)
    with patch.object(model_cls, "get", AsyncMock(return_value=foreign_record)):
        response = client.get(path)

    assert response.status_code == 404
    assert set(response.json()) == {"detail"}


def test_admin_cannot_read_another_users_job(client, auth_as, default_user):
    auth_as(default_user)
    _assert_foreign_job_matches_missing(
        client, lambda: client.get("/api/commands/jobs/command:1")
    )


# ---------------------------------------------------------------------------
# The reads a member genuinely needs stay open; only infra writes are 403
# ---------------------------------------------------------------------------


def test_member_can_read_the_shared_configuration(client, auth_as, member_user):
    auth_as(member_user)
    with (
        patch.object(
            ContentSettings,
            "get_instance",
            AsyncMock(return_value=ContentSettings()),
        ),
        patch.object(Model, "get_all", AsyncMock(return_value=[])),
        patch.object(Transformation, "get_all", AsyncMock(return_value=[])),
        patch.object(EpisodeProfile, "get_all", AsyncMock(return_value=[])),
        patch.object(SpeakerProfile, "get_all", AsyncMock(return_value=[])),
        patch(
            "api.routers.credentials.get_provider_status",
            AsyncMock(return_value={"encryption_configured": True, "source": {}}),
        ),
        patch(
            "api.routers.credentials.svc_get_env_status",
            AsyncMock(return_value={}),
        ),
    ):
        for path in (
            "/api/settings",
            "/api/models",
            "/api/transformations",
            "/api/episode-profiles",
            "/api/speaker-profiles",
            "/api/credentials/status",
            "/api/credentials/env-status",
            "/api/capabilities",
            "/api/languages",
        ):
            assert client.get(path).status_code == 200, path


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("put", "/api/settings", {"auto_delete_files": "no"}),
        (
            "post",
            "/api/models",
            {"name": "m", "provider": "openai", "type": "language"},
        ),
        ("post", "/api/episode-profiles", {"name": "p"}),
        ("post", "/api/speaker-profiles", {"name": "s"}),
        ("post", "/api/embeddings/rebuild", {"mode": "existing"}),
    ],
    ids=["settings", "models", "episode-profiles", "speaker-profiles", "rebuild"],
)
def test_member_write_to_infrastructure_is_403(
    client, auth_as, member_user, method, path, payload
):
    auth_as(member_user)
    response = (
        getattr(client, method)(path, json=payload)
        if payload is not None
        else getattr(client, method)(path)
    )
    assert response.status_code == 403


# ---------------------------------------------------------------------------
# No session at all: 401, not 403 or 404
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/notebooks",
        "/api/sources",
        "/api/notes",
        "/api/podcasts/episodes",
        "/api/settings",
        "/api/commands/jobs",
        "/api/users",
        "/api/research/candidates/command:1",
        "/api/sources/source:a/download",
    ],
)
def test_unauthenticated_access_is_401(client, no_auth_override, path):
    assert client.get(path).status_code == 401


def test_unauthenticated_search_is_401(client, no_auth_override):
    response = client.post("/api/search", json={"query": "hello", "type": "text"})
    assert response.status_code == 401
