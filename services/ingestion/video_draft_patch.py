"""Merge user edits into persisted video_draft_json."""
from __future__ import annotations

from typing import Any

from services.publishing.first_comment import validate_first_comment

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


def apply_video_draft_patch(draft: dict[str, Any], updates: dict[str, Any]) -> bool:
    """
    Apply PATCH fields to draft. Returns True if any field changed.
    Raises ValueError for validation errors.
    """
    changed = False
    content_touched = False
    poster_text_changed = False

    if "main_line1" in updates:
        raw = _clean_optional(updates["main_line1"])
        if not raw:
            raise ValueError("主标题第一行不能为空")
        val = raw
        if draft.get("main_line1") != val:
            changed = True
            poster_text_changed = True
        draft["main_line1"] = val
        content_touched = True

    if "main_line2" in updates:
        raw = _clean_optional(updates["main_line2"]) or ""
        val = raw
        if draft.get("main_line2") != val:
            changed = True
            poster_text_changed = True
        draft["main_line2"] = val
        content_touched = True

    if "short_title" in updates:
        raw = _clean_optional(updates["short_title"]) or ""
        val = raw
        if draft.get("short_title") != val:
            changed = True
        draft["short_title"] = val
        content_touched = True

    for field in ("sub_title", "sub_title2"):
        if field not in updates:
            continue
        raw = _clean_optional(updates[field]) or ""
        val = raw
        if draft.get(field) != val:
            changed = True
            poster_text_changed = True
        draft[field] = val
        content_touched = True

    if "summary" in updates:
        raw = _clean_optional(updates["summary"]) or ""
        val = raw[:500]
        if draft.get("summary") != val:
            changed = True
            poster_text_changed = True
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
        version = str(draft.get("playbook_version_id") or "").strip()
        copy_id = str(draft.get("copy_draft_id") or "").strip()
        next_attr = "edited" if version and copy_id else "regenerated"
        if draft.get("playbook_attribution") != next_attr:
            changed = True
        draft["playbook_attribution"] = next_attr
        if next_attr == "regenerated":
            if draft.pop("playbook_version_id", None) is not None:
                changed = True
            if draft.pop("copy_draft_id", None) is not None:
                changed = True
    poster_copy = draft.get("poster_copy")
    if poster_text_changed and isinstance(poster_copy, dict):
        if not poster_copy.get("manual_edit"):
            changed = True
        poster_copy["manual_edit"] = True

    return changed
