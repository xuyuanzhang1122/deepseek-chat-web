from httpx import AsyncClient
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.security import decrypt_api_key
from app.models import User


@pytest.mark.asyncio
async def test_register_duplicate_login_me_logout(client: AsyncClient) -> None:
    # Register
    reg_resp = await client.post(
        "/api/auth/register",
        json={
            "username": "charlie",
            "email": "charlie@example.com",
            "password": "password123",
        },
    )
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()
    assert reg_data["access_token"]
    assert reg_data["user"]["username"] == "charlie"
    assert reg_data["user"]["has_custom_api_key"] is False

    # Duplicate username rejected
    dup_user = await client.post(
        "/api/auth/register",
        json={
            "username": "charlie",
            "email": "charlie2@example.com",
            "password": "password123",
        },
    )
    assert dup_user.status_code == 409

    # Duplicate email rejected
    dup_email = await client.post(
        "/api/auth/register",
        json={
            "username": "charlie2",
            "email": "CHARLIE@example.com",
            "password": "password123",
        },
    )
    assert dup_email.status_code == 409

    # Login by username
    login_u = await client.post(
        "/api/auth/login",
        json={"identifier": "charlie", "password": "password123"},
    )
    assert login_u.status_code == 200
    token = login_u.json()["access_token"]

    # Login by email
    login_e = await client.post(
        "/api/auth/login",
        json={"identifier": "charlie@example.com", "password": "password123"},
    )
    assert login_e.status_code == 200

    # Wrong password rejected
    bad_login = await client.post(
        "/api/auth/login",
        json={"identifier": "charlie", "password": "wrongpassword"},
    )
    assert bad_login.status_code == 401

    # /me requires auth
    no_auth = await client.get("/api/auth/me")
    assert no_auth.status_code == 401

    me_resp = await client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "charlie@example.com"

    # /logout
    logout_resp = await client.post(
        "/api/auth/logout",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert logout_resp.status_code == 200
    assert logout_resp.json() == {"ok": True}


@pytest.mark.asyncio
async def test_settings_custom_api_key_encrypted_at_rest(
    client: AsyncClient,
    user_a: dict,
    db_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    secret_key = "sk-deepseek-super-secret-12345"
    resp = await client.put(
        "/api/auth/settings",
        headers=user_a["headers"],
        json={
            "custom_api_key": secret_key,
            "theme": "dark",
            "default_model": "deepseek-v4-pro",
            "default_thinking": True,
            "default_reasoning_effort": "max",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["has_custom_api_key"] is True
    assert secret_key not in resp.text
    assert "custom_api_key_encrypted" not in body
    assert body["settings_json"]["theme"] == "dark"
    assert body["settings_json"]["default_model"] == "deepseek-v4-pro"
    assert body["settings_json"]["default_thinking"] is True
    assert body["settings_json"]["default_reasoning_effort"] == "max"

    # Verify DB stores encrypted ciphertext, not raw key
    async with db_session_factory() as db:
        result = await db.execute(select(User).where(User.username == "alice"))
        db_user = result.scalar_one()
        assert db_user.custom_api_key_encrypted is not None
        assert db_user.custom_api_key_encrypted != secret_key
        assert secret_key not in db_user.custom_api_key_encrypted
        assert decrypt_api_key(db_user.custom_api_key_encrypted) == secret_key

    # Clear custom API key with empty string
    clear_resp = await client.put(
        "/api/auth/settings",
        headers=user_a["headers"],
        json={"custom_api_key": ""},
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["has_custom_api_key"] is False


@pytest.mark.asyncio
async def test_registration_disabled_and_invite_code(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # REGISTRATION_ENABLED=false rejects registration
    monkeypatch.setattr(settings, "REGISTRATION_ENABLED", False)
    disabled_resp = await client.post(
        "/api/auth/register",
        json={
            "username": "blocked_user",
            "email": "blocked@example.com",
            "password": "password123",
        },
    )
    assert disabled_resp.status_code == 403

    # INVITE_CODE enforcement
    monkeypatch.setattr(settings, "REGISTRATION_ENABLED", True)
    monkeypatch.setattr(settings, "INVITE_CODE", "DEEPSEEK-2026")

    missing_code = await client.post(
        "/api/auth/register",
        json={
            "username": "invited_user",
            "email": "invited@example.com",
            "password": "password123",
        },
    )
    assert missing_code.status_code == 403

    wrong_code = await client.post(
        "/api/auth/register",
        json={
            "username": "invited_user",
            "email": "invited@example.com",
            "password": "password123",
            "invite_code": "WRONG-CODE",
        },
    )
    assert wrong_code.status_code == 403

    valid_code = await client.post(
        "/api/auth/register",
        json={
            "username": "invited_user",
            "email": "invited@example.com",
            "password": "password123",
            "invite_code": "DEEPSEEK-2026",
        },
    )
    assert valid_code.status_code == 201
