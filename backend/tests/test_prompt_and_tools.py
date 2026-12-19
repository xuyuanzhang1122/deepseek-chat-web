"""Phase 2: system prompt constraints, tool loop, sandbox, workspace isolation."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

import fakeredis.aioredis
from httpx import AsyncClient
import pytest

from app.services.deepseek import DEFAULT_SYSTEM_PROMPT, assemble_tool_call_deltas, finalized_tool_calls
from app.services.sandbox.tools import SANDBOX_TOOLS, ToolContext, execute_tool, get_tool_definitions
from app.services.sandbox.workspace import (
    list_workspace_files,
    read_workspace_file,
    resolve_workspace_path,
    session_workspace,
    write_workspace_file,
)
from app.services.stream_manager import stream_manager
from tests.conftest import FakeDeepSeekClient, parse_sse_events, wait_for_stream_tasks


REQUIRED_PROMPT_SNIPPETS = [
    "DeepSeek Chat",
    "chatai.xumy.art",
    "run_python",
    "run_shell",
    "list_files",
    "read_file",
    "write_file",
    "artifact-html",
    "artifact-svg",
]


def test_default_system_prompt_has_constraints_and_tools() -> None:
    text = DEFAULT_SYSTEM_PROMPT
    assert "豆包" not in text
    for snippet in REQUIRED_PROMPT_SNIPPETS:
        assert snippet in text, f"missing {snippet!r}"
    # Cannot pretend
    assert "不能生成照片" in text or "不能" in text
    assert "导出" in text


def test_tool_definitions_match_prompt() -> None:
    names = {t["function"]["name"] for t in get_tool_definitions()}
    assert names == {"run_python", "run_shell", "list_files", "read_file", "write_file"}
    assert len(SANDBOX_TOOLS) == 5


def test_assemble_tool_call_deltas() -> None:
    buckets: dict[int, dict] = {}
    assemble_tool_call_deltas(
        buckets,
        [
            {
                "index": 0,
                "id": "call_abc",
                "type": "function",
                "function": {"name": "run_python", "arguments": '{"code":'},
            },
            {"index": 0, "function": {"arguments": '"print(1)"}'}},
        ],
    )
    calls = finalized_tool_calls(buckets)
    assert calls[0]["id"] == "call_abc"
    assert calls[0]["function"]["name"] == "run_python"
    assert "print(1)" in calls[0]["function"]["arguments"]


@pytest.mark.asyncio
async def test_workspace_path_traversal_rejected(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "uploads" / "workspaces"))
    from app.core import config as config_module

    config_module.get_settings.cache_clear()
    config_module.settings = config_module.get_settings()

    ws = session_workspace("user-a", "sess-a")
    write_workspace_file(ws, "ok.txt", "hello", 1000)
    with pytest.raises(ValueError):
        resolve_workspace_path(ws, "../escape.txt")
    with pytest.raises(ValueError):
        resolve_workspace_path(ws, "/etc/passwd")
    text, truncated = read_workspace_file(ws, "ok.txt", 1000)
    assert text == "hello"
    assert truncated is False


@pytest.mark.asyncio
async def test_sandbox_python_and_timeout_and_output_cap(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("WORKSPACE_DIR", str(tmp_path / "uploads" / "workspaces"))
    monkeypatch.setenv("SANDBOX_BACKEND", "local")
    monkeypatch.setenv("SANDBOX_FORCE_SUBPROCESS", "1")
    monkeypatch.setenv("SANDBOX_ALLOW_UNSANDBOXED", "1")  # tests only
    monkeypatch.setenv("SANDBOX_TIMEOUT_SEC", "2")
    monkeypatch.setenv("SANDBOX_MAX_OUTPUT_BYTES", "200")
    from app.core import config as config_module
    from app.services.sandbox.concurrency import reset_sandbox_semaphore_for_tests

    config_module.get_settings.cache_clear()
    config_module.settings = config_module.get_settings()
    reset_sandbox_semaphore_for_tests()

    ctx = ToolContext(user_id="u1", session_id="s1")
    ok = await execute_tool("run_python", {"code": "print('hi-sandbox')"}, ctx)
    assert ok["ok"] is True
    assert "hi-sandbox" in ok["stdout"]

    timed = await execute_tool(
        "run_python",
        {"code": "import time; time.sleep(10); print('late')"},
        ctx,
    )
    assert timed["ok"] is False
    assert timed.get("timed_out") is True or timed.get("exit_code") in (124, -9, 1)

    big = await execute_tool(
        "run_python",
        {"code": "print('X' * 5000)"},
        ctx,
    )
    assert big.get("truncated") is True or len(big.get("stdout") or "") <= 200


@pytest.mark.asyncio
async def test_tool_loop_sse_and_db_persistence(
    client: AsyncClient,
    user_a: dict,
) -> None:
    """Fake model requests run_python then returns final answer."""
    call = {
        "id": "call_test_1",
        "type": "function",
        "function": {
            "name": "run_python",
            "arguments": '{"code": "print(2+2)"}',
        },
    }

    class ToolLoopClient(FakeDeepSeekClient):
        def __init__(self, api_key=None):
            super().__init__(api_key=api_key)
            self._round = 0

        async def stream_chat(self, messages, model="deepseek-flash", thinking_enabled=False, reasoning_effort=None, tools=None, tool_choice=None):
            self._round += 1
            if self._round == 1:
                yield {"type": "tool_call", "tool_calls": [call]}
                yield {
                    "type": "message_complete",
                    "finish_reason": "tool_calls",
                    "tool_calls": [call],
                }
            else:
                yield {"type": "content_delta", "delta": "答案是 4"}
                yield {
                    "type": "usage",
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
                yield {
                    "type": "message_complete",
                    "finish_reason": "stop",
                    "tool_calls": None,
                }

    stream_manager.set_client_factory(lambda api_key: ToolLoopClient(api_key=api_key))

    sess = await client.post("/api/sessions", headers=user_a["headers"], json={"title": "Tool Loop"})
    session_id = sess.json()["id"]
    post = await client.post(
        f"/api/sessions/{session_id}/messages",
        headers=user_a["headers"],
        json={"content": "用工具算 2+2"},
    )
    assert post.status_code == 201
    assistant_id = post.json()["assistant_message"]["id"]
    await wait_for_stream_tasks(timeout=15)

    sse = await client.get(f"/api/messages/{assistant_id}/stream", headers=user_a["headers"])
    events = parse_sse_events(sse.text)
    names = [e["event"] for e in events]
    assert "tool_call" in names
    assert "tool_result" in names
    assert names[-1] == "done"

    detail = await client.get(f"/api/sessions/{session_id}", headers=user_a["headers"])
    msg = detail.json()["messages"][-1]
    assert msg["status"] == "completed"
    assert "4" in msg["content"]
    assert msg["tool_calls"]
    assert msg["tool_results"]
    assert msg["tool_calls"][0]["name"] == "run_python"
    assert msg["tool_results"][0]["ok"] is True
    assert "4" in (msg["tool_results"][0].get("stdout") or msg["tool_results"][0]["result"].get("stdout", ""))


@pytest.mark.asyncio
async def test_workspace_user_isolation(
    client: AsyncClient,
    user_a: dict,
    user_b: dict,
) -> None:
    stream_manager.set_client_factory(lambda api_key: FakeDeepSeekClient(api_key=api_key))

    sess_a = await client.post("/api/sessions", headers=user_a["headers"], json={"title": "A"})
    sid_a = sess_a.json()["id"]
    user_id = user_a["user"]["id"]

    ws = session_workspace(str(user_id), str(sid_a))
    write_workspace_file(ws, "secret.txt", "owner-a-only", 1000)

    listed = await client.get(f"/api/sessions/{sid_a}/workspace", headers=user_a["headers"])
    assert listed.status_code == 200
    assert any(f["path"] == "secret.txt" for f in listed.json()["files"])

    denied_list = await client.get(f"/api/sessions/{sid_a}/workspace", headers=user_b["headers"])
    assert denied_list.status_code in (403, 404)

    denied_dl = await client.get(
        f"/api/sessions/{sid_a}/workspace/file",
        headers=user_b["headers"],
        params={"path": "secret.txt"},
    )
    assert denied_dl.status_code in (403, 404)

    ok_dl = await client.get(
        f"/api/sessions/{sid_a}/workspace/file",
        headers=user_a["headers"],
        params={"path": "secret.txt"},
    )
    assert ok_dl.status_code == 200
    assert ok_dl.content == b"owner-a-only"
