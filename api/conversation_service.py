"""Conversation service: persistence, ownership, sharing and history."""

import asyncio
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Tuple

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, Field

from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.conversation import (
    ConversationAttachment,
    ConversationMessage,
    ConversationShare,
    ConversationToolCall,
)
from open_notebook.domain.notebook import ChatSession, Notebook
from open_notebook.domain.user import User
from open_notebook.exceptions import InvalidInputError, NotFoundError
from open_notebook.graphs.chat import graph as chat_graph


class ConversationSummary(BaseModel):
    id: str
    title: str
    mode: Optional[Literal["model", "rag"]] = None
    notebook_id: Optional[str] = None
    created: str
    updated: str
    message_count: int = 0
    model_override: Optional[str] = None
    system_prompt: Optional[str] = None
    folder: Optional[str] = None
    pinned: bool = False
    mcp_enabled: bool = False
    mcp_tools: List[str] = Field(default_factory=list)
    shared: bool = False


class ConversationMessageView(BaseModel):
    id: str
    type: Literal["human", "ai", "tool"]
    content: str
    status: Literal["complete", "error"] = "complete"
    model: Optional[str] = None
    citations: List[Dict[str, Any]] = Field(default_factory=list)
    attachments: List[Dict[str, Any]] = Field(default_factory=list)
    created: Optional[str] = None


def _record(value: Optional[str]) -> Optional[str]:
    return ensure_record_id(value) if value else None


def _session_id(session_id: str) -> str:
    return (
        session_id
        if session_id.startswith("chat_session:")
        else f"chat_session:{session_id}"
    )


async def _notebook_id_for_session(session_id: str) -> Optional[str]:
    rows = await repo_query(
        "SELECT out FROM refers_to WHERE in = $session_id",
        {"session_id": ensure_record_id(session_id)},
    )
    for row in rows:
        out = str(row.get("out") or "")
        if out.startswith("notebook:"):
            return out
    return None


async def _has_source_relation(session_id: str) -> bool:
    rows = await repo_query(
        "SELECT out FROM refers_to WHERE in = $session_id",
        {"session_id": ensure_record_id(session_id)},
    )
    return any(str(row.get("out") or "").startswith("source:") for row in rows)


async def _share_row(session_id: str, user_id: str) -> Optional[Dict[str, Any]]:
    rows = await repo_query(
        "SELECT * FROM chat_share WHERE session = $session_id AND shared_with = $user_id LIMIT 1",
        {
            "session_id": ensure_record_id(session_id),
            "user_id": ensure_record_id(user_id),
        },
    )
    return rows[0] if rows else None


async def get_conversation(
    user: User, session_id: str, *, allow_shared: bool = True
) -> Tuple[str, ChatSession]:
    full_id = _session_id(session_id)
    try:
        session = await ChatSession.get(full_id)
    except NotFoundError:
        raise
    if str(session.owner or "") == str(user.id):
        return full_id, session
    if allow_shared and user.id and await _share_row(full_id, str(user.id)):
        return full_id, session
    raise NotFoundError("Chat session not found")


async def require_owner(user: User, session_id: str) -> Tuple[str, ChatSession]:
    full_id, session = await get_conversation(user, session_id, allow_shared=False)
    if str(session.owner or "") != str(user.id):
        raise NotFoundError("Chat session not found")
    return full_id, session


async def get_conversation_summary(
    user: User, session_id: str
) -> ConversationSummary:
    _full_id, session = await get_conversation(user, session_id)
    shared = str(session.owner or "") != str(user.id)
    return await _summary(session, notebook_id=None, shared=shared)


async def create_conversation(user: User, payload: Dict[str, Any]) -> ConversationSummary:
    mode = payload.get("mode")
    if mode not in ("model", "rag"):
        raise InvalidInputError("Conversation mode must be 'model' or 'rag'")
    notebook_id = payload.get("notebook_id")
    if mode == "rag":
        if not notebook_id:
            raise InvalidInputError("RAG conversations require a notebook")
        notebook = await Notebook.get(notebook_id)
        if str(notebook.owner or "") != str(user.id):
            raise NotFoundError("Notebook not found")
    elif notebook_id:
        raise InvalidInputError("Model conversations cannot have a notebook")

    session = ChatSession(
        title=payload.get("title") or "New conversation",
        mode=mode,
        model_override=payload.get("model_override"),
        system_prompt=payload.get("system_prompt"),
        folder=payload.get("folder"),
        pinned=bool(payload.get("pinned", False)),
        mcp_enabled=bool(payload.get("mcp_enabled", False)),
        mcp_tools=list(payload.get("mcp_tools") or []),
        owner=user.id,
    )
    await session.save()
    if mode == "rag":
        await session.relate_to_notebook(notebook_id)
    return await _summary(session, notebook_id=notebook_id, shared=False)


