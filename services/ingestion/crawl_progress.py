"""Per-crawl-job progress lines shown on the crawl task page."""
from __future__ import annotations

from datetime import datetime, timezone

from src.utils.beijing_time import format_beijing_datetime
from src.utils.paths import get_data_dir

_LIMIT = 400


def crawl_progress_path(job_id: str):
    safe = "".join(ch for ch in str(job_id) if ch.isalnum() or ch in "-_")
    return get_data_dir() / "logs" / "crawl-jobs" / f"{safe}.log"


def append_crawl_progress(job_id: str | None, message: str) -> None:
    text = (message or "").strip()
    if not job_id or not text:
        return
    path = crawl_progress_path(job_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = format_beijing_datetime(datetime.now(timezone.utc))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{stamp} | {text}\n")


def read_crawl_progress(job_id: str, *, limit: int = _LIMIT) -> str:
    path = crawl_progress_path(job_id)
    if not path.is_file():
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    cap = max(1, int(limit))
    if len(lines) > cap:
        lines = lines[-cap:]
    return "\n".join(lines)
