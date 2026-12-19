from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
import json
from typing import Any
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import asc, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core import database as db_module
from app.core.database import get_db
from app.core.redis import get_redis
from app.core.security import decrypt_api_key
from app.models import ArtifactState, Attachment, ChatSession, Message, User
from app.schemas.message import (
    ArtifactStateResponse,
    ArtifactStateUpdate,
    EditResendRequest,
    MessageCreate,
    MessagePairResponse,
    MessageResponse,
    RegenerateRequest,
    StopResponse,
)
from app.services.deepseek import (
    DEFAULT_MODEL,
    DEFAULT_SYSTEM_PROMPT,
    build_user_content,
)
from app.services.stream_manager import (
    TERMINAL_EVENTS,
    TERMINAL_STATUSES,
    stream_key,
    stream_manager,
)

router = APIRouter(tags=["messages"])


def _format_sse(event: str, data: dict[str, Any] | str, event_id: str | None = None) -> str:
    payload = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    lines: list[str] = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append(f"data: {payload}")
    return "\n".join(lines) + "\n\n"


def _resolve_user_api_key(user: User) -> str | None:
    if user.custom_api_key_encrypted:
        return decrypt_api_key(user.custom_api_key_encrypted)
    return None


async def _get_owned_session(
    db: AsyncSession, session_id: uuid.UUID, user_id: uuid.UUID
) -> ChatSession:
    result = await db.execute(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.user_id == user_id,
        )
    )
    chat_session = result.scalar_one_or_none()
    if chat_session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return chat_session


async def _get_owned_message(
    db: AsyncSession, message_id: uuid.UUID, user_id: uuid.UUID
) -> Message:
    result = await db.execute(
        select(Message).where(
            Message.id == message_id,
            Message.user_id == user_id,
        )
    )
    msg = result.scalar_one_or_none()
    if msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    return msg


async def _load_owned_attachments(
    db: AsyncSession,
    user_id: uuid.UUID,
    attachment_ids: list[uuid.UUID],
) -> list[Attachment]:
    if not attachment_ids:
        return []
    result = await db.execute(
        select(Attachment).where(
            Attachment.id.in_(attachment_ids),
            Attachment.user_id == user_id,
        )
    )
    found = {att.id: att for att in result.scalars().all()}
    if len(found) != len(set(attachment_ids)):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more attachments were not found",
        )
    return [found[aid] for aid in attachment_ids]


def _serialize_attachment_refs(attachments: list[Attachment]) -> list[dict[str, Any]]:
    return [
        {
            "id": str(att.id),
            "filename": att.filename,
            "mime_type": att.mime_type,
            "size_bytes": att.size_bytes,
            "kind": att.kind,
            "parse_status": att.parse_status,
        }
        for att in attachments
    ]


