"""Delete an article image row, evaluations, and local files."""
from __future__ import annotations

import json
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from src.db.models.ingestion import ArticleImage, ImageEvalVideoUsage, ImageRelevanceEvaluation, IngestedArticle
from src.utils.paths import resolve_local_asset_path


def _delete_local_image_files(local_path: str | None) -> list[str]:
    removed: list[str] = []
    path = resolve_local_asset_path(local_path) if local_path else None
    if path is None:
        return removed
    if path.is_file():
        try:
            path.unlink()
            removed.append(str(path))
        except OSError as exc:
            logger.warning(f"delete article image file failed: {path} ({exc})")
    wm_dir = path.parent / "watermark_removed"
    if wm_dir.is_dir():
        for suffix in ("_auto_clean", "_clean"):
            for candidate in wm_dir.glob(f"{path.stem}{suffix}*"):
                if candidate.is_file():
                    try:
                        candidate.unlink()
                        removed.append(str(candidate))
                    except OSError:
                        pass
    return removed


def _prune_selected_images(article: IngestedArticle, article_image_id: str) -> bool:
    raw = article.selected_images_json
    if not raw:
        return False
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        return False
    if not isinstance(items, list):
        return False
    kept = [
        item
        for item in items
        if not (
            isinstance(item, dict)
            and item.get("source_type") == "article_image"
            and str(item.get("source_id") or "") == article_image_id
        )
    ]
    if len(kept) == len(items):
        return False
    article.selected_images_json = json.dumps(kept, ensure_ascii=False)
    return True


def delete_article_image(session: Session, article_image_id: str) -> dict[str, Any]:
    row = session.get(ArticleImage, article_image_id)
    if row is None:
        raise LookupError("配图不存在")

    article_id = row.article_id
    local_path = row.local_path
    eval_rows = (
        session.query(ImageRelevanceEvaluation)
        .filter_by(article_id=article_id, source_type="article_image", source_id=article_image_id)
        .all()
    )
    eval_ids = [ev.id for ev in eval_rows]
    if eval_ids:
        session.query(ImageEvalVideoUsage).filter(ImageEvalVideoUsage.eval_id.in_(eval_ids)).delete(
            synchronize_session=False
        )
    deleted_evals = (
        session.query(ImageRelevanceEvaluation)
        .filter_by(article_id=article_id, source_type="article_image", source_id=article_image_id)
        .delete(synchronize_session=False)
    )

    article = session.get(IngestedArticle, article_id)
    if article is not None:
        _prune_selected_images(article, article_image_id)

    from services.ingestion.image_content_dedupe import resolved_path_shared

    if resolved_path_shared(session, local_path, exclude_id=row.id):
        deleted_files: list[str] = []
    else:
        deleted_files = _delete_local_image_files(local_path)
    session.delete(row)
    session.commit()

    return {
        "success": True,
        "article_image_id": article_image_id,
        "article_id": article_id,
        "deleted_evaluations": int(deleted_evals or 0),
        "deleted_files": deleted_files,
    }
