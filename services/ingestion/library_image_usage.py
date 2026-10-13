"""Track library-tier eval picks for cross-video cooldown."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from src.db.models.ingestion import ImageEvalVideoUsage


def _eval_id_from_image(item: dict[str, Any]) -> str | None:
    raw = item.get("evaluation_id")
    if raw:
        return str(raw)
    evaluation = item.get("evaluation")
    if isinstance(evaluation, dict):
        nested = evaluation.get("id")
        if nested:
            return str(nested)
    return None


def recent_library_eval_ids(session: Session, *, cooldown_days: int) -> set[str]:
    if cooldown_days <= 0:
        return set()
    cutoff = datetime.utcnow() - timedelta(days=int(cooldown_days))
    rows = (
        session.query(ImageEvalVideoUsage.eval_id)
        .filter(ImageEvalVideoUsage.last_used_at >= cutoff)
        .all()
    )
    return {row[0] for row in rows}


def record_video_library_usage(session: Session, images: list[dict[str, Any]]) -> int:
    """Bump usage for library-tier picks only. Caller should commit session."""
    now = datetime.utcnow()
    updated = 0
    for item in images:
        if item.get("selection_tier") != "library":
            continue
        eval_id = _eval_id_from_image(item)
        if not eval_id:
            continue
        row = session.get(ImageEvalVideoUsage, eval_id)
        if row is None:
            session.add(ImageEvalVideoUsage(eval_id=eval_id, last_used_at=now, use_count=1))
        else:
            row.last_used_at = now
            row.use_count = int(row.use_count or 0) + 1
        updated += 1
    return updated
