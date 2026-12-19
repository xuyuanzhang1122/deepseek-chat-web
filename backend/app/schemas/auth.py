from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field


AllowedModel = Literal["deepseek-flash", "deepseek-v4-pro"]
AllowedTheme = Literal["light", "dark", "auto"]
AllowedReasoningEffort = Literal["low", "high", "max"]


class RegisterRequest(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    invite_code: str | None = None


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=255, description="Username or email")
    password: str = Field(min_length=1, max_length=128)


class UserSettingsUpdate(BaseModel):
    custom_api_key: str | None = Field(
        default=None,
        description="Set a new API key, or empty string '' to clear it. Omit (None) to keep unchanged.",
    )
    theme: AllowedTheme | None = None
    default_model: AllowedModel | None = None
    default_thinking: bool | None = None
    default_reasoning_effort: AllowedReasoningEffort | None = None


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    email: str
    has_custom_api_key: bool = False
    settings_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_user(cls, user: Any) -> "UserResponse":
        return cls(
            id=user.id,
            username=user.username,
            email=user.email,
            has_custom_api_key=bool(user.custom_api_key_encrypted),
            settings_json=user.settings_json or {},
            created_at=user.created_at,
            updated_at=user.updated_at,
        )


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
