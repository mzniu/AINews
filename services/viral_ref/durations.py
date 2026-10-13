from __future__ import annotations

from typing import Any

from services.ingestion.video_render_service import resolve_ingested_clip_durations


def clip_durations_for_render(
    *,
    image_count: int,
    template: dict[str, Any] | None,
    draft: dict[str, Any] | None,
    aligned: bool,
) -> list[float]:
    """Use aligned viral_ref snapshot durations; otherwise template table lookup."""
    table = resolve_ingested_clip_durations(image_count, template=template)
    if not aligned or image_count <= 0:
        return table
    snap = (draft or {}).get("viral_ref") if isinstance(draft, dict) else None
    if not isinstance(snap, dict):
        return table
    raw = snap.get("target_clip_durations")
    if not isinstance(raw, list) or len(raw) != image_count:
        return table
    try:
        values = [float(x) for x in raw]
    except (TypeError, ValueError):
        return table
    if any(v <= 0 for v in values):
        return table
    return values
