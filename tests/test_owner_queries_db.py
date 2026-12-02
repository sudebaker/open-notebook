"""Real-database proofs for the hand-written owner queries.

Four query shapes were previously asserted only as SQL text. Each test creates
rows for two accounts and proves that the query returns only the caller's rows:

* duplicate detection's grouped ``owner = $owner AND (… OR …)`` predicate;
* chat session listings that filter by ``chat_session.owner``;
* research candidate filtering by id set plus owner;
* podcast episode listings (the per-owner episode set/count).

Skipped unless ``SURREAL_URL`` points at a live SurrealDB.
"""

import os
import uuid

import pytest

from api.podcast_service import PodcastService
from api.routers.chat import get_sessions
from api.routers.sources import find_duplicate_sources
from open_notebook.domain.notebook import ChatSession, Notebook, Source
from open_notebook.domain.research import ResearchCandidate
from open_notebook.domain.user import User
from open_notebook.podcasts.models import PodcastEpisode

_REQUIRES_REAL_DB = pytest.mark.skipif(
    not os.getenv("SURREAL_URL"),
    reason="requires a real SurrealDB (SURREAL_URL)",
)


def _user(prefix: str) -> User:
    # Record ids without punctuation: ``str(RecordID)`` wraps a key containing
    # a hyphen in angle brackets, which the ownership string compare does not
    # normalise.
    suffix = uuid.uuid4().hex[:10]
    return User(
        id=f"user:{prefix.replace('-', '')}{suffix}",
        username=f"{prefix}-{suffix}",
        password_hash="x",
        role="member",
        status="active",
    )


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_duplicate_detection_only_matches_the_callers_sources():
    owner_a, owner_b = _user("dup-a"), _user("dup-b")
    shared_text = f"identical body {uuid.uuid4().hex}"
    shared_title = f"Same title {uuid.uuid4().hex}"
    source_a = Source(title=shared_title, full_text=shared_text, owner=owner_a.id)
    source_b = Source(title=shared_title, full_text=shared_text, owner=owner_b.id)
    await source_a.save()
    await source_b.save()
    try:
        a_hits = await find_duplicate_sources(
            source_type="text",
            content=shared_text,
            title=shared_title,
            owner_id=owner_a.id,
        )
        b_hits = await find_duplicate_sources(
            source_type="text",
            content=shared_text,
            title=shared_title,
            owner_id=owner_b.id,
        )

        assert [str(hit.id) for hit in a_hits] == [str(source_a.id)]
        assert [str(hit.id) for hit in b_hits] == [str(source_b.id)]
    finally:
        await source_a.delete()
        await source_b.delete()


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_chat_sessions_listing_only_returns_the_callers_sessions(monkeypatch):
    owner_a, owner_b = _user("chat-a"), _user("chat-b")
    notebook = Notebook(
        name="shared notebook fixture", description="", owner=owner_a.id
    )
    session_a = ChatSession(title="mine", owner=owner_a.id)
    session_b = ChatSession(title="theirs", owner=owner_b.id)
    await notebook.save()
    await session_a.save()
    await session_b.save()
    try:
        # Relate both rows to the same notebook so only the owner filter can
        # separate them; a query that merely follows the relation would leak.
        await session_a.relate_to_notebook(str(notebook.id))
        await session_b.relate_to_notebook(str(notebook.id))

        async def no_messages(_graph, _session_id):
            return 0

        monkeypatch.setattr("api.routers.chat.get_session_message_count", no_messages)

        listed = await get_sessions(str(notebook.id), current_user=owner_a)

        assert [row.id for row in listed] == [str(session_a.id)]
        assert all(row.id != str(session_b.id) for row in listed)
    finally:
        await session_a.delete()
        await session_b.delete()
        await notebook.delete()


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_research_candidates_only_returns_the_callers_rows():
    owner_a, owner_b = _user("research-a"), _user("research-b")
    session_id = f"research-{uuid.uuid4().hex}"
    candidate_a = ResearchCandidate(
        session_id=session_id,
        url=f"https://a.example/{uuid.uuid4().hex}",
        title="mine",
        domain="a.example",
        owner=owner_a.id,
    )
    candidate_b = ResearchCandidate(
        session_id=session_id,
        url=f"https://b.example/{uuid.uuid4().hex}",
        title="theirs",
        domain="b.example",
        owner=owner_b.id,
    )
    await candidate_a.save()
    await candidate_b.save()
    try:
        ids = [str(candidate_a.id), str(candidate_b.id)]
        a_rows = await ResearchCandidate.get_by_ids(ids, owner_id=owner_a.id)
        b_rows = await ResearchCandidate.get_by_ids(ids, owner_id=owner_b.id)

        assert [str(row.id) for row in a_rows] == [str(candidate_a.id)]
        assert [str(row.id) for row in b_rows] == [str(candidate_b.id)]
    finally:
        await candidate_a.delete()
        await candidate_b.delete()


@_REQUIRES_REAL_DB
@pytest.mark.asyncio
async def test_podcast_episode_listing_counts_only_the_callers_rows():
    owner_a, owner_b = _user("podcast-a"), _user("podcast-b")
    episode_a = PodcastEpisode(
        name="mine",
        episode_profile={},
        speaker_profile={},
        briefing="mine",
        content="mine",
        owner=owner_a.id,
    )
    episode_b = PodcastEpisode(
        name="theirs",
        episode_profile={},
        speaker_profile={},
        briefing="theirs",
        content="theirs",
        owner=owner_b.id,
    )
    await episode_a.save()
    await episode_b.save()
    try:
        listed_a = await PodcastService.list_episodes(owner_a.id or "")
        listed_b = await PodcastService.list_episodes(owner_b.id or "")

        assert [str(episode.id) for episode in listed_a] == [str(episode_a.id)]
        assert [str(episode.id) for episode in listed_b] == [str(episode_b.id)]
        assert len(listed_a) == 1
        assert len(listed_b) == 1
    finally:
        await episode_a.delete()
        await episode_b.delete()
