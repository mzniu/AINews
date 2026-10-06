"""Read-only probe: capture creator-center work-list API responses per platform.

Usage:
  python scripts/probe_post_identity.py --platform douyin
  python scripts/probe_post_identity.py --platform kuaishou --wait-sec 40

Output: data/publish/spike/post_identity_<platform>.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from services.publishing.human_interaction import open_stealth_browser
from services.publishing.session_store import load_encrypted
from src.db.engine import get_session_factory
from src.db.models.publishing import PublisherAccount
from src.utils.paths import get_data_dir, resolve_data_path

LIST_URLS = {
    "douyin": "https://creator.douyin.com/creator-micro/content/manage",
    "kuaishou": "https://cp.kuaishou.com/article/manage/video",
    "wechat_channels": "https://channels.weixin.qq.com/platform/post/list",
    "xiaohongshu": "https://creator.xiaohongshu.com/new/note-manager",
}
SKIP_HINTS = ("monitor", "log", "report", "slardar", "mcs", "collect", "track", "beacon")


def _pick_account(platform: str) -> PublisherAccount | None:
    with get_session_factory()() as session:
        return (
            session.query(PublisherAccount)
            .filter(PublisherAccount.platform == platform)
            .order_by(PublisherAccount.last_login_at.desc())
            .first()
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--platform", required=True, choices=sorted(LIST_URLS))
    parser.add_argument("--wait-sec", type=int, default=25)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--url", default="", help="override list page url")
    parser.add_argument("--tag", default="", help="suffix for output file name")
    args = parser.parse_args()

    account = _pick_account(args.platform)
    if account is None:
        print(f"no account for {args.platform}")
        return 2
    session_path = resolve_data_path(account.session_path)
    out_dir = get_data_dir() / "publish" / "spike"
    out_dir.mkdir(parents=True, exist_ok=True)
    temp_state = out_dir / f"_identity_{args.platform}_state.json"
    temp_state.write_bytes(load_encrypted(session_path))

    captured: list[dict] = []

    def on_response(resp):
        try:
            url = resp.url
            if any(h in url for h in SKIP_HINTS):
                return
            ctype = resp.headers.get("content-type", "")
            if "json" not in ctype:
                return
            body = resp.json()
            captured.append({"url": url, "status": resp.status, "body": body})
        except Exception:
            return

    playwright = sync_playwright().start()
    browser = None
    try:
        browser, context = open_stealth_browser(
            playwright, headless=args.headless, storage_state=str(temp_state)
        )
        page = context.new_page()
        page.on("response", on_response)
        page.goto(args.url or LIST_URLS[args.platform], wait_until="domcontentloaded", timeout=60_000)
        deadline = time.time() + args.wait_sec
        while time.time() < deadline:
            page.wait_for_timeout(1000)
        result = {
            "platform": args.platform,
            "account_id": account.id,
            "final_url": page.url,
            "captured": captured,
        }
        stem = f"post_identity_{args.platform}{('_' + args.tag) if args.tag else ''}"
        out = out_dir / f"{stem}.json"
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        page.screenshot(path=str(out_dir / f"{stem}.png"))
        print(f"final_url={page.url} responses={len(captured)} -> {out}")
        return 0
    finally:
        if browser is not None:
            browser.close()
        playwright.stop()
        temp_state.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
