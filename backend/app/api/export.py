import asyncio
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import quote
import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import asc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models import ChatSession, Message, User
from app.services.exporter import ExportDocument, ExportFormat, ExportMessage, render_export
from app.services.file_parser import sanitize_filename

router = APIRouter(prefix="/export", tags=["export"])


class ExportRequest(BaseModel):
    scope: Literal["message", "session"]
    id: uuid.UUID
    format: ExportFormat
    include_reasoning: bool = False


def _content_disposition(filename: str) -> str:
    ascii_fallback = filename.encode("ascii", "ignore").decode("ascii").replace('"', "_") or "export"
    encoded = quote(filename, safe="")
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}'


@router.post("")
async def export_content(
    payload: ExportRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    if payload.scope == "session":
        sess_res = await db.execute(
            select(ChatSession).where(
                ChatSession.id == payload.id,
                ChatSession.user_id == current_user.id,
            )
        )
        chat_session = sess_res.scalar_one_or_none()
        if chat_session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )

        msg_res = await db.execute(
            select(Message)
            .where(
                Message.session_id == chat_session.id,
                Message.user_id == current_user.id,
            )
            .order_by(asc(Message.created_at))
        )
        messages = list(msg_res.scalars().all())
        title = chat_session.title or "Chat Export"
        model_name = chat_session.model
    else:
        msg_res = await db.execute(
            select(Message).where(
                Message.id == payload.id,
                Message.user_id == current_user.id,
            )
        )
        msg = msg_res.scalar_one_or_none()
        if msg is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Message not found",
            )
        messages = [msg]
        title = f"Message {str(msg.id)[:8]}"
        model_name = msg.model

    export_doc = ExportDocument(
        title=title,
        model=model_name,
        exported_at=datetime.now(timezone.utc),
        include_reasoning=payload.include_reasoning,
        messages=[
            ExportMessage(
                role=m.role,
                content=m.content or "",
                reasoning_content=m.reasoning_content or "",
                model=m.model,
                created_at=m.created_at,
            )
            for m in messages
        ],
    )

    content_bytes, media_type = await asyncio.to_thread(render_export, export_doc, payload.format)
    safe_stem = sanitize_filename(title).rstrip(".") or "export"
    filename = f"{safe_stem}.{payload.format}"

    return Response(
        content=content_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": _content_disposition(filename),
        },
    )
