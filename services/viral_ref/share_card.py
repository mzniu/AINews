"""Breakdown share-card fields on viral-ref blueprints (no extra model calls)."""
from __future__ import annotations

_SHARE_CARD_KEYS = ("quadrant", "title_formula", "template", "cover_text", "why", "reusable")


def _share_card_nonempty(card: object) -> bool:
    if not isinstance(card, dict):
        return False
    return any(str(card.get(k) or "").strip() for k in _SHARE_CARD_KEYS)


def _cover_text_from_segments(segments: object) -> str:
    if not isinstance(segments, list) or not segments:
        return ""
    first = segments[0]
    if not isinstance(first, dict):
        return ""
    text = str(first.get("on_screen_text") or "")
    return text[:6]


def attach_share_card(blueprint: dict) -> dict:
    out = dict(blueprint)
    existing = out.get("share_card")
    if _share_card_nonempty(existing):
        return out
    duration = out.get("duration_sec")
    try:
        duration_f = float(duration) if duration is not None else 0.0
    except (TypeError, ValueError):
        duration_f = 0.0
    template = "list3" if duration_f <= 60 else "news_translate"
    out["share_card"] = {
        "quadrant": "",
        "title_formula": "",
        "template": template,
        "cover_text": _cover_text_from_segments(out.get("segments")),
        "why": "",
        "reusable": "",
    }
    return out