"""Phase 2 hardening: no unsandboxed fallback, runner auth, workspace permissions."""
from __future__ import annotations

import importlib.util
import os
import stat
from pathlib import Path

import pytest

from app.services.sandbox import executor
from app.services.sandbox import local as local_module
from app.services.sandbox.runner_client import run_via_runner
from app.services.sandbox.types import SandboxRunRequest
from app.services.sandbox.workspace import (
    session_workspace,
    write_workspace_file,
)

RUNNER_APP = Path(__file__).resolve().parents[2] / "sandbox-runner" / "app.py"


def _mode(p: Path) -> int:
    return stat.S_IMODE(p.stat().st_mode)


async def test_unknown_backend_refuses(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SANDBOX_BACKEND", "runner-typo")
    from app.core import config as config_module

    config_module.get_settings.cache_clear()
    result = await executor.run_sandbox(
        SandboxRunRequest(kind="shell", workspace_path=str(tmp_path), command="touch pwned")
    )
    assert result.ok is False
    assert "Unknown SANDBOX_BACKEND" in (result.error or "")
    assert not (tmp_path / "pwned").exists()


async def test_runner_failure_never_runs_locally(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SANDBOX_BACKEND", "runner")
    monkeypatch.setenv("SANDBOX_RUNNER_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("SANDBOX_RUNNER_TOKEN", "0123456789abcdef0123")
    from app.core import config as config_module

    config_module.get_settings.cache_clear()

    async def boom(*_a, **_k):
        raise AssertionError("local backend must not run when runner is selected")

    monkeypatch.setattr(local_module, "run_local", boom)
    result = await executor.run_sandbox(
        SandboxRunRequest(kind="shell", workspace_path=str(tmp_path), command="touch pwned")
    )
    assert result.ok is False
    assert result.error
    assert not (tmp_path / "pwned").exists()


async def test_runner_requires_token(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("SANDBOX_RUNNER_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("SANDBOX_RUNNER_TOKEN", "change-me-sandbox-token")
    from app.core import config as config_module

    config_module.get_settings.cache_clear()
    result = await run_via_runner(
        SandboxRunRequest(kind="shell", workspace_path=str(tmp_path), command="true")
    )
    assert result.ok is False
    assert "TOKEN" in (result.error or "")


async def test_local_without_bwrap_refuses_unless_allowed(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(local_module, "_which_bwrap", lambda: None)
    monkeypatch.delenv("SANDBOX_ALLOW_UNSANDBOXED", raising=False)
    monkeypatch.setenv("SANDBOX_FORCE_SUBPROCESS", "1")
    from app.core import config as config_module

    config_module.get_settings.cache_clear()
    result = await local_module.run_local(
        SandboxRunRequest(kind="shell", workspace_path=str(tmp_path), command="touch pwned")
    )
    assert result.ok is False
    assert "not allowed" in (result.error or "")
    assert not (tmp_path / "pwned").exists()

    monkeypatch.setenv("SANDBOX_ALLOW_UNSANDBOXED", "1")
    result = await local_module.run_local(
        SandboxRunRequest(kind="shell", workspace_path=str(tmp_path), command="echo allowed")
    )
    assert result.ok is True
    assert "allowed" in result.stdout


async def test_bwrap_isolates_filesystem(monkeypatch, tmp_path) -> None:
    if local_module._which_bwrap() is None:
        pytest.skip("bubblewrap not installed")
    monkeypatch.delenv("SANDBOX_FORCE_SUBPROCESS", raising=False)
    secret = tmp_path / "outside-secret.txt"
    secret.write_text("outside", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    result = await local_module.run_local(
        SandboxRunRequest(
            kind="shell",
            workspace_path=str(ws),
            command=f"cat {secret} 2>&1 || true; echo in-sandbox > made.txt",
        )
    )
    if not result.ok and "Sandbox unavailable" in (result.error or ""):
        pytest.skip("bubblewrap cannot create namespaces here")
    assert result.stdout.strip() == "" or "No such file" in result.stdout
    assert "outside\n" not in result.stdout
    assert (ws / "made.txt").exists()


def test_workspace_permissions_for_sandbox_user(tmp_path) -> None:
    ws = session_workspace("user-1", "sess-1")
    assert _mode(ws) == 0o777
    root = ws.parent.parent
    assert _mode(root) & 0o002 == 0
    assert _mode(ws.parent) & 0o002 == 0
    assert _mode(Path(os.environ["UPLOAD_DIR"])) & 0o002 == 0
    write_workspace_file(ws, "sub/dir/file.txt", "hello", 1000)
    assert _mode(ws / "sub") == 0o777
    assert _mode(ws / "sub" / "dir") == 0o777
    assert _mode(ws / "sub" / "dir" / "file.txt") & 0o006 == 0o006


def _load_runner(monkeypatch, **env):
    for key in (
        "SANDBOX_RUNNER_TOKEN",
        "SANDBOX_HOST_ROOT",
        "SANDBOX_HOST_UPLOADS_ROOT",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    spec = importlib.util.spec_from_file_location("sandbox_runner_app", RUNNER_APP)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_runner_config_requires_token_and_host_root(monkeypatch) -> None:
    runner = _load_runner(monkeypatch, SANDBOX_HOST_UPLOADS_ROOT="/host/uploads")
    assert runner._config_problem() == "SANDBOX_RUNNER_TOKEN is empty"
    runner = _load_runner(
        monkeypatch,
        SANDBOX_RUNNER_TOKEN="change-me-sandbox-token",
        SANDBOX_HOST_UPLOADS_ROOT="/host/uploads",
    )
    assert "insecure default" in (runner._config_problem() or "")
    runner = _load_runner(monkeypatch, SANDBOX_RUNNER_TOKEN="0123456789abcdef0123")
    assert "SANDBOX_HOST_ROOT" in (runner._config_problem() or "")
    runner = _load_runner(
        monkeypatch,
        SANDBOX_RUNNER_TOKEN="0123456789abcdef0123",
        SANDBOX_HOST_UPLOADS_ROOT="/var/lib/docker/volumes/deepseek-chat-web_uploads/_data",
    )
    assert runner._config_problem() is None
    assert runner._host_root() == "/var/lib/docker/volumes/deepseek-chat-web_uploads/_data/workspaces"


def test_runner_translates_to_host_path_and_rejects_escapes(monkeypatch, tmp_path) -> None:
    allowed = tmp_path / "uploads" / "workspaces"
    session = allowed / "u1" / "s1"
    session.mkdir(parents=True)
    (allowed / "u1" / "s2").mkdir()
    (allowed / "u1" / "link").symlink_to(allowed / "u1" / "s2")
    runner = _load_runner(
        monkeypatch,
        SANDBOX_RUNNER_TOKEN="0123456789abcdef0123",
        SANDBOX_ALLOWED_ROOT=str(allowed),
        SANDBOX_CONTAINER_UPLOADS_ROOT=str(tmp_path / "uploads"),
        SANDBOX_HOST_UPLOADS_ROOT="/var/lib/docker/volumes/proj_uploads/_data",
    )
    from fastapi import HTTPException

    container, host = runner._validate_workspace(str(session))
    assert container == session.resolve()
    assert host == "/var/lib/docker/volumes/proj_uploads/_data/workspaces/u1/s1"

    for bad in (
        str(allowed),
        str(allowed / "u1"),
        str(allowed / "u1" / "link"),
        str(session / ".." / ".." / ".."),
        "/etc",
        "relative/path",
    ):
        with pytest.raises(HTTPException) as exc:
            runner._validate_workspace(bad)
        assert exc.value.status_code == 400


def test_runner_clamps_limits(monkeypatch) -> None:
    runner = _load_runner(
        monkeypatch,
        SANDBOX_RUNNER_TOKEN="0123456789abcdef0123",
        SANDBOX_HOST_UPLOADS_ROOT="/host/uploads",
        SANDBOX_MEMORY_MB="256",
        SANDBOX_TIMEOUT_SEC="30",
    )
    assert runner._clamp_int(100000, runner.MAX_MEMORY_MB, floor=32) == 256
    assert runner._clamp_int(None, runner.MAX_TIMEOUT_SEC) == 30
    assert runner._clamp_float(64.0, runner.MAX_CPUS) == runner.MAX_CPUS
    body = runner.RunBody(kind="shell", workspace_path="/x", docker_image="evil:latest")
    assert runner.IMAGE != "evil:latest"
    assert body.docker_image == "evil:latest"  # accepted but never used
