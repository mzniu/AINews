"""Probe whether logged-in publish browser profiles can resolve others' videos from share/page URLs.

Usage:
  set AINEWS_DATA_DIR=...   # default: repo data/
  python scripts/probe_viral_link_browser.py --douyin-url "https://www.douyin.com/video/..."
  python scripts/probe_viral_link_browser.py --channels-url "https://weixin.qq.com/sph/..."

Uses persistent profile under data/publish/profiles/<account_id> (same as publish center).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from loguru import logger

from services.publishing.browser_profile import is_profile_initialized, resolve_profile_dir
from services.publishing.browser_session import open_publish_session
from src.db.engine import get_session_factory, init_db
from src.db.models.publishing import PublisherAccount

_VIDEO_URL_HINTS = (
    ".mp4",
    ".m3u8",
    "mime_type=video",
    "video/tos",
    "aweme/v1/play",
    "playwm",
    "play_addr",
    "video_id",
    "/play/",
    "finder.video",
    "snsvideo",
    "wxapp.tc.qq.com",
)
_SKIP = ("/log", "monitor", "slardar", "mcs.", "beacon", "abtest")


def _pick_account(platform: str) -> PublisherAccount | None:
    with get_session_factory()() as session:
        active = (
            session.query(PublisherAccount)
            .filter(PublisherAccount.platform == platform, PublisherAccount.status == "active")
            .order_by(PublisherAccount.created_at.desc())
            .first()
        )
        row = active or (
            session.query(PublisherAccount)
            .filter(PublisherAccount.platform == platform)
            .order_by(PublisherAccount.created_at.desc())
            .first()
        )
        return row


def _classify_media_url(url: str) -> str:
    lower = url.lower()
    if ".m3u8" in lower:
        return "m3u8"
    if ".mp4" in lower or "mime_type=video_mp4" in lower:
        return "mp4"
    if any(h in lower for h in ("playwm", "play_addr", "aweme")):
        return "play_api"
    if "wxapp.tc.qq.com" in lower or "finder.video" in lower:
        return "channels_cdn"
    return "video_like"


def probe_link(
    account: PublisherAccount,
    page_url: str,
    *,
    headless: bool,
    wait_ms: int = 8000,
) -> dict[str, Any]:
    profile_dir = resolve_profile_dir(account.id)
    report: dict[str, Any] = {
        "account_id": account.id,
        "platform": account.platform,
        "account_status": account.status,
        "profile_initialized": is_profile_initialized(profile_dir),
        "profile_dir": str(profile_dir),
        "input_url": page_url,
        "final_url": None,
        "media_hits": [],
        "page_title": None,
        "errors": [],
    }
    if not report["profile_initialized"]:
        report["errors"].append("browser profile not initialized")
        return report

    media_seen: set[str] = set()

    def on_response(response) -> None:
        try:
            url = response.url
            if any(s in url for s in _SKIP):
                return
            ctype = (response.headers.get("content-type") or "").lower()
            if "video" in ctype or "mpegurl" in ctype:
                if url not in media_seen:
                    media_seen.add(url)
                    report["media_hits"].append(
                        {
                            "kind": _classify_media_url(url),
                            "status": response.status,
                            "content_type": ctype,
                            "url": url[:500],
                        }
                    )
                return
            if any(h in url for h in _VIDEO_URL_HINTS):
                if url not in media_seen:
                    media_seen.add(url)
                    report["media_hits"].append(
                        {
                            "kind": _classify_media_url(url),
                            "status": response.status,
                            "content_type": ctype or None,
                            "url": url[:500],
                        }
                    )
        except Exception as exc:
            logger.debug("response hook: {}", exc)

    try:
        with open_publish_session(account.id, mode="metrics", headless=headless) as sess:
            page = sess.page
            page.on("response", on_response)
            page.goto(page_url, wait_until="domcontentloaded", timeout=120_000)
            page.wait_for_timeout(wait_ms)
            try:
                page.click("video", timeout=3000)
            except Exception:
                pass
            page.wait_for_timeout(3000)
            report["final_url"] = page.url
            report["page_title"] = page.title()
            try:
                vsrc = page.evaluate(
                    """() => {
                      const v = document.querySelector('video');
                      if (!v) return null;
                      return { src: v.currentSrc || v.src || '', ready: v.readyState };
                    }"""
                )
                report["video_element"] = vsrc
            except Exception as exc:
                report["errors"].append(f"video_element: {exc}")
    except Exception as exc:
        report["errors"].append(str(exc))

    report["media_hit_count"] = len(report["media_hits"])
    report["likely_downloadable"] = bool(
        report.get("video_element", {}).get("src")
        or any(
            h.get("status") in (200, 206)
            and h.get("kind") in ("mp4", "m3u8", "play_api", "channels_cdn")
            for h in report["media_hits"]
        )
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--douyin-url", default="", help="Douyin share or /video/ page URL")
    parser.add_argument("--channels-url", default="", help="WeChat Channels sph share URL")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--wait-ms", type=int, default=15000)
    parser.add_argument("--out", default="", help="Write JSON report path")
    args = parser.parse_args()

    init_db()
    reports: list[dict[str, Any]] = []

    if args.douyin_url.strip():
        acc = _pick_account("douyin")
        if acc is None:
            print("No douyin publisher account in DB")
        else:
            reports.append(
                probe_link(acc, args.douyin_url.strip(), headless=args.headless, wait_ms=args.wait_ms)
            )

    if args.channels_url.strip():
        acc = _pick_account("wechat_channels")
        if acc is None:
            print("No wechat_channels publisher account in DB")
        else:
            reports.append(
                probe_link(
                    acc,
                    args.channels_url.strip(),
                    headless=args.headless,
                    wait_ms=args.wait_ms,
                )
            )

    if not reports:
        print("Provide --douyin-url and/or --channels-url")
        sys.exit(2)

    text = json.dumps(reports, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
