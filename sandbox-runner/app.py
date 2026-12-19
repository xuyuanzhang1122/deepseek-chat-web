"""Privileged sandbox runner sidecar — owns docker.sock; backend calls over HTTP.

Security notes:
- Requires a non-empty SANDBOX_RUNNER_TOKEN that is not the compose placeholder;
  otherwise the process refuses to start.
- The job image and resource ceilings come from this service's own environment;
  request values can only lower them.
- Bind-mount sources are resolved by the HOST docker daemon, so the validated
  container path is translated to the host path via SANDBOX_HOST_ROOT (or
  SANDBOX_HOST_UPLOADS_ROOT) before it is passed to docker.
- Every job container gets a unique name and is force-removed on timeout,
  output overflow, disk overflow, cancellation, or error.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import os
import posixpath
import shlex
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

logger = logging.getLogger("sandbox-runner")

PLACEHOLDER_TOKEN = "change-me-sandbox-token"
SANDBOX_UID = 65534
SANDBOX_GID = 65534


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


ALLOWED_ROOT = Path(os.environ.get("SANDBOX_ALLOWED_ROOT", "/data/uploads/workspaces")).resolve()
CONTAINER_UPLOADS_ROOT = Path(os.environ.get("SANDBOX_CONTAINER_UPLOADS_ROOT", "/data/uploads")).resolve()
TOKEN = os.environ.get("SANDBOX_RUNNER_TOKEN", "").strip()
IMAGE = os.environ.get("SANDBOX_DOCKER_IMAGE", "python:3.12-slim").strip() or "python:3.12-slim"

MAX_TIMEOUT_SEC = max(1, _env_int("SANDBOX_TIMEOUT_SEC", 30))
MAX_MEMORY_MB = max(32, _env_int("SANDBOX_MEMORY_MB", 256))
MAX_CPUS = max(0.1, _env_float("SANDBOX_CPUS", 0.5))
MAX_PIDS = max(8, _env_int("SANDBOX_PIDS_LIMIT", 64))
MAX_OUTPUT_BYTES = max(1024, _env_int("SANDBOX_MAX_OUTPUT_BYTES", 65536))
MAX_WORKSPACE_BYTES = max(1024 * 1024, _env_int("SANDBOX_WORKSPACE_MAX_BYTES", 64 * 1024 * 1024))
MAX_WORKSPACE_FILES = max(10, _env_int("SANDBOX_WORKSPACE_MAX_FILES", 2000))
MAX_CONCURRENT = max(1, _env_int("SANDBOX_MAX_CONCURRENT", 2))
TMPFS_MB = max(8, _env_int("SANDBOX_TMPFS_MB", 64))

_semaphore: asyncio.Semaphore | None = None


def _get_semaphore() -> asyncio.Semaphore:
    global _semaphore
    if _semaphore is None:
        _semaphore = asyncio.Semaphore(MAX_CONCURRENT)
    return _semaphore


def _token_problem() -> str | None:
    if not TOKEN:
        return "SANDBOX_RUNNER_TOKEN is empty"
    if TOKEN == PLACEHOLDER_TOKEN:
        return "SANDBOX_RUNNER_TOKEN is the insecure default"
    return None


def _host_root() -> str | None:
    """Host path that corresponds to ALLOWED_ROOT, as seen by the docker daemon."""
    direct = os.environ.get("SANDBOX_HOST_ROOT", "").strip()
    if direct:
        return posixpath.normpath(direct) if direct.startswith("/") else None
    uploads = os.environ.get("SANDBOX_HOST_UPLOADS_ROOT", "").strip()
    if not uploads or not uploads.startswith("/"):
        return None
    try:
        suffix = ALLOWED_ROOT.relative_to(CONTAINER_UPLOADS_ROOT)
    except ValueError:
        return None
    return posixpath.normpath(posixpath.join(uploads, str(suffix)))


def _config_problem() -> str | None:
    problem = _token_problem()
    if problem:
        return problem
    if _host_root() is None:
        return (
            "SANDBOX_HOST_ROOT (or SANDBOX_HOST_UPLOADS_ROOT) must be set to an absolute host path "
            "so bind mounts point at the real uploads volume"
        )
    return None


@asynccontextmanager
async def lifespan(_: FastAPI):
    problem = _config_problem()
    if problem:
        logger.error("sandbox-runner refusing to start: %s", problem)
        raise RuntimeError(f"sandbox-runner configuration error: {problem}")
    await _cleanup_stale_containers()
    yield


app = FastAPI(title="DeepSeek Chat Sandbox Runner", version="0.2.0", lifespan=lifespan)


class RunBody(BaseModel):
    kind: str
    workspace_path: str
    code: str | None = None
    command: str | None = None
    # Hints only: clamped to this runner's configured ceilings.
    timeout_sec: int | None = None
    memory_mb: int | None = None
    cpus: float | None = None
    pids_limit: int | None = None
    max_output_bytes: int | None = None
    # Accepted for backward compatibility but ignored: the image is pinned by config.
    docker_image: str | None = None


def _clamp_int(value: int | None, ceiling: int, floor: int = 1) -> int:
    if value is None:
        return ceiling
    try:
        v = int(value)
    except (TypeError, ValueError):
        return ceiling
    return max(floor, min(v, ceiling))


def _clamp_float(value: float | None, ceiling: float, floor: float = 0.1) -> float:
    if value is None:
        return ceiling
    try:
        v = float(value)
    except (TypeError, ValueError):
        return ceiling
    return max(floor, min(v, ceiling))


def _auth(token: str | None) -> None:
    problem = _config_problem()
    if problem:
        raise HTTPException(status_code=503, detail=f"sandbox-runner misconfigured: {problem}")
    if not token or not hmac.compare_digest(token.encode(), TOKEN.encode()):
        raise HTTPException(status_code=401, detail="Unauthorized")


def _validate_workspace(path_str: str) -> tuple[Path, str]:
    """Return (container path, host bind source) for a validated session workspace."""
    if not path_str or "\x00" in path_str or not path_str.startswith("/"):
        raise HTTPException(status_code=400, detail="workspace_path must be absolute")
    raw = Path(path_str)
    if raw.is_symlink():
        raise HTTPException(status_code=400, detail="workspace_path must not be a symlink")
    path = raw.resolve()
    try:
        rel = path.relative_to(ALLOWED_ROOT)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="workspace_path outside allowed root") from exc
    parts = rel.parts
    # Expect workspaces/{user_id}/{session_id}; never mount the root or a user dir itself.
    if len(parts) != 2 or any(p in (".", "..") or p.startswith(".") for p in parts):
        raise HTTPException(status_code=400, detail="workspace_path must be a session workspace")
    if not path.is_dir():
        raise HTTPException(status_code=400, detail="workspace_path is not a directory")

    host_root = _host_root()
    if host_root is None:
        raise HTTPException(status_code=503, detail="sandbox-runner host root not configured")
    host_path = posixpath.normpath(posixpath.join(host_root, *parts))
    if not (host_path.startswith(host_root.rstrip("/") + "/")):
        raise HTTPException(status_code=400, detail="translated workspace escapes host root")
    if "," in host_path:
        raise HTTPException(status_code=400, detail="invalid workspace path")
    return path, host_path


def _workspace_usage(workspace: Path) -> tuple[int, int]:
    total = 0
    count = 0
    for root, dirs, files in os.walk(workspace, followlinks=False):
        count += len(dirs)
        for name in files:
            count += 1
            try:
                st = os.lstat(os.path.join(root, name))
            except OSError:
                continue
            total += st.st_size
    return total, count


def _snapshot(workspace: Path) -> dict[str, tuple[int, int]]:
    snap: dict[str, tuple[int, int]] = {}
    for root, _dirs, files in os.walk(workspace):
        for name in files:
            p = Path(root) / name
            try:
                st = p.lstat()
                snap[str(p.relative_to(workspace))] = (st.st_mtime_ns, st.st_size)
            except OSError:
                continue
    return snap


def _make_readable(workspace: Path) -> list[str]:
    """Remove symlinks/special files created by the job and make outputs readable
    by the backend and other uids. Returns removed entries."""
    removed: list[str] = []
    for root, dirs, files in os.walk(workspace, topdown=True, followlinks=False):
        for name in list(dirs):
            p = Path(root) / name
            if p.is_symlink():
                dirs.remove(name)
                try:
                    p.unlink()
                    removed.append(str(p.relative_to(workspace)))
                except OSError:
                    pass
                continue
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
        for name in files:
            p = Path(root) / name
            try:
                st = p.lstat()
            except OSError:
                continue
            if p.is_symlink() or not os.path.isfile(p):
                # Symlinks and special files (fifos, sockets, devices) are dropped.
                try:
                    p.unlink()
                    removed.append(str(p.relative_to(workspace)))
                except OSError:
                    pass
                continue
            try:
                mode = st.st_mode & 0o777
                os.chmod(p, (mode | 0o644) & ~0o022 | 0o600)
            except OSError:
                pass
    return removed


async def _docker(*args: str, timeout: float = 15) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        "docker", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        out, err = b"", b"timeout"
    return proc.returncode if proc.returncode is not None else -1, out, err


async def _force_remove(name: str) -> None:
    for _ in range(3):
        code, _out, err = await _docker("rm", "-f", name, timeout=20)
        if code == 0 or b"No such container" in err:
            return
        await asyncio.sleep(0.5)
    logger.warning("failed to force-remove sandbox container %s", name)


async def _cleanup_stale_containers() -> None:
    code, out, _err = await _docker("ps", "-aq", "--filter", "label=deepseek-chat.sandbox=1")
    if code != 0:
        return
    ids = [line for line in out.decode().split() if line]
    if ids:
        await _docker("rm", "-f", *ids, timeout=60)


class _CappedReader:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.buf = bytearray()
        self.truncated = False
        self.overflow = asyncio.Event()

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
                self.overflow.set()


def _fail(msg: str, started: float, code: int = 1) -> dict[str, Any]:
    return {
        "ok": False,
        "exit_code": code,
        "stdout": "",
        "stderr": msg,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "timed_out": False,
        "truncated": False,
        "error": msg,
        "files_changed": [],
    }


async def _docker_run(body: RunBody, workspace: Path, host_workspace: str) -> dict[str, Any]:
    started = time.monotonic()
    timeout_sec = _clamp_int(body.timeout_sec, MAX_TIMEOUT_SEC)
    memory_mb = _clamp_int(body.memory_mb, MAX_MEMORY_MB, floor=32)
    cpus = _clamp_float(body.cpus, MAX_CPUS)
    pids_limit = _clamp_int(body.pids_limit, MAX_PIDS, floor=8)
    max_output = _clamp_int(body.max_output_bytes, MAX_OUTPUT_BYTES, floor=1024)

    if body.kind == "python":
        if not body.code:
            return _fail("Missing code", started)
    elif body.kind == "shell":
        if not body.command:
            return _fail("Missing command", started)
    else:
        return _fail(f"Unknown kind: {body.kind}", started)

    async with _get_semaphore():
        script_path: Path | None = None
        name = f"ds-sbx-{uuid.uuid4().hex[:16]}"
        try:
            if body.kind == "python":
                fd, tmp_name = tempfile.mkstemp(prefix="sbx_", suffix=".py", dir=str(workspace))
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(body.code or "")
                script_path = Path(tmp_name)
                # mkstemp creates 0600 owned by the runner; the job runs as 65534.
                os.chmod(script_path, 0o644)
                inner = f"python -u /workspace/{shlex.quote(script_path.name)}"
            else:
                inner = f"bash -c {shlex.quote(body.command or '')}"

            before = _snapshot(workspace)
            file_cap_kb = max(1024, MAX_WORKSPACE_BYTES // 1024)
            # ulimit -f caps any single file; the watchdog below caps the whole workspace.
            wrapped = f"ulimit -f {file_cap_kb}; exec timeout -k 2s {timeout_sec}s {inner}"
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
                "--tmpfs", f"/tmp:rw,noexec,nosuid,nodev,size={TMPFS_MB}m",
                "--user", f"{SANDBOX_UID}:{SANDBOX_GID}",
                "--workdir", "/workspace",
                "--mount", f"type=bind,source={host_workspace},target=/workspace",
                "--env", "HOME=/tmp",
                "--env", "TMPDIR=/tmp",
                "--env", "PYTHONUNBUFFERED=1",
                "--env", "PYTHONDONTWRITEBYTECODE=1",
                IMAGE,
                "bash", "-c", wrapped,
            ]
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
            )
            out_reader = _CappedReader(max_output)
            err_reader = _CappedReader(max_output)
            pumps = [
                asyncio.create_task(out_reader.pump(proc.stdout)),
                asyncio.create_task(err_reader.pump(proc.stderr)),
            ]
            wait_task = asyncio.create_task(proc.wait())
            overflow_tasks = [
                asyncio.create_task(out_reader.overflow.wait()),
                asyncio.create_task(err_reader.overflow.wait()),
            ]

            timed_out = False
            output_overflow = False
            disk_exceeded = False
            deadline = time.monotonic() + timeout_sec + 10
            try:
                while True:
                    done, _pending = await asyncio.wait(
                        [wait_task, *overflow_tasks],
                        timeout=0.5,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if wait_task in done:
                        break
                    if any(t in done for t in overflow_tasks):
                        output_overflow = True
                        break
                    used, count = _workspace_usage(workspace)
                    if used > MAX_WORKSPACE_BYTES or count > MAX_WORKSPACE_FILES:
                        disk_exceeded = True
                        break
                    if time.monotonic() > deadline:
                        timed_out = True
                        break
            finally:
                for t in overflow_tasks:
                    t.cancel()

            if timed_out or output_overflow or disk_exceeded or not wait_task.done():
                await _force_remove(name)
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            try:
                await asyncio.wait_for(asyncio.shield(wait_task), timeout=10)
            except asyncio.TimeoutError:
                wait_task.cancel()
            try:
                await asyncio.wait_for(asyncio.gather(*pumps, return_exceptions=True), timeout=5)
            except asyncio.TimeoutError:
                for t in pumps:
                    t.cancel()

            exit_code = proc.returncode if proc.returncode is not None else 124
            stdout = bytes(out_reader.buf).decode("utf-8", errors="replace")
            stderr = bytes(err_reader.buf).decode("utf-8", errors="replace")
            truncated = out_reader.truncated or err_reader.truncated
            if exit_code in (124, 137) and not (output_overflow or disk_exceeded):
                # 124: inner timeout. 137: killed; treat as timeout only if near deadline.
                if exit_code == 124 or time.monotonic() - started >= timeout_sec:
                    timed_out = True
            if timed_out and not stderr:
                stderr = f"Execution timed out after {timeout_sec}s"
            error: str | None = None
            if output_overflow:
                note = f"[output exceeded {max_output} bytes; execution stopped]"
                stderr = (stderr + "\n" + note).strip()
            if disk_exceeded:
                error = "workspace disk limit exceeded"
                stderr = (stderr + f"\n[workspace exceeded {MAX_WORKSPACE_BYTES} bytes or {MAX_WORKSPACE_FILES} files; execution stopped]").strip()

            if script_path is not None:
                try:
                    script_path.unlink(missing_ok=True)
                except OSError:
                    pass
            if not disk_exceeded:
                # A fast job can finish between watchdog polls; check once more.
                used, count = _workspace_usage(workspace)
                if used > MAX_WORKSPACE_BYTES or count > MAX_WORKSPACE_FILES:
                    disk_exceeded = True
                    error = "workspace disk limit exceeded"
                    stderr = (stderr + f"\n[workspace exceeded {MAX_WORKSPACE_BYTES} bytes or {MAX_WORKSPACE_FILES} files]").strip()
            removed = _make_readable(workspace)
            after = _snapshot(workspace)
            changed = sorted(
                rel for rel, sig in after.items() if before.get(rel) != sig
            )[:200]
            ok = exit_code == 0 and not timed_out and not disk_exceeded and not output_overflow
            result = {
                "ok": ok,
                "exit_code": int(exit_code),
                "stdout": stdout,
                "stderr": stderr,
                "duration_ms": int((time.monotonic() - started) * 1000),
                "timed_out": timed_out,
                "truncated": truncated or output_overflow,
                "error": error,
                "files_changed": changed,
            }
            if removed:
                result["removed_unsafe_files"] = removed
            return result
        except asyncio.CancelledError:
            await _force_remove(name)
            raise
        except FileNotFoundError:
            await _force_remove(name)
            return _fail("docker not found", started, 127)
        except Exception as exc:  # noqa: BLE001
            await _force_remove(name)
            logger.exception("sandbox job failed")
            return _fail(str(exc), started)
        finally:
            if script_path is not None:
                try:
                    script_path.unlink(missing_ok=True)
                except OSError:
                    pass


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    problem = _config_problem()
    if problem:
        raise HTTPException(status_code=503, detail=problem)
    return {"status": "ok"}


@app.post("/v1/run")
async def run(
    body: RunBody,
    x_sandbox_token: str | None = Header(default=None),
) -> dict[str, Any]:
    _auth(x_sandbox_token)
    workspace, host_workspace = _validate_workspace(body.workspace_path)
    return await _docker_run(body, workspace, host_workspace)
