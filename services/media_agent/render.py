"""Render button copy and enqueue for a media-agent work."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from services.ingestion.media_job_service import enqueue_media_job
from services.media_agent.drafts import load_draft, refresh_fact_gate
from services.media_agent.works import refresh_status
from src.db.models.ingestion import IngestedArticle
from src.db.models.media_agent import MediaAgentWork


def _selected_count(article: IngestedArticle | None) -> int:
    if article is None or not article.selected_images_json:
        return 0
    try:
        data = json.loads(article.selected_images_json)
    except json.JSONDecodeError:
        return 0
    return len(data) if isinstance(data, list) else 0


def _edited(work: MediaAgentWork) -> list:
    try:
        data = json.loads(work.edited_fields_json or "[]")
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def render_action(session: Session, work: MediaAgentWork) -> dict:
    gate = refresh_fact_gate(session, work)
    refresh_status(session, work)
    article = session.get(IngestedArticle, work.article_id) if work.article_id else None
    draft = load_draft(article)
    title = str(draft.get("main_line1") or "").strip()
    passed = bool(gate.get("passed"))
    auto = work.image_selection != "user"
    picture = "自动选图" if auto else f"{_selected_count(article)} 张入选图"
    check = "事实校验通过" if passed else "事实校验未通过"
    summary = f"{title}，{picture}，{check}。开始后会新增一条出片任务"
    base = "仍要出片" if not passed else "同意并出片"
    if auto:
        base += "（自动选图）"
    action = {
        "enabled": bool(title),
        "label": base,
        "summary": summary,
        "reason": "",
        "confirm": False,
        "publish_href": "/publish-queue" if work.status == "rendered" else "",
    }
    if not article:
        action["enabled"] = False
        action["reason"] = "还没有主素材"
        return action
    if not title:
        action["enabled"] = False
        action["reason"] = "还没有主标题"
        return action
    if work.mode == "plan":
        action["enabled"] = False
        action["reason"] = "切换到执行后才能出片"
        return action
    if work.status == "rendering":
        action["enabled"] = False
        action["label"] = "出片中"
        if work.dirty_after_render:
            action["reason"] = "当前成片完成后可再用新稿出一条"
        return action
    if work.status == "failed":
        action["label"] = "再出一条"
        action["enabled"] = True
    elif work.dirty_after_render:
        action["label"] = "用新稿再出一条"
        action["enabled"] = True
    return action


def enqueue_work_render(session: Session, work: MediaAgentWork) -> dict:
    action = render_action(session, work)
    if not action["enabled"]:
        return {"enqueued": False, "reason": action["reason"]}
    article = session.get(IngestedArticle, work.article_id)
    config = {
        "skip_if_done": False,
        "generate_content": False,
        "prepare_video": True,
        "render_video": True,
        "render_cover": True,
        "reuse_selected_images": work.image_selection == "user",
    }
    if (work.cover_image_path or "").strip():
        config["cover_image_path"] = work.cover_image_path
    if (work.cover_template_id or "").strip():
        config["render_template_id"] = work.cover_template_id
    grade = article.score_grade or "C"
    total = float(article.score_total or 0)
    job = enqueue_media_job(
        session,
        article.id,
        trigger_reason="media_agent",
        final_grade=grade,
        final_total=total,
        pipeline_config=config,
        force=True,
    )
    if job is None:
        return {"enqueued": False, "reason": "出片中"}
    gate = json.loads(work.fact_gate_json or "{}")
    edited = _edited(work)
    work.media_job_id = job.id
    work.status = "rendering"
    work.dirty_after_render = False
    work.title_edited_before_render = "main_line1" in edited or "main_line2" in edited
    work.fact_gate_bypassed = not bool(gate.get("passed"))
    work.render_requested_at = datetime.utcnow()
    session.flush()
    return {"enqueued": True, "job_id": job.id, "config": config}
