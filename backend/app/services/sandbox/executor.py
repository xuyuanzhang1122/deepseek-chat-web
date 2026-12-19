"""Select sandbox backend from get_settings().

runner: HTTP to the sandbox-runner sidecar (production).
docker: docker CLI on the same host (development only).
local / bwrap: bubblewrap on this host; unsandboxed only if explicitly allowed.

A failure of one backend is returned as an error result; it never falls back to
another backend, and never to unsandboxed execution on the backend host.
"""
from __future__ import annotations

import logging

from app.core.config import get_settings
from app.services.sandbox.types import SandboxRunRequest, SandboxRunResult

logger = logging.getLogger(__name__)


async def run_sandbox(request: SandboxRunRequest) -> SandboxRunResult:
    backend = (get_settings().SANDBOX_BACKEND or "local").strip().lower()

    if backend in ("runner", "remote"):
        from app.services.sandbox.runner_client import run_via_runner

        return await run_via_runner(request)
    if backend == "docker":
        from app.services.sandbox.docker_exec import run_docker

        return await run_docker(request)
    if backend in ("local", "bwrap"):
        from app.services.sandbox.local import run_local

        return await run_local(request)
    logger.error("Unknown SANDBOX_BACKEND %r; refusing to execute", backend)
    return SandboxRunResult(
        ok=False,
        exit_code=1,
        stdout="",
        stderr="",
        duration_ms=0,
        error=f"Unknown SANDBOX_BACKEND: {backend}",
    )
