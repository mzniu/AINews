"""Open a path the director showed in the conversation."""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from src.utils.paths import get_data_dir, get_resource_dir, resolve_data_path

_BLOCKED_OPEN = frozenset({
    ".exe", ".bat", ".cmd", ".com", ".scr", ".ps1", ".vbs", ".msi", ".dll", ".lnk", ".hta",
})


class OpenPathError(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def _under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


def _temp_roots() -> list[Path]:
    roots = [Path(tempfile.gettempdir())]
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        roots.append(Path(local) / "AINews" / "premium-tmp")
    return roots


def _job_workspace(job_id: str, path: Path) -> bool:
    prefix = f"premium-{job_id}"
    for parent in (path, *path.parents):
        name = parent.name
        if name != prefix and not name.startswith(prefix + "-"):
            continue
        return any(_under(parent, root) for root in _temp_roots())
    return False


def _allowed(job_id: str, path: Path) -> bool:
    roots = [
        get_data_dir(),
        get_data_dir() / "premium-remotion" / str(job_id),
        get_resource_dir(),
    ]
    if any(_under(path, root) for root in roots):
        return True
    return _job_workspace(job_id, path)


def resolve_conversation_path(job_id: str, raw: str) -> Path:
    text = (raw or "").strip().strip('"').strip("'")
    if not text or "\x00" in text or ".." in Path(text).parts:
        raise OpenPathError("没有可以打开的文件")
    candidate = Path(text)
    if not candidate.is_absolute():
        cleaned = text.replace("\\", "/").lstrip("/")
        if not cleaned.startswith("data/"):
            raise OpenPathError("只能打开本任务目录里的文件", 403)
        candidate = resolve_data_path(cleaned)
    try:
        resolved = candidate.resolve(strict=False)
    except OSError as exc:
        raise OpenPathError("文件不在了", 404) from exc
    if not _allowed(job_id, resolved):
        raise OpenPathError("这个路径不在本任务可以打开的目录里", 403)
    if not resolved.exists():
        raise OpenPathError("文件不在了", 404)
    return resolved


def launch_conversation_path(path: Path, *, reveal: bool) -> None:
    if path.is_file() and not reveal and path.suffix.lower() in _BLOCKED_OPEN:
        raise OpenPathError("这个文件不能直接打开")
    if os.name != "nt":
        target = path if path.is_dir() or not reveal else path.parent
        subprocess.Popen(["xdg-open", str(target)])
        return
    if path.is_dir():
        subprocess.Popen(["explorer", str(path)])
        return
    if reveal:
        subprocess.Popen(["explorer", f"/select,{path}"])
        return
    os.startfile(str(path))  # type: ignore[attr-defined]
