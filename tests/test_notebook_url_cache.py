"""Unit tests for the per-notebook seen-URL cache helpers.

``repo_query`` is faked at the domain module seam: these tests pin the
normalization/dedupe decisions without a database.
"""

from typing import Any
from unittest.mock import AsyncMock

import pytest

from open_notebook.domain import notebook_url
from open_notebook.domain.base import ObjectModel
from open_notebook.domain.notebook import Asset, Notebook, Source


@pytest.mark.asyncio
async def test_load_normalizes_rows(monkeypatch) -> None:
    async def fake_query(sql: str, params: dict) -> list:
        assert "FROM notebook_url" in sql
        return [
            {
                "id": "notebook_url:1",
                "url": "https://A.example/x/",
                "status": "fetched",
            }
        ]

    monkeypatch.setattr(notebook_url, "repo_query", fake_query)
    rows = await notebook_url.load_notebook_urls("notebook:1")
    assert list(rows) == ["https://a.example/x"]
    assert rows["https://a.example/x"]["status"] == "fetched"


@pytest.mark.asyncio
async def test_load_fails_open(monkeypatch) -> None:
    async def broken_query(*args: Any, **kwargs: Any) -> list:
        raise RuntimeError("db down")

    monkeypatch.setattr(notebook_url, "repo_query", broken_query)
    assert await notebook_url.load_notebook_urls("notebook:1") == {}


@pytest.mark.asyncio
async def test_record_updates_a_normalized_match(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    async def fake_query(sql: str, params: dict) -> list:
        calls.append((sql, params))
        return []

    monkeypatch.setattr(notebook_url, "repo_query", fake_query)
    known = {
        "https://a.example/x": {
            "id": "notebook_url:1",
            "url": "https://a.example/x",
            "status": "fetched",
        }
    }

    await notebook_url.record_notebook_urls(
        "notebook:1",
        [("https://A.example/x/", "imported", "source:1")],
        known=known,
    )

    assert calls[0][0].startswith("UPDATE $id")
    assert calls[0][1]["status"] == "imported"
    assert known["https://a.example/x"]["status"] == "imported"


@pytest.mark.asyncio
async def test_record_creates_an_unknown_url_and_swallows_errors(monkeypatch) -> None:
    calls: list[str] = []

    async def fake_query(sql: str, params: dict) -> list:
        calls.append(sql)
        if sql.startswith("CREATE"):
            raise RuntimeError("write down")
        return []

    monkeypatch.setattr(notebook_url, "repo_query", fake_query)

    await notebook_url.record_notebook_urls(
        "notebook:1", [("https://new.example/x", "failed", None)]
    )

    assert any(call.startswith("CREATE notebook_url") for call in calls)


@pytest.mark.asyncio
async def test_delete_is_strict(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    async def fake_query(sql: str, params: dict) -> list:
        calls.append((sql, params))
        return []

    monkeypatch.setattr(notebook_url, "repo_query", fake_query)

    await notebook_url.delete_notebook_urls("notebook:1")

    assert calls[0][0].startswith("DELETE notebook_url WHERE notebook")


@pytest.mark.asyncio
async def test_linking_a_link_source_records_it(monkeypatch) -> None:
    recorded: list[tuple[str, list]] = []

    async def fake_record(
        notebook_id: str, entries: list, *, known: Any = None
    ) -> None:
        recorded.append((notebook_id, list(entries)))

    monkeypatch.setattr(
        "open_notebook.domain.notebook.record_notebook_urls", fake_record
    )
    monkeypatch.setattr(Notebook, "get", AsyncMock(return_value=object()))
    monkeypatch.setattr(Source, "relate", AsyncMock(return_value="reference:1"))
    source = Source(
        id="source:1",
        title="t",
        asset=Asset(url="https://a.example/x"),
        owner="user:1",
    )

    await source.add_to_notebook("notebook:1")

    assert recorded == [
        ("notebook:1", [("https://a.example/x", "imported", "source:1")])
    ]


@pytest.mark.asyncio
async def test_notebook_delete_drops_its_url_cache(monkeypatch) -> None:
    deleted: list[str] = []

    async def fake_delete(notebook_id: str) -> None:
        deleted.append(notebook_id)

    monkeypatch.setattr(
        "open_notebook.domain.notebook.delete_notebook_urls", fake_delete
    )
    monkeypatch.setattr(Notebook, "get_notes", AsyncMock(return_value=[]))
    monkeypatch.setattr(Notebook, "get_chat_sessions", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        "open_notebook.domain.notebook.repo_query", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(ObjectModel, "delete", AsyncMock(return_value=True))

    await Notebook(id="notebook:1", name="n", description="d").delete()

    assert deleted == ["notebook:1"]
