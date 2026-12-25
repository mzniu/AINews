"""Execute media pipeline: image scoring, AI copy, prepare-video, render video."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from loguru import logger
from sqlalchemy.orm import Session

from services.content_generation_service import generate_video_content
from services.copy_agent.drafts import draft_selectable, generate_one_draft
from services.copy_agent.settings_store import get_settings
from src.db.models.playbook import PlaybookVersion
from services.ingestion.bgm_picker import select_bgm
from services.ingestion.cover_picker import pick_best_cover_image
from services.ingestion.cover_render_service import render_article_cover
from services.ingestion.cover_video_utils import prepend_cover_intro_to_video
from services.ingestion.bridge import prepare_video_metadata
from services.ingestion.video_image_selection import poster_visuals, rank_poster_images, select_video_flash_images
from services.ingestion.image_scorer import load_image_scoring_config
from services.ingestion.image_score_service import score_article_images
from services.ingestion.media_pipeline_trigger import load_media_pipeline_config
from services.ingestion.poster_copy import (
    EDITORIAL_STRATEGIES,
    POSTER_COPY_VERSION,
    generate_poster_copy,
    is_current_poster_copy,
    poster_copy_matches_source,
    poster_copy_to_video_draft,
    template_uses_poster_copy,
)
from services.ingestion.render_image_utils import filter_renderable_image_dicts
from services.ingestion.video_render_service import render_ingested_video, resolve_ingested_clip_durations
from services.ingestion.media_paths import restore_generated_media_paths
from services.ingestion.watermark_clean import clean_images_for_render
from src.db.models.ingestion import IngestedArticle
from src.utils.paths import to_data_url_path
from utils.title_units import resolve_short_title, truncate_han_equiv, MAIN_LINE1_MAX_UNITS


def _normalize_local_path(path: str | None) -> str:
    return to_data_url_path(path)


def _checkpoint(session: Session) -> None:
    """Commit progress so long-running steps do not hold SQLite write locks."""
    session.commit()


def _normalize_video_draft_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Map legacy LLM fields (title / main_title) onto main_line1 for render."""
    if not str(data.get("main_line1") or "").strip():
        legacy = str(data.get("main_title") or data.get("title") or "").strip()
        if "|" in legacy:
            legacy = legacy.split("|", 1)[0].strip()
        if legacy:
            data["main_line1"] = legacy
    return data


def _parse_existing_draft(article: IngestedArticle) -> dict[str, Any] | None:
    raw = article.video_draft_json
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    data = _normalize_video_draft_dict(data)
    if data.get("main_line1") or data.get("title"):
        return data
    return None


def article_has_persisted_video_draft(article: IngestedArticle) -> bool:
    return _parse_existing_draft(article) is not None


def reload_article_video_draft(session: Session, article: IngestedArticle) -> dict[str, Any] | None:
    """Re-read video_draft_json from DB (e.g. after user PATCH before manual re-render)."""
    session.refresh(article, attribute_names=["video_draft_json", "video_draft_generated_at"])
    return _parse_existing_draft(article)


def _fallback_draft(article: IngestedArticle) -> dict[str, Any]:
    title = (article.title or "未命名").strip()
    main_line1 = truncate_han_equiv(title, MAIN_LINE1_MAX_UNITS)
    return {
        "main_line1": main_line1,
        "short_title": resolve_short_title("", main_line1),
        "main_line2": "",
        "sub_title": "",
        "sub_title2": "",
        "summary": ((article.summary or title)[:80]),
        "tags": "",
        "highlight_keywords": [],
        "fallback": True,
    }


def playbook_rerender_config() -> dict[str, Any]:
    """Force a new copy. Does not change the manual retry helper."""
    return {
        "skip_if_done": False,
        "post_score_automation": {
            "media_pipeline": {
                "generate_content": True,
            }
        },
    }


