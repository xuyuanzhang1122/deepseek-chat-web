from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict


class AttachmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    session_id: uuid.UUID | None = None
    filename: str
    mime_type: str
    size_bytes: int
    kind: str
    parse_status: str
    extracted_text: str | None = None
    rendered_page_count: int = 0
    has_preview: bool = False
    created_at: datetime

    @classmethod
    def from_attachment(cls, att: Any) -> "AttachmentResponse":
        rendered_pages = att.rendered_page_paths or []
        has_preview = (
            (att.kind == "image" and att.parse_status == "ready")
            or len(rendered_pages) > 0
        )
        return cls(
            id=att.id,
            user_id=att.user_id,
            session_id=att.session_id,
            filename=att.filename,
            mime_type=att.mime_type,
            size_bytes=att.size_bytes,
            kind=att.kind,
            parse_status=att.parse_status,
            extracted_text=att.extracted_text,
            rendered_page_count=len(rendered_pages),
            has_preview=has_preview,
            created_at=att.created_at,
        )
