"""Async streaming runtime for the global model chat and RAG conversations."""

import asyncio
import base64
import mimetypes
import re
from datetime import datetime
from pathlib import Path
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
from open_notebook.ai.models import DefaultModels, Model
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
from open_notebook.mcp_client import McpClient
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


async def explain_selection(
    user: User,
    session: ChatSession,
    selection: str,
    message: Optional[str] = None,
) -> str:
    """Explain a selected excerpt, using the notebook context in RAG mode."""
    context = ""
    if session.mode == "rag":
        try:
            notebook_id = await _notebook_id_for_session(str(session.id))
            if notebook_id:
                rag = await build_rag_context(user, notebook_id, selection)
                context = rag.context
        except Exception as exc:  # noqa: BLE001 - context is optional
            logger.warning(f"Selection explanation context failed: {exc}")
    prompt = Prompter(prompt_template="conversation/selection_explanation").render(
        data={
            "selection": selection,
            "message": message or "",
            "context": context,
        }
    )
    model = await provision_langchain_model(
        f"{selection}\n\n{message or ''}",
        session.model_override or "",
        "chat",
        max_tokens=4096,
    )
    response = await model.ainvoke(prompt)
    answer = clean_thinking_content(
        extract_text_content(getattr(response, "content", response))
    )
    if not answer.strip():
        raise ValueError("The model returned an empty response")
    return answer


def _chunk_text(chunk: object) -> str:
    content = getattr(chunk, "content", chunk)
    if isinstance(content, list):
        content = "".join(
            item.get("text", "") if isinstance(item, dict) else str(item)
            for item in content
        )
    return clean_thinking_content(extract_text_content(str(content)))


def _clean_question(line: str) -> str:
    cleaned = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip()
    return cleaned.strip('"').strip("'").strip()


async def _suggest_followups(
    model: Any, answer: str, rag: Optional[RagContext] = None
) -> List[str]:
    """Ask the model for up to three short follow-up questions."""
    prompt = Prompter(prompt_template="conversation/followups").render(
        data={
            "answer": answer,
            "notebook_name": rag.notebook_name if rag is not None else "",
        }
    )
    response = await model.ainvoke(prompt)
    text = clean_thinking_content(
        extract_text_content(getattr(response, "content", response))
    )
    questions = [
        question
        for line in text.splitlines()
        if (question := _clean_question(line)) and len(question) <= 160
    ]
    return questions[:3]


