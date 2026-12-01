"""Platform-aware title candidates from plan and viral copy."""
from __future__ import annotations

import json
import re
import string
from typing import Any

from services.premium_video.channels_compliance import BANNED_PHRASES
from services.publishing.registry import get_platform_config, list_platforms
from services.publishing.platform_capabilities import can_video_publish

_PUNCT = re.compile(
    rf"[{re.escape(string.punctuation)}\u3000-\u303f\uff00-\uffef]+"
)
_OPENER_PHRASES = ("震惊", "注意", "快看", "居然", "竟然", "天呐")
_SLANG = ("yyds", "绝了", "破防")


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _text(value) -> str:
    return str(value or "").strip()


def _title_rows(block: dict) -> list[dict]:
    rows: list[dict] = []
    main = _text(block.get("title"))
    if main:
        rows.append({"text": main, "strategy": "主标题", "source": "draft"})
    for item in block.get("titles") or []:
        if isinstance(item, str) and _text(item):
            rows.append({"text": _text(item), "strategy": "", "source": "draft"})
        elif isinstance(item, dict):
            text = _text(item.get("text") or item.get("title"))
            if text:
                rows.append({
                    "text": text,
                    "strategy": _text(item.get("strategy")),
                    "source": "draft",
                })
    return rows


def _from_channels(plan: dict, draft: dict) -> list[dict]:
    channels = draft.get("channels") if isinstance(draft.get("channels"), dict) else {}
    if not channels and isinstance(plan.get("channels"), dict):
        channels = plan["channels"]
    rows = []
    for key, label in (("title", "视频号标题"), ("hook", "开头钩子")):
        text = _text(channels.get(key))
        if text:
            rows.append({"text": text, "strategy": label, "source": "channels"})
    return rows


def _clip(text: str, limit: int) -> str:
    text = _text(text)
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit].rstrip("，。 ") + ("…" if len(text) > limit else "")


def _detect_formula(text: str) -> str:
    if "注意了" in text or (text.startswith("做") and "的" in text):
        return "identity_call"
    if re.search(r"\d", text):
        return "number_promise"
    if "不是" in text or "反而" in text or text.startswith("先"):
        return "counter_intuitive"
    if "没告诉" in text or "为什么" in text or "真相" in text:
        return "suspense_gap"
    if "同样" in text or "比" in text:
        return "comparison"
    return "unclassified"


def _channels_lint(text: str) -> list[str]:
    lint: list[str] = []
    if len(text) > 12:
        lint.append("超过 12 字")
    head = _PUNCT.sub("", text[:6])
    if not head or head in _OPENER_PHRASES:
        lint.append("前 6 字没有信息")
    else:
        for phrase in _OPENER_PHRASES:
            if head.startswith(phrase):
                lint.append(f"前 6 字含「{phrase}」")
                break
    lower = text.lower()
    if any(tag in lower or tag in text for tag in _SLANG):
        lint.append("有网络梗")
    for word in BANNED_PHRASES:
        if word in text:
            lint.append(f"有禁词「{word}」")
    return lint


def annotate_title(text: str, *, platform_id: str = "") -> dict[str, Any]:
    raw = _text(text)
    formula = _detect_formula(raw)
    lint: list[str] = []
    if platform_id == "wechat_channels":
        lint = _channels_lint(raw)
    return {"text": raw, "formula": formula, "lint": lint}


def _pick_candidates(
    unique: list[dict],
    *,
    platform_id: str,
    max_len: int,
) -> list[dict]:
    annotated: list[dict] = []
    for item in unique:
        meta = annotate_title(item["text"], platform_id=platform_id)
        clipped = _clip(item["text"], max_len)
        if not clipped:
            continue
        annotated.append({
            "text": clipped,
            "strategy": item.get("strategy") or "",
            "source": item.get("source") or "",
            "formula": meta["formula"],
            "lint": meta["lint"],
            "_raw": item["text"],
        })

    if platform_id != "wechat_channels":
        order = annotated
    else:
        clean = [row for row in annotated if not row["lint"]]
        flagged = [row for row in annotated if row["lint"]]
        order = clean + flagged

    picks: list[dict] = []
    seen: set[str] = set()
    for row in order:
        if row["text"] in seen:
            continue
        seen.add(row["text"])
        picks.append({
            "text": row["text"],
            "strategy": row["strategy"],
            "source": row["source"],
            "formula": row["formula"],
            "lint": row["lint"],
        })
        if len(picks) >= 5:
            break
    return picks


def build_title_suggestions(plan: dict) -> dict[str, Any]:
    draft = plan.get("viral_copy_draft")
    draft = dict(draft) if isinstance(draft, dict) else {}
    viral = plan.get("viral_copy")
    viral = dict(viral) if isinstance(viral, dict) else {}
    wechat = draft.get("wechat") if isinstance(draft.get("wechat"), dict) else {}
    xhs = draft.get("xiaohongshu") if isinstance(draft.get("xiaohongshu"), dict) else {}

    pool: list[dict] = []
    pool.extend(_title_rows(wechat))
    pool.extend(_title_rows(xhs))
    pool.extend(_from_channels(plan, draft))
    plan_title = _text(plan.get("title"))
    if plan_title:
        pool.append({"text": plan_title, "strategy": "片头", "source": "plan"})

    lines = [_text(row.get("text")) for row in plan.get("lines") or [] if isinstance(row, dict)]
    if lines and lines[0]:
        pool.append({"text": lines[0][:40], "strategy": "首句口播", "source": "plan"})

    seen: set[str] = set()
    unique: list[dict] = []
    for row in pool:
        key = row["text"]
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)

    by_platform: list[dict] = []
    for row in list_platforms():
        pid = _text(row.get("id"))
        if not pid or not row.get("enabled", True):
            continue
        if not can_video_publish(pid):
            continue
        try:
            cfg = get_platform_config(pid)
            limits = dict(cfg.get("limits") or {})
            display = str(cfg.get("display_name") or pid)
        except Exception:
            limits = {}
            display = pid
        max_len = int(limits.get("max_title_length") or 30)
        picks = _pick_candidates(unique, platform_id=pid, max_len=max_len)
        by_platform.append({
            "platform_id": pid,
            "display_name": display,
            "max_title_length": max_len,
            "candidates": picks,
        })

    return {
        "candidates": unique[:12],
        "by_platform": by_platform,
        "has_viral_copy": bool(viral.get("dir")),
    }