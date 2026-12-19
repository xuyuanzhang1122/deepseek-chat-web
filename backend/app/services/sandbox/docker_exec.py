"""Docker-based sandbox executor (development only: docker CLI on the same host).

Production uses the sandbox-runner sidecar instead; this module mirrors its
hardening: pinned image from settings, named containers force-removed on
timeout/error, cap-drop, no-new-privileges, capped output reads.
"""
from __future__ import annotations

import asyncio
import os
import shlex
import tempfile
import time
import uuid
from pathlib import Path

from app.core.config import get_settings
from app.services.sandbox.types import SandboxRunRequest, SandboxRunResult
from app.services.sandbox.workspace import (
    diff_changed_files,
    normalize_workspace_after_sandbox,
    snapshot_file_mtimes,
)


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


async def _force_remove(name: str) -> None:
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", "rm", "-f", name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=20)
    except Exception:  # noqa: BLE001
        pass


def _err(msg: str, started: float, code: int = 1) -> SandboxRunResult:
    return SandboxRunResult(
        ok=False, exit_code=code, stdout="", stderr=msg,
        duration_ms=int((time.monotonic() - started) * 1000), error=msg,
    )


async def run_docker(request: SandboxRunRequest) -> SandboxRunResult:
    started = time.monotonic()
    settings = get_settings()
    workspace = Path(request.workspace_path).resolve()
    if not workspace.is_dir():
        return _err("Workspace does not exist", started)

    timeout_sec = max(1, min(int(request.timeout_sec), int(settings.SANDBOX_TIMEOUT_SEC)))
    memory_mb = max(32, min(int(request.memory_mb), int(settings.SANDBOX_MEMORY_MB)))
    cpus = max(0.1, min(float(request.cpus), float(settings.SANDBOX_CPUS)))
    pids_limit = max(8, min(int(request.pids_limit), int(settings.SANDBOX_PIDS_LIMIT)))
    max_output = max(1024, min(int(request.max_output_bytes), int(settings.SANDBOX_MAX_OUTPUT_BYTES)))
    image = settings.SANDBOX_DOCKER_IMAGE

    before = snapshot_file_mtimes(workspace)
    script_path: Path | None = None
    name = f"ds-sbx-{uuid.uuid4().hex[:16]}"
    try:
        if request.kind == "python":
            if not request.code:
                return _err("Missing code", started)
            fd, tmp_name = tempfile.mkstemp(prefix="sbx_", suffix=".py", dir=str(workspace))
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(request.code)
            script_path = Path(tmp_name)
            os.chmod(script_path, 0o644)
            inner = f"python -u /workspace/{shlex.quote(script_path.name)}"
        elif request.kind == "shell":
            if not request.command:
                return _err("Missing command", started)
            inner = f"bash -c {shlex.quote(request.command)}"
        else:
            return _err(f"Unknown kind: {request.kind}", started)

        argv = [
            "docker", "run", "--rm",
            "--name", name,
            "--label", "deepseek-chat.sandbox=1",
            "--network", "none",
            "--memory", f"{memory_mb}m",
            "--memory-swap", f"{memory_mb}m",
            "--cpus", str(cpus),
            "--pids-limit", str(pids_limit),
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=64m",
            "--user", "65534:65534",
            "--workdir", "/workspace",
            "--mount", f"type=bind,source={workspace},target=/workspace",
            "--env", "HOME=/tmp",
            "--env", "TMPDIR=/tmp",
            "--env", "PYTHONUNBUFFERED=1",
            "--env", "PYTHONDONTWRITEBYTECODE=1",
            image,
            "bash", "-c", f"exec timeout -k 2s {timeout_sec}s {inner}",
        ]
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        out, err = _Capped(max_output), _Capped(max_output)
        pumps = [asyncio.create_task(out.pump(proc.stdout)), asyncio.create_task(err.pump(proc.stderr))]
        timed_out = False
        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout_sec + 10)
        except asyncio.TimeoutError:
            timed_out = True
        except asyncio.CancelledError:
            await _force_remove(name)
            raise
        if timed_out:
            await _force_remove(name)
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass
        try:
            await asyncio.wait_for(asyncio.gather(*pumps, return_exceptions=True), timeout=5)
        except asyncio.TimeoutError:
            for t in pumps:
                t.cancel()

        exit_code = proc.returncode if proc.returncode is not None else 124
        if exit_code == 124:
            timed_out = True
        stdout = bytes(out.buf).decode("utf-8", errors="replace")
        stderr = bytes(err.buf).decode("utf-8", errors="replace")
        if timed_out and not stderr:
            stderr = f"Execution timed out after {timeout_sec}s"

        if script_path is not None:
            script_path.unlink(missing_ok=True)
            script_path = None
        normalize_workspace_after_sandbox(workspace)
        after = snapshot_file_mtimes(workspace)
        changed = [c for c in diff_changed_files(before, after) if not c.startswith("sbx_")]
        return SandboxRunResult(
            ok=(exit_code == 0) and not timed_out,
            exit_code=int(exit_code),
            stdout=stdout,
            stderr=stderr,
            duration_ms=int((time.monotonic() - started) * 1000),
            timed_out=timed_out,
            truncated=out.truncated or err.truncated,
            files_changed=changed,
        )
    except FileNotFoundError:
        return _err("docker binary not found on host", started, 127)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        await _force_remove(name)
        return _err(str(exc), started)
    finally:
        if script_path is not None:
            try:
                script_path.unlink(missing_ok=True)
            except OSError:
                pass
