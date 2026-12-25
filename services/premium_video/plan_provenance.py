"""Optional plan.provenance ledger for images and narration."""
from __future__ import annotations

import json
from typing import Any

_DEFAULT_LICENSE = "library_evaluated"
_VALID_SOURCES = frozenset({"library", "article_pack", "ai_generated"})


def _image_id(row: dict) -> str:
    return str(row.get("image_id") or row.get("id") or "").strip()


def normalize_image_row(row: dict) -> dict | None:
    if not isinstance(row, dict):
        return None
    image_id = _image_id(row)
    if not image_id:
        return None
    source = str(row.get("source") or "library").strip().lower()
    if source not in _VALID_SOURCES:
        source = "library"
    license_tag = str(row.get("license") or _DEFAULT_LICENSE).strip() or _DEFAULT_LICENSE
    out: dict[str, Any] = {
        "image_id": image_id,
        "source": source,
        "watermark_removed": bool(row.get("watermark_removed")),
        "license": license_tag,
    }
    if "watermark" in row and row.get("watermark") is not None:
        out["watermark"] = bool(row.get("watermark"))
    return out


def image_entry_from_hit(hit: dict) -> dict | None:
    if not isinstance(hit, dict):
        return None
    payload = dict(hit)
    if "image_id" not in payload and payload.get("id"):
        payload["image_id"] = payload["id"]
    payload.setdefault("source", "library")
    payload["watermark_removed"] = bool(payload.get("watermark_removed"))
    if payload.get("watermark") is True and payload.get("watermark_removed"):
        pass
    return normalize_image_row(payload)


def merge_image_provenance(existing: list, additions: list) -> list[dict]:
    by_id: dict[str, dict] = {}
    for row in existing:
        normalized = normalize_image_row(row) if isinstance(row, dict) else None
        if normalized:
            by_id[normalized["image_id"]] = normalized
    for row in additions:
        normalized = normalize_image_row(row) if isinstance(row, dict) else None
        if normalized:
            prior = by_id.get(normalized["image_id"]) or {}
            merged = {**prior, **normalized}
            if prior.get("watermark_removed"):
                merged["watermark_removed"] = True
            by_id[normalized["image_id"]] = merged
    return [by_id[key] for key in sorted(by_id)]


def sanitize_provenance(provenance: dict | None) -> dict:
    if not isinstance(provenance, dict):
        return {}
    images = merge_image_provenance([], list(provenance.get("images") or []))
    out: dict[str, Any] = {}
    if images:
        out["images"] = images
    narration = provenance.get("narration")
    if isinstance(narration, dict):
        engine = str(narration.get("engine") or "").strip()
        if engine:
            out["narration"] = {
                "engine": engine,
                "voice": str(narration.get("voice") or "").strip(),
            }
    return out


def apply_provenance_to_plan(plan: dict) -> dict:
    updated = dict(plan)
    block = sanitize_provenance(updated.get("provenance"))
    if block:
        updated["provenance"] = block
    else:
        updated.pop("provenance", None)
    return updated


def provenance_from_search_hits(hits: list[dict]) -> list[dict]:
    rows: list[dict] = []
    for hit in hits or []:
        row = image_entry_from_hit(hit)
        if row:
            rows.append(row)
    return rows


def merge_hits_into_plan(plan: dict, hits: list[dict]) -> dict:
    updated = dict(plan)
    block = sanitize_provenance(updated.get("provenance"))
    block["images"] = merge_image_provenance(block.get("images") or [], provenance_from_search_hits(hits))
    updated["provenance"] = block
    return updated


def mark_watermark_removed(plan: dict, image_id: str) -> dict:
    text = str(image_id or "").strip()
    if not text:
        return dict(plan)
    updated = dict(plan)
    block = sanitize_provenance(updated.get("provenance"))
    images = merge_image_provenance(block.get("images") or [], [{
        "image_id": text,
        "source": "library",
        "watermark_removed": True,
        "license": _DEFAULT_LICENSE,
    }])
    block["images"] = images
    updated["provenance"] = block
    return updated


def stamp_narration_provenance(plan: dict, *, engine: str = "job_narrate", voice: str = "") -> dict:
    updated = dict(plan)
    block = sanitize_provenance(updated.get("provenance"))
    block["narration"] = {"engine": engine, "voice": voice}
    updated["provenance"] = block
    return updated


def narration_voice_label(session, job) -> str:
    from src.db.models.premium_video import PresenterProfile

    if not job.profile_id:
        return "default_preset"
    row = session.get(PresenterProfile, job.profile_id)
    if row is None:
        return ""
    if str(row.voice_kind or "") == "clone":
        return "clone"
    return str(row.preset_voice_id or row.name or "preset")


def _load_plan(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def attach_hits_to_job_plan(job, hits: list[dict]) -> None:
    plan = apply_provenance_to_plan(merge_hits_into_plan(_load_plan(job.plan_json), hits))
    from services.premium_video.jobs import update_plan

    update_plan(job, plan)


def attach_narration_to_job_plan(session, job) -> None:
    voice = narration_voice_label(session, job)
    plan = apply_provenance_to_plan(stamp_narration_provenance(_load_plan(job.plan_json), voice=voice))
    from services.premium_video.jobs import update_plan

    update_plan(job, plan)


def attach_watermark_removed_to_job_plan(job, image_id: str) -> None:
    plan = apply_provenance_to_plan(mark_watermark_removed(_load_plan(job.plan_json), image_id))
    from services.premium_video.jobs import update_plan

    update_plan(job, plan)
