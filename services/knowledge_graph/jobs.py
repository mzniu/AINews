"""Queue knowledge graph extraction without changing articles or videos."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from services.knowledge_graph.config import load_knowledge_graph_config
from src.db.models.ingestion import IngestedArticle
from src.db.models.knowledge_graph import KgExtractionJob

_SHANGHAI = ZoneInfo("Asia/Shanghai")


def enqueue_backfill(session) -> dict:
    cfg = load_knowledge_graph_config()
    if not cfg.get("enabled"):
        return {"enqueued": 0, "skipped_pending_full": 0}
    max_pending = int(cfg.get("max_pending", 100))
    min_chars = int(cfg.get("min_content_chars", 200))
    pending = session.query(KgExtractionJob).filter_by(status="pending").count()
    existing = {row[0] for row in session.query(KgExtractionJob.article_id).all()}
    articles = [row for row in session.query(IngestedArticle).all() if row.id not in existing]
    articles.sort(key=_article_sort_key)
    enqueued = 0
    skipped_pending_full = 0
    for article in articles:
        if len(article.content_text or "") < min_chars:
            session.add(
                KgExtractionJob(article_id=article.id, reason="backfill", status="skipped")
            )
            continue
        if pending >= max_pending:
            skipped_pending_full += 1
            continue
        session.add(
            KgExtractionJob(article_id=article.id, reason="backfill", status="pending")
        )
        pending += 1
        enqueued += 1
    session.flush()
    return {"enqueued": enqueued, "skipped_pending_full": skipped_pending_full}


def enqueue_manual(session, article_id: str) -> dict:
    cfg = load_knowledge_graph_config()
    if not cfg.get("enabled"):
        raise PermissionError("knowledge graph is disabled")
    article = session.get(IngestedArticle, article_id)
    if article is None:
        raise LookupError(article_id)
    job = session.query(KgExtractionJob).filter_by(article_id=article_id).one_or_none()
    min_chars = int(cfg.get("min_content_chars", 200))
    short = len(article.content_text or "") < min_chars
    if job is None:
        job = KgExtractionJob(
            article_id=article_id,
            reason="manual",
            status="skipped" if short else "pending",
        )
        session.add(job)
        session.flush()
        return {"status": job.status, "job_id": job.id}
    if job.status in {"pending", "running"}:
        return {"status": job.status, "job_id": job.id}
    job.status = "skipped" if short else "pending"
    job.attempt = 0
    job.last_error = None
    job.reason = "manual"
    session.flush()
    return {"status": job.status, "job_id": job.id}


def job_counts(session) -> tuple[int, int, int]:
    start = _shanghai_midnight_utc()
    done = (
        session.query(KgExtractionJob)
        .filter(
            KgExtractionJob.status == "done",
            KgExtractionJob.finished_at.is_not(None),
            KgExtractionJob.finished_at >= start,
        )
        .count()
    )
    pending = session.query(KgExtractionJob).filter_by(status="pending").count()
    failed = session.query(KgExtractionJob).filter_by(status="failed").count()
    return done, pending, failed


def _article_sort_key(article: IngestedArticle):
    published = article.published_at
    created = article.created_at or datetime.min
    return (
        published is None,
        -(published.timestamp() if published is not None else 0),
        -created.timestamp(),
    )


def _shanghai_midnight_utc() -> datetime:
    now = datetime.now(_SHANGHAI)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc).replace(tzinfo=None)


def process_one_extraction(session, *, complete) -> dict:
    cfg = load_knowledge_graph_config()
    if not cfg.get("enabled"):
        return {"status": "idle"}
    done_today, _, _ = job_counts(session)
    if done_today >= int(cfg.get("daily_extract_cap", 40)):
        return {"status": "idle"}
    job = (
        session.query(KgExtractionJob)
        .filter_by(status="pending")
        .order_by(KgExtractionJob.created_at.asc())
        .first()
    )
    if job is None:
        return {"status": "idle"}
    job.status = "running"
    job.attempt = int(job.attempt or 0) + 1
    job.started_at = datetime.utcnow()
    article = session.get(IngestedArticle, job.article_id)
    try:
        if article is None:
            raise LookupError(job.article_id)
        from services.knowledge_graph.store import apply_extraction, build_extract_prompt

        raw = complete(
            build_extract_prompt(article.title or "", article.summary or "", article.content_text or "")
        )
        payload = json.loads(raw)
        if not isinstance(payload, dict) or not payload.get("nodes"):
            raise ValueError("extractor returned no nodes")
        stored = apply_extraction(session, article, payload)
        if int(stored.get("nodes") or 0) <= 0:
            raise ValueError("extractor resolved no nodes")
    except Exception as exc:
        job.last_error = str(exc)[:500]
        job.status = "failed" if job.attempt >= 3 else "pending"
        job.finished_at = datetime.utcnow()
        session.flush()
        return {"status": job.status, "job_id": job.id}
    job.status = "done"
    job.last_error = None
    job.finished_at = datetime.utcnow()
    session.flush()
    from services.knowledge_graph.embeddings import embed_pending_nodes
    from services.ingestion.embedding_service import embed_texts

    embed_pending_nodes(session, limit=8, embed=embed_texts)
    return {"status": "done", "job_id": job.id}


def production_extract_complete(prompt: str) -> str:
    from services.content_generation_service import _build_openai_client
    from utils.content_compliance import _complete_json_text

    client, model, _base_url, profile = _build_openai_client()
    _response, text, _tokens = _complete_json_text(
        client=client,
        create_kwargs={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
            "max_tokens": 16384,
            "response_format": {"type": "json_object"},
            "timeout": 60,
        },
        model=model,
        profile=profile,
        task="kg_extract",
    )
    return text
