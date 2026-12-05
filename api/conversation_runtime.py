"""Async streaming runtime for the global model chat and RAG conversations."""

import asyncio
from datetime import datetime
from typing import AsyncGenerator, Dict, Iterable, List, Optional

from ai_prompter import Prompter
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from loguru import logger

from api.conversation_service import (
    ConversationMessageView,
    _notebook_id_for_session,
    list_messages,
)
from open_notebook.ai.provision import provision_langchain_model
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.conversation import ConversationMessage
from open_notebook.domain.notebook import ChatSession
from open_notebook.domain.user import User
from open_notebook.exceptions import OpenNotebookError
from open_notebook.utils import clean_thinking_content
from open_notebook.utils.error_classifier import classify_error
from open_notebook.utils.rag_context import RagContext, build_rag_context
from open_notebook.utils.text_utils import extract_text_content


def _history_text(messages: Iterable[ConversationMessageView]) -> str:
    return "\n".join(
        f"{'User' if message.type == 'human' else 'Assistant'}: {message.content}"
        for message in messages
    )


def _langchain_history(messages: Iterable[ConversationMessageView]) -> List[BaseMessage]:
    history: List[BaseMessage] = []
    for message in messages:
        if message.type == "human":
            history.append(HumanMessage(content=message.content))
        elif message.type == "ai":
            history.append(AIMessage(content=message.content))
    return history


def _system_prompt(session: ChatSession, rag: Optional[RagContext] = None) -> str:
    if rag is not None:
        return Prompter(prompt_template="conversation/rag_system").render(
            data={
                "notebook_name": rag.notebook_name,
                "context": rag.context,
                "date": datetime.now().date().isoformat(),
            }
        )
    return Prompter(prompt_template="conversation/chat_system").render(
        data={
            "system_prompt": session.system_prompt or "",
            "date": datetime.now().date().isoformat(),
        }
    )


def _chunk_text(chunk: object) -> str:
    content = getattr(chunk, "content", chunk)
    if isinstance(content, list):
        content = "".join(
            item.get("text", "") if isinstance(item, dict) else str(item)
            for item in content
        )
    return clean_thinking_content(extract_text_content(str(content)))


async def _stream_response(
    user: User,
    session: ChatSession,
    user_message: ConversationMessage,
    *,
    rag: Optional[RagContext] = None,
) -> AsyncGenerator[Dict[str, object], None]:
    session_id = str(session.id)
    messages = await list_messages(user, session_id)
    history = _langchain_history(messages)
    system = _system_prompt(session, rag)
    payload = [SystemMessage(content=system)] + history
    model_id = session.model_override or ""
    try:
        model = await provision_langchain_model(
            _history_text(messages), model_id, "chat", max_tokens=8192
        )
        content = ""
        async for chunk in model.astream(payload):
            piece = _chunk_text(chunk)
            if not piece:
                continue
            content += piece
            yield {"type": "token", "content": piece}

        if not content.strip():
            raise ValueError("The model returned an empty response")
        assistant = ConversationMessage(
            session=session_id,
            type="ai",
            content=content,
            status="complete",
            model=model_id or None,
        )
        await assistant.save()
        yield {
            "type": "message_complete",
            "id": str(assistant.id or ""),
            "model": model_id or None,
        }
    except OpenNotebookError as exc:
        yield {"type": "error", "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - classified for the client
        logger.error(f"Conversation stream failed: {exc}")
        _, message = classify_error(exc)
        yield {"type": "error", "message": message}


async def stream_turn(
    user: User,
    session: ChatSession,
    content: str,
    *,
    attachment_ids: Iterable[str] = (),
    context_config: Optional[dict] = None,
) -> AsyncGenerator[Dict[str, object], None]:
    """Persist the human turn and stream the assistant response."""
    message = ConversationMessage(
        session=str(session.id),
        type="human",
        content=content,
        status="complete",
    )
    await message.save()
    yield {"type": "user_message", "id": str(message.id or ""), "content": content}
    rag = None
    if session.mode == "rag":
        notebook_id = await _notebook_id_for_session(str(session.id))
        if not notebook_id:
            yield {"type": "error", "message": "This RAG conversation has no notebook."}
            yield {"type": "complete"}
            return
        rag = await build_rag_context(user, notebook_id, content, context_config)
        yield {
            "type": "citations",
            "citations": [citation.model_dump() for citation in rag.citations],
        }
    async for event in _stream_response(user, session, message, rag=rag):
        yield event
    yield {"type": "complete"}


async def stream_regeneration(
    user: User,
    session: ChatSession,
    message_id: str,
    *,
    content: Optional[str] = None,
) -> AsyncGenerator[Dict[str, object], None]:
    """Delete everything after the target human turn and stream it again."""
    full_id = message_id if message_id.startswith("chat_message:") else f"chat_message:{message_id}"
    target = await ConversationMessage.get(full_id)
    if str(target.session) != str(session.id):
        raise ValueError("Message does not belong to this conversation")
    if content is not None:
        target.content = content
        await target.save()
    await repo_query(
        "DELETE chat_message WHERE session = $session_id AND created > $created",
        {
            "session_id": ensure_record_id(str(session.id)),
            "created": target.created,
        },
    )
    rag = None
    if session.mode == "rag":
        notebook_id = await _notebook_id_for_session(str(session.id))
        if notebook_id:
            rag = await build_rag_context(user, notebook_id, target.content)
    async for event in _stream_response(user, session, target, rag=rag):
        yield event
    yield {"type": "complete"}
