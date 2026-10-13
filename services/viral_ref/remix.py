from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from services.ingestion.render_image_utils import filter_renderable_image_dicts
from services.ingestion.video_image_selection import select_video_flash_images
from src.db.models.ingestion import IngestedArticle, MediaGenerationJob
from services.viral_ref.links import LinkError, get_link
from services.viral_ref.settings import load_viral_ref_settings
from services.viral_ref import jobs as viral_jobs


def _has_draft(article: IngestedArticle) -> bool:
    raw = article.video_draft_json
    if not raw:
        return False
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return False
    return bool(isinstance(data, dict) and (data.get("main_line1") or data.get("title")))


def _fallback_draft(article: IngestedArticle) -> dict[str, Any]:
    title = (article.title or "未命名").strip()
    return {
        "main_line1": title[:32],
        "short_title": title[:16],
        "main_line2": "",
        "sub_title": "",
        "sub_title2": "",
        "summary": ((article.summary or title)[:80]),
        "tags": "",
        "fallback": True,
    }


class DraftConflictError(ValueError):
    pass


def collapse_segments(segments: list[dict[str, Any]], max_slots: int) -> list[dict[str, Any]]:
    items = [dict(s) for s in segments if s]
    max_slots = max(1, int(max_slots))
    while len(items) > max_slots:
        pair_i = _pick_merge_index(items)
        left = items[pair_i]
        right = items[pair_i + 1]
        speech = " ".join(
            p for p in (left.get("speech_text") or "", right.get("speech_text") or "") if p
        ).strip()
        merged = {
            **left,
            "end_sec": right.get("end_sec"),
            "duration_sec": round(
                float(left.get("duration_sec") or 0) + float(right.get("duration_sec") or 0),
                3,
            ),
            "role": left.get("role") if left.get("role") == "hook" else right.get("role") or left.get("role"),
            "speech_text": speech or left.get("speech_text") or right.get("speech_text"),
            "visual_query": left.get("visual_query") or right.get("visual_query"),
            "visual_intent": left.get("visual_intent") or right.get("visual_intent"),
        }
        items = items[:pair_i] + [merged] + items[pair_i + 2 :]
    for i, seg in enumerate(items):
        seg["index"] = i
    return items


def _pick_merge_index(items: list[dict[str, Any]]) -> int:
    best_i = 0
    best_score = None
    for i in range(len(items) - 1):
        a, b = items[i], items[i + 1]
        dur = float(a.get("duration_sec") or 0) + float(b.get("duration_sec") or 0)
        body_pair = a.get("role") == "body" and b.get("role") == "body"
        score = (0 if body_pair else 1, dur)
        if best_score is None or score < best_score:
            best_score = score
            best_i = i
    return best_i


def target_clip_durations(
    segments: list[dict[str, Any]],
    *,
    max_total_sec: float,
    scale_cap: float,
) -> list[float]:
    raw = [max(0.01, float(s.get("duration_sec") or 0)) for s in segments]
    total = sum(raw) or 1.0
    scale = min(float(scale_cap or 1.0), float(max_total_sec) / total) if max_total_sec else 1.0
    scale = max(0.0, scale)
    return [round(d * scale, 3) for d in raw]


def generate_article_draft(
    session: Session,
    *,
    article_id: str,
    confirm_overwrite: bool = False,
) -> dict[str, Any]:
    remix_cfg = load_viral_ref_settings().get("remix") or {}
    if remix_cfg.get("auto_render_on_draft"):
        raise DraftConflictError("配置禁止生成草稿时自动渲染")

    link = get_link(session, article_id=article_id)
    if not link:
        raise LinkError("未绑定参考任务")
    job = viral_jobs.get_job(link["job_id"])
    if not job or job.get("status") != "analyzed" or not job.get("blueprint"):
        raise DraftConflictError("参考任务不可用")

    expected_job_id = link["job_id"]
    expected_revision = int(job.get("blueprint_revision") or 0)

    article = session.get(IngestedArticle, article_id)
    if article is None:
        raise LinkError("文章不存在")
    if _has_draft(article) and not confirm_overwrite:
        raise DraftConflictError("已有草稿，需确认覆盖")

    blueprint = job["blueprint"]
    max_slots = int(remix_cfg.get("max_flash_slots") or 5)
    collapsed = collapse_segments(list(blueprint.get("segments") or []), max_slots)
    durations = target_clip_durations(
        collapsed,
        max_total_sec=float(remix_cfg.get("max_total_sec") or 90),
        scale_cap=float(remix_cfg.get("duration_scale_cap") or 1.0),
    )

    try:
        from services.content_generation_service import generate_video_content

        draft = generate_video_content(
            title=article.title or "",
            content=(article.content_text or article.summary or article.title or "")[:3000],
        )
        if not isinstance(draft, dict):
            draft = _fallback_draft(article)
    except Exception:
        draft = _fallback_draft(article)

    slot_queries = [(s.get("visual_query") or "").strip() for s in collapsed]
    if not any(slot_queries):
        slot_queries = None
    segment_speech = [(s.get("speech_text") or s.get("transcript") or "").strip() for s in collapsed]
    selection = select_video_flash_images(
        session,
        article,
        max_count=len(collapsed),
        min_count=min(1, len(collapsed)),
        include_story_images=True,
        slot_queries=slot_queries,
    )
    selected = filter_renderable_image_dicts(selection.images)[: len(collapsed)]

    live = get_link(session, article_id=article_id)
    live_job = viral_jobs.get_job(expected_job_id) if live else None
    if (
        not live
        or live.get("job_id") != expected_job_id
        or not live_job
        or int(live_job.get("blueprint_revision") or 0) != expected_revision
    ):
        raise DraftConflictError("参考绑定已变化，请重试")

    draft["viral_ref"] = {
        "job_id": expected_job_id,
        "source_kind": job.get("source_kind") or "video",
        "blueprint_version": int((blueprint or {}).get("version") or 1),
        "blueprint_revision": expected_revision,
        "duration_sec": blueprint.get("duration_sec"),
        "segment_roles": [s.get("role") for s in collapsed],
        "target_clip_durations": durations,
        "applied_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "replaced_from_job_id": live.get("replaced_from_job_id"),
        "unlinked_at": None,
    }
    if any(segment_speech):
        draft["viral_ref"]["segment_speech"] = segment_speech
    if slot_queries:
        draft["viral_ref"]["slot_queries"] = slot_queries
    article.video_draft_json = json.dumps(draft, ensure_ascii=False)
    article.video_draft_generated_at = datetime.utcnow()
    if selected:
        article.selected_images_json = json.dumps(selected, ensure_ascii=False)
    session.flush()

    queued = (
        session.query(MediaGenerationJob)
        .filter(MediaGenerationJob.article_id == article_id)
        .count()
    )
    return {
        "article_id": article_id,
        "draft": draft,
        "aligned": True,
        "selected_count": len(selected),
        "media_jobs": queued,
    }
