from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from src.db.models.ingestion import IngestedArticle, ViralRefArticleLink
from services.viral_ref import jobs as viral_jobs


class LinkError(ValueError):
    pass


def snapshot_is_aligned(
    *,
    link: dict[str, Any] | None,
    snapshot: dict[str, Any] | None,
    job: dict[str, Any] | None,
) -> bool:
    if not link or not snapshot or not job:
        return False
    if job.get("status") != "analyzed":
        return False
    if str(link.get("job_id") or "") != str(snapshot.get("job_id") or ""):
        return False
    try:
        snap_rev = int(snapshot.get("blueprint_revision") or 0)
        job_rev = int(job.get("blueprint_revision") or 0)
    except (TypeError, ValueError):
        return False
    return snap_rev == job_rev and snap_rev > 0


def _row_to_dict(row: ViralRefArticleLink) -> dict[str, Any]:
    return {
        "id": row.id,
        "job_id": row.job_id,
        "article_id": row.ingestion_article_id,
        "replaced_from_job_id": row.replaced_from_job_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _article_snapshot(article: IngestedArticle | None) -> dict[str, Any] | None:
    if article is None or not article.video_draft_json:
        return None
    import json

    try:
        draft = json.loads(article.video_draft_json)
    except json.JSONDecodeError:
        return None
    if not isinstance(draft, dict):
        return None
    snap = draft.get("viral_ref")
    return snap if isinstance(snap, dict) else None


def link_public_view(session: Session, row: ViralRefArticleLink) -> dict[str, Any]:
    article = session.get(IngestedArticle, row.ingestion_article_id)
    job = viral_jobs.get_job(row.job_id)
    snapshot = _article_snapshot(article)
    data = _row_to_dict(row)
    data["aligned"] = snapshot_is_aligned(link=data, snapshot=snapshot, job=job)
    data["job"] = (
        {
            "id": job.get("id"),
            "title": job.get("title"),
            "status": job.get("status"),
            "blueprint_revision": job.get("blueprint_revision"),
            "duration_sec": job.get("duration_sec"),
            "segment_count": job.get("segment_count"),
        }
        if job
        else None
    )
    return data


def upsert_link(session: Session, *, article_id: str, job_id: str) -> dict[str, Any]:
    article = session.get(IngestedArticle, article_id)
    if article is None:
        raise LinkError("文章不存在")
    job = viral_jobs.get_job(job_id)
    if not job:
        raise LinkError("任务不存在")
    if job.get("status") != "analyzed":
        raise LinkError("任务尚未拆解完成")

    row = (
        session.query(ViralRefArticleLink)
        .filter(ViralRefArticleLink.ingestion_article_id == article_id)
        .one_or_none()
    )
    now = datetime.utcnow()
    if row is None:
        row = ViralRefArticleLink(
            job_id=job_id,
            ingestion_article_id=article_id,
            created_at=now,
            updated_at=now,
            replaced_from_job_id=None,
        )
        session.add(row)
    else:
        if row.job_id != job_id:
            row.replaced_from_job_id = row.job_id
            row.job_id = job_id
        row.updated_at = now
    session.flush()
    return link_public_view(session, row)


def unbind_article(session: Session, *, article_id: str) -> None:
    row = (
        session.query(ViralRefArticleLink)
        .filter(ViralRefArticleLink.ingestion_article_id == article_id)
        .one_or_none()
    )
    if row is None:
        raise LinkError("未绑定参考任务")
    session.delete(row)
    session.flush()


def unbind_job(session: Session, *, job_id: str) -> int:
    q = session.query(ViralRefArticleLink).filter(ViralRefArticleLink.job_id == job_id)
    count = q.count()
    q.delete(synchronize_session=False)
    session.flush()
    return count


def get_link(session: Session, *, article_id: str) -> dict[str, Any] | None:
    row = (
        session.query(ViralRefArticleLink)
        .filter(ViralRefArticleLink.ingestion_article_id == article_id)
        .one_or_none()
    )
    if row is None:
        return None
    return link_public_view(session, row)