async def _summary(
    session: ChatSession, *, notebook_id: Optional[str], shared: bool
) -> ConversationSummary:
    if notebook_id is None:
        notebook_id = await _notebook_id_for_session(str(session.id))
    count_rows = await repo_query(
        "SELECT count() AS total FROM chat_message WHERE session = $session_id GROUP ALL",
        {"session_id": ensure_record_id(str(session.id))},
    )
    message_count = int(count_rows[0]["total"]) if count_rows else 0
    return ConversationSummary(
        id=str(session.id),
        title=session.title or "Untitled conversation",
        mode=session.mode,
        notebook_id=notebook_id,
        created=str(session.created),
        updated=str(session.updated),
        message_count=message_count,
        model_override=session.model_override,
        system_prompt=session.system_prompt,
        folder=session.folder,
        pinned=session.pinned,
        mcp_enabled=session.mcp_enabled,
        mcp_tools=session.mcp_tools,
        shared=shared,
    )


async def list_conversations(
    user: User,
    *,
    mode: Optional[str] = None,
    notebook_id: Optional[str] = None,
    query: Optional[str] = None,
    folder: Optional[str] = None,
    pinned: Optional[bool] = None,
    shared: bool = False,
) -> List[ConversationSummary]:
    if shared:
        if not user.id:
            return []
        rows = await repo_query(
            "SELECT session FROM chat_share WHERE shared_with = $user_id",
            {"user_id": ensure_record_id(user.id)},
        )
        session_ids = [str(row["session"]) for row in rows if row.get("session")]
        results: List[ConversationSummary] = []
        for session_id in session_ids:
            try:
                _, session = await get_conversation(user, session_id)
            except NotFoundError:
                continue
            results.append(
                await _summary(session, notebook_id=None, shared=True)
            )
        return results

    rows = await repo_query(
        "SELECT * FROM chat_session WHERE owner = $owner ORDER BY updated DESC",
        {"owner": ensure_record_id(str(user.id))},
    )
    results = []
    for row in rows:
        session = ChatSession(**row)
        session_id = str(session.id)
        session_notebook = await _notebook_id_for_session(session_id)
        if session.mode is None and session_notebook is None:
            # Legacy source chat stays out of the conversation product.
            if await _has_source_relation(session_id):
                continue
        if mode == "rag":
            if session.mode not in (None, "rag") or session_notebook is None:
                continue
        elif mode == "model":
            if session.mode != "model":
                continue
        if notebook_id and session_notebook != notebook_id:
            continue
        if query and query.lower() not in (session.title or "").lower():
            continue
        if folder is not None and session.folder != folder:
            continue
        if pinned is not None and session.pinned != pinned:
            continue
        results.append(
            await _summary(session, notebook_id=session_notebook, shared=False)
        )
    return results


async def update_conversation(
    user: User, session_id: str, payload: Dict[str, Any]
) -> ConversationSummary:
    full_id, session = await require_owner(user, session_id)
    for field in (
        "title",
        "model_override",
        "system_prompt",
        "folder",
        "pinned",
        "mcp_enabled",
        "mcp_tools",
    ):
        if field in payload:
            setattr(session, field, payload[field])
    await session.save()
    return await _summary(session, notebook_id=None, shared=False)


async def delete_conversation(user: User, session_id: str) -> None:
    full_id, session = await require_owner(user, session_id)
    await repo_query(
        "DELETE chat_tool_call WHERE session = $session_id; "
        "DELETE chat_attachment WHERE session = $session_id; "
        "DELETE chat_share WHERE session = $session_id; "
        "DELETE chat_message WHERE session = $session_id;",
        {"session_id": ensure_record_id(full_id)},
    )
    await session.delete()


