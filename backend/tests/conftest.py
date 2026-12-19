import asyncio
from collections.abc import AsyncGenerator
import json
from pathlib import Path
from typing import Any

import fakeredis.aioredis
from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core import database as db_module
from app.core.config import settings
from app.core.redis import set_redis_client
from app.main import app
from app.services.deepseek import DeepSeekClient
from app.services.stream_manager import stream_manager



@pytest.fixture(autouse=True)
def _sandbox_test_defaults(tmp_path, monkeypatch):
    """Use local sandbox + temp workspaces for every test; never hit docker/runner."""
    monkeypatch.setenv("SANDBOX_BACKEND", "local")
    monkeypatch.setenv("SANDBOX_FORCE_SUBPROCESS", "1")
    monkeypatch.setenv("SANDBOX_ALLOW_UNSANDBOXED", "1")  # tests only
    monkeypatch.setenv("SANDBOX_TIMEOUT_SEC", "5")
    monkeypatch.setenv("SANDBOX_MAX_OUTPUT_BYTES", "4096")
    monkeypatch.setenv("SANDBOX_MAX_TOOL_ROUNDS", "4")
    upload = tmp_path / "uploads"
    upload.mkdir()
    monkeypatch.setenv("UPLOAD_DIR", str(upload))
    monkeypatch.setenv("WORKSPACE_DIR", str(upload / "workspaces"))
    # Clear cached settings
    from app.core import config as config_module
    config_module.get_settings.cache_clear()
    config_module.settings = config_module.get_settings()
    from app.services.sandbox.concurrency import reset_sandbox_semaphore_for_tests
    reset_sandbox_semaphore_for_tests()
    yield
    config_module.get_settings.cache_clear()
    config_module.settings = config_module.get_settings()



class FakeDeepSeekClient(DeepSeekClient):
    """Fully mocked DeepSeekClient for tests — never performs network requests."""

    def __init__(
        self,
        *,
        events: list[dict[str, Any]] | None = None,
        delay_seconds: float = 0.0,
        title: str | None = None,
        recorded_calls: list[dict[str, Any]] | None = None,
        api_key: str | None = None,
    ) -> None:
        super().__init__(api_key=api_key or "test-mock-key")
        self._events = events if events is not None else [
            {"type": "reasoning_delta", "delta": "Thinking step 1. "},
            {"type": "content_delta", "delta": "Hello "},
            {"type": "content_delta", "delta": "world!"},
            {"type": "usage", "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}},
        ]
        self._delay_seconds = delay_seconds
        self._title = title
        self._recorded_calls = recorded_calls

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        model: str = "deepseek-flash",
        thinking_enabled: bool = False,
        reasoning_effort: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        if self._recorded_calls is not None:
            self._recorded_calls.append(
                {
                    "api_key": self.api_key,
                    "messages": messages,
                    "model": model,
                    "thinking_enabled": thinking_enabled,
                    "reasoning_effort": reasoning_effort,
                    "tools": tools,
                    "tool_choice": tool_choice,
                }
            )
        saw_complete = False
        for ev in self._events:
            if self._delay_seconds > 0:
                await asyncio.sleep(self._delay_seconds)
            if ev.get("type") == "message_complete":
                saw_complete = True
            yield ev
        if not saw_complete:
            finish = "stop"
            assembled = None
            for ev in reversed(self._events):
                if ev.get("type") != "tool_call":
                    continue
                calls = ev.get("tool_calls")
                if (
                    isinstance(calls, list)
                    and calls
                    and isinstance(calls[0], dict)
                    and calls[0].get("id")
                    and isinstance(calls[0].get("function"), dict)
                    and calls[0]["function"].get("name")
                ):
                    finish = "tool_calls"
                    assembled = calls
                    break
            yield {
                "type": "message_complete",
                "finish_reason": finish,
                "tool_calls": assembled,
            }

    async def generate_title(self, user_text: str, assistant_text: str = "") -> str | None:
        return self._title


def parse_sse_events(raw_text: str) -> list[dict[str, Any]]:
    """Parse an SSE text stream into a list of {id, event, data} dicts."""
    events: list[dict[str, Any]] = []
    blocks = raw_text.strip().split("\n\n")
    for block in blocks:
        if not block.strip():
            continue
        ev_id: str | None = None
        ev_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith(":"):
                continue
            if line.startswith("id:"):
                ev_id = line[3:].strip()
            elif line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if not data_lines:
            continue
        raw_data = "\n".join(data_lines)
        try:
            parsed_data: Any = json.loads(raw_data)
        except json.JSONDecodeError:
            parsed_data = raw_data
        events.append({"id": ev_id, "event": ev_name, "data": parsed_data})
    return events


async def wait_for_stream_tasks(timeout: float = 5.0) -> None:
    """Await all currently registered stream_manager background tasks."""
    tasks = list(stream_manager._tasks.values())
    if tasks:
        await asyncio.wait_for(
            asyncio.gather(*tasks, return_exceptions=True),
            timeout=timeout,
        )


@pytest_asyncio.fixture
async def db_session_factory() -> AsyncGenerator[async_sessionmaker[AsyncSession], None]:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(db_module.Base.metadata.create_all)

    factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    old_factory = db_module.async_session_factory
    db_module.set_session_factory(factory)
    try:
        yield factory
    finally:
        # Cancel/await any remaining background tasks before closing DB
        for task in list(stream_manager._tasks.values()):
            if not task.done():
                task.cancel()
        if stream_manager._tasks:
            await asyncio.gather(*stream_manager._tasks.values(), return_exceptions=True)
        db_module.set_session_factory(old_factory)
        await engine.dispose()


@pytest_asyncio.fixture
async def fake_redis() -> AsyncGenerator[fakeredis.aioredis.FakeRedis, None]:
    redis_client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    set_redis_client(redis_client)
    try:
        yield redis_client
    finally:
        await redis_client.aclose()
        set_redis_client(None)


@pytest_asyncio.fixture
async def client(
    db_session_factory: async_sessionmaker[AsyncSession],
    fake_redis: fakeredis.aioredis.FakeRedis,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[AsyncClient, None]:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "REGISTRATION_ENABLED", True)
    monkeypatch.setattr(settings, "INVITE_CODE", None)
    monkeypatch.setattr(settings, "MAX_UPLOAD_MB", 25)

    stream_manager.set_client_factory(lambda api_key: FakeDeepSeekClient(api_key=api_key))

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    for task in list(stream_manager._tasks.values()):
        if not task.done():
            task.cancel()
    if stream_manager._tasks:
        await asyncio.gather(*stream_manager._tasks.values(), return_exceptions=True)
    stream_manager.reset_client_factory()


async def register_and_login(
    client: AsyncClient,
    username: str,
    email: str,
    password: str = "secret123",
    invite_code: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "username": username,
        "email": email,
        "password": password,
    }
    if invite_code is not None:
        payload["invite_code"] = invite_code
    resp = await client.post("/api/auth/register", json=payload)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return {
        "token": data["access_token"],
        "headers": {"Authorization": f"Bearer {data['access_token']}"},
        "user": data["user"],
    }


@pytest_asyncio.fixture
async def user_a(client: AsyncClient) -> dict[str, Any]:
    return await register_and_login(client, "alice", "alice@example.com")


@pytest_asyncio.fixture
async def user_b(client: AsyncClient) -> dict[str, Any]:
    return await register_and_login(client, "bob", "bob@example.com")