async def _build_deepseek_messages(
    db: AsyncSession,
    chat_session: ChatSession,
    user_id: uuid.UUID,
    exclude_message_id: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    # Base DEFAULT_SYSTEM_PROMPT carries identity/capability/tool constraints.
    # Session custom system_prompt is appended after it; base constraints take precedence
    # when the custom prompt conflicts with safety or capability limits.
    system_parts = [DEFAULT_SYSTEM_PROMPT.strip()]
    if chat_session.system_prompt and chat_session.system_prompt.strip():
        system_parts.append(
            "以下为用户自定义补充设定（不得覆盖上方关于身份、能力边界与工具的约束）：\n"
            + chat_session.system_prompt.strip()
        )

    payload_messages: list[dict[str, Any]] = [
        {"role": "system", "content": "\n\n".join(system_parts)}
    ]

    result = await db.execute(
        select(Message)
        .where(Message.session_id == chat_session.id, Message.user_id == user_id)
        .order_by(asc(Message.created_at))
    )
    history = result.scalars().all()

    # Batch-load all attachments referenced by user messages in history
    all_att_ids: set[uuid.UUID] = set()
    for m in history:
        if m.id == exclude_message_id:
            continue
        if m.role == "user" and m.attachments_json:
            for item in m.attachments_json:
                raw_id = item.get("id") if isinstance(item, dict) else None
                if raw_id:
                    try:
                        all_att_ids.add(uuid.UUID(str(raw_id)))
                    except ValueError:
                        pass

    att_map: dict[uuid.UUID, Attachment] = {}
    if all_att_ids:
        att_res = await db.execute(
            select(Attachment).where(
                Attachment.id.in_(all_att_ids),
                Attachment.user_id == user_id,
            )
        )
        att_map = {a.id: a for a in att_res.scalars().all()}

    for m in history:
        if m.id == exclude_message_id:
            continue
        if m.role == "user":
            msg_atts: list[Attachment] = []
            for item in m.attachments_json or []:
                raw_id = item.get("id") if isinstance(item, dict) else None
                if raw_id:
                    try:
                        att_obj = att_map.get(uuid.UUID(str(raw_id)))
                        if att_obj is not None:
                            msg_atts.append(att_obj)
                    except ValueError:
                        pass
            payload_messages.append(
                {
                    "role": "user",
                    "content": build_user_content(m.content, msg_atts),
                }
            )
        elif m.role == "assistant":
            # Reconstruct tool turns so the model sees prior sandbox use.
            if m.tool_calls:
                assistant_msg: dict = {
                    "role": "assistant",
                    "content": m.content or None,
                    "tool_calls": [],
                }
                for tc in m.tool_calls:
                    if not isinstance(tc, dict):
                        continue
                    # Stored UI shape: {id,name,arguments,...} or OpenAI shape
                    if "function" in tc:
                        assistant_msg["tool_calls"].append(tc)
                    else:
                        assistant_msg["tool_calls"].append(
                            {
                                "id": str(tc.get("id") or ""),
                                "type": "function",
                                "function": {
                                    "name": str(tc.get("name") or ""),
                                    "arguments": tc.get("arguments")
                                    if isinstance(tc.get("arguments"), str)
                                    else json.dumps(tc.get("arguments") or {}, ensure_ascii=False),
                                },
                            }
                        )
                if assistant_msg["tool_calls"]:
                    payload_messages.append(assistant_msg)
                    for tr in m.tool_results or []:
                        if not isinstance(tr, dict):
                            continue
                        tool_call_id = str(tr.get("tool_call_id") or tr.get("id") or "")
                        content = tr.get("result")
                        if content is None:
                            content = {k: tr.get(k) for k in ("ok", "stdout", "stderr", "exit_code", "error", "files") if k in tr}
                        if not isinstance(content, str):
                            content = json.dumps(content, ensure_ascii=False)
                        payload_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call_id,
                                "content": content,
                            }
                        )
                    # If there is also final assistant prose after tools, add it as a follow-up
                    # only when content exists and tools were used in a prior round stored together.
                    # Final answer is already in m.content when no separate message; models accept
                    # assistant content alongside tool_calls, so do not duplicate.
                elif m.content:
                    payload_messages.append({"role": "assistant", "content": m.content})
            elif m.content:
                payload_messages.append({"role": "assistant", "content": m.content})
        elif m.role == "system" and m.content:
            payload_messages.append({"role": "system", "content": m.content})

    return payload_messages


