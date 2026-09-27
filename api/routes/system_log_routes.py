"""Read application log files under the data directory (desktop / local server)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from src.utils.paths import get_data_dir

router = APIRouter(prefix="/api/system/logs", tags=["system-logs"])

_SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+\.log$")
_MAX_TAIL_LINES = 2000
_MAX_TAIL_BYTES = 1_048_576


def _logs_dir() -> Path:
    return get_data_dir() / "logs"


def _resolve_log_file(name: str | None) -> Path:
    log_dir = _logs_dir()
    if not log_dir.is_dir():
        raise HTTPException(status_code=404, detail="日志目录不存在")

    if name:
        if not _SAFE_NAME.match(name) or ".." in name or "/" in name or "\\" in name:
            raise HTTPException(status_code=400, detail="无效的日志文件名")
        path = log_dir / name
        if not path.is_file():
            raise HTTPException(status_code=404, detail="日志文件不存在")
        return path

    candidates = [
        p
        for p in log_dir.iterdir()
        if p.is_file() and p.suffix == ".log" and p.stat().st_size > 0
    ]
    if not candidates:
        raise HTTPException(status_code=404, detail="暂无日志文件")
    return max(candidates, key=lambda p: p.stat().st_mtime)


def _read_tail(path: Path, lines: int, max_bytes: int) -> tuple[str, bool]:
    line_cap = min(max(1, lines), _MAX_TAIL_LINES)
    byte_cap = min(max(4096, max_bytes), _MAX_TAIL_BYTES)
    chunk = 65536
    data = b""
    truncated = False
    with path.open("rb") as handle:
        handle.seek(0, 2)
        pos = handle.tell()
        while pos > 0 and len(data) < byte_cap:
            read_size = min(chunk, pos)
            pos -= read_size
            handle.seek(pos)
            data = handle.read(read_size) + data
        if pos > 0:
            truncated = True
    text = data.decode("utf-8", errors="replace")
    parts = text.splitlines()
    if len(parts) > line_cap:
        truncated = True
        parts = parts[-line_cap:]
    return "\n".join(parts), truncated


class LogFileRow(BaseModel):
    name: str
    size_bytes: int
    modified_at: str


@router.get("")
def list_logs():
    log_dir = _logs_dir()
    rows: list[LogFileRow] = []
    if log_dir.is_dir():
        for path in sorted(log_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not path.is_file():
                continue
            if path.suffix != ".log":
                continue
            stat = path.stat()
            rows.append(
                LogFileRow(
                    name=path.name,
                    size_bytes=stat.st_size,
                    modified_at=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
                )
            )
    default_name = rows[0].name if rows else None
    return {
        "log_dir": str(log_dir),
        "files": rows,
        "default_file": default_name,
    }


class LogTailResponse(BaseModel):
    name: str
    path: str
    lines: int
    truncated: bool
    text: str


@router.get("/tail", response_model=LogTailResponse)
def tail_log(
    name: str | None = Query(None, description="日志文件名，省略则取最近更新的 .log"),
    lines: int = Query(400, ge=1, le=_MAX_TAIL_LINES),
    max_bytes: int = Query(512_000, ge=4096, le=_MAX_TAIL_BYTES),
):
    path = _resolve_log_file(name)
    text, truncated = _read_tail(path, lines, max_bytes)
    return LogTailResponse(
        name=path.name,
        path=str(path),
        lines=lines,
        truncated=truncated,
        text=text,
    )
