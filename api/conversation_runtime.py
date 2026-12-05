"""Async streaming runtime for the global model chat and RAG conversations."""

from datetime import datetime
from typing import Any, AsyncGenerator, Dict, Iterable, List, Optional

from ai_prompter import Prompter
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from loguru import logger

from api.conversation_service import (
    ConversationMessageView,
    _notebook_id_for_session,
    list_messages,
)
from open_notebook.ai.mcp_tooling import mcp_tool_to_langchain
from open_notebook.ai.provision import provision_langchain_model
from open_notebook.database.repository import ensure_record_id, repo_query
from open_notebook.domain.conversation import (
    ConversationAttachment,
    ConversationMessage,
    ConversationToolCall,
)
from open_notebook.domain.integrations import get_mcp_orchestrator_config
from open_notebook.domain.notebook import ChatSession, Source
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


def _langchain_history(
    messages: Iterable[ConversationMessageView],
) -> List[BaseMessage]:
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
    extra_context: Optional[str] = None,
) -> AsyncGenerator[Dict[str, object], None]:
    session_id = str(session.id)
    messages = await list_messages(user, session_id)
    history = _langchain_history(messages)
    system = _system_prompt(session, rag)
    if extra_context:
        system += f"\n\n# ATTACHMENTS\n\n{extra_context}"
    payload = [SystemMessage(content=system)] + history
    model_id = session.model_override or ""
    mcp_client = None
    try:
        model = await provision_langchain_model(
            _history_text(messages), model_id, "chat", max_tokens=8192
        )
        stream_model: Any = model
        if session.mcp_enabled and session.mcp_tools:
            url, key = await get_mcp_orchestrator_config()
            if url and key:
                from open_notebook.mcp_client import McpClient

                mcp_client = McpClient(url, key)
                definitions = await mcp_client.list_tools()
                selected = [
                    definition
                    for definition in definitions
                    if definition.name in session.mcp_tools
                ]
                tools = [
                    mcp_tool_to_langchain(definition, mcp_client)
                    for definition in selected
                ]
                if tools:
                    if not hasattr(model, "bind_tools"):
                        raise ValueError(
                            "The selected model does not support MCP tool calls"
                        )
                    stream_model = model.bind_tools(tools)

        content = ""
        aggregated = None
        async for chunk in stream_model.astream(payload):
            piece = _chunk_text(chunk)
            if piece:
                content += piece
                yield {"type": "token", "content": piece}
            try:
                aggregated = chunk if aggregated is None else aggregated + chunk
            except Exception:
                aggregated = chunk

        tool_calls = getattr(aggregated, "tool_calls", None) if aggregated else None
        if tool_calls:
            for call in tool_calls:
                if isinstance(call, dict):
                    name = call.get("name")
                    arguments = call.get("args") or {}
                else:
                    name = getattr(call, "name", None)
                    arguments = getattr(call, "args", None) or {}
                if not name:
                    continue
                pending = ConversationToolCall(
                    session=session_id,
                    tool=str(name),
                    arguments=arguments,
                    status="pending",
                )
                await pending.save()
                yield {
                    "type": "tool_approval_required",
                    "id": str(pending.id or ""),
                    "tool": str(name),
                    "arguments": arguments,
                }
            return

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
    finally:
        if mcp_client is not None:
            await mcp_client.aclose()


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
    attachment_context: List[str] = []
    for attachment_id in attachment_ids:
        try:
            attachment = await ConversationAttachment.get(attachment_id)
            if str(attachment.session) != str(session.id):
                continue
            attachment.message = str(message.id)
            await attachment.save()
            source = await Source.get(attachment.source)
            attachment_context.append(
                f"[{source.id}] {source.title or 'Attachment'}\n"
                f"{source.full_text or '[No extracted text available yet.]'}"
            )
        except Exception:
            continue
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
    async for event in _stream_response(
        user,
        session,
        message,
        rag=rag,
        extra_context="\n\n".join(attachment_context) if attachment_context else None,
    ):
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
    full_id = (
        message_id
        if message_id.startswith("chat_message:")
        else f"chat_message:{message_id}"
    )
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
