from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from open_notebook.domain.notebook import ChatSession


@pytest.fixture
def client():
    from api.main import app

    return TestClient(app)


def _session() -> ChatSession:
    return ChatSession(
        id="chat_session:1", title="Chat", mode="model", owner="user:test"
    )


@pytest.mark.asyncio
@patch("api.routers.conversations.ConversationAttachment.save", new_callable=AsyncMock)
@patch("api.routers.conversations.Source.save", new_callable=AsyncMock)
@patch("api.routers.conversations.Source.add_to_notebook", new_callable=AsyncMock)
@patch("api.routers.conversations.save_uploaded_file", new_callable=AsyncMock)
@patch("api.routers.conversations.require_owner", new_callable=AsyncMock)
async def test_image_attachment_is_stored_without_content_core(
    mock_owner,
    mock_save_file,
    mock_add_notebook,
    mock_source_save,
    mock_attachment_save,
    client,
    tmp_path,
):
    image = tmp_path / "image.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    mock_owner.return_value = ("chat_session:1", _session())
    mock_save_file.return_value = str(image)

    response = client.post(
        "/api/conversations/chat_session:1/attachments/upload",
        params={"notebook_id": "notebook:1"},
        files={"file": ("image.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
    )

    assert response.status_code == 200
    assert response.json()["kind"] == "image"
    assert response.json()["mode"] == "vision"
    mock_add_notebook.assert_awaited_once_with("notebook:1")
    mock_source_save.assert_awaited_once()
    mock_attachment_save.assert_awaited_once()


@pytest.mark.asyncio
@patch("api.routers.conversations.ConversationAttachment.save", new_callable=AsyncMock)
@patch("api.routers.conversations.Source.add_to_notebook", new_callable=AsyncMock)
@patch("api.routers.conversations.save_uploaded_file", new_callable=AsyncMock)
@patch("api.routers.conversations.require_owner", new_callable=AsyncMock)
async def test_csv_attachment_is_stored_as_text(
    mock_owner,
    mock_save_file,
    mock_add_notebook,
    mock_attachment_save,
    client,
    tmp_path,
):
    from open_notebook.domain.notebook import Source

    csv = tmp_path / "data.csv"
    csv.write_text("name,value\nalice,1\n", encoding="utf-8")
    mock_owner.return_value = ("chat_session:1", _session())
    mock_save_file.return_value = str(csv)
    captured = []

    async def capture_source(source):
        captured.append(source)

    with patch.object(Source, "save", new=capture_source):
        response = client.post(
            "/api/conversations/chat_session:1/attachments/upload",
            params={"notebook_id": "notebook:1"},
            files={"file": ("data.csv", b"name,value\nalice,1\n", "text/csv")},
        )

    assert response.status_code == 200
    assert response.json()["kind"] == "file"
    assert response.json()["mode"] == "text"
    assert captured[0].full_text == "name,value\nalice,1\n"


@pytest.mark.asyncio
@patch("api.routers.conversations.require_owner", new_callable=AsyncMock)
async def test_unsupported_document_uses_the_source_pipeline(mock_owner, client):
    mock_owner.return_value = ("chat_session:1", _session())

    response = client.post(
        "/api/conversations/chat_session:1/attachments/upload",
        files={
            "file": (
                "report.docx",
                b"fake",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )

    assert response.status_code == 400
    assert "use /api/sources" in response.json()["detail"]
