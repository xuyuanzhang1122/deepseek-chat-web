"""Shared sandbox request/result types."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class SandboxRunRequest:
    kind: str  # python | shell
    workspace_path: str
    code: str | None = None
    command: str | None = None
    timeout_sec: int = 30
    memory_mb: int = 256
    cpus: float = 0.5
    pids_limit: int = 64
    max_output_bytes: int = 65536
    docker_image: str = "python:3.12-slim"


@dataclass
class SandboxRunResult:
    ok: bool
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool = False
    truncated: bool = False
    error: str | None = None
    files_changed: list[str] = field(default_factory=list)

    def to_tool_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": self.ok,
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_ms": self.duration_ms,
            "timed_out": self.timed_out,
            "truncated": self.truncated,
        }
        if self.error:
            payload["error"] = self.error
        if self.files_changed:
            payload["files"] = self.files_changed
        return payload