def _current_auto_playbook(session: Session) -> PlaybookVersion | None:
    settings = get_settings(session)
    if not settings.auto_uses_current_playbook or not settings.current_playbook_version_id:
        return None
    version = session.get(PlaybookVersion, settings.current_playbook_version_id)
    if version is None or not (version.body or "").strip():
        return None
    return version


def _draft_selection_extras(copy) -> dict[str, Any]:
    try:
        sel = json.loads(copy.selection_json or "{}")
    except json.JSONDecodeError:
        return {}
    if not isinstance(sel, dict):
        return {}
    out: dict[str, Any] = {}
    if sel.get("cluster_key"):
        out["pattern_cluster_key"] = sel["cluster_key"]
    if sel.get("pattern_name"):
        out["pattern_name"] = sel["pattern_name"]
    if sel.get("confidence"):
        out["playbook_selection_confidence"] = sel["confidence"]
    if sel.get("reason"):
        out["playbook_selection_reason"] = sel["reason"]
    if "fallback" in sel:
        out["playbook_selection_fallback"] = bool(sel.get("fallback"))
    return out


def _mark_attribution(
    draft: dict[str, Any],
    attribution: str,
    *,
    version_id: str | None = None,
    copy_draft_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    draft["playbook_attribution"] = attribution
    draft["playbook_version_id"] = version_id
    draft["copy_draft_id"] = copy_draft_id
    if extra:
        draft.update(extra)
    return draft


def _poster_context(session, article, strategy_version: str) -> dict[str, Any]:
    return {
        "strategy_version": strategy_version,
        "source_url": getattr(article, "canonical_url", "") or "",
        "visuals": poster_visuals(session, getattr(article, "id", "")) if strategy_version in EDITORIAL_STRATEGIES else [],
    }


def _generate_pipeline_draft(
    session: Session,
    article: IngestedArticle,
    content_text: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    common = {
        "title": article.title or "",
        "content": content_text,
        "voiceover_min_chars": int(cfg.get("voiceover_min_chars", 40)),
        "voiceover_max_chars": int(cfg.get("voiceover_max_chars", 90)),
    }
    if template_uses_poster_copy(cfg.get("render_template")):
        base = _fallback_draft(article)
        strategy_version = str(
            (cfg.get("render_template") or {}).get("copy_strategy") or POSTER_COPY_VERSION
        )
        poster = generate_poster_copy(
            title=common["title"],
            content=content_text,
            draft=base,
            **_poster_context(session, article, strategy_version),
        )
        return poster_copy_to_video_draft(
            poster,
            title=common["title"],
            content=content_text,
            base_draft=base,
            strategy_version=strategy_version,
        )

    version = _current_auto_playbook(session)
    if version is None:
        return generate_video_content(**common)

    def complete(_messages: list[dict]) -> str:
        produced = generate_video_content(**common, playbook_body=version.body)
        return json.dumps(produced, ensure_ascii=False)

    from services.copy_agent.pattern_ranking import production_rank_complete

    copy = generate_one_draft(
        session,
        title=common["title"],
        content=content_text,
        complete=complete,
        complete_rank=production_rank_complete,
        for_auto_pipeline=True,
        voiceover_min_chars=common["voiceover_min_chars"],
        voiceover_max_chars=common["voiceover_max_chars"],
    )
    if draft_selectable(copy):
        payload = json.loads(json.loads(copy.body_json)["text"])
        if not isinstance(payload, dict):
            raise ValueError("打法稿不是对象")
        extra = _draft_selection_extras(copy)
        return _mark_attribution(
            payload,
            "playbook",
            version_id=copy.playbook_version_id,
            copy_draft_id=copy.id,
            extra=extra,
        )
    from services.copy_agent.fact_gate import fact_gate_summary

    try:
        gate = json.loads(copy.fact_gate_json or "{}")
    except json.JSONDecodeError:
        gate = {}
    fallback = generate_video_content(**common)
    gate_extra = {
        "fact_gate_violations": gate.get("violations") if isinstance(gate.get("violations"), list) else [],
        "fact_gate_reason": fact_gate_summary(gate),
        "attempted_playbook_version_id": copy.playbook_version_id,
        "failed_copy_draft_id": copy.id,
    }
    return _mark_attribution(fallback, "fact_gate_fallback", extra=gate_extra)


def _attach_poster_copy(
    article: IngestedArticle,
    draft: dict[str, Any],
    *,
    reuse_generated_copy: bool = False,
    session: Session | None = None,
    strategy_version: str = POSTER_COPY_VERSION,
) -> dict[str, Any]:
    existing = draft.get("poster_copy")
    source_text = article.content_text or article.summary or ""
    if isinstance(existing, dict) and existing.get("manual_edit"):
        return {"skipped": True, "reused": True, "manual_edit": True}
    if isinstance(existing, dict) and is_current_poster_copy(
        existing,
        article.title or "",
        source_text,
        strategy_version=strategy_version,
    ):
        return {"skipped": True, "reused": True}
    if (
        isinstance(existing, dict)
        and reuse_generated_copy
        and poster_copy_matches_source(
            existing,
            article.title or "",
            source_text,
            strategy_version=strategy_version,
        )
    ):
        return {
            "skipped": True,
            "reused": True,
            "fallback": bool(existing.get("fallback")),
            "violations": list(existing.get("fact_gate_violations") or []),
            "generation_error": str(existing.get("generation_error") or ""),
        }
    base_draft = dict(draft)
    poster = generate_poster_copy(
        title=article.title or "", content=source_text, draft=base_draft,
        **_poster_context(session, article, strategy_version),
    )
    draft.clear()
    draft.update(
        poster_copy_to_video_draft(
            poster,
            title=article.title or "",
            content=source_text,
            base_draft=base_draft,
            strategy_version=strategy_version,
        )
    )
    article.video_draft_json = json.dumps(draft, ensure_ascii=False)
    return {
        "fallback": bool(poster.get("fallback")),
        "violations": list(poster.get("fact_gate_violations") or []),
    }


def resolve_cover_source(session, article_id: str, cfg: dict) -> dict | None:
    forced = str(cfg.get("cover_image_path") or "").strip()
    if forced:
        return {"local_path": forced}
    return pick_best_cover_image(session, article_id)


def run_media_pipeline(
    session: Session,
    article_id: str,
    *,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    article = session.get(IngestedArticle, article_id)
    if article is None:
        raise ValueError(f"Article not found: {article_id}")

    cfg = load_media_pipeline_config(config)
    article.media_pipeline_status = "running"
    session.flush()
    _checkpoint(session)

    started = datetime.utcnow()
    steps: dict[str, Any] = {}
    errors: list[str] = []
    draft: dict[str, Any] | None = None
    selected_images: list[dict[str, Any]] = []
    video_path: str | None = None
    cover_path: str | None = None

    if cfg.get("score_images", True):
        try:
            img_result = score_article_images(
                session,
                article.id,
                force=bool(cfg.get("force_score_images", False)),
                include_story_images=bool(cfg.get("include_story_images", True)),
            )
            steps["score_images"] = {
                "scored_count": img_result.get("scored_count"),
                "from_cache": img_result.get("from_cache"),
            }
        except Exception as exc:
            logger.warning(f"media_pipeline score_images failed: {exc}")
            errors.append(f"score_images: {exc}")
            steps["score_images"] = {"error": str(exc)}
        else:
            _checkpoint(session)

    existing = _parse_existing_draft(article) or {}
    manual_poster = template_uses_poster_copy(cfg.get("render_template")) and bool(
        isinstance(existing.get("poster_copy"), dict) and existing["poster_copy"].get("manual_edit")
    )
    if cfg.get("generate_content", True) and not manual_poster:
        trying_playbook = (
            not template_uses_poster_copy(cfg.get("render_template"))
            and _current_auto_playbook(session) is not None
        )
        try:
            content_text = article.content_text or article.summary or ""
            if not content_text.strip():
                raise ValueError("文章无正文")
            draft = _generate_pipeline_draft(session, article, content_text, cfg)
            article.video_draft_json = json.dumps(draft, ensure_ascii=False)
            article.video_draft_generated_at = datetime.utcnow()
            steps["generate_content"] = {"model": draft.get("model")}
        except Exception as exc:
            logger.warning(f"media_pipeline generate_content failed: {exc}")
            errors.append(f"generate_content: {exc}")
            steps["generate_content"] = {"error": str(exc)}
            draft = _parse_existing_draft(article)
            if draft:
                steps["generate_content"]["reused_existing_draft"] = True
            else:
                draft = _fallback_draft(article)
                steps["generate_content"]["used_fallback_draft"] = True
            if trying_playbook and draft is not None:
                err_msg = str(exc)
                if len(err_msg) > 400:
                    err_msg = err_msg[:400] + "…"
                _mark_attribution(
                    draft,
                    "generation_fallback",
                    extra={"generation_error": err_msg},
                )
                article.video_draft_json = json.dumps(draft, ensure_ascii=False)
        else:
            _checkpoint(session)
    else:
        draft = reload_article_video_draft(session, article)
        if draft:
            steps["generate_content"] = {"skipped": True, "reused_existing_draft": True}

    if draft and template_uses_poster_copy(cfg.get("render_template")):
        try:
            steps["poster_copy"] = _attach_poster_copy(
                article,
                draft,
                session=session,
                reuse_generated_copy=bool(
                    cfg.get("generate_content", True)
                    and isinstance(draft.get("poster_copy"), dict)
                ),
                strategy_version=str(
                    (cfg.get("render_template") or {}).get("copy_strategy") or POSTER_COPY_VERSION
                ),
            )
        except Exception as exc:
            logger.warning(f"media_pipeline poster_copy failed: {exc}")
            errors.append(f"poster_copy: {exc}")
            steps["poster_copy"] = {"error": str(exc)}
        else:
            _checkpoint(session)

    poster = (draft or {}).get("poster_copy")
    auto_poster = (
        (cfg.get("render_template") or {}).get("copy_strategy") in EDITORIAL_STRATEGIES
        and isinstance(poster, dict) and not poster.get("manual_edit")
        and not cfg.get("reuse_selected_images") and not (draft or {}).get("viral_ref")
    )
    image_selection_ok = True
    if cfg.get("prepare_video", True):
        try:
            reused = []
            if cfg.get("reuse_selected_images") and article.selected_images_json:
                try:
                    reused = json.loads(article.selected_images_json)
                except json.JSONDecodeError:
                    reused = []
                if isinstance(reused, list):
                    reused = filter_renderable_image_dicts(reused)
                else:
                    reused = []
            prep = prepare_video_metadata(
                session,
                article.id,
                include_story_images=bool(cfg.get("include_story_images", True)),
                sort_by_relevance=True,
                auto_select=False,
            )
            max_n = int(cfg.get("max_selected_images", 5))
            min_renderable = min(int(cfg.get("min_selected_images", 3)), max_n)
            if reused:
                selected_images = reused[:max_n]
                image_selection_ok = bool(selected_images)
                steps["prepare_video"] = {
                    "auto_selected_count": len(selected_images),
                    "selection_mode": "reuse_selected_images",
                    "metadata_path": prep.get("metadata_path"),
                    "renderable_count": len(selected_images),
                    "reused": True,
                }
            else:
                selection = select_video_flash_images(
                    session,
                    article,
                    max_count=max_n,
                    min_count=min_renderable,
                    include_story_images=bool(cfg.get("include_story_images", True)),
                    **({"poster_copy": poster} if auto_poster else {}),
                )
                selected_images = filter_renderable_image_dicts(selection.images)[:max_n]
                if auto_poster:
                    selected_images = rank_poster_images(
                        selected_images, poster, min_count=min_renderable, max_count=max_n,
                    )
                image_selection_ok = selection.ok and bool(selected_images)
                steps["prepare_video"] = {
                    "auto_selected_count": len(selected_images),
                    "selection_mode": "ab_own_story_library",
                    "metadata_path": prep.get("metadata_path"),
                    "renderable_count": len(selected_images),
                    "image_selection": selection.as_dict(),
                }
            if not image_selection_ok:
                reason = "配图不足，无法制作视频"
                if not reused:
                    reason = selection.reason or reason
                errors.append(f"prepare_video: {reason}")
                steps["prepare_video"]["skipped"] = True
                selected_images = []
            else:
                article.selected_images_json = json.dumps(selected_images, ensure_ascii=False)
                from services.ingestion.library_image_usage import record_video_library_usage

                record_video_library_usage(session, selected_images)
        except Exception as exc:
            logger.warning(f"media_pipeline prepare_video failed: {exc}")
            errors.append(f"prepare_video: {exc}")
            steps["prepare_video"] = {"error": str(exc)}
            image_selection_ok = False
            selected_images = []
        else:
            _checkpoint(session)

    cover_source = None
    if cfg.get("render_cover", True):
        try:
            if auto_poster and selected_images and not str(cfg.get("cover_image_path") or "").strip():
                cover_source = selected_images[0]
            else:
                cover_source = resolve_cover_source(session, article.id, cfg)
        except Exception as exc:
            logger.warning(f"media_pipeline pick cover before clean failed: {exc}")

    clean_map: dict[str, Any] = {}
    try:
        pending_paths: list[str] = []
        seen_pending: set[str] = set()
        for img in selected_images:
            path = _normalize_local_path(img.get("local_path"))
            if path and path not in seen_pending:
                seen_pending.add(path)
                pending_paths.append(path)
        cover_local = _normalize_local_path((cover_source or {}).get("local_path"))
        if cover_local and cover_local not in seen_pending:
            pending_paths.append(cover_local)
        clean_map = clean_images_for_render(
            pending_paths,
            enabled=bool(cfg.get("auto_remove_watermark", True)),
        )
        for img in selected_images:
            key = _normalize_local_path(img.get("local_path"))
            cleaned = clean_map.get(key)
            if cleaned is None:
                continue
            img["cleaned_path"] = cleaned.cleaned_path
            img["watermark_clean"] = {
                "status": cleaned.status,
                "reason": cleaned.reason,
                "regions": [
                    {
                        "x": region.x,
                        "y": region.y,
                        "width": region.width,
                        "height": region.height,
                        "kind": region.kind,
                    }
                    for region in cleaned.regions
                ],
            }
        if selected_images:
            article.selected_images_json = json.dumps(selected_images, ensure_ascii=False)
        steps["clean_watermarks"] = {
            key: {"status": item.status, "reason": item.reason}
            for key, item in clean_map.items()
        }
    except Exception as exc:
        logger.warning(f"media_pipeline clean_watermarks failed: {exc}")
        steps["clean_watermarks"] = {"error": str(exc)}

    seen_render_paths: set[str] = set()
    image_paths: list[str] = []
    archive_indices: list[int] = []
    for img in selected_images:
        original = _normalize_local_path(img.get("local_path"))
        cleaned = clean_map.get(original)
        path = cleaned.path if cleaned is not None else original
        if not path or path in seen_render_paths:
            continue
        seen_render_paths.add(path)
        if img.get("selection_tier") == "library":
            archive_indices.append(len(image_paths))
        image_paths.append(path)

    if not image_selection_ok and cfg.get("render_video", True):
        detail = next(
            (e.replace("prepare_video:", "", 1).strip() for e in errors if e.startswith("prepare_video:")),
            "配图不足，无法制作视频",
        )
        steps["render_video"] = {
            "skipped": True,
            "reason": "insufficient_ab_images",
            "detail": detail,
            "image_count": 0,
        }

    if cfg.get("render_video", True) and draft and image_paths and image_selection_ok:
        fresh = reload_article_video_draft(session, article)
        if fresh is not None:
            draft = fresh
        try:
            music = select_bgm(
                cfg,
                article_id=str(article.id),
                title=article.title or "",
                draft=draft,
                summary=article.summary or "",
                theme=article.theme or "",
            )
            steps["bgm"] = music
            aligned = False
            try:
                from services.viral_ref.links import get_link, snapshot_is_aligned
                from services.viral_ref import jobs as viral_jobs

                link = get_link(session, article_id=article.id)
                job = viral_jobs.get_job(link["job_id"]) if link else None
                aligned = snapshot_is_aligned(
                    link=link,
                    snapshot=(draft or {}).get("viral_ref") if isinstance(draft, dict) else None,
                    job=job,
                )
            except Exception:
                aligned = False
            from services.viral_ref.durations import clip_durations_for_render

            clip_durations = clip_durations_for_render(
                image_count=len(image_paths),
                template=cfg.get("render_template"),
                draft=draft if isinstance(draft, dict) else None,
                aligned=aligned,
            )
            render_spec = cfg.get("render_template")
            if archive_indices and (render_spec or {}).get("copy_strategy") in EDITORIAL_STRATEGIES:
                render_spec = {**render_spec, "archive_indices": archive_indices}
            render_result = render_ingested_video(
                article_id=article.id,
                draft=draft,
                image_paths=image_paths,
                bgm_path=music["path"],
                background_image=str(cfg.get("background_image", "static/imgs/bg.png")),
                clip_duration_sec=float(cfg.get("clip_duration_sec", 2.5)),
                template=render_spec,
                clip_durations=clip_durations,
            )
            if render_result.get("success"):
                article.selected_bgm_path = music["path"] or None
                video_path = render_result.get("video_path")
                article.generated_video_path = video_path
                article.generated_video_at = datetime.utcnow()
                steps["render_video"] = {
                    "video_path": video_path,
                    "duration": render_result.get("duration"),
                    "clip_durations": clip_durations,
                    "image_count": len(image_paths),
                    "renderer": render_result.get("renderer"),
                    "fallback_from": render_result.get("fallback_from"),
                }
                if render_result.get("renderer"):
                    try:
                        from api.routes.runtime_routes import set_last_render_renderer

                        set_last_render_renderer(str(render_result.get("renderer")))
                    except Exception:
                        pass
            else:
                errors.append(f"render_video: {render_result.get('error')}")
                steps["render_video"] = render_result
        except Exception as exc:
            logger.warning(f"media_pipeline render_video failed: {exc}")
            errors.append(f"render_video: {exc}")
            steps["render_video"] = {"error": str(exc)}
        else:
            _checkpoint(session)
    elif cfg.get("render_video", True):
        reason = "missing_draft" if not draft else "missing_images"
        errors.append(f"render_video: skipped ({reason})")
        steps["render_video"] = {
            "skipped": True,
            "image_count": len(image_paths),
            "reason": reason,
        }

    if cfg.get("render_cover", True) and draft:
        try:
            if cover_source:
                cover_key = _normalize_local_path(cover_source.get("local_path"))
                cleaned_cover = clean_map.get(cover_key)
                cover_image_path = (
                    cleaned_cover.path
                    if cleaned_cover is not None
                    else cover_source["local_path"]
                )
                cover_template = cfg.get("render_template")
                if (cover_template or {}).get("copy_strategy") == POSTER_COPY_VERSION and cover_source.get("selection_tier") == "library":
                    cover_template = {**cover_template, "archive_indices": [0]}
                cover_result = render_article_cover(
                    article_id=article.id,
                    draft=draft,
                    image_path=cover_image_path,
                    background_image=str(cfg.get("background_image", "static/imgs/bg.png")),
                    width=int(cfg.get("cover_width", 1080)),
                    height=int(cfg.get("cover_height", 1920)),
                    template=cover_template,
                )
                if cover_result.get("success"):
                    cover_path = cover_result.get("cover_path")
                    article.generated_cover_path = cover_path
                    steps["render_cover"] = cover_result
                else:
                    errors.append(f"render_cover: {cover_result.get('error')}")
                    steps["render_cover"] = cover_result
            else:
                steps["render_cover"] = {"skipped": True, "reason": "no_scored_cover_image"}
        except Exception as exc:
            logger.warning(f"media_pipeline render_cover failed: {exc}")
            errors.append(f"render_cover: {exc}")
            steps["render_cover"] = {"error": str(exc)}
        else:
            _checkpoint(session)

    if (
        cfg.get("prepend_cover_intro", True)
        and video_path
        and cover_path
    ):
        try:
            intro_result = prepend_cover_intro_to_video(
                video_path=video_path,
                cover_path=cover_path,
                **({"preserve_body_audio": True} if (
                    (cfg.get("render_template") or {}).get("copy_strategy") in EDITORIAL_STRATEGIES
                ) else {}),
                intro_duration=float(cfg.get("cover_intro_duration_sec", 1.0 / 24)),
            )
            if intro_result.get("success"):
                video_path = str(intro_result.get("video_path") or video_path)
                article.generated_video_path = video_path
                steps["prepend_cover_intro"] = intro_result
            else:
                errors.append(f"prepend_cover_intro: {intro_result.get('error')}")
                steps["prepend_cover_intro"] = intro_result
        except Exception as exc:
            logger.warning(f"media_pipeline prepend_cover_intro failed: {exc}")
            errors.append(f"prepend_cover_intro: {exc}")
            steps["prepend_cover_intro"] = {"error": str(exc)}

    if video_path:
        article.generated_video_path = video_path
        if article.generated_video_at is None:
            article.generated_video_at = datetime.utcnow()
    if cover_path:
        article.generated_cover_path = cover_path
        try:
            from services.publishing.auto_publish import sync_pending_publish_covers

            sync_pending_publish_covers(session, article)
        except Exception as exc:
            logger.warning(f"media_pipeline sync pending covers failed: {exc}")

    video_ok = bool(video_path)
    partial_ok = bool(draft) and not video_ok
    success = video_ok or (partial_ok and not errors)

    status_payload = {
        "success": success,
        "video_rendered": video_ok,
        "started_at": started.isoformat(),
        "finished_at": datetime.utcnow().isoformat(),
        "steps": steps,
        "errors": errors,
        "render_template_id": cfg.get("render_template_id"),
        "layout_kind": cfg.get("layout_kind"),
        "canvas": (cfg.get("render_template") or {}).get("canvas"),
        "default_template_id": cfg.get("render_template_id"),
    }
    article.video_prep_status_json = json.dumps(status_payload, ensure_ascii=False)
    restore_generated_media_paths(article)
    if video_ok:
        article.video_prep_at = datetime.utcnow()
        article.media_pipeline_status = "succeeded"
        try:
            from services.publishing.auto_publish import maybe_enqueue_auto_publish_jobs

            auto_publish = maybe_enqueue_auto_publish_jobs(session, article)
            status_payload["auto_publish"] = auto_publish
        except Exception as exc:
            logger.exception(f"auto_publish failed article={article.id}: {exc}")
            status_payload["auto_publish"] = {"success": False, "error": str(exc)}
    elif partial_ok:
        article.media_pipeline_status = "failed"
    else:
        article.media_pipeline_status = "failed"

    session.flush()
    return status_payload
