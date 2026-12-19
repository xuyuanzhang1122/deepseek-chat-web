from datetime import datetime
import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.auth import AllowedModel, AllowedReasoningEffort
from app.schemas.message import ArtifactStateResponse, MessageResponse


class SessionCreate(BaseModel):
    title: str = Field(default="New Chat", min_length=1, max_length=255)
    model: AllowedModel | None = None
    thinking_enabled: bool | None = None
    reasoning_effort: AllowedReasoningEffort | None = None
    system_prompt: str | None = None


class SessionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    model: AllowedModel | None = None
    thinking_enabled: bool | None = None
    reasoning_effort: AllowedReasoningEffort | None = None
    system_prompt: str | None = None


class SessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    model: str
    thinking_enabled: bool
    reasoning_effort: str
    system_prompt: str | None = None
    created_at: datetime
    updated_at: datetime


class SessionDetailResponse(SessionResponse):
    messages: list[MessageResponse] = Field(default_factory=list)
    artifact_states: list[ArtifactStateResponse] = Field(default_factory=list)
