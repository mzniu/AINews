"""Build normalized publish content previews for UI modals."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from services.industry.query_filter import apply_active_industry_filter
from services.ingestion.media_paths import restore_generated_media_paths
from services.publishing.auto_publish import parse_video_draft_dict, plan_ingestion_publish_job
from services.publishing.path_guard import (
    PathGuardError,
    cover_display_revision,
    resolve_cover_path,
    resolve_video_path,
)
from services.publishing.registry import PlatformNotFoundError, get_platform_config
from src.db.models.ingestion import IngestedArticle
from src.db.models.publishing import AutoPublishCandidate, PublishJob, PublisherAccount

SOURCE_TYPE_INGESTION = "ingestion"


class ContentPreviewError(Exception):
    """Preview cannot be built; carries an HTTP-friendly code."""

    _HTTP_STATUS: dict[str, int] = {
        "not_found": 404,
        "no_video": 409,
        "media_unavailable": 409,
        "article_missing": 409,
    }

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    @property
    def http_status(self) -> int:
        return self._HTTP_STATUS.get(self.code, 422)


def raise_preview_http_error(exc: ContentPreviewError) -> None:
    from fastapi import HTTPException

    raise HTTPException(status_code=exc.http_status, detail=exc.message) from exc


def _platform_display_name(platform: str) -> str:
    try:
        return str(get_platform_config(platform).get("display_name") or platform)
    except PlatformNotFoundError:
        return platform


def _posix_web_path(relative: str | None) -> str | None:
    if not relative:
        return None
    text = str(relative).strip().replace("\\", "/")
    if not text:
        return None
    return text if text.startswith("/") else f"/{text}"


def cover_web_url(cover_rel: str | None) -> str | None:
    """Browser URL for a cover, with a revision so a rewritten file is not cached."""
    url = _posix_web_path(cover_rel)
    if not url:
        return None
    revision = cover_display_revision(cover_rel)
    if not revision:
        return url
    joiner = "&" if "?" in url else "?"
    return f"{url}{joiner}v={revision}"


def _resolve_candidate_media(article: IngestedArticle) -> tuple[str, str | None, str | None]:
    """Resolve video (required) and cover (optional) for preview."""
    from services.publishing.path_guard import to_relative_posix

    try:
        video = resolve_video_path(article.generated_video_path or "")
        video_rel = to_relative_posix(video)
    except PathGuardError as exc:
        raise ContentPreviewError("media_unavailable", str(exc)) from exc

    cover_rel: str | None = None
    cover_resolve_note: str | None = None
    if article.generated_cover_path:
        try:
            cover = resolve_cover_path(article.generated_cover_path)
            cover_rel = to_relative_posix(cover) if cover else None
        except PathGuardError:
            cover_resolve_note = "封面路径无效或不在允许目录，无法展示。"
    return video_rel, cover_rel, cover_resolve_note


def _resolve_web_media(*, video_rel: str, cover_rel: str | None) -> dict[str, Any]:
    video_url = _posix_web_path(video_rel)
    cover_url: str | None = None
    if cover_rel:
        try:
            if resolve_cover_path(cover_rel):
                cover_url = cover_web_url(cover_rel)
        except PathGuardError:
            cover_url = None
    return {"video_url": video_url, "cover_url": cover_url, "cover_note": None}


def _generation_warning(raw_draft: dict[str, Any]) -> str | None:
    attr = str(raw_draft.get("playbook_attribution") or "").strip()
    if attr == "generation_fallback":
        err = str(raw_draft.get("generation_error") or "").strip()
        if "Insufficient Balance" in err or "402" in err:
            return "模型账户余额不足，完整文案可能未生成。"
        if err:
            return f"打法生成失败，已用标题/摘要兜底：{err[:160]}"
        return "打法生成失败，已用标题/摘要兜底（无口播、标签等）。"
    if attr == "fact_gate_fallback":
        reason = str(raw_draft.get("fact_gate_reason") or "").strip()
        if reason:
            return f"打法未过事实闸门，已用宪法版：{reason[:160]}"
        return "打法未过事实闸门，成片文案可能为宪法兜底版。"
    return None


def _draft_extras(raw_draft: dict[str, Any]) -> dict[str, Any]:
    tags_raw = raw_draft.get("tags")
    tags_text = tags_raw.strip() if isinstance(tags_raw, str) else ""
    return {
        "main_line1": str(raw_draft.get("main_line1") or ""),
        "main_line2": str(raw_draft.get("main_line2") or ""),
        "short_title": str(raw_draft.get("short_title") or ""),
        "sub_title": str(raw_draft.get("sub_title") or ""),
        "sub_title2": str(raw_draft.get("sub_title2") or ""),
        "summary": str(raw_draft.get("summary") or ""),
        "tags_text": tags_text,
        "pattern_name": str(raw_draft.get("pattern_name") or ""),
        "playbook_attribution": str(raw_draft.get("playbook_attribution") or ""),
        "generation_warning": _generation_warning(raw_draft),
    }


def _candidate_query(session: Session, candidate_id: str) -> AutoPublishCandidate | None:
    query = apply_active_industry_filter(
        session.query(AutoPublishCandidate).filter(AutoPublishCandidate.id == candidate_id),
        AutoPublishCandidate,
    )
    return query.first()


def _load_article(session: Session, article_id: str) -> IngestedArticle | None:
    return session.get(IngestedArticle, article_id)


_ACTIVE_PREVIEW_JOB_STATUSES = ("pending", "uploading")


def _platform_switch_options(session: Session, job: PublishJob) -> list[dict[str, str]]:
    if job.source_type != SOURCE_TYPE_INGESTION or not job.source_id:
        return []
    rows = (
        session.query(PublishJob, PublisherAccount)
        .join(PublisherAccount, PublishJob.account_id == PublisherAccount.id)
        .filter(
            PublishJob.source_type == SOURCE_TYPE_INGESTION,
            PublishJob.source_id == job.source_id,
            PublishJob.status.in_(_ACTIVE_PREVIEW_JOB_STATUSES),
        )
        .all()
    )
    options: list[dict[str, str]] = []
    for row, account in rows:
        platform = account.platform or ""
        options.append(
            {
                "job_id": row.id,
                "platform": platform,
                "platform_display_name": _platform_display_name(platform),
            }
        )
    options.sort(key=lambda item: item["platform"])
    return options


def preview_for_candidate(session: Session, candidate_id: str) -> dict[str, Any]:
    candidate = _candidate_query(session, candidate_id)
    if candidate is None:
        raise ContentPreviewError("not_found", "candidate not found")

    article = _load_article(session, candidate.article_id)
    if article is None:
        raise ContentPreviewError("article_missing", "article not found")

    restore_generated_media_paths(article)
    if not (article.generated_video_path or "").strip():
        raise ContentPreviewError("no_video", "文章尚未生成成片")

    platform = candidate.platform
    raw_draft = parse_video_draft_dict(article)
    plan = plan_ingestion_publish_job(article, platform, strict_media=False)
    media = _resolve_web_media(
        video_rel=plan.video_path,
        cover_rel=plan.preview_cover_path,
    )
    note_text = " · ".join(plan.cover_notes).strip()
    media["cover_note"] = note_text or None

    hint = "与「立即入队」将使用的内容一致；素材库重新出片后请关闭并重新打开。"
    if not plan.compliance.ok:
        hint = "命中禁限词，立即入队将失败。请先在素材库修改文案后再入队。"

    try:
        reasons = json.loads(candidate.reasons_json or "[]")
    except (TypeError, json.JSONDecodeError):
        reasons = []

    return {
        "context": "candidate",
        "context_id": candidate.id,
        "article_id": article.id,
        "platform": platform,
        "platform_display_name": _platform_display_name(platform),
        "source_label": "live_draft",
        "source_label_hint": hint,
        "publish": {
            "title": plan.title,
            "description": plan.description or "",
            "tags": list(plan.tags),
            "first_comment": plan.first_comment,
        },
        "draft_extras": _draft_extras(raw_draft),
        "draft_extras_label": "完整草稿字段（与入队规划一致）",
        "live_draft_extras": None,
        "platform_switch_options": [],
        "media": media,
        "compliance": {
            "ok": plan.compliance.ok,
            "violations": plan.violations_payload(),
        },
        "meta": {
            "article_title": article.title or "",
            "media_pipeline_status": article.media_pipeline_status or "",
            "evaluated_at": candidate.evaluated_at,
            "scheduled_at": None,
            "job_status": None,
            "priority": candidate.priority,
            "recommended_action": candidate.recommended_action,
            "reasons": reasons,
        },
        "links": {
            "ingestion_article": f"/ingestion-library?article_id={article.id}",
        },
    }


def preview_for_job(session: Session, job_id: str) -> dict[str, Any]:
    job = session.get(PublishJob, job_id)
    if job is None:
        raise ContentPreviewError("not_found", "job not found")

    account = session.get(PublisherAccount, job.account_id)
    platform = account.platform if account else ""
    try:
        tags = json.loads(job.tags_json or "[]")
    except json.JSONDecodeError:
        tags = []

    cover_rel = job.cover_path
    cover_note: str | None = None
    article: IngestedArticle | None = None
    if job.source_type == SOURCE_TYPE_INGESTION and job.source_id:
        article = _load_article(session, job.source_id)
        if article is not None:
            restore_generated_media_paths(article)
            if not cover_rel and article.generated_cover_path:
                try:
                    _, article_cover, _ = _resolve_candidate_media(article)
                    cover_rel = article_cover
                    cover_note = "队列快照未存封面，展示文章当前封面仅供参考。"
                except ContentPreviewError:
                    pass

    video_missing_note: str | None = None
    try:
        resolve_video_path(job.video_path)
        video_url = _posix_web_path(job.video_path)
    except PathGuardError:
        video_url = None
        video_missing_note = "成片文件不可用或已清理，仍展示入队时的文案快照。"

    media = {
        "video_url": video_url,
        "cover_url": None,
        "cover_note": cover_note or video_missing_note,
    }
    if cover_rel:
        try:
            if resolve_cover_path(cover_rel):
                media["cover_url"] = cover_web_url(cover_rel)
        except PathGuardError:
            pass

    raw_draft: dict[str, Any] = {}
    if article is not None:
        raw_draft = parse_video_draft_dict(article)

    links: dict[str, str] = {}
    if article is not None:
        links["ingestion_article"] = f"/ingestion-library?article_id={article.id}"

    live_extras = _draft_extras(raw_draft) if raw_draft else None
    extras_label = "当前素材库草稿（非入队快照）" if live_extras else None

    return {
        "context": "job",
        "context_id": job.id,
        "article_id": article.id if article else None,
        "platform": platform,
        "platform_display_name": _platform_display_name(platform) if platform else "",
        "source_label": "job_snapshot",
        "source_label_hint": "以下为入队时的快照；素材库重新出片不会自动更新队列任务。",
        "publish": {
            "title": job.title or "",
            "description": job.description or "",
            "tags": tags if isinstance(tags, list) else [],
            "first_comment": (job.first_comment_text or "").strip() or None,
        },
        "draft_extras": None,
        "draft_extras_label": extras_label,
        "live_draft_extras": live_extras,
        "platform_switch_options": _platform_switch_options(session, job),
        "media": media,
        "compliance": None,
        "meta": {
            "article_title": (article.title if article else job.title) or "",
            "media_pipeline_status": (article.media_pipeline_status if article else "") or "",
            "evaluated_at": None,
            "scheduled_at": job.scheduled_at,
            "job_status": job.status,
            "priority": None,
            "recommended_action": None,
            "reasons": [],
        },
        "links": links,
    }
