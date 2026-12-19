"""Conversation workspace file listing and download (owner-only)."""
from __future__ import annotations

from pathlib import Path
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.models import ChatSession, User
from app.services.sandbox.workspace import (
    list_workspace_files,
    resolve_workspace_path,
    session_workspace,
)
from sqlalchemy import select

router = APIRouter(tags=["workspace"])


async def _owned_session(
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


@router.get("/sessions/{session_id}/workspace")
async def list_session_workspace(
    session_id: uuid.UUID,
    path: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await _owned_session(db, session_id, current_user.id)
    workspace = session_workspace(str(current_user.id), str(session_id))
    try:
        files = list_workspace_files(workspace, path)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"files": files}


@router.get("/sessions/{session_id}/workspace/file")
async def download_workspace_file(
    session_id: uuid.UUID,
    path: str = Query(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    await _owned_session(db, session_id, current_user.id)
    workspace = session_workspace(str(current_user.id), str(session_id))
    try:
        file_path = resolve_workspace_path(workspace, path)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if not file_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    # Cap download size for safety
    max_bytes = int(get_settings().SANDBOX_MAX_FILE_BYTES) * 8
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found") from exc
    if size > max_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="File too large")
    return FileResponse(
        path=str(file_path),
        filename=file_path.name,
        media_type="application/octet-stream",
    )
