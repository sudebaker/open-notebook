"""Integration settings: the web-research MCP orchestrator.

The effective configuration resolves the database first and falls back to the
``MCP_ORCHESTRATOR_*`` environment variables:

- the base URL lives in the ``ContentSettings`` record (settings are stored
  unencrypted, and a URL is not a secret);
- the bearer key lives as a ``credential`` record with provider
  ``mcp_orchestrator``, so it is encrypted at rest (ADR-009) and never returned
  by the API.

Reads must happen per use, not at import time: the worker resolves the
configuration for every job so a change in Settings applies to the next job
without a restart.
"""

from typing import Any, Dict, List, Optional, Tuple

from loguru import logger
from pydantic import SecretStr

from open_notebook.config import MCP_ORCHESTRATOR_KEY, MCP_ORCHESTRATOR_URL
from open_notebook.domain.content_settings import ContentSettings
from open_notebook.domain.credential import Credential

#: Pseudo-provider that marks the credential holding the orchestrator key. It is
#: deliberately not a model provider: no modality, no models to discover.
MCP_ORCHESTRATOR_PROVIDER = "mcp_orchestrator"
MCP_ORCHESTRATOR_CREDENTIAL_NAME = "MCP orchestrator"


def _clean(value: Optional[str]) -> str:
    return (value or "").strip()


async def _mcp_credentials() -> List[Credential]:
    return await Credential.get_by_provider(MCP_ORCHESTRATOR_PROVIDER)


async def get_mcp_orchestrator_url() -> str:
    """Effective base URL: the stored setting, else ``MCP_ORCHESTRATOR_URL``."""
    settings: ContentSettings = await ContentSettings.get_instance()  # type: ignore[assignment]
    return _clean(settings.mcp_orchestrator_url) or _clean(MCP_ORCHESTRATOR_URL)


async def get_mcp_orchestrator_key() -> str:
    """Effective bearer key: the stored credential, else ``MCP_ORCHESTRATOR_KEY``."""
    for credential in await _mcp_credentials():
        if not credential.api_key:
            continue
        raw = credential.api_key
        value = raw.get_secret_value() if isinstance(raw, SecretStr) else str(raw)
        if _clean(value):
            return _clean(value)
    return _clean(MCP_ORCHESTRATOR_KEY)


async def get_mcp_orchestrator_config() -> Tuple[str, str]:
    """Return ``(url, key)``, each resolved database-first with env fallback."""
    return await get_mcp_orchestrator_url(), await get_mcp_orchestrator_key()


async def get_mcp_orchestrator_status() -> Dict[str, Any]:
    """Configuration state for the settings UI. Never returns the key itself."""
    settings: ContentSettings = await ContentSettings.get_instance()  # type: ignore[assignment]
    stored_url = _clean(settings.mcp_orchestrator_url)
    effective_url = stored_url or _clean(MCP_ORCHESTRATOR_URL)

    key_from_database = any(
        _clean(
            credential.api_key.get_secret_value()
            if isinstance(credential.api_key, SecretStr)
            else str(credential.api_key or "")
        )
        for credential in await _mcp_credentials()
    )
    key_from_environment = bool(_clean(MCP_ORCHESTRATOR_KEY))

    return {
        "url": stored_url or None,
        "url_source": (
            "database"
            if stored_url
            else ("environment" if _clean(MCP_ORCHESTRATOR_URL) else "none")
        ),
        "effective_url": effective_url,
        "key_configured": key_from_database or key_from_environment,
        "key_source": (
            "database"
            if key_from_database
            else ("environment" if key_from_environment else "none")
        ),
        "ready": bool(effective_url and (key_from_database or key_from_environment)),
    }


async def save_mcp_orchestrator_key(api_key: str) -> None:
    """Store (or replace) the orchestrator key as an encrypted credential."""
    value = _clean(api_key)
    if not value:
        raise ValueError("The orchestrator key cannot be empty")

    credentials = await _mcp_credentials()
    if credentials:
        credential = credentials[0]
        credential.api_key = SecretStr(value)
        await credential.save()
        logger.info("MCP orchestrator key updated")
        return

    credential = Credential(
        name=MCP_ORCHESTRATOR_CREDENTIAL_NAME,
        provider=MCP_ORCHESTRATOR_PROVIDER,
        modalities=[],
        api_key=SecretStr(value),
    )
    await credential.save()
    logger.info("MCP orchestrator key stored")


async def delete_mcp_orchestrator_key() -> None:
    """Remove the stored key so ``MCP_ORCHESTRATOR_KEY`` applies again."""
    for credential in await _mcp_credentials():
        await credential.delete()
    logger.info("MCP orchestrator key removed")
