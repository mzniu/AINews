"""Persist intake screen_status for images downloaded before screening existed."""
from __future__ import annotations

from typing import Any


def backfill_unscored_images(
    session,
    *,
    limit: int = 50,
    config: dict[str, Any] | None = None,
) -> int:
    """Screen one batch of unscored images and store the result. Does not delete files."""
    from services.ingestion.image_intake import screen_image_intake
    from src.db.models.ingestion import ArticleImage

    if limit <= 0:
        return 0
    rows = (
        session.query(ArticleImage)
        .filter(
            ArticleImage.download_status == "ok",
            ArticleImage.local_path.isnot(None),
            ArticleImage.screen_status.is_(None),
        )
        .order_by(ArticleImage.id.asc())
        .limit(limit)
        .all()
    )
    for row in rows:
        result = screen_image_intake(
            original_url=row.original_url,
            local_path=row.local_path,
            width=row.width,
            height=row.height,
            byte_size=row.byte_size,
            download_status=row.download_status,
            config=config,
        )
        if result.passed:
            row.screen_status = "passed"
            row.screen_reason = None
            continue
        row.screen_reason = (result.reason or "unknown")[:64]
        row.screen_status = "unavailable" if result.reason == "qrcode" else "rejected"
    return len(rows)
