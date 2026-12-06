from unittest.mock import AsyncMock, patch

import pytest

from api.routers import config


@pytest.fixture(autouse=True)
def reset_version_cache():
    config._version_cache.update(
        latest_version=None,
        has_update=False,
        timestamp=0,
        check_failed=False,
    )
    yield
    config._version_cache.update(
        latest_version=None,
        has_update=False,
        timestamp=0,
        check_failed=False,
    )


@pytest.mark.asyncio
@patch("api.routers.config.get_version_from_github_async", new_callable=AsyncMock)
async def test_latest_version_comes_from_the_house_fork(mock_version):
    mock_version.return_value = "1.17.0"

    latest, has_update = await config.get_latest_version_cached("1.16.0")

    mock_version.assert_awaited_once_with(
        "https://github.com/sudebaker/open-notebook", "main"
    )
    assert latest == "1.17.0"
    assert has_update is True