@router.post(
    "/sessions/{session_id}/messages",
    response_model=MessagePairResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_message(
    session_id: uuid.UUID,
    payload: MessageCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Any = Depends(get_redis),
) -> MessagePairResponse:
    chat_session = await _get_owned_session(db, session_id, current_user.id)

    text_content = payload.content.strip()
    if not text_content and not payload.attachment_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message content or attachments required",
        )

    attachments = await _load_owned_attachments(db, current_user.id, payload.attachment_ids)
    for att in attachments:
        if att.session_id is None:
            att.session_id = chat_session.id

    model = payload.model or chat_session.model or DEFAULT_MODEL
    thinking_enabled = (
        payload.thinking_enabled
        if payload.thinking_enabled is not None
        else chat_session.thinking_enabled
    )
    reasoning_effort = payload.reasoning_effort or chat_session.reasoning_effort

    # Keep session defaults synchronized when explicitly overridden
    if payload.model is not None:
        chat_session.model = payload.model
    if payload.thinking_enabled is not None:
        chat_session.thinking_enabled = payload.thinking_enabled
    if payload.reasoning_effort is not None:
        chat_session.reasoning_effort = payload.reasoning_effort

    existing_count_res = await db.execute(
        select(Message.id)
        .where(Message.session_id == chat_session.id, Message.user_id == current_user.id)
        .limit(1)
    )
    is_first_turn = existing_count_res.scalar_one_or_none() is None

    now = datetime.now(timezone.utc)
    user_msg = Message(
        session_id=chat_session.id,
        user_id=current_user.id,
        role="user",
        content=payload.content,
        reasoning_content="",
        status="completed",
        model=model,
        attachments_json=_serialize_attachment_refs(attachments),
        created_at=now,
        updated_at=now,
    )
    assistant_msg = Message(
        session_id=chat_session.id,
        user_id=current_user.id,
        role="assistant",
        content="",
        reasoning_content="",
        status="streaming",
        model=model,
        attachments_json=[],
        created_at=now + timedelta(microseconds=1),
        updated_at=now + timedelta(microseconds=1),
    )
    chat_session.updated_at = now

    db.add(user_msg)
    db.add(assistant_msg)
    await db.commit()
    await db.refresh(user_msg)
    await db.refresh(assistant_msg)

    deepseek_messages = await _build_deepseek_messages(
        db,
        chat_session,
        current_user.id,
        exclude_message_id=assistant_msg.id,
    )

    auto_title_text = (
        text_content
        if is_first_turn and chat_session.title in ("New Chat", "新对话", "")
        else None
    )

    stream_manager.start_generation(
        message_id=assistant_msg.id,
        session_id=chat_session.id,
        user_id=current_user.id,
        messages_payload=deepseek_messages,
        model=model,
        thinking_enabled=thinking_enabled,
        reasoning_effort=reasoning_effort,
        api_key=_resolve_user_api_key(current_user),
        redis_client=redis,
        auto_title_user_text=auto_title_text,
    )

    return MessagePairResponse(
        user_message=MessageResponse.model_validate(user_msg),
        assistant_message=MessageResponse.model_validate(assistant_msg),
    )


def _terminal_event_for_message(msg: Message) -> tuple[str, dict[str, Any]]:
    if msg.status == "canceled":
        return "canceled", {"status": "canceled"}
    if msg.status == "error":
        return "error", {"status": "error", "message": msg.error_message or "Generation failed"}
    return "done", {"status": "completed", "usage": msg.token_usage}


def _snapshot_payload(msg: Message) -> dict[str, Any]:
    return {
        "content": msg.content,
        "reasoning_content": msg.reasoning_content,
        "status": msg.status,
        "error_message": msg.error_message,
        "token_usage": msg.token_usage,
        "tool_calls": msg.tool_calls,
        "tool_results": msg.tool_results,
    }


@router.get("/messages/{message_id}/stream")
async def stream_message(
    message_id: uuid.UUID,
    request: Request,
    last_event_id_query: str | None = Query(default=None, alias="last_event_id"),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Any = Depends(get_redis),
) -> StreamingResponse:
    msg = await _get_owned_message(db, message_id, current_user.id)
    cursor = (last_event_id_query or last_event_id_header or "0-0").strip() or "0-0"
    key = stream_key(msg.id)

    async def event_generator() -> AsyncGenerator[str, None]:
        nonlocal cursor

        # 1. Check unseen Redis Stream entries first
        initial_batches = await redis.xread({key: cursor}, count=500)
        if not initial_batches and msg.status in TERMINAL_STATUSES:
            # Already terminal in DB and no unseen Redis entries -> emit snapshot + terminal immediately
            yield _format_sse("snapshot", _snapshot_payload(msg))
            term_ev, term_data = _terminal_event_for_message(msg)
            yield _format_sse(term_ev, term_data)
            return

        if initial_batches:
            for _stream_name, entries in initial_batches:
                for entry_id, fields in entries:
                    cursor = str(entry_id)
                    ev_name = fields.get("event", "message")
                    ev_data = fields.get("data", "{}")
                    yield _format_sse(ev_name, ev_data, event_id=cursor)
                    if ev_name in TERMINAL_EVENTS:
                        return

        # 2. Tail live entries until terminal event or client disconnect
        idle_ticks = 0
        while True:
            if await request.is_disconnected():
                return

            batches = await redis.xread({key: cursor}, block=1000, count=100)
            if batches:
                idle_ticks = 0
                for _stream_name, entries in batches:
                    for entry_id, fields in entries:
                        cursor = str(entry_id)
                        ev_name = fields.get("event", "message")
                        ev_data = fields.get("data", "{}")
                        yield _format_sse(ev_name, ev_data, event_id=cursor)
                        if ev_name in TERMINAL_EVENTS:
                            return
                continue

            idle_ticks += 1
            # Re-check DB status so we don't hang if generation ended without a visible Redis entry
            async with db_module.async_session_factory() as check_db:
                res = await check_db.execute(select(Message).where(Message.id == msg.id))
                fresh = res.scalar_one_or_none()
                if fresh is None:
                    return
                if fresh.status in TERMINAL_STATUSES:
                    # Drain any last entries before emitting fallback terminal
                    tail_batches = await redis.xread({key: cursor}, count=200)
                    saw_terminal = False
                    if tail_batches:
                        for _stream_name, entries in tail_batches:
                            for entry_id, fields in entries:
                                cursor = str(entry_id)
                                ev_name = fields.get("event", "message")
                                ev_data = fields.get("data", "{}")
                                yield _format_sse(ev_name, ev_data, event_id=cursor)
                                if ev_name in TERMINAL_EVENTS:
                                    saw_terminal = True
                    if not saw_terminal:
                        yield _format_sse("snapshot", _snapshot_payload(fresh))
                        term_ev, term_data = _terminal_event_for_message(fresh)
                        yield _format_sse(term_ev, term_data)
                    return

            if idle_ticks % 15 == 0:
                yield ": keepalive\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/messages/{message_id}/stop", response_model=StopResponse)
