"""Premium job stage changes. Rendering and speech stay outside this module."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from services.premium_video.materials import build_story_pack
from services.premium_video.reference import effective_style, locked_line_error
from services.premium_video.plan import (
    ARTICLE_MODES, DEFAULT_PRODUCTION_MODE, DIGITAL_HUMAN_NEWS_MODE, PRODUCTION_MODES, REMAKE_MODE,
    validate_plan, with_full_digital_presenter,
)
from src.db.models.ingestion import IngestedArticle
from src.db.models.premium_video import PremiumVideoJob


STATUS_LABEL = {
    "active": "制作中",
    "ready": "已完成",
    "qa_failed": "质检未过",
    "abandoned": "已放弃",
}
STAGE_LABEL = {
    "plan": "计划",
    "narration": "配音",
    "avatar": "数字人",
    "render": "成片",
}
NARRATION_GAP_SECONDS = 0.2


def touch(job: PremiumVideoJob) -> None:
    job.updated_at = datetime.utcnow()


def list_agent_works(session: Session) -> list[dict]:
    rows = session.query(PremiumVideoJob).all()
    rows.sort(key=lambda job: job.updated_at or job.created_at or datetime.min, reverse=True)
    works = []
    for job in rows:
        article = session.get(IngestedArticle, job.entry_article_id) if job.entry_article_id else None
        pack = _load_json(job.materials_json)
        ref = pack.get("reference") or pack.get("remake") or {}
        title = _load_json(job.plan_json).get("title") if pack.get("remake") else None
        works.append({
            "id": job.id,
            "title": title or (article.title if article is not None else "") or "未选素材",
            "status": job.status,
            "status_label": STATUS_LABEL.get(job.status, job.status),
            "stage": job.stage,
            "stage_label": STAGE_LABEL.get(job.stage, job.stage),
            "mode": job.mode or "execute",
            "production_mode": production_mode_for_job(job),
            "reference_title": ref.get("title", ""),
            "reference_kind": ref.get("source_kind", ""),
            "entry_article_id": job.entry_article_id,
        })
    return works


def plan_signature(plan: dict) -> str:
    lines = plan.get("lines") if isinstance(plan.get("lines"), list) else []
    payload = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        payload.append({
            "id": str(line.get("id") or ""),
            "text": str(line.get("text") or ""),
            "on_camera": bool(line.get("on_camera")),
        })
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def narration_matches_plan(job: PremiumVideoJob) -> bool:
    timeline = _timeline(job)
    current = narration_input_signature(_load_json(job.plan_json))
    stored = str(timeline.get("narration_sig") or "")
    if stored:
        return stored == current
    signature = str(timeline.get("plan_sig") or "")
    if not signature:
        return False
    return signature == plan_signature(_load_json(job.plan_json))


def narration_total_sec(durations: list[float]) -> float:
    if not durations:
        return 0.0
    return float(sum(durations) + NARRATION_GAP_SECONDS * (len(durations) - 1))


def _load_json(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def production_mode_for_job(job: PremiumVideoJob) -> str:
    mode = str(_load_json(job.plan_json).get("production_mode") or DEFAULT_PRODUCTION_MODE)
    return mode if mode in PRODUCTION_MODES else DEFAULT_PRODUCTION_MODE


def _timeline(job: PremiumVideoJob) -> dict:
    data = _load_json(getattr(job, "timeline_json", None))
    lines = data.get("lines")
    if not isinstance(lines, list):
        data["lines"] = []
    return data


def _stable_signature(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def narration_input_signature(plan: dict) -> str:
    lines = plan.get("lines") if isinstance(plan.get("lines"), list) else []
    payload = {
        "profile_id": str(plan.get("profile_id") or ""),
        "lines": [
            {"id": str(line.get("id") or ""), "text": str(line.get("text") or "")}
            for line in lines
            if isinstance(line, dict)
        ],
    }
    from services.premium_video.channels_plan import channels_target

    if plan.get("production_mode") == REMAKE_MODE:
        payload["profile_id"] = plan.get("voice_key") or payload["profile_id"]
    payload["channels_rate"] = bool(channels_target(plan))
    return _stable_signature(payload)


def _avatar_input_signature(plan: dict) -> str:
    lines = plan.get("lines") if isinstance(plan.get("lines"), list) else []
    return _stable_signature({
        "mode": plan.get("production_mode") or DEFAULT_PRODUCTION_MODE,
        "profile_id": str(plan.get("profile_id") or ""),
        "lines": [
            {"id": str(line.get("id") or ""), "on_camera": bool(line.get("on_camera"))}
            for line in lines
            if isinstance(line, dict)
        ],
    })


def _render_input_signature(plan: dict) -> str:
    ignored = {
        "provenance",
        "review_passes",
        "content_studio",
        "publish_copy",
        "podcast",
        "playbook",
        "viral_copy",
        "viral_copy_draft",
    }
    inputs = {key: value for key, value in plan.items() if key not in ignored}
    return _stable_signature(inputs)


def _selected_material_signature(plan: dict, materials: dict) -> str:
    lines = plan.get("lines") if isinstance(plan.get("lines"), list) else []
    image_ids = {
        str(image_id)
        for line in lines
        if isinstance(line, dict)
        for image_id in (
            line.get("evidence_asset_id"),
            (line.get("visual") or {}).get("image_id") if isinstance(line.get("visual"), dict) else "",
        )
        if image_id
    }
    tracks = materials.get("cutaways") or {}
    inserts = [shot for track in tracks.values() for shot in track["shots"]]
    image_ids.update(shot["image_id"] for shot in inserts if shot.get("image_id"))
    asset_ids = {shot["asset_id"] for shot in inserts if shot.get("asset_id")}
    article_ids = {
        str(line.get("source_article_id"))
        for line in lines
        if isinstance(line, dict) and line.get("source_article_id")
    }
    image_rows = {
        str(row.get("id") or ""): row
        for row in materials.get("images") or []
        if isinstance(row, dict)
    }
    article_rows = {
        str(row.get("id") or ""): row
        for row in materials.get("articles") or []
        if isinstance(row, dict)
    }
    return _stable_signature({
        "cutaways": tracks,
        "video_style": effective_style(materials),
        "recipe_id": (materials.get("reference") or {}).get("recipe_id"),
        "cutaway_assets": [row for row in materials.get("cutaway_assets") or [] if row["id"] in asset_ids],
        "images": [
            {
                "id": image_id,
                "path": image_rows.get(image_id, {}).get("local_path") or image_rows.get(image_id, {}).get("path") or "",
                "clean": image_rows.get(image_id, {}).get("clean") or {},
                "source_title": image_rows.get(image_id, {}).get("source_title") or image_rows.get(image_id, {}).get("title") or "",
                "source_url": image_rows.get(image_id, {}).get("source_url") or "",
                "width": image_rows.get(image_id, {}).get("width"),
                "height": image_rows.get(image_id, {}).get("height"),
            }
            for image_id in sorted(image_ids)
        ],
        "articles": [
            {
                "id": article_id,
                "title": article_rows.get(article_id, {}).get("title") or "",
                "source_url": article_rows.get(article_id, {}).get("source_url") or "",
            }
            for article_id in sorted(article_ids)
        ],
    })


def _invalidate_render(job: PremiumVideoJob) -> None:
    job.video_path = ""
    job.qa_json = ""
    if getattr(job, "status", "active") != "abandoned":
        job.status = "active"


def invalidate_avatar_products(job: PremiumVideoJob, plan: dict | None = None) -> None:
    timeline = _timeline(job)
    timeline.pop("avatar", None)
    for line in timeline["lines"]:
        if isinstance(line, dict):
            line["avatar_path"] = ""
            line.pop("avatar_error", None)
    _save_timeline(job, timeline)
    _invalidate_render(job)
    plan = plan if isinstance(plan, dict) else _load_json(job.plan_json)
    if job.stage in {"avatar", "render"} and (
        plan.get("production_mode") == DIGITAL_HUMAN_NEWS_MODE
        or any(bool(line.get("on_camera")) for line in plan.get("lines") or [] if isinstance(line, dict))
    ):
        job.stage = "avatar"


def invalidate_plan_products(job: PremiumVideoJob, previous: dict, updated: dict) -> None:
    """Invalidate only products whose recorded plan inputs have changed."""
    narration_changed = narration_input_signature(previous) != narration_input_signature(updated)
    avatar_changed = _avatar_input_signature(previous) != _avatar_input_signature(updated)
    render_changed = _render_input_signature(previous) != _render_input_signature(updated)
    if not (narration_changed or avatar_changed or render_changed):
        return

    timeline_before = _timeline(job)
    has_spoken_products = any(
        isinstance(line, dict) and (line.get("audio_path") or line.get("avatar_path"))
        for line in timeline_before["lines"]
    )
    has_render_products = bool(getattr(job, "video_path", "") or getattr(job, "qa_json", ""))
    if not has_spoken_products and not has_render_products:
        return

    if narration_changed:
        invalidate_all_audio(job)
        if job.stage != "plan":
            job.stage = "narration"
        return
    elif avatar_changed:
        invalidate_avatar_products(job, updated)
    elif render_changed:
        _invalidate_render(job)

    timeline = _timeline(job)
    if timeline.get("narration_sig"):
        timeline["narration_sig"] = narration_input_signature(updated)
        _save_timeline(job, timeline)
    elif timeline.get("plan_sig") == plan_signature(previous):
        timeline["plan_sig"] = plan_signature(updated)
        _save_timeline(job, timeline)


def update_plan(job: PremiumVideoJob, plan: dict) -> None:
    plan = with_full_digital_presenter(plan)
    previous = _load_json(job.plan_json)
    invalidate_plan_products(job, previous, plan)
    job.plan_json = json.dumps(plan, ensure_ascii=False)
    pack = _load_json(getattr(job, "materials_json", None))
    tracks = pack.get("cutaways") or {}
    if tracks:
        keys = {str(row.get("id")) for row in plan.get("lines") or [] if isinstance(row, dict)}
        pack["cutaways"] = {key: track for key, track in tracks.items() if key in keys}
        if pack["cutaways"] != tracks:
            update_materials(job, pack)


def invalidate_material_products(job: PremiumVideoJob, previous: dict, updated: dict) -> None:
    plan = _load_json(getattr(job, "plan_json", None))
    if _selected_material_signature(plan, previous) == _selected_material_signature(plan, updated):
        return
    if any(
        isinstance(line, dict) and (line.get("audio_path") or line.get("avatar_path"))
        for line in _timeline(job)["lines"]
    ) or getattr(job, "video_path", "") or getattr(job, "qa_json", ""):
        _invalidate_render(job)


def update_materials(job: PremiumVideoJob, materials: dict) -> None:
    previous = _load_json(getattr(job, "materials_json", None))
    invalidate_material_products(job, previous, materials)
    job.materials_json = json.dumps(materials, ensure_ascii=False)


def _save_timeline(job: PremiumVideoJob, data: dict) -> None:
    job.timeline_json = json.dumps(data, ensure_ascii=False)


def invalidate_line(job: PremiumVideoJob, line_id: str) -> None:
    data = _timeline(job)
    for line in data["lines"]:
        if line.get("id") == line_id:
            data.pop("avatar", None)
            line["audio_path"] = ""
            line["duration"] = 0
            line["words"] = []
            line["avatar_path"] = ""
    _save_timeline(job, data)
    _invalidate_render(job)


def invalidate_all_audio(job: PremiumVideoJob) -> None:
    data = _timeline(job)
    data.pop("avatar", None)
    for line in data["lines"]:
        line["audio_path"] = ""
        line["duration"] = 0
        line["words"] = []
        line["avatar_path"] = ""
        line.pop("avatar_error", None)
    _invalidate_render(job)
    _save_timeline(job, data)


def loaded_article_text(materials: dict) -> dict[str, str]:
    loaded = {
        row["id"]: row.get("text") or ""
        for row in materials.get("articles") or []
        if isinstance(row, dict) and row.get("loaded")
    }
    if not materials.get("related_excluded"):
        for row in materials.get("related") or []:
            if isinstance(row, dict) and row.get("loaded") and row.get("text"):
                loaded[str(row.get("story_id") or "")] = row["text"]
    return loaded


def agree(session: Session, job: PremiumVideoJob) -> PremiumVideoJob:
    previous_plan = _load_json(job.plan_json)
    plan = with_full_digital_presenter(previous_plan)
    materials = _load_json(job.materials_json)
    from services.premium_video.profiles import split_passed_profiles

    avatar_ids, voice_ids = split_passed_profiles(session)
    errors = validate_plan(
        plan,
        loaded_article_text=loaded_article_text(materials),
        image_ids={row["id"] for row in materials.get("images") or [] if isinstance(row, dict) and row.get("id")},
        passed_profile_ids=avatar_ids,
        voice_only_profile_ids=voice_ids,
    )
    if errors:
        job.error = "；".join(errors)
        return job
    if plan != previous_plan:
        update_plan(job, plan)
    job.error = ""
    if job.profile_id != (plan.get("profile_id") or None):
        job.profile_id = plan.get("profile_id") or None
    if job.stage == "plan":
        job.stage = "narration"
        return job
    if job.stage in {"narration", "avatar", "render"} and not narration_matches_plan(job):
        job.stage = "narration"
        return job
    if job.stage == "narration":
        on_camera = any(bool(line.get("on_camera")) for line in plan.get("lines") or [])
        job.stage = "avatar" if on_camera else "render"
        return job
    if plan.get("production_mode") == DIGITAL_HUMAN_NEWS_MODE:
        from services.premium_video.avatar import continuous_avatar_ready

        if not continuous_avatar_ready(job):
            job.stage = "avatar"
            return job
    if job.stage == "avatar":
        job.stage = "render"
    return job


def open_or_create(
    session: Session,
    entry_article_id: str,
    production_mode: str = DEFAULT_PRODUCTION_MODE,
    *,
    reference: dict | None = None,
) -> PremiumVideoJob:
    return open_or_create_with_status(session, entry_article_id, production_mode, reference=reference)[0]


def is_standard_work(job: PremiumVideoJob) -> bool:
    pack = _load_json(job.materials_json)
    return not (pack.get("reference") or pack.get("reference_version") or pack.get("remake"))


def open_or_create_with_status(
    session: Session, entry_article_id: str, production_mode: str, *, reference: dict | None = None,
) -> tuple[PremiumVideoJob, bool]:
    if production_mode not in ARTICLE_MODES:
        raise ValueError("生产模式标识无效")
    article = session.get(IngestedArticle, entry_article_id)
    if article is None:
        raise ValueError("稿件不存在")
    query = session.query(PremiumVideoJob).filter(PremiumVideoJob.status == "active")
    if article.story_id:
        query = query.filter(PremiumVideoJob.story_id == article.story_id)
    else:
        query = query.filter(
            PremiumVideoJob.entry_article_id == article.id,
            PremiumVideoJob.story_id.is_(None),
        )
    if not reference:
        for existing in query.order_by(PremiumVideoJob.created_at.desc()).all():
            if production_mode_for_job(existing) == production_mode and is_standard_work(existing):
                return existing, False
    pack = build_story_pack(session, article.id)
    if reference:
        pack["reference"] = reference
        # Keep this independent draft separate even after detaching its reference.
        pack["reference_version"] = True
    job = PremiumVideoJob(
        story_id=article.story_id,
        entry_article_id=article.id,
        stage="plan",
        status="active",
        plan_json=json.dumps({"production_mode": production_mode}, ensure_ascii=False),
        materials_json=json.dumps(pack, ensure_ascii=False),
        mode="execute",
    )
    touch(job)
    session.add(job)
    session.flush()
    return job, True


def save_plan(
    session: Session,
    job: PremiumVideoJob,
    lines: list,
    profile_id: str,
    template_id: str | None = None,
    title_lines: list[str] | None = None,
) -> list[str]:
    from services.premium_video.profiles import split_passed_profiles

    materials = _load_json(job.materials_json)
    existing = _load_json(job.plan_json)
    if existing.get("production_mode") == REMAKE_MODE:
        return ["请在复刻工作台编辑分段"]
    plan = dict(existing) if isinstance(existing, dict) else {}
    plan["profile_id"] = profile_id or None
    from services.premium_video.text_encoding import repair_plan_text

    plan["lines"] = repair_plan_text(lines)
    lock_error = locked_line_error(materials, existing, plan)
    if lock_error:
        return [lock_error]
    if title_lines is not None:
        plan["title_lines"] = [str(value).strip() for value in title_lines if str(value).strip()]
    if template_id is not None:
        plan["template_id"] = template_id
    plan = repair_plan_text(plan)
    from services.premium_video.plan_provenance import apply_provenance_to_plan

    plan = apply_provenance_to_plan(plan)
    if plan.get("production_mode") == DIGITAL_HUMAN_NEWS_MODE:
        from services.premium_video.bgm import choose_digital_news_bgm

        plan["bgm"] = choose_digital_news_bgm(job, plan, materials)
    avatar_ids, voice_ids = split_passed_profiles(session)
    errors = validate_plan(
        plan,
        loaded_article_text=loaded_article_text(materials),
        image_ids={row["id"] for row in materials.get("images") or [] if isinstance(row, dict) and row.get("id")},
        passed_profile_ids=avatar_ids,
        voice_only_profile_ids=voice_ids,
    )
    if errors:
        return errors
    update_plan(job, plan)
    job.profile_id = profile_id or None
    job.error = ""
    touch(job)
    return []


def list_finished(session: Session, story_id: str, limit: int = 8) -> list[PremiumVideoJob]:
    return (
        session.query(PremiumVideoJob)
        .filter(PremiumVideoJob.story_id == story_id, PremiumVideoJob.status != "active")
        .order_by(PremiumVideoJob.created_at.desc())
        .limit(limit)
        .all()
    )
