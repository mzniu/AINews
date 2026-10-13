"""Merge user edits into persisted video_draft_json."""
from __future__ import annotations

from typing import Any

from services.publishing.first_comment import validate_first_comment
from utils.title_units import (
    MAIN_LINE1_MAX_UNITS,
    MAIN_LINE2_MAX_UNITS,
    SHORT_TITLE_MAX_CHARS,
    SUBTITLE2_MAX_UNITS,
    SUBTITLE_MAX_UNITS,
    han_equiv_len,
    resolve_short_title,
    sanitize_short_title,
    truncate_han_equiv,
)

_EDITABLE_TEXT_FIELDS = (
    "main_line1",
    "main_line2",
    "short_title",
    "sub_title",
    "sub_title2",
    "summary",
    "tags",
)


def _clean_optional(text: str | None) -> str | None:
    if text is None:
        return None
    cleaned = str(text).strip()
    return cleaned if cleaned else ""


def _validate_length(label: str, value: str, max_units: float) -> str:
    if han_equiv_len(value) > max_units + 1e-9:
        raise ValueError(f"{label}过长（上限约 {int(max_units)} 字）")
    return value


def apply_video_draft_patch(draft: dict[str, Any], updates: dict[str, Any]) -> bool:
    """
    Apply PATCH fields to draft. Returns True if any field changed.
    Raises ValueError for validation errors.
    """
    changed = False
    content_touched = False

    if "main_line1" in updates:
        raw = _clean_optional(updates["main_line1"])
        if not raw:
            raise ValueError("主标题第一行不能为空")
        val = truncate_han_equiv(raw, MAIN_LINE1_MAX_UNITS)
        _validate_length("主标题第一行", val, MAIN_LINE1_MAX_UNITS)
        if draft.get("main_line1") != val:
            changed = True
        draft["main_line1"] = val
        content_touched = True

    if "main_line2" in updates:
        raw = _clean_optional(updates["main_line2"]) or ""
        val = truncate_han_equiv(raw, MAIN_LINE2_MAX_UNITS) if raw else ""
        if val:
            _validate_length("主标题第二行", val, MAIN_LINE2_MAX_UNITS)
        if draft.get("main_line2") != val:
            changed = True
        draft["main_line2"] = val
        content_touched = True

    if "short_title" in updates:
        raw = _clean_optional(updates["short_title"]) or ""
        main1 = str(draft.get("main_line1") or "")
        val = sanitize_short_title(raw or resolve_short_title("", main1), max_chars=SHORT_TITLE_MAX_CHARS)
        if draft.get("short_title") != val:
            changed = True
        draft["short_title"] = val
        content_touched = True

    for field, max_units in (
        ("sub_title", SUBTITLE_MAX_UNITS),
        ("sub_title2", SUBTITLE2_MAX_UNITS),
    ):
        if field not in updates:
            continue
        raw = _clean_optional(updates[field]) or ""
        val = truncate_han_equiv(raw, max_units) if raw else ""
        if val:
            _validate_length(field, val, max_units)
        if draft.get(field) != val:
            changed = True
        draft[field] = val
        content_touched = True

    if "summary" in updates:
        raw = _clean_optional(updates["summary"]) or ""
        val = raw[:500]
        if draft.get("summary") != val:
            changed = True
        draft["summary"] = val
        content_touched = True

    if "tags" in updates:
        raw = _clean_optional(updates["tags"]) or ""
        val = raw[:200]
        if draft.get("tags") != val:
            changed = True
        draft["tags"] = val
        content_touched = True

    if "first_comment" in updates:
        raw = updates["first_comment"]
        if raw is None:
            pass
        else:
            cleaned = str(raw).strip()
            if cleaned:
                ok, err = validate_first_comment(cleaned)
                if not ok:
                    raise ValueError(err or "首评无效")
                if draft.get("first_comment") != cleaned:
                    changed = True
                draft["first_comment"] = cleaned
            else:
                if "first_comment" in draft:
                    changed = True
                draft.pop("first_comment", None)

    if content_touched:
        draft["playbook_attribution"] = "edited"
        changed = True

    return changed
