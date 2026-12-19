import asyncio
from collections.abc import Callable
from datetime import datetime, timezone
import json
import logging
import re
import time
from typing import Any
import uuid

from sqlalchemy import select

from app.core import database as db_module
from app.core.config import get_settings
from app.core.redis import get_redis_client
from app.models import ChatSession, Message
from app.services.deepseek import DeepSeekClient
from app.services.sandbox.tools import (
    ToolContext,
    execute_tool,
    get_tool_definitions,
    tool_result_content_for_model,
)

logger = logging.getLogger(__name__)

STREAM_TTL_SECONDS = 24 * 60 * 60  # 24 hours
CANCEL_TTL_SECONDS = 300
FLUSH_INTERVAL_SECONDS = 0.5

TERMINAL_EVENTS = frozenset({"done", "canceled", "error"})
TERMINAL_STATUSES = frozenset({"completed", "canceled", "error"})

_ARTIFACT_HEADER_RE = re.compile(
    r"```artifact-(html|svg)[ \t]*\n(?:<!--[ \t]*(\{[^\n]*\})[ \t]*-->)?",
    re.IGNORECASE,
)


def stream_key(message_id: uuid.UUID | str) -> str:
    return f"stream:msg:{message_id}"


def cancel_key(message_id: uuid.UUID | str) -> str:
    return f"cancel:msg:{message_id}"


def _extract_artifact_metas(content: str) -> list[dict[str, Any]]:
    metas: list[dict[str, Any]] = []
    for idx, match in enumerate(_ARTIFACT_HEADER_RE.finditer(content)):
        art_type = match.group(1).lower()
        title = f"Artifact {idx + 1}"
        meta_json_str = match.group(2)
        if meta_json_str:
            try:
                parsed = json.loads(meta_json_str)
                if isinstance(parsed, dict):
                    if isinstance(parsed.get("title"), str) and parsed["title"].strip():
                        title = parsed["title"].strip()
                    if isinstance(parsed.get("type"), str) and parsed["type"].strip():
                        art_type = parsed["type"].strip().lower()
            except json.JSONDecodeError:
                pass
        metas.append({"index": idx, "title": title, "type": art_type})
    return metas


DeepSeekClientFactory = Callable[[str | None], DeepSeekClient]


def _default_client_factory(api_key: str | None) -> DeepSeekClient:
    return DeepSeekClient(api_key=api_key)


