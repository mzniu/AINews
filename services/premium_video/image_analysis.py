"""Analyze premium-pack images and store the results for later jobs."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from src.db.models.ingestion import ArticleImage, ImageRelevanceEvaluation


def analyze_pack_images(session: Session, pack: dict, *, analyze, on_progress=None) -> dict:
    images = [row for row in pack.get("images") or [] if isinstance(row, dict) and row.get("id")]
    ids = [row["id"] for row in images]
    stored = _stored(session, ids)
    pending = [row for row in images if row["id"] not in stored]
    analyzed = 0
    failed = 0

    def snapshot() -> dict:
        return {
            "analyzed": analyzed,
            "reused": len(ids) - len(pending),
            "failed": failed,
            "pending": len(pending) - analyzed - failed,
        }

    if on_progress is not None and images:
        on_progress(snapshot())
    for row in pending:
        try:
            analyze(session, row.get("article_id"), row["id"])
            analyzed += 1
        except Exception as exc:
            _store_failure(session, row, str(exc))
            failed += 1
        stored.add(row["id"])
        if on_progress is not None:
            on_progress(snapshot())
    _apply_stored(session, images, stored)
    return snapshot()


def production_analyze(session: Session, article_id: str, image_id: str) -> None:
    from services.ingestion.image_score_service import score_article_images

    score_article_images(
        session,
        article_id,
        force=True,
        include_story_images=False,
        only_keys=[("article_image", image_id)],
    )


def _stored(session: Session, image_ids: list[str]) -> set[str]:
    if not image_ids:
        return set()
    rows = (
        session.query(ImageRelevanceEvaluation.source_id)
        .filter(
            ImageRelevanceEvaluation.source_type == "article_image",
            ImageRelevanceEvaluation.source_id.in_(image_ids),
        )
        .all()
    )
    return {row[0] for row in rows if row[0]}


def _apply_stored(session: Session, images: list[dict], stored_ids: set[str]) -> None:
    if not stored_ids:
        return
    rows = {
        row.source_id: row
        for row in session.query(ImageRelevanceEvaluation)
        .filter(
            ImageRelevanceEvaluation.source_type == "article_image",
            ImageRelevanceEvaluation.source_id.in_(stored_ids),
        )
        .all()
        if row.source_id
    }
    for image in images:
        evaluation = rows.get(image["id"])
        if evaluation is None:
            continue
        image["description"] = evaluation.content_description or evaluation.caption or ""
        image["score"] = evaluation.relevance_score


def _store_failure(session: Session, image: dict, error: str) -> None:
    article_image = session.get(ArticleImage, image["id"])
    session.add(ImageRelevanceEvaluation(
        article_id=image.get("article_id") or (article_image.article_id if article_image else ""),
        source_type="article_image",
        source_id=image["id"],
        original_url=(article_image.original_url if article_image else "") or "",
        local_path=article_image.local_path if article_image else None,
        error_message=error[:500],
        scored_at=datetime.utcnow(),
    ))
    session.flush()
