"""Per-conversation workspace path helpers with traversal protection."""
from __future__ import annotations

import os
from pathlib import Path
import stat

from app.core.config import get_settings


def workspace_root() -> Path:
    settings = get_settings()
    override = (settings.WORKSPACE_DIR or "").strip()
    if override:
        root = Path(override)
    else:
        root = Path(settings.UPLOAD_DIR) / "workspaces"
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


SANDBOX_UID = 65534
SANDBOX_GID = 65534


def _chmod(path: Path, mode: int) -> None:
    try:
        if stat.S_IMODE(path.stat().st_mode) != mode:
            os.chmod(path, mode)
    except OSError:
        pass


def prepare_workspace_for_sandbox(workspace: Path) -> None:
    """Make one session workspace writable by the sandbox uid (65534).

    Production backend runs as root and /data/uploads is root-owned 0755, so a
    job running as 65534 could not create files. Only the session directory and
    its contents are opened up (dirs 0777, files rw for everyone); the uploads
    root and the workspaces/ and user directories stay 0755.
    """
    _chmod(workspace, 0o777)
    for root, dirs, files in os.walk(workspace, followlinks=False):
        for name in dirs:
            p = Path(root) / name
            if not p.is_symlink():
                _chmod(p, 0o777)
        for name in files:
            p = Path(root) / name
            if p.is_symlink():
                continue
            try:
                mode = stat.S_IMODE(p.stat().st_mode)
            except OSError:
                continue
            _chmod(p, mode | 0o666)


def normalize_workspace_after_sandbox(workspace: Path) -> list[str]:
    """Drop symlinks/special files left by a job and make outputs readable."""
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
        for name in files:
            p = Path(root) / name
            try:
                if p.is_symlink() or not p.is_file():
                    p.unlink()
                    removed.append(str(p.relative_to(workspace)))
                    continue
                mode = stat.S_IMODE(p.stat().st_mode)
            except OSError:
                continue
            _chmod(p, mode | 0o644)
    return removed


def session_workspace(user_id: str, session_id: str) -> Path:
    root = workspace_root()
    path = root / str(user_id) / str(session_id)
    path.mkdir(parents=True, exist_ok=True)
    resolved = path.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("Session workspace escapes the workspace root") from exc
    prepare_workspace_for_sandbox(resolved)
    return resolved


def resolve_workspace_path(workspace: Path, relative: str | None) -> Path:
    """Resolve a relative path inside workspace; raise ValueError on escape."""
    rel = (relative or ".").strip() or "."
    if rel.startswith("/") or rel.startswith("~"):
        raise ValueError("Path must be relative to the conversation workspace")
    # Reject null bytes and Windows-style absolute drives
    if "\0" in rel or "\x00" in rel or (len(rel) >= 2 and rel[1] == ":"):
        raise ValueError("Invalid path")
    candidate = (workspace / rel).resolve()
    workspace_resolved = workspace.resolve()
    try:
        candidate.relative_to(workspace_resolved)
    except ValueError as exc:
        raise ValueError("Path escapes the conversation workspace") from exc
    return candidate


def list_workspace_files(workspace: Path, relative: str | None = None) -> list[dict[str, object]]:
    base = resolve_workspace_path(workspace, relative)
    if not base.exists():
        return []
    if base.is_file():
        stat = base.stat()
        return [
            {
                "path": str(base.relative_to(workspace.resolve())),
                "size": stat.st_size,
                "is_dir": False,
            }
        ]
    entries: list[dict[str, object]] = []
    for root, dirs, files in os.walk(base):
        root_path = Path(root)
        # Stable order
        dirs.sort()
        files.sort()
        for name in dirs:
            p = root_path / name
            rel = str(p.relative_to(workspace.resolve()))
            entries.append({"path": rel + "/", "size": 0, "is_dir": True})
        for name in files:
            p = root_path / name
            rel = str(p.relative_to(workspace.resolve()))
            try:
                size = p.stat().st_size
            except OSError:
                size = 0
            entries.append({"path": rel, "size": size, "is_dir": False})
    return entries


def read_workspace_file(workspace: Path, relative: str, max_bytes: int) -> tuple[str, bool]:
    path = resolve_workspace_path(workspace, relative)
    if not path.is_file():
        raise FileNotFoundError(f"File not found: {relative}")
    data = path.read_bytes()
    truncated = len(data) > max_bytes
    if truncated:
        data = data[:max_bytes]
    # Best-effort text decode
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
    return text, truncated


def write_workspace_file(workspace: Path, relative: str, content: str, max_bytes: int) -> str:
    if relative is None or not str(relative).strip() or str(relative).strip() in (".", "/"):
        raise ValueError("A file path is required")
    raw = content.encode("utf-8")
    if len(raw) > max_bytes:
        raise ValueError(f"File content exceeds limit of {max_bytes} bytes")
    path = resolve_workspace_path(workspace, relative)
    # Disallow writing through symlink escapes: parent must stay in workspace
    missing: list[Path] = []
    probe = path.parent
    ws_resolved = workspace.resolve()
    while probe != ws_resolved and not probe.exists() and ws_resolved in probe.parents:
        missing.append(probe)
        probe = probe.parent
    path.parent.mkdir(parents=True, exist_ok=True)
    for d in missing:
        # New subdirectories must also be writable by sandbox jobs (uid 65534).
        _chmod(d, 0o777)
    path.write_bytes(raw)
    # Keep files written by the backend editable by later sandbox jobs (uid 65534).
    _chmod(path, 0o666)
    return str(path.relative_to(workspace.resolve()))


def snapshot_file_mtimes(workspace: Path) -> dict[str, float]:
    result: dict[str, float] = {}
    if not workspace.exists():
        return result
    for root, _dirs, files in os.walk(workspace):
        for name in files:
            p = Path(root) / name
            try:
                result[str(p.relative_to(workspace.resolve()))] = p.stat().st_mtime
            except OSError:
                continue
    return result


def diff_changed_files(before: dict[str, float], after: dict[str, float]) -> list[str]:
    changed: list[str] = []
    for path, mtime in after.items():
        if path not in before or before[path] != mtime:
            changed.append(path)
    return sorted(changed)
