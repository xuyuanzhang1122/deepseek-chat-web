import asyncio
from pathlib import Path
from urllib.parse import quote
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.models import Attachment, ChatSession, User
from app.schemas.file import AttachmentResponse
from app.services.file_parser import (
    build_storage_path,
    generate_preview_bytes,
    parse_attachment,
    sanitize_filename,
)

router = APIRouter(prefix="/files", tags=["files"])

_READ_CHUNK_SIZE = 1024 * 1024  # 1 MiB


def _build_content_disposition(filename: str, disposition: str = "attachment") -> str:
    ascii_fallback = filename.encode("ascii", "ignore").decode("ascii").replace('"', "_") or "file"
    encoded = quote(filename, safe="")
    return f'{disposition}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded}'


async def _get_owned_attachment(
    db: AsyncSession,
    file_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Attachment:
    result = await db.execute(
        select(Attachment).where(
            Attachment.id == file_id,
            Attachment.user_id == user_id,
        )
    )
    attachment = result.scalar_one_or_none()
    if attachment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )
    return attachment


@router.post("", response_model=AttachmentResponse, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    session_id: uuid.UUID | None = Form(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AttachmentResponse:
    if session_id is not None:
        sess_res = await db.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == current_user.id,
            )
        )
        if sess_res.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )

    safe_name = sanitize_filename(file.filename)
    attachment_id = uuid.uuid4()
    storage_path = build_storage_path(
        settings.UPLOAD_DIR,
        current_user.id,
        attachment_id,
        safe_name,
    )
    storage_path.parent.mkdir(parents=True, exist_ok=True)

    max_bytes = settings.max_upload_bytes
    total_bytes = 0
    try:
        with storage_path.open("wb") as out_file:
            while True:
                chunk = await file.read(_READ_CHUNK_SIZE)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_MB} MB",
                    )
                out_file.write(chunk)
    except HTTPException:
        storage_path.unlink(missing_ok=True)
        raise
    except Exception:
        storage_path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()

    if total_bytes == 0:
        storage_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        )

    parse_result = await asyncio.to_thread(
        parse_attachment,
        storage_path,
        filename=safe_name,
        mime_type=file.content_type,
        upload_dir=settings.UPLOAD_DIR,
        user_id=current_user.id,
        attachment_id=attachment_id,
    )

    attachment = Attachment(
        id=attachment_id,
        user_id=current_user.id,
        session_id=session_id,
        filename=safe_name,
        mime_type=parse_result.mime_type or file.content_type or "application/octet-stream",
        size_bytes=total_bytes,
        storage_path=str(storage_path),
        kind=parse_result.kind,
        parse_status=parse_result.parse_status,
        extracted_text=parse_result.extracted_text,
        rendered_page_paths=parse_result.rendered_page_paths,
    )
    db.add(attachment)
    await db.commit()
    await db.refresh(attachment)

    return AttachmentResponse.from_attachment(attachment)


@router.get("/{file_id}")
async def download_file(
    file_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    attachment = await _get_owned_attachment(db, file_id, current_user.id)
    file_path = Path(attachment.storage_path).resolve()
    upload_root = Path(settings.UPLOAD_DIR).resolve()

    if not file_path.is_file() or not file_path.is_relative_to(upload_root):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File content not found",
        )

    return FileResponse(
        path=str(file_path),
        media_type=attachment.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": _build_content_disposition(attachment.filename, "attachment"),
        },
    )


@router.get("/{file_id}/preview")
async def preview_file(
    file_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    attachment = await _get_owned_attachment(db, file_id, current_user.id)

    preview = await asyncio.to_thread(
        generate_preview_bytes,
        kind=attachment.kind,
        storage_path=attachment.storage_path,
        rendered_page_paths=attachment.rendered_page_paths,
    )
    if preview is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Preview not available for this file",
        )

    preview_bytes, media_type = preview
    return Response(
        content=preview_bytes,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )
