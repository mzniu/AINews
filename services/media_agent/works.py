"""Create, open, and bind media-agent works."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from src.db.models.ingestion import IngestedArticle, MediaGenerationJob
from src.db.models.media_agent import MediaAgentMessage, MediaAgentWork

STATUS_LABELS = {
    "picking": "待选素材",
    "drafting": "待改文案",
    "ready": "待出片",
    "rendering": "出片中",
    "rendered": "已出片",
    "failed": "出片失败",
}


def _touch(work: MediaAgentWork) -> None:
    work.updated_at = datetime.utcnow()


def _draft(article: IngestedArticle | None) -> dict:
    if article is None or not article.video_draft_json:
        return {}
    try:
        data = json.loads(article.video_draft_json)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def add_message(session: Session, work: MediaAgentWork, role: str, body: str, card_json: str = "") -> MediaAgentMessage:
    message = MediaAgentMessage(work_id=work.id, role=role, body=body, card_json=card_json or "")
    session.add(message)
    _touch(work)
    session.flush()
    return message


def refresh_status(session: Session, work: MediaAgentWork) -> str:
    if work.media_job_id:
        job = session.get(MediaGenerationJob, work.media_job_id)
        if job is not None:
            if job.status in ("pending", "running"):
                work.status = "rendering"
                _touch(work)
                return work.status
            article = session.get(IngestedArticle, work.article_id) if work.article_id else None
            if job.status == "succeeded" and article and str(article.generated_video_path or "").strip():
                work.status = "rendered"
                _touch(work)
                return work.status
            work.status = "failed"
            _touch(work)
            return work.status
    if not work.article_id:
        work.status = "picking"
    else:
        article = session.get(IngestedArticle, work.article_id)
        if str(_draft(article).get("main_line1") or "").strip():
            work.status = "ready"
        else:
            work.status = "drafting"
    _touch(work)
    return work.status


def create_work(session: Session) -> MediaAgentWork:
    work = MediaAgentWork(status="picking", mode="execute")
    session.add(work)
    session.flush()
    return work


def list_works(session: Session) -> list[MediaAgentWork]:
    return session.query(MediaAgentWork).order_by(MediaAgentWork.updated_at.desc()).all()


def get_work(session: Session, work_id: str) -> MediaAgentWork:
    work = session.get(MediaAgentWork, work_id)
    if work is None:
        raise ValueError("作品不存在")
    return work


def open_for_article(session: Session, article_id: str) -> tuple[MediaAgentWork, bool]:
    article = session.get(IngestedArticle, article_id)
    if article is None:
        raise ValueError("稿件不存在")
    existing = session.query(MediaAgentWork).filter(MediaAgentWork.article_id == article_id).one_or_none()
    if existing is not None:
        refresh_status(session, existing)
        return existing, False
    work = MediaAgentWork(article_id=article_id, status="drafting", mode="execute")
    session.add(work)
    session.flush()
    refresh_status(session, work)
    add_message(session, work, "system", f"已选定《{article.title}》")
    return work, True


def bind_article(session: Session, work: MediaAgentWork, article_id: str) -> MediaAgentWork:
    if work.article_id == article_id:
        refresh_status(session, work)
        return work
    other = session.query(MediaAgentWork).filter(MediaAgentWork.article_id == article_id).one_or_none()
    if work.article_id or other is not None:
        opened, _created = open_for_article(session, article_id)
        return opened
    article = session.get(IngestedArticle, article_id)
    if article is None:
        raise ValueError("稿件不存在")
    work.article_id = article_id
    add_message(session, work, "system", f"已选定《{article.title}》")
    refresh_status(session, work)
    return work
