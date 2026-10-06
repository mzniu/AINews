"""Passive JSON response recorder for publish sessions.

Records platform API responses during a publish browser session so the
publish/upload endpoints that return real post ids can be identified.
Never raises into the publish flow.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from loguru import logger

from services.publishing.registry import load_publishing_yaml
from src.utils.paths import get_data_dir

_SKIP_URL_HINTS = (
    "monitor",
    "/log",
    "log-sdk",
    "report",
    "slardar",
    "mcs.",
    "collect",
    "track",
    "beacon",
    "abtest",
    "heartbeat",
    "feature_gates",
)
_SKIP_CONTENT_TYPES = ("image/", "video/", "audio/", "font/", "text/css", "javascript")


def load_publish_network_capture_config(yaml: dict[str, Any] | None = None) -> dict[str, Any]:
    data = yaml or load_publishing_yaml()
    cfg = dict((data.get("defaults") or {}).get("publish_network_capture") or {})
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "max_body_chars": int(cfg.get("max_body_chars", 200_000)),
        "max_request_chars": int(cfg.get("max_request_chars", 8_000)),
        "max_entries": int(cfg.get("max_entries", 600)),
        "keep_files": int(cfg.get("keep_files", 60)),
    }


def _clip(text: str | None, limit: int) -> str | None:
    if text is None:
        return None
    return text if len(text) <= limit else text[:limit] + f"...<clipped {len(text) - limit}>"


class PublishNetworkRecorder:
    def __init__(self, context: Any, *, profile_key: str, cfg: dict[str, Any]) -> None:
        self._context = context
        self._profile_key = profile_key or "unknown"
        self._cfg = cfg
        self._entries: list[dict[str, Any]] = []
        self._started = time.time()
        self._marks: list[dict[str, Any]] = []
        self._attached = False

    def attach(self) -> None:
        try:
            self._context.on("response", self._on_response)
            self._attached = True
        except Exception as exc:
            logger.debug("publish network capture attach failed: {}", exc)

    def mark(self, label: str, **extra: Any) -> None:
        self._marks.append({"label": label, "t": round(time.time(), 3), **extra})

    def _on_response(self, resp: Any) -> None:
        if len(self._entries) >= self._cfg["max_entries"]:
            return
        try:
            url = resp.url
            if any(hint in url for hint in _SKIP_URL_HINTS):
                return
            ctype = (resp.headers or {}).get("content-type", "")
            if any(ctype.startswith(t) or t in ctype for t in _SKIP_CONTENT_TYPES):
                return
            if "json" not in ctype and "text/plain" not in ctype:
                return
            req = resp.request
            body_text = resp.text()
            self._entries.append(
                {
                    "t": round(time.time(), 3),
                    "method": req.method,
                    "url": url,
                    "status": resp.status,
                    "request_body": _clip(req.post_data, self._cfg["max_request_chars"])
                    if req.method != "GET"
                    else None,
                    "body": _clip(body_text, self._cfg["max_body_chars"]),
                }
            )
        except Exception:
            return

    def flush(self) -> Path | None:
        if self._attached:
            try:
                self._context.remove_listener("response", self._on_response)
            except Exception:
                pass
        if not self._entries:
            return None
        try:
            out_dir = get_data_dir() / "publish" / "network_capture"
            out_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            path = out_dir / f"{stamp}_{self._profile_key}.json"
            payload = {
                "profile_key": self._profile_key,
                "started_at": self._started,
                "finished_at": time.time(),
                "marks": self._marks,
                "entries": self._entries,
            }
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            _prune(out_dir, keep=self._cfg["keep_files"])
            logger.info("publish network capture saved: {} ({} responses)", path.name, len(self._entries))
            return path
        except Exception as exc:
            logger.warning("publish network capture flush failed: {}", exc)
            return None


def _prune(out_dir: Path, *, keep: int) -> None:
    files = sorted(out_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in files[keep:]:
        stale.unlink(missing_ok=True)


def start_publish_network_capture(context: Any, *, profile_key: str) -> PublishNetworkRecorder | None:
    try:
        cfg = load_publish_network_capture_config()
        if not cfg["enabled"]:
            return None
        recorder = PublishNetworkRecorder(context, profile_key=profile_key, cfg=cfg)
        recorder.attach()
        return recorder
    except Exception as exc:
        logger.debug("publish network capture disabled: {}", exc)
        return None