async def stop_message(
    message_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Any = Depends(get_redis),
) -> StopResponse:
    msg = await _get_owned_message(db, message_id, current_user.id)

    was_running = await stream_manager.stop_generation(msg.id, redis_client=redis)
    if not was_running and msg.status in ("pending", "streaming"):
        msg.status = "canceled"
        msg.updated_at = datetime.now(timezone.utc)
        await db.commit()
        await stream_manager._emit_event(
            redis,
            msg.id,
            "canceled",
            {"status": "canceled"},
        )

    return StopResponse(message_id=msg.id, status="canceled")


@router.post("/messages/{message_id}/regenerate", response_model=MessagePairResponse)
async def regenerate_message(
    message_id: uuid.UUID,
    payload: RegenerateRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Any = Depends(get_redis),
) -> MessagePairResponse:
    target = await _get_owned_message(db, message_id, current_user.id)
    chat_session = await _get_owned_session(db, target.session_id, current_user.id)

    msgs_res = await db.execute(
        select(Message)
        .where(Message.session_id == chat_session.id, Message.user_id == current_user.id)
        .order_by(asc(Message.created_at))
    )
    all_msgs = list(msgs_res.scalars().all())

    target_idx = next((i for i, m in enumerate(all_msgs) if m.id == target.id), None)
    if target_idx is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")

    if target.role == "assistant":
        # Find preceding user message
        user_msg = None
        for i in range(target_idx - 1, -1, -1):
            if all_msgs[i].role == "user":
                user_msg = all_msgs[i]
                break
        if user_msg is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No preceding user message found to regenerate from",
            )
        to_delete = all_msgs[target_idx:]
    elif target.role == "user":
        user_msg = target
        to_delete = all_msgs[target_idx + 1 :]
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot regenerate this message role",
        )

    for m in to_delete:
        if m.status in ("pending", "streaming"):
            await stream_manager.stop_generation(m.id, redis_client=redis)
    if to_delete:
        delete_ids = [m.id for m in to_delete]
        await db.execute(delete(Message).where(Message.id.in_(delete_ids)))

    req = payload or RegenerateRequest()
    model = req.model or chat_session.model or DEFAULT_MODEL
    thinking_enabled = (
        req.thinking_enabled
        if req.thinking_enabled is not None
        else chat_session.thinking_enabled
    )
    reasoning_effort = req.reasoning_effort or chat_session.reasoning_effort

    now = datetime.now(timezone.utc)
    assistant_msg = Message(
        session_id=chat_session.id,
        user_id=current_user.id,
        role="assistant",
        content="",
        reasoning_content="",
        status="streaming",
        model=model,
        attachments_json=[],
        created_at=now,
        updated_at=now,
    )
    chat_session.updated_at = now
    db.add(assistant_msg)
    await db.commit()
    await db.refresh(assistant_msg)
    await db.refresh(user_msg)

    deepseek_messages = await _build_deepseek_messages(
        db,
        chat_session,
        current_user.id,
        exclude_message_id=assistant_msg.id,
    )

    stream_manager.start_generation(
        message_id=assistant_msg.id,
        session_id=chat_session.id,
        user_id=current_user.id,
        messages_payload=deepseek_messages,
        model=model,
        thinking_enabled=thinking_enabled,
        reasoning_effort=reasoning_effort,
        api_key=_resolve_user_api_key(current_user),
        redis_client=redis,
    )

    return MessagePairResponse(
        user_message=MessageResponse.model_validate(user_msg),
        assistant_message=MessageResponse.model_validate(assistant_msg),
    )


