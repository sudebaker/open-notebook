"""Administrators alone may change the installation's infrastructure.

Models, provider credentials, application settings, transformations and the
episode/speaker profiles configure the whole deployment, so a member writing
them is refused with 403. Reads the product still needs (model pickers,
transformation execution, capabilities, languages) stay open to members, and
an unauthenticated caller keeps getting 401 rather than 403.
"""

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.ai.models import Model
from open_notebook.domain.content_settings import ContentSettings
from open_notebook.domain.transformation import Transformation
from open_notebook.podcasts.models import EpisodeProfile, SpeakerProfile


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        (
            "post",
            "/api/models",
            {"name": "m", "provider": "openai", "type": "language"},
        ),
        ("delete", "/api/models/model:1", None),
        ("put", "/api/models/defaults", {}),
        ("post", "/api/models/auto-assign", None),
        ("post", "/api/transformations", {"name": "t", "title": "T", "prompt": "p"}),
        ("delete", "/api/transformations/transformation:1", None),
        ("put", "/api/settings", {"auto_delete_files": "no"}),
        (
            "post",
            "/api/credentials",
            {"name": "c", "provider": "openai", "api_key": "k"},
        ),
        ("post", "/api/episode-profiles", {"name": "p"}),
        ("post", "/api/speaker-profiles", {"name": "s"}),
        ("post", "/api/embeddings/rebuild", {"mode": "existing"}),
    ],
)
def test_member_cannot_write_infrastructure(
    client, auth_as, member_user, method, path, payload
):
    auth_as(member_user)
    response = (
        getattr(client, method)(path, json=payload)
        if payload is not None
        else getattr(client, method)(path)
    )
    assert response.status_code == 403


def test_member_can_read_models_and_transformations(client, auth_as, member_user):
    auth_as(member_user)
    with (
        patch.object(Model, "get_all", AsyncMock(return_value=[])),
        patch.object(Transformation, "get_all", AsyncMock(return_value=[])),
    ):
        assert client.get("/api/models").status_code == 200
        assert client.get("/api/transformations").status_code == 200
    assert client.get("/api/capabilities").status_code == 200
    assert client.get("/api/languages").status_code == 200


def test_member_can_read_settings_and_podcast_profiles(client, auth_as, member_user):
    """The source dialog reads settings and the podcast dialog reads profiles."""
    auth_as(member_user)
    with (
        patch.object(
            ContentSettings,
            "get_instance",
            AsyncMock(return_value=ContentSettings()),
        ),
        patch.object(EpisodeProfile, "get_all", AsyncMock(return_value=[])),
        patch.object(SpeakerProfile, "get_all", AsyncMock(return_value=[])),
    ):
        assert client.get("/api/settings").status_code == 200
        assert client.get("/api/episode-profiles").status_code == 200
        assert client.get("/api/speaker-profiles").status_code == 200


def test_member_can_read_credential_status_for_the_setup_banner(
    client, auth_as, member_user
):
    auth_as(member_user)
    with (
        patch(
            "api.routers.credentials.get_provider_status",
            AsyncMock(return_value={"encryption_configured": True, "source": {}}),
        ),
        patch(
            "api.routers.credentials.svc_get_env_status",
            AsyncMock(return_value={}),
        ),
    ):
        assert client.get("/api/credentials/status").status_code == 200
        assert client.get("/api/credentials/env-status").status_code == 200


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        (
            "post",
            "/api/models",
            {"name": "m", "provider": "openai", "type": "language"},
        ),
        ("put", "/api/settings", {"auto_delete_files": "no"}),
        ("post", "/api/embeddings/rebuild", {"mode": "existing"}),
    ],
)
def test_unauthenticated_write_infrastructure_is_401(
    client, no_auth_override, method, path, payload
):
    response = getattr(client, method)(path, json=payload)
    assert response.status_code == 401


def test_admin_can_write_models(client, default_user):
    with (
        patch(
            "open_notebook.database.repository.repo_query", AsyncMock(return_value=[])
        ),
        patch.object(Model, "save", AsyncMock()),
    ):
        response = client.post(
            "/api/models",
            json={"name": "m", "provider": "openai", "type": "language"},
        )
    assert response.status_code == 200
