"""HTTP client for the privileged sandbox-runner sidecar."""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import get_settings
from app.services.sandbox.types import SandboxRunRequest, SandboxRunResult

logger = logging.getLogger(__name__)


async def run_via_runner(request: SandboxRunRequest) -> SandboxRunResult:
    base = (get_settings().SANDBOX_RUNNER_URL or "").rstrip("/")
    if not base:
        return SandboxRunResult(
            ok=False, exit_code=1, stdout="", stderr="", duration_ms=0, error="SANDBOX_RUNNER_URL not configured"
        )
    headers = {"Content-Type": "application/json"}
    token = (get_settings().SANDBOX_RUNNER_TOKEN or "").strip()
    if not token or token == "change-me-sandbox-token":
        return SandboxRunResult(
            ok=False,
            exit_code=1,
            stdout="",
            stderr="",
            duration_ms=0,
            error="SANDBOX_RUNNER_TOKEN is missing or insecure",
        )
    headers["X-Sandbox-Token"] = token

    payload: dict[str, Any] = {
        "kind": request.kind,
        "workspace_path": request.workspace_path,
        "code": request.code,
        "command": request.command,
        "timeout_sec": request.timeout_sec,
        "memory_mb": request.memory_mb,
        "cpus": request.cpus,
        "pids_limit": request.pids_limit,
        "max_output_bytes": request.max_output_bytes,
    }

    timeout = httpx.Timeout(request.timeout_sec + 15.0, connect=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(f"{base}/v1/run", headers=headers, json=payload)
        if resp.status_code >= 400:
            return SandboxRunResult(
                ok=False,
                exit_code=1,
                stdout="",
                stderr=resp.text[:500],
                duration_ms=0,
                error=f"sandbox-runner HTTP {resp.status_code}",
            )
        data = resp.json()
        return SandboxRunResult(
            ok=bool(data.get("ok")),
            exit_code=int(data["exit_code"]) if data.get("exit_code") is not None else 1,
            stdout=str(data.get("stdout") or ""),
            stderr=str(data.get("stderr") or ""),
            duration_ms=int(data.get("duration_ms") or 0),
            timed_out=bool(data.get("timed_out")),
            truncated=bool(data.get("truncated")),
            error=data.get("error"),
            files_changed=list(data.get("files_changed") or data.get("files") or []),
        )
    except Exception as exc:
        logger.warning("sandbox-runner call failed: %s", exc)
        return SandboxRunResult(
            ok=False, exit_code=1, stdout="", stderr=str(exc), duration_ms=0, error=str(exc)
        )
