"""Integrations endpoints: the web-research MCP orchestrator.

The base URL is a normal setting (``ContentSettings.mcp_orchestrator_url``);
the bearer key is an encrypted ``credential`` (provider ``mcp_orchestrator``).
Both resolve database-first and fall back to the ``MCP_ORCHESTRATOR_*``
environment variables. The key is write-only: the status endpoint only reports
where it comes from.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger

from api.auth import require_admin
from api.credentials_service import require_encryption_key
from api.models import (
    McpConnectionTestResult,
    McpIntegrationStatus,
    McpIntegrationUpdate,
)
from open_notebook.domain.content_settings import ContentSettings
from open_notebook.domain.integrations import (
    delete_mcp_orchestrator_key,
    get_mcp_orchestrator_config,
    get_mcp_orchestrator_status,
    save_mcp_orchestrator_key,
)
from open_notebook.domain.user import User
from open_notebook.exceptions import InvalidInputError, OpenNotebookError
from open_notebook.mcp_client import McpClient
from open_notebook.utils.url_validation import validate_url

router = APIRouter()

_NOT_CONFIGURED = (
    "The web research MCP orchestrator is not configured. Set its URL and key "
    "in Settings → Integrations."
)


async def _status() -> McpIntegrationStatus:
    return McpIntegrationStatus(**await get_mcp_orchestrator_status())


@router.get("/integrations/mcp", response_model=McpIntegrationStatus)
async def get_mcp_integration() -> McpIntegrationStatus:
    """Configuration state of the web-research orchestrator (never the key)."""
    try:
        return await _status()
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error reading MCP integration settings: {e}")
        raise HTTPException(
            status_code=500, detail="Error reading MCP integration settings"
        )


@router.put("/integrations/mcp", response_model=McpIntegrationStatus)
async def update_mcp_integration(
    payload: McpIntegrationUpdate,
    user: User = Depends(require_admin),
) -> McpIntegrationStatus:
    """Save the orchestrator URL and/or key.

    An omitted field is left unchanged. An empty URL or an empty key clears the
    stored value, so the matching environment variable applies again.
    """
    try:
        if payload.url is not None:
            url: Optional[str] = payload.url.strip() or None
            if url:
                try:
                    await validate_url(url, "mcp_orchestrator")
                except ValueError as e:
                    raise InvalidInputError(str(e)) from e
            settings: ContentSettings = await ContentSettings.get_instance()  # type: ignore[assignment]
            settings.mcp_orchestrator_url = url
            await settings.update()

        if payload.api_key is not None:
            if payload.api_key.strip():
                try:
                    require_encryption_key()
                except ValueError as e:
                    raise InvalidInputError(str(e)) from e
                await save_mcp_orchestrator_key(payload.api_key)
            else:
                await delete_mcp_orchestrator_key()

        return await _status()
    except HTTPException:
        raise
    except InvalidInputError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OpenNotebookError:
        raise
    except Exception as e:
        logger.error(f"Error updating MCP integration settings: {e}")
        raise HTTPException(
            status_code=500, detail="Error updating MCP integration settings"
        )


@router.post("/integrations/mcp/test", response_model=McpConnectionTestResult)
async def test_mcp_integration(
    user: User = Depends(require_admin),
) -> McpConnectionTestResult:
    """Run the MCP initialize handshake against the effective configuration."""
    url, key = await get_mcp_orchestrator_config()
    if not url or not key:
        raise HTTPException(status_code=400, detail=_NOT_CONFIGURED)

    client = McpClient(url, key)
    try:
        info = await client.test_connection()
    except OpenNotebookError as e:
        # Typed transport/auth failures are the expected result of a wrong URL
        # or key; report them without failing the request.
        return McpConnectionTestResult(ok=False, error=str(e))
    except Exception as e:
        logger.error(f"Unexpected MCP connection test failure: {e}")
        return McpConnectionTestResult(ok=False, error=str(e))
    finally:
        await client.aclose()

    return McpConnectionTestResult(
        ok=True,
        server_name=info.get("name"),
        server_version=info.get("version"),
        protocol_version=info.get("protocol_version") or None,
    )