class StreamManager:
    """Manages background DeepSeek streaming tasks with Redis Streams & periodic DB persistence."""

    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._client_factory: DeepSeekClientFactory = _default_client_factory

    def set_client_factory(self, factory: DeepSeekClientFactory) -> None:
        self._client_factory = factory

    def reset_client_factory(self) -> None:
        self._client_factory = _default_client_factory

    def is_running(self, message_id: uuid.UUID | str) -> bool:
        task = self._tasks.get(str(message_id))
        return task is not None and not task.done()

    async def _emit_event(
        self,
        redis_client: Any,
        message_id: uuid.UUID | str,
        event: str,
        data: dict[str, Any],
    ) -> str:
        key = stream_key(message_id)
        entry_id = await redis_client.xadd(
            key,
            {
                "event": event,
                "data": json.dumps(data, ensure_ascii=False),
            },
        )
        await redis_client.expire(key, STREAM_TTL_SECONDS)
        return str(entry_id)

    async def _flush_message(
        self,
        message_id: uuid.UUID,
        *,
        content: str,
        reasoning_content: str,
        status: str | None = None,
        error_message: str | None = None,
        token_usage: dict[str, Any] | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        tool_results: list[dict[str, Any]] | None = None,
    ) -> None:
        async with db_module.async_session_factory() as db:
            result = await db.execute(select(Message).where(Message.id == message_id))
            msg = result.scalar_one_or_none()
            if msg is None:
                return
            msg.content = content
            msg.reasoning_content = reasoning_content
            if status is not None:
                msg.status = status
            if error_message is not None:
                msg.error_message = error_message
            if token_usage is not None:
                msg.token_usage = token_usage
            if tool_calls is not None:
                msg.tool_calls = tool_calls
            if tool_results is not None:
                msg.tool_results = tool_results
            msg.updated_at = datetime.now(timezone.utc)
            await db.commit()

    def start_generation(
        self,
        *,
        message_id: uuid.UUID,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
        messages_payload: list[dict[str, Any]],
        model: str,
        thinking_enabled: bool,
        reasoning_effort: str | None,
        api_key: str | None = None,
        redis_client: Any | None = None,
        auto_title_user_text: str | None = None,
    ) -> asyncio.Task[Any]:
        key = str(message_id)
        existing = self._tasks.get(key)
        if existing is not None and not existing.done():
            existing.cancel()

        task = asyncio.create_task(
            self._run_stream(
                message_id=message_id,
                session_id=session_id,
                user_id=user_id,
                messages_payload=messages_payload,
                model=model,
                thinking_enabled=thinking_enabled,
                reasoning_effort=reasoning_effort,
                api_key=api_key,
                redis_client=redis_client,
                auto_title_user_text=auto_title_user_text,
            ),
            name=f"stream-msg-{message_id}",
        )
        self._tasks[key] = task

        def _cleanup(done_task: asyncio.Task[Any]) -> None:
            if self._tasks.get(key) is done_task:
                self._tasks.pop(key, None)

        task.add_done_callback(_cleanup)
        return task

    async def stop_generation(
        self,
        message_id: uuid.UUID | str,
        redis_client: Any | None = None,
    ) -> bool:
        redis = redis_client or get_redis_client()
        await redis.set(cancel_key(message_id), "1", ex=CANCEL_TTL_SECONDS)
        task = self._tasks.get(str(message_id))
        if task is not None and not task.done():
            task.cancel()
            return True
        return False

    async def _check_canceled(self, redis: Any, message_id: uuid.UUID) -> None:
        if await redis.get(cancel_key(message_id)):
            raise asyncio.CancelledError()

    async def _run_stream(
        self,
        *,
        message_id: uuid.UUID,
        session_id: uuid.UUID,
        user_id: uuid.UUID,
        messages_payload: list[dict[str, Any]],
        model: str,
        thinking_enabled: bool,
        reasoning_effort: str | None,
        api_key: str | None,
        redis_client: Any | None,
        auto_title_user_text: str | None,
    ) -> None:
        redis = redis_client or get_redis_client()
        client = self._client_factory(api_key)
        tools = get_tool_definitions()
        tool_ctx = ToolContext(user_id=user_id, session_id=session_id)
        max_rounds = max(1, int(get_settings().SANDBOX_MAX_TOOL_ROUNDS))

        working_messages: list[dict[str, Any]] = list(messages_payload)
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_calls_acc: list[dict[str, Any]] = []
        tool_results_acc: list[dict[str, Any]] = []
        usage: dict[str, Any] | None = None
        emitted_artifact_count = 0
        last_flush = time.monotonic()

        try:
            await redis.delete(cancel_key(message_id))

            for round_idx in range(max_rounds):
                await self._check_canceled(redis, message_id)
                round_content: list[str] = []
                finish_reason = "stop"
                assembled_calls: list[dict[str, Any]] | None = None

                async for event in client.stream_chat(
                    messages=working_messages,
                    model=model,
                    thinking_enabled=thinking_enabled,
                    reasoning_effort=reasoning_effort,
                    tools=tools,
                ):
                    await self._check_canceled(redis, message_id)
                    ev_type = event.get("type")

                    if ev_type == "reasoning_delta":
                        delta = str(event.get("delta", ""))
                        if delta:
                            reasoning_parts.append(delta)
                            await self._emit_event(
                                redis, message_id, "reasoning_delta", {"delta": delta}
                            )
                    elif ev_type == "content_delta":
                        delta = str(event.get("delta", ""))
                        if delta:
                            content_parts.append(delta)
                            round_content.append(delta)
                            await self._emit_event(
                                redis, message_id, "content_delta", {"delta": delta}
                            )
                            marker = "```" + "artifact-"
                            if marker in "".join(content_parts):
                                current_content = "".join(content_parts)
                                metas = _extract_artifact_metas(current_content)
                                while emitted_artifact_count < len(metas):
                                    await self._emit_event(
                                        redis,
                                        message_id,
                                        "artifact_meta",
                                        metas[emitted_artifact_count],
                                    )
                                    emitted_artifact_count += 1
                    elif ev_type == "tool_call":
                        tc = event.get("tool_calls")
                        if tc:
                            await self._emit_event(
                                redis,
                                message_id,
                                "tool_call_delta",
                                {"tool_calls": tc, "round": round_idx},
                            )
                    elif ev_type == "usage":
                        usage = event.get("usage") or usage
                    elif ev_type == "message_complete":
                        finish_reason = str(event.get("finish_reason") or "stop")
                        assembled_calls = event.get("tool_calls")

                    now = time.monotonic()
                    if now - last_flush >= FLUSH_INTERVAL_SECONDS:
                        await self._flush_message(
                            message_id,
                            content="".join(content_parts),
                            reasoning_content="".join(reasoning_parts),
                            status="streaming",
                            tool_calls=tool_calls_acc or None,
                            tool_results=tool_results_acc or None,
                        )
                        last_flush = now

                if finish_reason == "tool_calls" and assembled_calls:
                    assistant_tool_msg: dict[str, Any] = {
                        "role": "assistant",
                        "content": "".join(round_content) or None,
                        "tool_calls": assembled_calls,
                    }
                    working_messages.append(assistant_tool_msg)

                    for call in assembled_calls:
                        await self._check_canceled(redis, message_id)
                        call_id = str(call.get("id") or "")
                        fn = call.get("function") or {}
                        name = str(fn.get("name") or "")
                        arguments = fn.get("arguments") or "{}"

                        call_record = {
                            "id": call_id,
                            "name": name,
                            "arguments": arguments,
                            "round": round_idx,
                            "status": "running",
                        }
                        tool_calls_acc.append(call_record)
                        await self._emit_event(
                            redis,
                            message_id,
                            "tool_call",
                            {"tool_call": call_record},
                        )
                        await self._flush_message(
                            message_id,
                            content="".join(content_parts),
                            reasoning_content="".join(reasoning_parts),
                            status="streaming",
                            tool_calls=tool_calls_acc,
                            tool_results=tool_results_acc or None,
                        )

                        started = time.monotonic()
                        result = await execute_tool(name, arguments, tool_ctx)
                        duration_ms = int((time.monotonic() - started) * 1000)
                        result_record: dict[str, Any] = {
                            "tool_call_id": call_id,
                            "name": name,
                            "ok": bool(result.get("ok")),
                            "result": result,
                            "duration_ms": duration_ms,
                            "round": round_idx,
                        }
                        for key in (
                            "stdout",
                            "stderr",
                            "exit_code",
                            "files",
                            "error",
                            "timed_out",
                            "truncated",
                        ):
                            if key in result:
                                result_record[key] = result[key]
                        tool_results_acc.append(result_record)
                        call_record["status"] = "ok" if result.get("ok") else "error"

                        await self._emit_event(
                            redis,
                            message_id,
                            "tool_result",
                            {"tool_result": result_record},
                        )
                        working_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": call_id,
                                "content": tool_result_content_for_model(result),
                            }
                        )
                        await self._flush_message(
                            message_id,
                            content="".join(content_parts),
                            reasoning_content="".join(reasoning_parts),
                            status="streaming",
                            tool_calls=tool_calls_acc,
                            tool_results=tool_results_acc,
                        )
                    continue

                break
            else:
                note = "\n\n[已达到工具调用轮次上限，停止继续执行。]"
                content_parts.append(note)
                await self._emit_event(
                    redis, message_id, "content_delta", {"delta": note}
                )

            final_content = "".join(content_parts)
            final_reasoning = "".join(reasoning_parts)
            await self._flush_message(
                message_id,
                content=final_content,
                reasoning_content=final_reasoning,
                status="completed",
                token_usage=usage,
                tool_calls=tool_calls_acc or None,
                tool_results=tool_results_acc or None,
            )
            await self._emit_event(
                redis,
                message_id,
                "done",
                {
                    "status": "completed",
                    "usage": usage,
                    "content": final_content,
                    "reasoning_content": final_reasoning,
                    "tool_calls": tool_calls_acc or None,
                    "tool_results": tool_results_acc or None,
                },
            )

            if auto_title_user_text:
                await self._maybe_update_session_title(
                    client=client,
                    session_id=session_id,
                    user_text=auto_title_user_text,
                    assistant_text=final_content,
                )

        except asyncio.CancelledError:
            final_content = "".join(content_parts)
            final_reasoning = "".join(reasoning_parts)
            await self._flush_message(
                message_id,
                content=final_content,
                reasoning_content=final_reasoning,
                status="canceled",
                tool_calls=tool_calls_acc or None,
                tool_results=tool_results_acc or None,
            )
            await self._emit_event(
                redis,
                message_id,
                "canceled",
                {"status": "canceled"},
            )
        except Exception as exc:
            logger.exception("Streaming failed for message %s: %s", message_id, exc)
            final_content = "".join(content_parts)
            final_reasoning = "".join(reasoning_parts)
            err_text = str(exc) or "Generation failed"
            try:
                await self._flush_message(
                    message_id,
                    content=final_content,
                    reasoning_content=final_reasoning,
                    status="error",
                    error_message=err_text,
                    tool_calls=tool_calls_acc or None,
                    tool_results=tool_results_acc or None,
                )
                await self._emit_event(
                    redis,
                    message_id,
                    "error",
                    {"status": "error", "message": err_text},
                )
            except Exception as flush_exc:
                logger.warning(
                    "Failed to persist error state for message %s: %s",
                    message_id,
                    flush_exc,
                )

    async def _maybe_update_session_title(
        self,
        *,
        client: DeepSeekClient,
        session_id: uuid.UUID,
        user_text: str,
        assistant_text: str,
    ) -> None:
        try:
            title = await client.generate_title(user_text, assistant_text)
            if not title:
                return
            async with db_module.async_session_factory() as db:
                result = await db.execute(
                    select(ChatSession).where(ChatSession.id == session_id)
                )
                chat_session = result.scalar_one_or_none()
                if chat_session is not None and chat_session.title in ("New Chat", "新对话", ""):
                    chat_session.title = title
                    chat_session.updated_at = datetime.now(timezone.utc)
                    await db.commit()
        except Exception as exc:
            logger.debug("Ignoring auto-title DB update error: %s", exc)


stream_manager = StreamManager()
