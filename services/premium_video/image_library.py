"""Search the shared image library and attach hits to one premium job."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from services.premium_video.watermark import INDEX_FIELDS, annotate_pack, inspect_path
from src.db.models.ingestion import ArticleImage, ImageRelevanceEvaluation

_GRADES = ("A", "B", "C")
_DESCRIPTION_LIMIT = 300


def search_and_attach(
    session: Session,
    pack: dict,
    query: str,
    *,
    limit: int = 8,
    job_id: str = "",
) -> tuple[list[dict], str]:
    """Find library images for a visual query and keep their ids in the material pack."""
    hits = find_library_images(session, query, limit=limit)
    existing = {str(row.get("id") or "") for row in pack.get("images") or [] if isinstance(row, dict)}
    images = [row for row in pack.get("images") or [] if isinstance(row, dict)]
    for hit in hits:
        image_id = str(hit.get("image_id") or "")
        if not image_id or image_id in existing:
            continue
        images.append({
            "id": image_id,
            "article_id": hit.get("article_id") or "",
            "score": hit.get("score"),
            "description": hit.get("description") or "",
            "watermark": hit.get("watermark"),
            "watermark_checked": bool(hit.get("watermark_checked")),
        })
        existing.add(image_id)
    pack["images"] = images
    annotate_pack(session, pack)
    by_id = {
        str(row.get("id") or ""): row
        for row in pack.get("images") or []
        if isinstance(row, dict)
    }
    for hit in hits:
        row = by_id.get(str(hit.get("image_id") or ""))
        if row is not None:
            hit["watermark"] = row.get("watermark")
    _publish_image_index(pack, job_id)
    if not hits:
        return [], "素材库没有检索到合适的配图"
    marked = sum(1 for hit in hits if hit.get("watermark") is True)
    note = f"素材库检索到 {len(hits)} 张"
    if marked:
        note += f"，其中 {marked} 张检出水印"
    return hits, note


def find_library_images(session: Session, query: str, *, limit: int = 8) -> list[dict]:
    text = (query or "").strip()
    if not text:
        raise ValueError("检索词是空的")
    limit = max(1, min(int(limit or 8), 12))
    from services.ingestion.embedding_service import embed_query
    from services.ingestion.image_search.capability import get_image_search_capability
    from services.ingestion.image_search.index import knn_image_evaluations
    from services.ingestion.render_image_utils import is_renderable_local_image

    if get_image_search_capability() != "pgvector":
        raise RuntimeError("素材库向量检索还没准备好")
    vector = embed_query(text)
    if not vector:
        raise RuntimeError("检索词没有生成向量")

    chosen: list[dict] = []
    seen_images: set[str] = set()
    seen_hash: set[str] = set()
    for grade in _GRADES:
        if len(chosen) >= limit:
            break
        hits = knn_image_evaluations(
            session,
            vector,
            industry_id=None,
            grade=grade,
            exclude_article_id=None,
            limit=40,
            any_industry=True,
        )
        for hit in hits:
            if len(chosen) >= limit:
                break
            evaluation = session.get(ImageRelevanceEvaluation, hit.eval_id)
            if evaluation is None or evaluation.source_type != "article_image":
                continue
            image = session.get(ArticleImage, evaluation.source_id)
            if image is None or image.id in seen_images:
                continue
            if not is_renderable_local_image(image.local_path):
                continue
            fingerprint = image.content_sha256 or image.id
            if fingerprint in seen_hash:
                continue
            seen_images.add(image.id)
            seen_hash.add(fingerprint)
            description = (evaluation.content_description or evaluation.caption or "").strip()
            chosen.append({
                "image_id": image.id,
                "article_id": image.article_id,
                "description": description[:_DESCRIPTION_LIMIT],
                "score": evaluation.relevance_score,
                "grade": evaluation.relevance_grade or grade,
                "article_title": (hit.source_article_title or "")[:80],
                **inspect_path(image.local_path),
            })
    return chosen


def _publish_image_index(pack: dict, job_id: str) -> None:
    """Keep the workspace image list in step with images attached mid-turn."""
    if not job_id:
        return
    try:
        from services.premium_video.dsh_bridge import active_workspace
    except Exception:
        return
    workspace = active_workspace(job_id)
    if workspace is None:
        return
    rows = []
    for row in pack.get("images") or []:
        if isinstance(row, dict):
            rows.append({key: row.get(key) for key in INDEX_FIELDS})
    path = Path(workspace) / "material" / "images" / "index.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
