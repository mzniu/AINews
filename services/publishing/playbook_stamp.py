"""Stamp playbook attribution onto a publish job before it is stored."""
from __future__ import annotations

_TRACKED = {"playbook", "edited"}
_FALLBACK = {"fact_gate_fallback", "generation_fallback", "regenerated"}


def _nonempty_id(value: object) -> str | None:
    text = str(value or "").strip()
    return text or None


def sanitize_playbook_source(source: dict | None) -> dict:
    """Drop or downgrade incomplete playbook/edited lineage (manual edits, stale drafts)."""
    source = source or {}
    attr = source.get("playbook_attribution") or None
    version = _nonempty_id(source.get("playbook_version_id"))
    draft = _nonempty_id(source.get("copy_draft_id"))
    if attr in _TRACKED and (not version or not draft):
        return {
            "playbook_attribution": "regenerated",
            "playbook_version_id": None,
            "copy_draft_id": None,
        }
    return {
        "playbook_attribution": attr,
        "playbook_version_id": version,
        "copy_draft_id": draft,
    }


def playbook_source_from_draft(data: dict | None) -> dict:
    return sanitize_playbook_source(data)


def stamp_playbook(job, source: dict | None) -> None:
    source = sanitize_playbook_source(source)
    if source.get("playbook_version_id") == "constitution":
        raise ValueError("constitution is not a playbook id")
    attr = source.get("playbook_attribution") or None
    version = source.get("playbook_version_id") or None
    draft = source.get("copy_draft_id") or None
    if attr is None and version is None and draft is None:
        return
    if attr in _TRACKED:
        if not version or not draft:
            raise ValueError("playbook attribution requires version and draft")
    elif attr in _FALLBACK:
        version = None
        draft = None
    else:
        raise ValueError(f"invalid playbook attribution: {attr}")
    job.playbook_attribution = attr
    job.playbook_version_id = version
    job.copy_draft_id = draft
