"""Local sandbox executor: bubblewrap isolation, or an explicitly allowed
unsandboxed subprocess for tests.

Never used as a fallback for the runner/docker backends.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import signal
import tempfile
import time
from pathlib import Path

from app.core.config import get_settings
from app.services.sandbox.types import SandboxRunRequest, SandboxRunResult
from app.services.sandbox.workspace import (
    diff_changed_files,
    normalize_workspace_after_sandbox,
    snapshot_file_mtimes,
)

logger = logging.getLogger(__name__)


def _which_bwrap() -> str | None:
    return shutil.which("bwrap")


def _scrubbed_env() -> dict[str, str]:
    return {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": "/workspace",
        "TMPDIR": "/tmp",
        "PYTHONUNBUFFERED": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def unsandboxed_allowed() -> bool:
    """Unsandboxed host execution is only for tests and must be opted into."""
    if os.environ.get("SANDBOX_ALLOW_UNSANDBOXED") == "1":
        return True
    return bool(getattr(get_settings(), "SANDBOX_ALLOW_UNSANDBOXED", False))


class _Capped:
    def __init__(self, limit: int) -> None:
        self.limit = max(0, limit)
        self.buf = bytearray()
        self.truncated = False

    async def pump(self, stream: asyncio.StreamReader | None) -> None:
        if stream is None:
            return
        while True:
            chunk = await stream.read(16384)
            if not chunk:
                return
            remaining = self.limit - len(self.buf)
            if remaining > 0:
                self.buf.extend(chunk[:remaining])
            if len(chunk) > max(remaining, 0):
                self.truncated = True


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass


async def _run_subprocess(
    argv: list[str],
    *,
    cwd: str,
    env: dict[str, str],
    timeout_sec: int,
    max_output_bytes: int,
) -> tuple[int, str, str, bool, bool]:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    out = _Capped(max_output_bytes)
    err = _Capped(max_output_bytes)
    pumps = [asyncio.create_task(out.pump(proc.stdout)), asyncio.create_task(err.pump(proc.stderr))]
    timed_out = False
    try:
        await asyncio.wait_for(proc.wait(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        timed_out = True
        _kill_group(proc)
        try:
            await asyncio.wait_for(proc.wait(), timeout=3)
        except asyncio.TimeoutError:
            pass
    except asyncio.CancelledError:
        _kill_group(proc)
        raise
    # Make sure no descendant keeps the pipes (and the process group) alive.
    _kill_group(proc)
    try:
        await asyncio.wait_for(asyncio.gather(*pumps, return_exceptions=True), timeout=3)
    except asyncio.TimeoutError:
        for t in pumps:
            t.cancel()
    exit_code = proc.returncode if proc.returncode is not None else (124 if timed_out else -1)
    stdout = bytes(out.buf).decode("utf-8", errors="replace")
    stderr = bytes(err.buf).decode("utf-8", errors="replace")
    if timed_out and not stderr:
        stderr = f"Execution timed out after {timeout_sec}s"
    return exit_code, stdout, stderr, timed_out, out.truncated or err.truncated


def _bwrap_argv(bwrap: str, workspace: Path, inner_argv: list[str]) -> list[str]:
    argv = [
        bwrap,
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin",
        "--setenv", "LANG", "C.UTF-8",
        "--setenv", "HOME", "/workspace",
        "--setenv", "TMPDIR", "/tmp",
        "--setenv", "PYTHONUNBUFFERED", "1",
        "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
        "--bind", str(workspace), "/workspace",
        "--tmpfs", "/tmp",
        "--proc", "/proc",
        "--dev", "/dev",
        "--chdir", "/workspace",
    ]
    for src in ("/usr", "/bin", "/lib", "/lib64"):
        if Path(src).exists():
            argv += ["--ro-bind", src, src]
    for src in ("/etc/ssl", "/etc/resolv.conf", "/usr/local"):
        if Path(src).exists() and not Path(src).is_symlink():
            argv += ["--ro-bind", src, src]
    argv += ["--", *inner_argv]
    return argv


def _error(msg: str, started: float) -> SandboxRunResult:
    return SandboxRunResult(
        ok=False,
        exit_code=1,
        stdout="",
        stderr=msg,
        duration_ms=int((time.monotonic() - started) * 1000),
        error=msg,
    )


async def run_local(request: SandboxRunRequest) -> SandboxRunResult:
    started = time.monotonic()
    workspace = Path(request.workspace_path).resolve()
    if not workspace.is_dir():
        return _error("Workspace does not exist", started)

    before = snapshot_file_mtimes(workspace)
    script_path: Path | None = None
    try:
        if request.kind == "python":
            if not request.code:
                return _error("Missing code", started)
            fd, tmp_name = tempfile.mkstemp(prefix="sbx_", suffix=".py", dir=str(workspace))
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(request.code)
            script_path = Path(tmp_name)
            inner = ["python3", "-u", f"/workspace/{script_path.name}"]
            host_argv = ["python3", "-u", script_path.name]
        elif request.kind == "shell":
            if not request.command:
                return _error("Missing command", started)
            inner = ["bash", "-c", request.command]
            host_argv = ["bash", "-c", request.command]
        else:
            return _error(f"Unknown kind: {request.kind}", started)

        allow_unsandboxed = unsandboxed_allowed()
        bwrap = _which_bwrap()
        force_plain = os.environ.get("SANDBOX_FORCE_SUBPROCESS") == "1"

        if bwrap is not None and not force_plain:
            argv = _bwrap_argv(bwrap, workspace, inner)
            exit_code, stdout, stderr, timed_out, truncated = await _run_subprocess(
                argv,
                cwd="/",
                env=_scrubbed_env(),
                timeout_sec=request.timeout_sec,
                max_output_bytes=request.max_output_bytes,
            )
            if exit_code != 0 and stderr.startswith("bwrap:") and not stdout and allow_unsandboxed:
                logger.warning("bwrap failed to start; unsandboxed subprocess explicitly allowed")
                exit_code, stdout, stderr, timed_out, truncated = await _run_subprocess(
                    host_argv,
                    cwd=str(workspace),
                    env=_scrubbed_env(),
                    timeout_sec=request.timeout_sec,
                    max_output_bytes=request.max_output_bytes,
                )
            elif exit_code != 0 and stderr.startswith("bwrap:") and not stdout:
                return _error(f"Sandbox unavailable: {stderr.strip()}", started)
        elif allow_unsandboxed:
            exit_code, stdout, stderr, timed_out, truncated = await _run_subprocess(
                host_argv,
                cwd=str(workspace),
                env=_scrubbed_env(),
                timeout_sec=request.timeout_sec,
                max_output_bytes=request.max_output_bytes,
            )
        else:
            return _error(
                "Sandbox unavailable: bubblewrap is missing or disabled and unsandboxed execution is not allowed",
                started,
            )

        after = snapshot_file_mtimes(workspace)
        changed = diff_changed_files(before, after)
        if script_path is not None:
            changed = [c for c in changed if c != script_path.name]
        return SandboxRunResult(
            ok=(exit_code == 0) and not timed_out,
            exit_code=int(exit_code) if exit_code is not None else 1,
            stdout=stdout,
            stderr=stderr,
            duration_ms=int((time.monotonic() - started) * 1000),
            timed_out=timed_out,
            truncated=truncated,
            files_changed=changed,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        return _error(str(exc), started)
    finally:
        if script_path is not None:
            try:
                script_path.unlink(missing_ok=True)
            except OSError:
                pass
        normalize_workspace_after_sandbox(workspace)