async def _stream_response(
    user: User,
    session: ChatSession,
    user_message: ConversationMessage,
    *,
    rag: Optional[RagContext] = None,
    extra_context: Optional[str] = None,
    vision_blocks: Optional[List[Dict[str, Any]]] = None,
    current_message_id: Optional[str] = None,
    model_override: Optional[str] = None,
) -> AsyncGenerator[Dict[str, object], None]:
    session_id = str(session.id)
    messages = await list_messages(user, session_id)
    if vision_blocks and current_message_id:
        history = _langchain_history(
            [message for message in messages if message.id != current_message_id]
        )
        history.append(
            HumanMessage(
                content=[
                    {"type": "text", "text": user_message.content},
                    *vision_blocks,
                ]
            )
        )
    else:
        history = _langchain_history(messages)
    system = _system_prompt(session, rag)
    if extra_context:
        system += f"\n\n# ATTACHMENTS\n\n{extra_context}"
    payload = [SystemMessage(content=system)] + history
    model_id = model_override or session.model_override or ""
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
                tool_call = {
                    "id": str(pending.id or ""),
                    "session": session_id,
                    "tool": str(name),
                    "arguments": arguments,
                    "status": pending.status,
                }
                yield {
                    "type": "tool_approval_required",
                    "tool_call": tool_call,
                    "id": tool_call["id"],
                    "tool": tool_call["tool"],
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
        try:
            suggestions = await _suggest_followups(model, content, rag)
        except Exception as exc:  # noqa: BLE001 - suggestions are optional
            logger.warning(f"Follow-up suggestions failed: {exc}")
            suggestions = []
        if suggestions:
            yield {"type": "suggestions", "suggestions": suggestions}
    except OpenNotebookError as exc:
        yield {"type": "error", "message": str(exc)}
    except Exception as exc:  # noqa: BLE001 - classified for the client
        logger.error(f"Conversation stream failed: {exc}")
        _, message = classify_error(exc)
        yield {"type": "error", "message": message}
    finally:
        if mcp_client is not None:
            await mcp_client.aclose()


async def _resolve_vision_model(session: ChatSession) -> tuple[Optional[str], bool]:
    """Return the model to use for images and whether it accepts vision."""
    try:
        defaults = await DefaultModels.get_instance()
    except Exception:
        defaults = None
    candidates = []
    if session.model_override:
        candidates.append(session.model_override)
    if defaults is not None and defaults.default_chat_model:
        candidates.append(defaults.default_chat_model)
    for model_id in candidates:
        try:
            model = await Model.get(model_id)
        except Exception:
            continue
        if model.supports_vision:
            return model_id, True
    if defaults is not None and defaults.default_vision_model:
        try:
            vision = await Model.get(defaults.default_vision_model)
        except Exception:
            vision = None
        if vision is not None and vision.supports_vision:
            return defaults.default_vision_model, True
    return None, False


async def _image_block(source: Source) -> Optional[Dict[str, Any]]:
    asset = getattr(source, "asset", None)
    file_path = getattr(asset, "file_path", None) if asset else None
    if not file_path:
        return None
    path = Path(str(file_path))
    if not path.is_file():
        return None
    data = await asyncio.to_thread(path.read_bytes)
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    encoded = base64.b64encode(data).decode("ascii")
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime};base64,{encoded}"},
    }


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
    vision_blocks: List[Dict[str, Any]] = []
    vision_model_id: Optional[str] = None
    vision_resolved = False
    vision_available = False
    for attachment_id in attachment_ids:
        try:
            attachment = await ConversationAttachment.get(attachment_id)
            if str(attachment.session) != str(session.id):
                continue
            attachment.message = str(message.id)
            await attachment.save()
            source = await Source.get(attachment.source)
            if attachment.kind == "image":
                if not vision_resolved:
                    vision_model_id, vision_available = await _resolve_vision_model(
                        session
                    )
                    vision_resolved = True
                if vision_available:
                    block = await _image_block(source)
                    if block is not None:
                        vision_blocks.append(block)
                        continue
                yield {
                    "type": "vision_fallback",
                    "source_id": str(source.id),
                    "reason": "No vision-capable model is configured; using OCR text.",
                }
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
        try:
            rag = await build_rag_context(
                user, notebook_id, content, context_config
            )
        except Exception as exc:  # noqa: BLE001 - reported to the client as SSE
            logger.error(f"RAG context failed: {exc}")
            _, error_message = classify_error(exc)
            yield {"type": "error", "message": error_message}
            yield {"type": "complete"}
            return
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
        vision_blocks=vision_blocks or None,
        current_message_id=str(message.id) if vision_blocks else None,
        model_override=vision_model_id,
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
            try:
                rag = await build_rag_context(user, notebook_id, target.content)
            except Exception as exc:  # noqa: BLE001 - reported as SSE
                logger.error(f"RAG context failed during regeneration: {exc}")
                _, error_message = classify_error(exc)
                yield {"type": "error", "message": error_message}
                yield {"type": "complete"}
                return
    async for event in _stream_response(user, session, target, rag=rag):
        yield event
    yield {"type": "complete"}


async def stream_tool_decision(
    user: User,
    session: ChatSession,
    call_id: str,
    approved: bool,
) -> AsyncGenerator[Dict[str, object], None]:
    """Execute or reject one pending MCP call and continue the assistant turn."""
    full_call_id = (
        call_id
        if call_id.startswith("chat_tool_call:")
        else f"chat_tool_call:{call_id}"
    )
    call = await ConversationToolCall.get(full_call_id)
    if str(call.session) != str(session.id):
        raise ValueError("Tool call does not belong to this conversation")
    if call.status != "pending":
        raise ValueError("Tool call is no longer pending")

    if approved:
        url, key = await get_mcp_orchestrator_config()
        if not url or not key:
            raise ValueError("MCP orchestrator is not configured")
        client = McpClient(url, key)
        try:
            result = await client.call_tool(call.tool, call.arguments)
        finally:
            await client.aclose()
        call.status = "error" if result.is_error else "completed"
        call.result = result.text
        tool_content = f"Tool {call.tool} returned:\n{result.text}"
    else:
        call.status = "rejected"
        tool_content = f"The user rejected the tool call {call.tool}."
    await call.save()

    tool_message = ConversationMessage(
        session=str(session.id),
        type="tool",
        content=tool_content,
        status="complete",
    )
    await tool_message.save()
    yield {
        "type": "tool_result",
        "id": str(call.id or ""),
        "tool": call.tool,
        "status": call.status,
        "content": call.result or "",
    }
    async for event in _stream_response(
        user,
        session,
        tool_message,
        extra_context=tool_content,
    ):
        yield event
    yield {"type": "complete"}