async def ensure_relational_history(session: ChatSession, user: User) -> None:
    """Copy a legacy checkpointed notebook session into chat_message once."""
    if session.history_migrated or session.mode == "model":
        return
    session_id = str(session.id)
    existing = await repo_query(
        "SELECT count() AS total FROM chat_message WHERE session = $session_id GROUP ALL",
        {"session_id": ensure_record_id(session_id)},
    )
    if existing and int(existing[0]["total"]) > 0:
        session.history_migrated = True
        await session.save()
        return
    if await _notebook_id_for_session(session_id) is None:
        return
    state = await asyncio.to_thread(
        chat_graph.get_state,
        config=RunnableConfig(configurable={"thread_id": session_id}),
    )
    raw = (state.values or {}).get("messages", []) if state else []
    for index, message in enumerate(raw):
        message_type = getattr(message, "type", "human")
        if message_type not in ("human", "ai"):
            continue
        await ConversationMessage(
            session=session_id,
            type=message_type,
            content=str(getattr(message, "content", "")),
            status="complete",
        ).save()
    session.history_migrated = True
    await session.save()


async def list_messages(user: User, session_id: str) -> List[ConversationMessageView]:
    full_id, session = await get_conversation(user, session_id)
    await ensure_relational_history(session, user)
    rows = await repo_query(
        "SELECT * FROM chat_message WHERE session = $session_id ORDER BY created ASC",
        {"session_id": ensure_record_id(full_id)},
    )
    messages: List[ConversationMessageView] = []
    for row in rows:
        message = ConversationMessage(**row)
        attachment_rows = await repo_query(
            "SELECT * FROM chat_attachment WHERE message = $message_id",
            {"message_id": record_id(message.id)},
        )
        attachments = [
            {
                "id": str(item.get("id")),
                "source_id": str(item.get("source")),
                "kind": item.get("kind"),
                "mode": item.get("mode"),
            }
            for item in attachment_rows
        ]
        messages.append(
            ConversationMessageView(
                id=str(message.id),
                type=message.type,
                content=message.content,
                status=message.status,
                model=message.model,
                citations=message.citations,
                attachments=attachments,
                created=str(message.created) if message.created else None,
            )
        )
    return messages


def record_id(value: Optional[str]) -> Optional[Any]:
    return ensure_record_id(value) if value else None


async def share_conversation(
    owner: User, session_id: str, username: str
) -> ConversationShare:
    full_id, session = await require_owner(owner, session_id)
    target = await User.get_by_username(username.strip().lower())
    if target is None:
        raise NotFoundError("User not found")
    if str(target.id) == str(owner.id):
        raise InvalidInputError("You cannot share a conversation with yourself")
    if await _share_row(full_id, str(target.id or "")):
        rows = await repo_query(
            "SELECT * FROM chat_share WHERE session = $session_id AND shared_with = $user_id LIMIT 1",
            {
                "session_id": ensure_record_id(full_id),
                "user_id": ensure_record_id(str(target.id)),
            },
        )
        return ConversationShare(**rows[0])
    share = ConversationShare(
        session=full_id, owner=str(owner.id), shared_with=str(target.id)
    )
    await share.save()
    return share


async def revoke_share(owner: User, session_id: str, username: str) -> None:
    full_id, _session = await require_owner(owner, session_id)
    target = await User.get_by_username(username.strip().lower())
    if target is None:
        raise NotFoundError("User not found")
    await repo_query(
        "DELETE chat_share WHERE session = $session_id AND shared_with = $user_id",
        {
            "session_id": ensure_record_id(full_id),
            "user_id": ensure_record_id(str(target.id)),
        },
    )


async def export_markdown(user: User, session_id: str) -> str:
    full_id, session = await get_conversation(user, session_id)
    messages = await list_messages(user, session_id)
    lines = [f"# {session.title or 'Conversation'}", ""]
    for message in messages:
        label = "User" if message.type == "human" else "Assistant"
        lines.append(f"## {label}")
        lines.append("")
        lines.append(message.content)
        if message.citations:
            lines.append("")
            lines.append(
                "Citations: "
                + ", ".join(str(item.get("id")) for item in message.citations)
            )
        if message.attachments:
            lines.append("")
            lines.append(
                "Attachments: "
                + ", ".join(str(item.get("source_id")) for item in message.attachments)
            )
        lines.append("")
    return "\n".join(lines).strip() + "\n"
