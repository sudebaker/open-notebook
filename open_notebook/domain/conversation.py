"""Conversation storage: messages, attachments, shares and MCP tool calls.

`ChatSession` remains the conversation identity and ownership record. These
models hold the relational history that the new chat/RAG runtime reads and
writes; the source-chat checkpoint stays untouched.
"""

from datetime import datetime
from typing import Any, ClassVar, Dict, List, Literal, Optional

from pydantic import Field

from open_notebook.database.repository import ensure_record_id
from open_notebook.domain.base import ObjectModel


def _record(value: Optional[str]) -> Optional[str]:
    return ensure_record_id(value) if value else None


class ConversationMessage(ObjectModel):
    table_name: ClassVar[str] = "chat_message"
    nullable_fields: ClassVar[set[str]] = {"model"}

    session: str
    type: Literal["human", "ai", "tool"]
    content: str = ""
    status: Literal["complete", "error"] = "complete"
    model: Optional[str] = None
    citations: List[Dict[str, Any]] = Field(default_factory=list)
    # Loaded from `chat_attachment.message`, never a column on chat_message.
    attachments: List["ConversationAttachment"] = Field(default_factory=list)

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        data["session"] = _record(self.session)
        data["model"] = self.model
        data.pop("attachments", None)
        return data


class ConversationAttachment(ObjectModel):
    table_name: ClassVar[str] = "chat_attachment"
    nullable_fields: ClassVar[set[str]] = {"message"}

    session: str
    source: str
    kind: Literal["image", "file"]
    mode: Literal["vision", "text"]
    message: Optional[str] = None

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        data["session"] = _record(self.session)
        data["source"] = _record(self.source)
        data["message"] = _record(self.message)
        return data


class ConversationShare(ObjectModel):
    table_name: ClassVar[str] = "chat_share"

    session: str
    owner: str
    shared_with: str

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        data["session"] = _record(self.session)
        data["owner"] = _record(self.owner)
        data["shared_with"] = _record(self.shared_with)
        return data


class ConversationToolCall(ObjectModel):
    table_name: ClassVar[str] = "chat_tool_call"
    nullable_fields: ClassVar[set[str]] = {"message", "result", "error"}

    session: str
    message: Optional[str] = None
    tool: str
    arguments: Dict[str, Any] = Field(default_factory=dict)
    status: Literal[
        "pending", "running", "completed", "rejected", "error"
    ] = "pending"
    result: Optional[str] = None
    error: Optional[str] = None

    def _prepare_save_data(self) -> Dict[str, Any]:
        data = super()._prepare_save_data()
        data["session"] = _record(self.session)
        data["message"] = _record(self.message)
        return data
