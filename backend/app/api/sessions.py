import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models import ArtifactState, ChatSession, Message, User
from app.schemas.message import ArtifactStateResponse, MessageResponse
from app.schemas.session import (
    SessionCreate,
    SessionDetailResponse,
    SessionResponse,
    SessionUpdate,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])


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
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found",
        )
    return chat_session


@router.get("", response_model=list[SessionResponse])
async def list_sessions(
    q: str | None = Query(default=None, max_length=255),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[SessionResponse]:
    stmt = select(ChatSession).where(ChatSession.user_id == current_user.id)
    if q and q.strip():
        stmt = stmt.where(ChatSession.title.ilike(f"%{q.strip()}%"))
    stmt = stmt.order_by(desc(ChatSession.updated_at))

    result = await db.execute(stmt)
    sessions = result.scalars().all()
    return [SessionResponse.model_validate(s) for s in sessions]


@router.post("", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: SessionCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SessionResponse:
    user_settings = current_user.settings_json or {}
    model = payload.model or user_settings.get("default_model", "deepseek-flash")
    thinking_enabled = (
        payload.thinking_enabled
        if payload.thinking_enabled is not None
        else bool(user_settings.get("default_thinking", False))
    )
    reasoning_effort = (
        payload.reasoning_effort
        or user_settings.get("default_reasoning_effort", "high")
    )

    chat_session = ChatSession(
        user_id=current_user.id,
        title=payload.title.strip() or "New Chat",
        model=model,
        thinking_enabled=thinking_enabled,
        reasoning_effort=reasoning_effort,
        system_prompt=payload.system_prompt,
    )
    db.add(chat_session)
    await db.commit()
    await db.refresh(chat_session)
    return SessionResponse.model_validate(chat_session)


@router.get("/{session_id}", response_model=SessionDetailResponse)
async def get_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SessionDetailResponse:
    chat_session = await _get_owned_session(db, session_id, current_user.id)

    msg_result = await db.execute(
        select(Message)
        .where(Message.session_id == chat_session.id, Message.user_id == current_user.id)
        .order_by(asc(Message.created_at))
    )
    messages = msg_result.scalars().all()
    message_ids = [m.id for m in messages]

    artifact_states: list[ArtifactState] = []
    if message_ids:
        art_result = await db.execute(
            select(ArtifactState)
            .where(
                ArtifactState.message_id.in_(message_ids),
                ArtifactState.user_id == current_user.id,
            )
            .order_by(asc(ArtifactState.artifact_index))
        )
        artifact_states = list(art_result.scalars().all())

    return SessionDetailResponse(
        id=chat_session.id,
        user_id=chat_session.user_id,
        title=chat_session.title,
        model=chat_session.model,
        thinking_enabled=chat_session.thinking_enabled,
        reasoning_effort=chat_session.reasoning_effort,
        system_prompt=chat_session.system_prompt,
        created_at=chat_session.created_at,
        updated_at=chat_session.updated_at,
        messages=[MessageResponse.model_validate(m) for m in messages],
        artifact_states=[ArtifactStateResponse.model_validate(a) for a in artifact_states],
    )


@router.patch("/{session_id}", response_model=SessionResponse)
async def update_session(
    session_id: uuid.UUID,
    payload: SessionUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SessionResponse:
    chat_session = await _get_owned_session(db, session_id, current_user.id)

    if payload.title is not None:
        chat_session.title = payload.title.strip() or chat_session.title
    if payload.model is not None:
        chat_session.model = payload.model
    if payload.thinking_enabled is not None:
        chat_session.thinking_enabled = payload.thinking_enabled
    if payload.reasoning_effort is not None:
        chat_session.reasoning_effort = payload.reasoning_effort
    if payload.system_prompt is not None:
        chat_session.system_prompt = payload.system_prompt

    await db.commit()
    await db.refresh(chat_session)
    return SessionResponse.model_validate(chat_session)


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    chat_session = await _get_owned_session(db, session_id, current_user.id)
    await db.delete(chat_session)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
