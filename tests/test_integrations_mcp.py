"""Integrations: MCP orchestrator URL/key storage, resolution and test endpoint."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from open_notebook.exceptions import ConfigurationError

ORCHESTRATOR_URL = "http://192.168.1.40:8080"
ENV_URL = "http://orchestrator.internal:7000"
ENV_KEY = "env-secret"


@pytest.fixture
def client():
    """Test client after conftest has cleared auth."""
    from api.main import app

    return TestClient(app)


def _stored_settings(**overrides):
    """A ContentSettings stand-in whose update() keeps assigned values."""
    fields = {
        "default_content_processing_engine_doc": "auto",
        "default_content_processing_engine_url": "auto",
        "default_embedding_option": "ask",
        "auto_delete_files": "yes",
        "docling_ocr": True,
        "docling_formulas": False,
        "docling_vision": False,
        "docling_vision_url": None,
        "docling_vision_model": None,
        "docling_vision_prompt": None,
        "mcp_orchestrator_url": None,
        "youtube_preferred_languages": ["en"],
    }
    settings = SimpleNamespace(**{**fields, **overrides})
    settings.update = AsyncMock(return_value=settings)
    return settings


# --------------------------------------------------------------------------- #
# Settings round-trip
# --------------------------------------------------------------------------- #


class TestOrchestratorUrlSetting:
    def test_get_returns_the_orchestrator_url(self, client):
        settings = _stored_settings(mcp_orchestrator_url=ORCHESTRATOR_URL)
        with patch(
            "api.routers.settings.ContentSettings.get_instance",
            new=AsyncMock(return_value=settings),
        ):
            response = client.get("/api/settings")

        assert response.status_code == 200
        assert response.json()["mcp_orchestrator_url"] == ORCHESTRATOR_URL

    def test_put_stores_a_trimmed_url(self, client):
        settings = _stored_settings()
        with patch(
            "api.routers.settings.ContentSettings.get_instance",
            new=AsyncMock(return_value=settings),
        ):
            response = client.put(
                "/api/settings", json={"mcp_orchestrator_url": f"  {ORCHESTRATOR_URL} "}
            )

        assert response.status_code == 200
        settings.update.assert_awaited_once()
        assert settings.mcp_orchestrator_url == ORCHESTRATOR_URL
        assert response.json()["mcp_orchestrator_url"] == ORCHESTRATOR_URL

    def test_empty_url_clears_it_so_the_environment_applies(self, client):
        settings = _stored_settings(mcp_orchestrator_url=ORCHESTRATOR_URL)
        with patch(
            "api.routers.settings.ContentSettings.get_instance",
            new=AsyncMock(return_value=settings),
        ):
            response = client.put("/api/settings", json={"mcp_orchestrator_url": " "})

        assert response.status_code == 200
        assert settings.mcp_orchestrator_url is None

    def test_bad_scheme_is_rejected(self, client):
        settings = _stored_settings()
        with patch(
            "api.routers.settings.ContentSettings.get_instance",
            new=AsyncMock(return_value=settings),
        ):
            response = client.put(
                "/api/settings", json={"mcp_orchestrator_url": "ftp://orchestrator"}
            )

        assert response.status_code == 400
        settings.update.assert_not_awaited()


# --------------------------------------------------------------------------- #
# Resolution: database first, environment fallback
# --------------------------------------------------------------------------- #


class TestResolution:
    @pytest.mark.asyncio
    async def test_database_values_win_over_environment(self, monkeypatch):
        from open_notebook.domain import integrations

        settings = _stored_settings(mcp_orchestrator_url=ORCHESTRATOR_URL)
        monkeypatch.setattr(
            integrations.ContentSettings,
            "get_instance",
            AsyncMock(return_value=settings),
        )
        monkeypatch.setattr(integrations, "MCP_ORCHESTRATOR_URL", ENV_URL)
        monkeypatch.setattr(integrations, "MCP_ORCHESTRATOR_KEY", ENV_KEY)
        monkeypatch.setattr(
            integrations,
            "_mcp_credentials",
            AsyncMock(return_value=[SimpleNamespace(api_key=SecretStr("db-secret"))]),
        )

        url, key = await integrations.get_mcp_orchestrator_config()

        assert (url, key) == (ORCHESTRATOR_URL, "db-secret")

    @pytest.mark.asyncio
    async def test_environment_applies_when_nothing_is_stored(self, monkeypatch):
        from open_notebook.domain import integrations

        settings = _stored_settings()
        monkeypatch.setattr(
            integrations.ContentSettings,
            "get_instance",
            AsyncMock(return_value=settings),
        )
        monkeypatch.setattr(integrations, "MCP_ORCHESTRATOR_URL", ENV_URL)
        monkeypatch.setattr(integrations, "MCP_ORCHESTRATOR_KEY", ENV_KEY)
        monkeypatch.setattr(
            integrations, "_mcp_credentials", AsyncMock(return_value=[])
        )

        status = await integrations.get_mcp_orchestrator_status()

        assert status["url_source"] == "environment"
        assert status["key_source"] == "environment"
        assert status["effective_url"] == ENV_URL
        assert status["ready"] is True

    @pytest.mark.asyncio
    async def test_nothing_configured_is_not_ready(self, monkeypatch):
        from open_notebook.domain import integrations

        settings = _stored_settings()
        monkeypatch.setattr(
            integrations.ContentSettings,
            "get_instance",
            AsyncMock(return_value=settings),
        )
        monkeypatch.setattr(integrations, "MCP_ORCHESTRATOR_URL", "")
        monkeypatch.setattr(integrations, "MCP_ORCHESTRATOR_KEY", "")
        monkeypatch.setattr(
            integrations, "_mcp_credentials", AsyncMock(return_value=[])
        )

        status = await integrations.get_mcp_orchestrator_status()

        assert status["ready"] is False
        assert status["url_source"] == "none"
        assert status["key_source"] == "none"


# --------------------------------------------------------------------------- #
# API: /api/integrations/mcp
# --------------------------------------------------------------------------- #


def _status_payload(**overrides):
    payload = {
        "url": ORCHESTRATOR_URL,
        "url_source": "database",
        "effective_url": ORCHESTRATOR_URL,
        "key_configured": True,
        "key_source": "database",
        "ready": True,
    }
    payload.update(overrides)
    return payload


class TestIntegrationsEndpoint:
    def test_get_returns_status_without_the_key(self, client):
        with patch(
            "api.routers.integrations.get_mcp_orchestrator_status",
            new=AsyncMock(return_value=_status_payload()),
        ):
            response = client.get("/api/integrations/mcp")

        assert response.status_code == 200
        body = response.json()
        assert body["ready"] is True
        assert "api_key" not in body
        assert "db-secret" not in response.text

    def test_put_stores_url_and_key(self, client):
        settings = _stored_settings()
        save_key = AsyncMock()
        with (
            patch(
                "api.routers.integrations.ContentSettings.get_instance",
                new=AsyncMock(return_value=settings),
            ),
            patch("api.routers.integrations.save_mcp_orchestrator_key", new=save_key),
            patch("api.routers.integrations.require_encryption_key"),
            patch(
                "api.routers.integrations.get_mcp_orchestrator_status",
                new=AsyncMock(return_value=_status_payload()),
            ),
        ):
            response = client.put(
                "/api/integrations/mcp",
                json={"url": f" {ORCHESTRATOR_URL} ", "api_key": " new-secret "},
            )

        assert response.status_code == 200
        settings.update.assert_awaited_once()
        assert settings.mcp_orchestrator_url == ORCHESTRATOR_URL
        save_key.assert_awaited_once()

    def test_put_with_an_empty_key_removes_the_stored_one(self, client):
        delete_key = AsyncMock()
        with (
            patch(
                "api.routers.integrations.delete_mcp_orchestrator_key",
                new=delete_key,
            ),
            patch(
                "api.routers.integrations.get_mcp_orchestrator_status",
                new=AsyncMock(
                    return_value=_status_payload(
                        url=None, url_source="none", key_source="none", ready=False
                    )
                ),
            ),
        ):
            response = client.put("/api/integrations/mcp", json={"api_key": ""})

        assert response.status_code == 200
        delete_key.assert_awaited_once()

    def test_put_rejects_a_key_without_an_encryption_key(self, client):
        with (
            patch(
                "api.routers.integrations.require_encryption_key",
                side_effect=ValueError("OPEN_NOTEBOOK_ENCRYPTION_KEY is not set"),
            ),
        ):
            response = client.put("/api/integrations/mcp", json={"api_key": "k"})

        assert response.status_code == 400
        assert "OPEN_NOTEBOOK_ENCRYPTION_KEY" in response.json()["detail"]


class _InitializeHandler:
    """MockTransport handler for the MCP initialize handshake."""

    def __init__(self, status: int = 200) -> None:
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        payload = httpx.Response(200, content=b"{}")
        import json

        body = json.loads(request.content or b"{}")
        if body.get("method") == "initialize":
            if self.status != 200:
                return httpx.Response(self.status, json={"error": "unauthorized"})
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "session-1"},
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "serverInfo": {"name": "mcp-orchestrator", "version": "0.1.0"},
                    },
                },
            )
        return payload


class TestConnectionTest:
    def test_reports_the_server_identity(self, client):
        from open_notebook.mcp_client import McpClient

        handler = _InitializeHandler()
        original = McpClient

        def _client(url, key):
            return original(url, key, transport=httpx.MockTransport(handler))

        with (
            patch(
                "api.routers.integrations.get_mcp_orchestrator_config",
                new=AsyncMock(return_value=(ORCHESTRATOR_URL, "secret")),
            ),
            patch("api.routers.integrations.McpClient", new=_client),
        ):
            response = client.post("/api/integrations/mcp/test")

        assert response.status_code == 200
        body = response.json()
        assert body["ok"] is True
        assert body["server_name"] == "mcp-orchestrator"
        assert body["server_version"] == "0.1.0"

    def test_wrong_key_is_reported_not_raised(self, client):
        from open_notebook.mcp_client import McpClient

        handler = _InitializeHandler(status=401)
        original = McpClient

        def _client(url, key):
            return original(url, key, transport=httpx.MockTransport(handler))

        with (
            patch(
                "api.routers.integrations.get_mcp_orchestrator_config",
                new=AsyncMock(return_value=(ORCHESTRATOR_URL, "wrong")),
            ),
            patch("api.routers.integrations.McpClient", new=_client),
        ):
            response = client.post("/api/integrations/mcp/test")

        assert response.status_code == 200
        assert response.json()["ok"] is False
        assert response.json()["error"]

    def test_unconfigured_answers_400(self, client):
        with patch(
            "api.routers.integrations.get_mcp_orchestrator_config",
            new=AsyncMock(return_value=("", "")),
        ):
            response = client.post("/api/integrations/mcp/test")

        assert response.status_code == 400
        assert "Settings" in response.json()["detail"]


# --------------------------------------------------------------------------- #
# Guards and worker resolution
# --------------------------------------------------------------------------- #


class TestResearchGuard:
    def test_search_is_rejected_when_unconfigured(self, client):
        with (
            patch(
                "api.routers.research.get_owned_or_404",
                new=AsyncMock(return_value=object()),
            ),
            patch(
                "api.routers.research.get_mcp_orchestrator_config",
                new=AsyncMock(return_value=("", "")),
            ),
        ):
            response = client.post(
                "/api/research/search",
                json={"query": "kubernetes", "notebook_id": "notebook:test"},
            )

        assert response.status_code == 400
        assert "Integrations" in response.json()["detail"]

    def test_search_is_queued_when_configured(self, client):
        with (
            patch(
                "api.routers.research.get_owned_or_404",
                new=AsyncMock(return_value=object()),
            ),
            patch(
                "api.routers.research.get_mcp_orchestrator_config",
                new=AsyncMock(return_value=(ORCHESTRATOR_URL, "secret")),
            ),
            patch(
                "api.routers.research.CommandService.submit_command_job",
                new=AsyncMock(return_value="command:job-1"),
            ),
        ):
            response = client.post(
                "/api/research/search",
                json={"query": "kubernetes", "notebook_id": "notebook:test"},
            )

        assert response.status_code == 201
        assert response.json()["job_id"] == "command:job-1"


class TestWorkerClient:
    @pytest.mark.asyncio
    async def test_uses_the_resolved_configuration(self, monkeypatch):
        from commands import research_commands

        monkeypatch.setattr(
            research_commands,
            "get_mcp_orchestrator_config",
            AsyncMock(return_value=(ORCHESTRATOR_URL, "worker-secret")),
        )

        client = await research_commands._build_mcp_client()

        assert client.base_url == ORCHESTRATOR_URL
        assert client.auth_key == "worker-secret"

    @pytest.mark.asyncio
    async def test_unconfigured_worker_fails_before_calling_out(self, monkeypatch):
        from commands import research_commands

        monkeypatch.setattr(
            research_commands,
            "get_mcp_orchestrator_config",
            AsyncMock(return_value=("", "")),
        )

        with pytest.raises(ConfigurationError):
            await research_commands._build_mcp_client()


class TestIntegrationAuthorization:
    def test_member_can_read_the_status(self, client, auth_as, member_user):
        auth_as(member_user)
        status = {
            "url": None,
            "url_source": "none",
            "effective_url": "",
            "key_configured": False,
            "key_source": "none",
            "ready": False,
        }
        with patch(
            "api.routers.integrations.get_mcp_orchestrator_status",
            new=AsyncMock(return_value=status),
        ):
            response = client.get("/api/integrations/mcp")

        assert response.status_code == 200
        assert response.json()["ready"] is False

    def test_member_cannot_update_or_test(self, client, auth_as, member_user):
        auth_as(member_user)

        assert (
            client.put(
                "/api/integrations/mcp", json={"url": "http://example.test"}
            ).status_code
            == 403
        )
        assert client.post("/api/integrations/mcp/test").status_code == 403
