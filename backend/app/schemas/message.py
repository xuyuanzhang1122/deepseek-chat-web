from datetime import datetime
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.auth import AllowedModel, AllowedReasoningEffort


class MessageCreate(BaseModel):
    content: str = Field(default="", max_length=200_000)
    attachment_ids: list[uuid.UUID] = Field(default_factory=list)
    model: AllowedModel | None = None
    thinking_enabled: bool | None = None
    reasoning_effort: AllowedReasoningEffort | None = None


class EditResendRequest(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)
    attachment_ids: list[uuid.UUID] | None = None
    model: AllowedModel | None = None
    thinking_enabled: bool | None = None
    reasoning_effort: AllowedReasoningEffort | None = None


class RegenerateRequest(BaseModel):
    model: AllowedModel | None = None
    thinking_enabled: bool | None = None
    reasoning_effort: AllowedReasoningEffort | None = None


class ArtifactStateUpdate(BaseModel):
    artifact_index: int = Field(ge=0)
    state_json: dict[str, Any] = Field(default_factory=dict)


class ArtifactStateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    message_id: uuid.UUID
    artifact_index: int
    state_json: dict[str, Any]
    updated_at: datetime


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    user_id: uuid.UUID
    role: str
    content: str
    reasoning_content: str
    status: str
    model: str | None = None
    error_message: str | None = None
    attachments_json: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] | None = None
    tool_results: list[dict[str, Any]] | None = None
    token_usage: dict[str, Any] | None = None
    created_at: datetime
    updated_at: datetime


class MessagePairResponse(BaseModel):
    user_message: MessageResponse
    assistant_message: MessageResponse


class StopResponse(BaseModel):
    message_id: uuid.UUID
    status: str
