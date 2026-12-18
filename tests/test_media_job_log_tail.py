from __future__ import annotations

import os
from pathlib import Path

from services.ingestion import media_job_query


def _write_log(path: Path, count: int, *, job_id: str) -> list[str]:
    rows = [f"line-{index:03d} {job_id} log payload" for index in range(count)]
    path.write_text("\r\n".join(rows) + "\r\n", encoding="utf-8")
    return rows


def _set_age(path: Path, age_seconds: int) -> None:
    timestamp = 1_800_000_000 - age_seconds
    os.utime(path, (timestamp, timestamp))


def test_streamed_log_tail_preserves_exact_cap_and_truncation(tmp_path, monkeypatch):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    monkeypatch.setattr(media_job_query, "get_data_dir", lambda: tmp_path)

    newest = log_dir / "newest.log"
    middle = log_dir / "middle.log"
    oldest = log_dir / "oldest.log"
    exact_rows = _write_log(newest, 50, job_id="job-exact")
    _write_log(middle, 10, job_id="job-exact")
    _write_log(oldest, 10, job_id="job-exact")
    _set_age(newest, 0)
    _set_age(middle, 10)
    _set_age(oldest, 20)

    exact = media_job_query.tail_logs_for_media_job(
        job_id="job-exact",
        article_id="article-exact",
        lines=50,
    )
    assert exact["text"].splitlines() == exact_rows
    assert exact["matched_lines"] == 50
    assert exact["truncated"] is False
    assert exact["log_files_scanned"] == ["newest.log", "middle.log", "oldest.log"]

    overflow_rows = []
    overflow_rows.extend(_write_log(newest, 30, job_id="job-overflow"))
    overflow_rows.extend(_write_log(middle, 30, job_id="job-overflow"))
    overflow_rows.extend(_write_log(oldest, 30, job_id="job-overflow"))
    overflow = media_job_query.tail_logs_for_media_job(
        job_id="job-overflow",
        article_id="article-overflow",
        lines=50,
    )
    assert overflow["text"].splitlines() == overflow_rows[-50:]
    assert overflow["matched_lines"] == 50
    assert overflow["truncated"] is True


def test_streamed_log_tail_discards_a_file_that_fails_mid_read(tmp_path, monkeypatch):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    monkeypatch.setattr(media_job_query, "get_data_dir", lambda: tmp_path)

    newest = log_dir / "newest.log"
    broken = log_dir / "broken.log"
    oldest = log_dir / "oldest.log"
    newest_rows = _write_log(newest, 20, job_id="job-partial")
    _write_log(broken, 20, job_id="job-partial")
    oldest_rows = _write_log(oldest, 20, job_id="job-partial")
    _set_age(newest, 0)
    _set_age(broken, 10)
    _set_age(oldest, 20)

    original_open = Path.open

    class PartialRead:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return self.handle.__exit__(*args)

        def __iter__(self):
            for index, row in enumerate(self.handle):
                if index == 10:
                    raise OSError("simulated log read error")
                yield row

    def open_with_partial_failure(path, *args, **kwargs):
        handle = original_open(path, *args, **kwargs)
        if path == broken:
            return PartialRead(handle)
        return handle

    monkeypatch.setattr(Path, "open", open_with_partial_failure)
    result = media_job_query.tail_logs_for_media_job(
        job_id="job-partial",
        article_id="article-partial",
        lines=50,
    )

    assert result["text"].splitlines() == newest_rows + oldest_rows
    assert result["matched_lines"] == 40
    assert result["truncated"] is False
    assert result["log_files_scanned"] == ["newest.log", "broken.log", "oldest.log"]
