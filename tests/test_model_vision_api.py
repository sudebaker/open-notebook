from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


@pytest.mark.asyncio
@patch("api.routers.models.Model.get_all", new_callable=AsyncMock)
async def test_model_response_exposes_supports_vision(mock_get_all, client):
    from open_notebook.ai.models import Model

    mock_get_all.return_value = [
        Model(
            id="model:vision",
            name="gpt-4o",
            provider="openai",
            type="language",
            supports_vision=True,
        )
    ]

    response = client.get("/api/models")
    assert response.status_code == 200
    assert response.json()[0]["supports_vision"] is True


@pytest.mark.asyncio
@patch("api.routers.models.Model.save", new_callable=AsyncMock)
@patch("api.routers.models.Model.get", new_callable=AsyncMock)
async def test_patch_model_toggles_vision(mock_get, mock_save, client):
    from open_notebook.ai.models import Model

    model = Model(
        id="model:vision",
        name="gpt-4o",
        provider="openai",
        type="language",
        supports_vision=False,
    )
    mock_get.return_value = model

    response = client.patch(
        "/api/models/model:vision", json={"supports_vision": True}
    )
    assert response.status_code == 200
    assert response.json()["supports_vision"] is True
    mock_save.assert_awaited_once()


@pytest.mark.asyncio
@patch("api.routers.models.DefaultModels.update", new_callable=AsyncMock)
@patch("api.routers.models.DefaultModels.get_instance", new_callable=AsyncMock)
async def test_default_vision_model_round_trips(mock_get, mock_update, client):
    from open_notebook.ai.models import DefaultModels

    mock_get.return_value = DefaultModels(default_vision_model=None)

    response = client.put(
        "/api/models/defaults", json={"default_vision_model": "model:vision"}
    )
    assert response.status_code == 200
    assert response.json()["default_vision_model"] == "model:vision"
