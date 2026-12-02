"""Startup warnings for unsafe default security configuration."""

from unittest.mock import AsyncMock

import pytest

from api import main as api_main
from open_notebook.utils.encryption import DEFAULT_ENCRYPTION_KEY


@pytest.mark.asyncio
async def test_lifespan_warns_for_public_encryption_key(monkeypatch):
    values = {
        "OPEN_NOTEBOOK_ENCRYPTION_KEY": DEFAULT_ENCRYPTION_KEY,
    }
    monkeypatch.setattr(api_main, "get_secret_from_env", values.get)
    monkeypatch.setattr(api_main, "_run_database_migrations", AsyncMock())
    monkeypatch.setattr(api_main, "initialize_first_run", AsyncMock())
    warnings: list[str] = []
    monkeypatch.setattr(api_main.logger, "warning", warnings.append)

    async with api_main.lifespan(None):  # type: ignore[arg-type]
        pass

    assert any("public example value" in message for message in warnings)


@pytest.mark.asyncio
async def test_lifespan_does_not_warn_for_file_loaded_encryption_key(
    monkeypatch, tmp_path
):
    key_file = tmp_path / "encryption-key"
    key_file.write_text("private-test-key")
    monkeypatch.delenv("OPEN_NOTEBOOK_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("OPEN_NOTEBOOK_ENCRYPTION_KEY_FILE", str(key_file))
    monkeypatch.setattr(api_main, "_run_database_migrations", AsyncMock())
    monkeypatch.setattr(api_main, "initialize_first_run", AsyncMock())
    warnings: list[str] = []
    monkeypatch.setattr(api_main.logger, "warning", warnings.append)

    async with api_main.lifespan(None):  # type: ignore[arg-type]
        pass

    assert not any("OPEN_NOTEBOOK_ENCRYPTION_KEY" in message for message in warnings)
