from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    encrypt_api_key,
    hash_password,
    verify_password,
)
from app.models import User
from app.schemas.auth import (
    AuthTokenResponse,
    LoginRequest,
    RegisterRequest,
    UserResponse,
    UserSettingsUpdate,
)

router = APIRouter(prefix="/auth", tags=["auth"])

DEFAULT_USER_SETTINGS = {
    "theme": "light",
    "default_model": "deepseek-flash",
    "default_thinking": False,
    "default_reasoning_effort": "high",
}


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthTokenResponse:
    if not settings.REGISTRATION_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is currently disabled",
        )

    if settings.INVITE_CODE:
        if not payload.invite_code or payload.invite_code.strip() != settings.INVITE_CODE.strip():
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid invite code",
            )

    normalized_email = payload.email.strip().lower()
    normalized_username = payload.username.strip()

    existing = await db.execute(
        select(User).where(
            or_(User.username == normalized_username, User.email == normalized_email)
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email already registered",
        )

    user = User(
        username=normalized_username,
        email=normalized_email,
        password_hash=hash_password(payload.password),
        settings_json=dict(DEFAULT_USER_SETTINGS),
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token = create_access_token(subject=str(user.id))
    return AuthTokenResponse(
        access_token=token,
        user=UserResponse.from_user(user),
    )


@router.post("/login", response_model=AuthTokenResponse)
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
) -> AuthTokenResponse:
    identifier = payload.identifier.strip()
    result = await db.execute(
        select(User).where(
            or_(User.username == identifier, User.email == identifier.lower())
        )
    )
    user = result.scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )

    token = create_access_token(subject=str(user.id))
    return AuthTokenResponse(
        access_token=token,
        user=UserResponse.from_user(user),
    )


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.from_user(current_user)


@router.post("/logout")
async def logout(current_user: User = Depends(get_current_user)) -> dict[str, bool]:
    # JWT is stateless; client discards the token.
    return {"ok": True}


@router.put("/settings", response_model=UserResponse)
async def update_settings(
    payload: UserSettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserResponse:
    new_settings = dict(DEFAULT_USER_SETTINGS)
    if current_user.settings_json:
        new_settings.update(current_user.settings_json)

    if payload.theme is not None:
        new_settings["theme"] = payload.theme
    if payload.default_model is not None:
        new_settings["default_model"] = payload.default_model
    if payload.default_thinking is not None:
        new_settings["default_thinking"] = payload.default_thinking
    if payload.default_reasoning_effort is not None:
        new_settings["default_reasoning_effort"] = payload.default_reasoning_effort

    current_user.settings_json = new_settings

    if payload.custom_api_key is not None:
        stripped = payload.custom_api_key.strip()
        if stripped == "":
            current_user.custom_api_key_encrypted = None
        else:
            current_user.custom_api_key_encrypted = encrypt_api_key(stripped)

    await db.commit()
    await db.refresh(current_user)
    return UserResponse.from_user(current_user)
