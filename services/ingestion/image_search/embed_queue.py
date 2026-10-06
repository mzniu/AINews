"""Drain pending image embedding jobs (DB-backed queue)."""
from __future__ import annotations

from datetime import datetime

from loguru import logger
from sqlalchemy.orm import Session

from services.ingestion.embedding_service import embed_texts
from services.ingestion.image_search.config import load_image_search_config
from services.ingestion.image_search.index import upsert_evaluation_embedding
from services.ingestion.image_search.search_text import build_search_text_from_eval
from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle


def process_pending_embeddings(session: Session, *, limit: int = 32) -> int:
    from services.ingestion.image_search.capability import get_image_search_capability

    if get_image_search_capability() != "pgvector":
        return 0

    cfg = load_image_search_config().get("embedding") or {}
    model = str(cfg.get("model", "text-embedding-3-small"))
    rows = (
        session.query(ImageRelevanceEvaluation, IngestedArticle.title)
        .join(IngestedArticle, IngestedArticle.id == ImageRelevanceEvaluation.article_id)
        .filter(ImageRelevanceEvaluation.relevance_grade.in_(("A", "B")))
        .filter(ImageRelevanceEvaluation.local_path.isnot(None))
        .filter(ImageRelevanceEvaluation.embedded_at.is_(None))
        .order_by(ImageRelevanceEvaluation.scored_at.desc().nullslast())
        .limit(limit)
        .all()
    )
    if not rows:
        return 0

    texts: list[str] = []
    evals: list[ImageRelevanceEvaluation] = []
    for ev, title in rows:
        doc = build_search_text_from_eval(ev, title or "")
        if len(doc.strip()) < 4:
            ev.embedding_last_error = "search_text_too_short"
            ev.embedded_at = None
            continue
        texts.append(doc)
        evals.append(ev)

    vectors = embed_texts(texts) if texts else None
    if vectors is None or len(vectors) != len(evals):
        for ev in evals:
            ev.embedding_last_error = "embedding_api_failed"
        session.flush()
        return 0

    done = 0
    for ev, doc, vec in zip(evals, texts, vectors):
        try:
            upsert_evaluation_embedding(
                session,
                ev.id,
                search_text=doc,
                vector=vec,
                model_id=model,
            )
            ev.search_text = doc
            ev.embedding_model = model
            ev.embedded_at = datetime.utcnow()
            ev.embedding_last_error = None
            done += 1
        except Exception as exc:
            logger.warning("embed upsert failed for {}: {}", ev.id, exc)
            ev.embedding_last_error = str(exc)[:500]
    session.flush()
    if done > 0:
        try:
            from services.ingestion.image_search.index_job import ensure_hnsw_index
            from src.db.engine import get_engine

            ensure_hnsw_index(get_engine())
        except Exception:
            pass
    return done
