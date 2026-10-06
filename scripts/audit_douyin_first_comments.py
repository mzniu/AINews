"""Read-only audit: did each Douyin first comment land on the right work?

Usage:
  python scripts/audit_douyin_first_comments.py --days 7

Matches jobs to works by exact title, then reads the work's comment list and
checks whether the job's first_comment_text appears as an author comment.
Also scans pinned works for stray first comments.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from services.publishing.human_interaction import open_stealth_browser
from services.publishing.session_store import load_encrypted
from src.db.engine import get_session_factory
from src.db.models.publishing import PublisherAccount, PublishJob
from src.utils.paths import get_data_dir, resolve_data_path

WORK_LIST_JS = """
async (cursor) => {
  const url = `https://creator.douyin.com/janus/douyin/creator/pc/work_list?status=0&count=20&max_cursor=${cursor}&scene=star_atlas&device_platform=android&aid=1128`;
  const r = await fetch(url, {credentials: 'include'});
  return await r.json();
}
"""

def _norm(s: str | None) -> str:
    return "".join((s or "").split())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--pages", type=int, default=4)
    args = parser.parse_args()

    since = datetime.utcnow() - timedelta(days=args.days)
    with get_session_factory()() as session:
        account = session.query(PublisherAccount).filter(PublisherAccount.platform == "douyin").first()
        jobs = (
            session.query(PublishJob)
            .filter(
                PublishJob.account_id == account.id,
                PublishJob.status == "published",
                PublishJob.published_at >= since,
            )
            .order_by(PublishJob.published_at.desc())
            .all()
        )
        job_rows = [
            {
                "id": j.id,
                "title": j.title,
                "published_at": j.published_at,
                "post_id": j.platform_post_id,
                "comment_status": j.comment_status,
                "comment_text": j.first_comment_text,
            }
            for j in jobs
        ]
        session_path = resolve_data_path(account.session_path)

    out_dir = get_data_dir() / "publish" / "spike"
    out_dir.mkdir(parents=True, exist_ok=True)
    temp_state = out_dir / "_audit_douyin_state.json"
    temp_state.write_bytes(load_encrypted(session_path))
    playwright = sync_playwright().start()
    browser = None
    report: list[dict] = []
    try:
        browser, context = open_stealth_browser(playwright, headless=False, storage_state=str(temp_state))
        page = context.new_page()
        page.goto("https://creator.douyin.com/creator-micro/content/manage", wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(6000)

        works: list[dict] = []
        cursor = 0
        for _ in range(args.pages):
            body = page.evaluate(WORK_LIST_JS, cursor)
            works.extend(body.get("aweme_list") or [])
            if not body.get("has_more"):
                break
            cursor = body.get("max_cursor") or 0
            page.wait_for_timeout(1500)
        print(f"works fetched: {len(works)}")

        def comments_of(aweme_id: str) -> list[dict]:
            # Bare fetch is rejected as logged-out; let the page issue its own signed request.
            with page.expect_response(
                lambda r: "comment/list/select" in r.url and f"aweme_id={aweme_id}" in r.url,
                timeout=30_000,
            ) as resp_info:
                page.goto(
                    f"https://creator.douyin.com/creator-micro/interactive/comment?item_id={aweme_id}",
                    wait_until="domcontentloaded",
                    timeout=45_000,
                )
            body = resp_info.value.json()
            page.wait_for_timeout(1500)
            return body.get("comments") or []

        author_uid = None
        for job in job_rows:
            match = [w for w in works if _norm(w.get("item_title")) == _norm(job["title"])]
            entry = {
                "title": job["title"],
                "published_at": job["published_at"].isoformat() if job["published_at"] else None,
                "stored_post_id": job["post_id"],
                "comment_status": job["comment_status"],
                "title_matches": [w["aweme_id"] for w in match],
            }
            if len(match) == 1:
                w = match[0]
                entry["aweme_id"] = w["aweme_id"]
                entry["create_time_minus_published"] = int(
                    w["create_time"] - job["published_at"].replace(tzinfo=timezone.utc).timestamp()
                ) if job["published_at"] else None
                if job["comment_status"] == "posted" and job["comment_text"]:
                    try:
                        cms = comments_of(w["aweme_id"])
                    except Exception as exc:
                        entry["comment_fetch_error"] = str(exc)[:200]
                        report.append(entry)
                        continue
                    author_uid = author_uid or str((w.get("author") or {}).get("uid") or "")
                    texts = [_norm(c.get("text")) for c in cms if str((c.get("user") or {}).get("uid")) == author_uid]
                    entry["author_comments"] = texts[:5]
                    entry["first_comment_on_work"] = _norm(job["comment_text"]) in texts
            report.append(entry)

        pinned = [w for w in works if w.get("is_pinned")]
        posted_texts = {_norm(j["comment_text"]) for j in job_rows if j["comment_text"]}
        stray: list[dict] = []
        for w in pinned:
            try:
                pinned_comments = comments_of(w["aweme_id"])
            except Exception:
                continue
            for c in pinned_comments:
                if _norm(c.get("text")) in posted_texts:
                    stray.append({"pinned_aweme": w["aweme_id"], "pinned_title": w.get("item_title"), "text": c.get("text")})

        result = {"jobs": report, "stray_on_pinned": stray, "works_fetched": len(works)}
        out = out_dir / "audit_douyin_first_comments.json"
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        ok = sum(1 for r in report if r.get("first_comment_on_work") is True)
        bad = [r for r in report if r.get("first_comment_on_work") is False]
        unmatched = [r for r in report if len(r["title_matches"]) != 1]
        print(f"jobs={len(report)} comment_ok={ok} comment_missing={len(bad)} title_unmatched={len(unmatched)} stray_on_pinned={len(stray)}")
        for r in bad:
            print("MISSING", r["published_at"], r["title"])
        for r in unmatched:
            print("UNMATCHED", r["published_at"], r["title"], r["title_matches"])
        for s in stray:
            print("STRAY", s)
        print(f"-> {out}")
        return 0
    finally:
        if browser is not None:
            browser.close()
        playwright.stop()
        temp_state.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
