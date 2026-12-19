"""Tool schemas and dispatch for the conversation sandbox."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.core.config import get_settings
from app.services.sandbox.concurrency import get_sandbox_semaphore
from app.services.sandbox.executor import run_sandbox
from app.services.sandbox.types import SandboxRunRequest
from app.services.sandbox.workspace import (
    list_workspace_files,
    read_workspace_file,
    normalize_workspace_after_sandbox,
    session_workspace,
    write_workspace_file,
)

logger = logging.getLogger(__name__)


SANDBOX_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "run_python",
            "description": (
                "Execute Python 3 code in an isolated sandbox for this conversation. "
                "Use for calculation, data processing, generating charts/files, or verifying code. "
                "No network access. Working directory is the conversation workspace."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {
                        "type": "string",
                        "description": "Python source to run. Print results to stdout.",
                    }
                },
                "required": ["code"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": (
                "Run a non-interactive shell command in the isolated sandbox. "
                "Prefer simple one-liners. No network. Cwd is the conversation workspace."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute via bash -lc.",
                    }
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": (
                "List files and directories in this conversation's workspace. "
                "Use before reading/writing to see what exists."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Optional relative subdirectory (default: workspace root).",
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read a text file from this conversation's workspace (size-capped). "
                "Paths must be relative and stay inside the workspace."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative file path inside the workspace.",
                    }
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": (
                "Create or overwrite a text file in this conversation's workspace (size-capped). "
                "Use to save scripts, CSV, JSON, or other outputs the user can download."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative file path inside the workspace.",
                    },
                    "content": {
                        "type": "string",
                        "description": "Full file contents to write (UTF-8).",
                    },
                },
                "required": ["path", "content"],
            },
        },
    },
]


def get_tool_definitions() -> list[dict[str, Any]]:
    return SANDBOX_TOOLS


@dataclass
class ToolContext:
    user_id: UUID | str
    session_id: UUID | str


def _parse_args(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {"_raw": raw}
    return {}


def _request_limits() -> dict[str, Any]:
    settings = get_settings()
    return {
        "timeout_sec": int(settings.SANDBOX_TIMEOUT_SEC),
        "memory_mb": int(settings.SANDBOX_MEMORY_MB),
        "cpus": float(settings.SANDBOX_CPUS),
        "pids_limit": int(settings.SANDBOX_PIDS_LIMIT),
        "max_output_bytes": int(settings.SANDBOX_MAX_OUTPUT_BYTES),
        "docker_image": settings.SANDBOX_DOCKER_IMAGE,
    }


async def execute_tool(name: str, arguments: Any, ctx: ToolContext) -> dict[str, Any]:
    """Execute one tool and return a JSON-serializable result for the model + UI."""
    args = _parse_args(arguments)
    workspace = session_workspace(str(ctx.user_id), str(ctx.session_id))
    limits = _request_limits()
    max_file = int(get_settings().SANDBOX_MAX_FILE_BYTES)

    try:
        if name == "list_files":
            entries = list_workspace_files(workspace, args.get("path"))
            return {"ok": True, "files": entries, "cwd": "."}

        if name == "read_file":
            path = str(args.get("path") or "").strip()
            if not path:
                return {"ok": False, "error": "path is required"}
            text, truncated = read_workspace_file(workspace, path, max_file)
            return {"ok": True, "path": path, "content": text, "truncated": truncated}

        if name == "write_file":
            path = str(args.get("path") or "").strip()
            content = args.get("content")
            if content is None:
                return {"ok": False, "error": "content is required"}
            written = write_workspace_file(workspace, path, str(content), max_file)
            return {
                "ok": True,
                "path": written,
                "bytes": len(str(content).encode("utf-8")),
                "files": [{"path": written}],
            }

        if name == "run_python":
            code = args.get("code")
            if not isinstance(code, str) or not code.strip():
                return {"ok": False, "error": "code is required"}
            sem = get_sandbox_semaphore()
            async with sem:
                result = await run_sandbox(
                    SandboxRunRequest(
                        kind="python",
                        workspace_path=str(workspace),
                        code=code,
                        **limits,
                    )
                )
            normalize_workspace_after_sandbox(workspace)
            return _with_file_refs(result.to_tool_payload())

        if name == "run_shell":
            command = args.get("command")
            if not isinstance(command, str) or not command.strip():
                return {"ok": False, "error": "command is required"}
            sem = get_sandbox_semaphore()
            async with sem:
                result = await run_sandbox(
                    SandboxRunRequest(
                        kind="shell",
                        workspace_path=str(workspace),
                        command=command,
                        **limits,
                    )
                )
            normalize_workspace_after_sandbox(workspace)
            return _with_file_refs(result.to_tool_payload())

        return {"ok": False, "error": f"Unknown tool: {name}"}
    except FileNotFoundError as exc:
        return {"ok": False, "error": str(exc)}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        logger.exception("Tool %s failed: %s", name, exc)
        return {"ok": False, "error": str(exc) or "Tool execution failed"}


def _with_file_refs(payload: dict[str, Any]) -> dict[str, Any]:
    """Use one files shape everywhere: [{"path": ...}], same as list_files."""
    files = payload.get("files")
    if isinstance(files, list):
        payload["files"] = [f if isinstance(f, dict) else {"path": str(f)} for f in files]
    return payload


def tool_result_content_for_model(result: dict[str, Any]) -> str:
    """Compact JSON string fed back to the model as a tool message."""
    try:
        return json.dumps(result, ensure_ascii=False)
    except (TypeError, ValueError):
        return json.dumps(
            {"ok": False, "error": "failed to serialize tool result"},
            ensure_ascii=False,
        )
