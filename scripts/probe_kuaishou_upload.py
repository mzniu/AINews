#!/usr/bin/env python3
"""Probe Kuaishou publish page upload surface (no publish)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.utils.config import Config
from src.utils.paths import get_data_dir, resolve_data_path


def main() -> int:
    from sqlalchemy import create_engine, text

    from services.publishing.adapters.kuaishou_form import (
        _locate_kuaishou_file_input,
        ensure_upload_surface,
        upload_kuaishou_video,
    )
    from services.publishing.browser_nav import open_creator_pages
    from services.publishing.browser_session import open_adapter_browser
    from services.publishing.publish_warmup import warmup_creator_session
    from services.publishing.registry import get_platform_config

    engine = create_engine(
        __import__("os").environ.get(
            "INGESTION_DATABASE_URL",
            "postgresql+psycopg://ainews@127.0.0.1:55432/ainews",
        )
    )
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT id, session_path, status
                FROM publisher_accounts
                WHERE platform = 'kuaishou'
                ORDER BY last_login_at DESC NULLS LAST
                LIMIT 1
                """
            )
        ).fetchone()
    if not row:
        print(json.dumps({"error": "no_kuaishou_account"}, ensure_ascii=False))
        return 1
    if row[2] != "active":
        print(json.dumps({"error": "account_not_active", "status": row[2]}, ensure_ascii=False))
        return 1

    cfg = get_platform_config("kuaishou")
    session_file = resolve_data_path(row[1])
    video_candidates = list((get_data_dir() / "videos").glob("*.mp4"))[:1]
    if not video_candidates:
        video_candidates = list((ROOT / "remotion" / "qa-artifacts").glob("*.mp4"))[:1]
    if not video_candidates:
        print(json.dumps({"error": "no_test_video"}, ensure_ascii=False))
        return 1
    video_path = video_candidates[0]

    report: dict = {
        "account_id": row[0],
        "session_path": str(session_file),
        "video": str(video_path),
        "url": None,
        "before": {},
        "after_ensure": {},
        "upload_ok": False,
        "error": None,
    }

    warmup_url = cfg.get("qr_profile", {}).get("post_login_url") or cfg["login_url"]
    target_url = cfg["creator_url"]

    try:
        with open_adapter_browser(session_file, mode="publish") as sess:
            page = sess.page
            open_creator_pages(
                page,
                warmup_url=warmup_url,
                target_url=target_url,
                timeout_ms=60_000,
            )
            warmup_creator_session(page, platform_id="kuaishou")
            report["url"] = page.url

            def count_inputs() -> dict:
                loc = page.locator('input[type="file"]')
                n = loc.count()
                details = []
                for i in range(min(n, 6)):
                    el = loc.nth(i)
                    try:
                        details.append(
                            {
                                "accept": el.get_attribute("accept"),
                                "visible": el.is_visible(timeout=500),
                            }
                        )
                    except Exception as exc:
                        details.append({"error": str(exc)})
                return {"count": n, "inputs": details}

            report["before"] = count_inputs()
            report["before"]["located"] = _locate_kuaishou_file_input(page) is not None
            report["before"]["ensure"] = ensure_upload_surface(page, timeout_ms=15_000)
            report["after_ensure"] = count_inputs()
            report["after_ensure"]["located"] = _locate_kuaishou_file_input(page) is not None

            ok = upload_kuaishou_video(page, str(video_path.resolve()), timeout_ms=120_000)
            report["upload_ok"] = ok
            if not ok:
                report["error"] = "upload_kuaishou_video returned False"

            shot = Config.DATA_DIR / "publish" / "screenshots" / "probe_kuaishou_upload.png"
            shot.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(shot), full_page=True)
            report["screenshot"] = str(shot)

            page.wait_for_timeout(5000)
            report["after_upload_text_snippet"] = (page.inner_text("body") or "")[:800]
    except Exception as exc:
        report["error"] = str(exc)

    sys.stdout.buffer.write(json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"))
    sys.stdout.buffer.write(b"\n")
    return 0 if report.get("upload_ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