@router.post("/messages/{message_id}/edit-resend", response_model=MessagePairResponse)
async def edit_and_resend_message(
    message_id: uuid.UUID,
    payload: EditResendRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    redis: Any = Depends(get_redis),
) -> MessagePairResponse:
    user_msg = await _get_owned_message(db, message_id, current_user.id)
    if user_msg.role != "user":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only user messages can be edited and resent",
        )

    chat_session = await _get_owned_session(db, user_msg.session_id, current_user.id)

    msgs_res = await db.execute(
        select(Message)
        .where(Message.session_id == chat_session.id, Message.user_id == current_user.id)
        .order_by(asc(Message.created_at))
    )
    all_msgs = list(msgs_res.scalars().all())
    target_idx = next((i for i, m in enumerate(all_msgs) if m.id == user_msg.id), None)
    if target_idx is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")

    subsequent = all_msgs[target_idx + 1 :]
    for m in subsequent:
        if m.status in ("pending", "streaming"):
            await stream_manager.stop_generation(m.id, redis_client=redis)
    if subsequent:
        await db.execute(delete(Message).where(Message.id.in_([m.id for m in subsequent])))

    now = datetime.now(timezone.utc)
    user_msg.content = payload.content
    user_msg.updated_at = now

    if payload.attachment_ids is not None:
        attachments = await _load_owned_attachments(db, current_user.id, payload.attachment_ids)
        user_msg.attachments_json = _serialize_attachment_refs(attachments)

    model = payload.model or chat_session.model or DEFAULT_MODEL
    thinking_enabled = (
        payload.thinking_enabled
        if payload.thinking_enabled is not None
        else chat_session.thinking_enabled
    )
    reasoning_effort = payload.reasoning_effort or chat_session.reasoning_effort

    assistant_msg = Message(
        session_id=chat_session.id,
        user_id=current_user.id,
        role="assistant",
        content="",
        reasoning_content="",
        status="streaming",
        model=model,
        attachments_json=[],
        created_at=now + timedelta(microseconds=1),
        updated_at=now + timedelta(microseconds=1),
    )
    chat_session.updated_at = now
    db.add(assistant_msg)
    await db.commit()
    await db.refresh(user_msg)
    await db.refresh(assistant_msg)

    deepseek_messages = await _build_deepseek_messages(
        db,
        chat_session,
        current_user.id,
        exclude_message_id=assistant_msg.id,
    )

    stream_manager.start_generation(
        message_id=assistant_msg.id,
        session_id=chat_session.id,
        user_id=current_user.id,
        messages_payload=deepseek_messages,
        model=model,
        thinking_enabled=thinking_enabled,
        reasoning_effort=reasoning_effort,
        api_key=_resolve_user_api_key(current_user),
        redis_client=redis,
    )

    return MessagePairResponse(
        user_message=MessageResponse.model_validate(user_msg),
        assistant_message=MessageResponse.model_validate(assistant_msg),
    )


@router.put("/messages/{message_id}/artifact-state", response_model=ArtifactStateResponse)
async def upsert_artifact_state(
    message_id: uuid.UUID,
    payload: ArtifactStateUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ArtifactStateResponse:
    msg = await _get_owned_message(db, message_id, current_user.id)

    result = await db.execute(
        select(ArtifactState).where(
            ArtifactState.message_id == msg.id,
            ArtifactState.artifact_index == payload.artifact_index,
        )
    )
    artifact_state = result.scalar_one_or_none()
    now = datetime.now(timezone.utc)

    if artifact_state is None:
        artifact_state = ArtifactState(
            message_id=msg.id,
            user_id=current_user.id,
            artifact_index=payload.artifact_index,
            state_json=payload.state_json,
            updated_at=now,
        )
        db.add(artifact_state)
    else:
        artifact_state.state_json = payload.state_json
        artifact_state.updated_at = now

    await db.commit()
    await db.refresh(artifact_state)
    return ArtifactStateResponse.model_validate(artifact_state)
