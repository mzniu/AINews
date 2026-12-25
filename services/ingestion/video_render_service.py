"""Render ingested article video using the homepage animated-video pipeline."""
from __future__ import annotations

import os
from typing import Any

from fastapi.responses import JSONResponse
from loguru import logger

from api.schemas.request_models import CreateAnimatedVideoRequest, ImageWithDuration
from services.ingestion.video_renderer_config import (
    choose_renderer_for_render,
    env_renderer_override,
    load_desktop_runtime_config,
    load_remotion_marker,
    remotion_runtime_ready,
)

MIN_VIDEO_DURATION_SEC = 8.0
PYTHON_VIDEO_RENDERER_ALIASES = frozenset({"python", "moviepy"})


def _normalize_call_override(renderer: str | None) -> str | None:
    if renderer is None:
        return None
    choice = str(renderer).strip().lower()
    if choice in PYTHON_VIDEO_RENDERER_ALIASES:
        return "python"
    if choice == "remotion":
        return "remotion"
    return None


def _ingest_render_choice(renderer: str | None = None):
    from services.ingestion.remotion_render_service import remotion_available

    cfg = load_desktop_runtime_config()
    vr = cfg.get("video_renderer") or {}
    preferred = str(vr.get("preferred") or "auto").strip().lower()
    if preferred not in ("auto", "remotion", "python"):
        preferred = "auto"
    allow_fallback = bool(vr.get("allow_python_fallback", True))
    ready, _ = remotion_runtime_ready(
        remotion_available=remotion_available(),
        marker=load_remotion_marker(),
    )
    return choose_renderer_for_render(
        preferred=preferred,  # type: ignore[arg-type]
        allow_python_fallback=allow_fallback,
        remotion_ready=ready,
        env_override=env_renderer_override(),
        call_override=_normalize_call_override(renderer),
    )


def resolve_video_renderer(renderer: str | None = None) -> str:
    """Return ``remotion`` or ``python`` using yaml/env/call override chain."""
    choice = _ingest_render_choice(renderer)
    if choice.action == "fail":
        return "remotion"
    return choice.action


def _normalize_image_path(path: str) -> str:
    return str(path or "").strip().lstrip("/").replace("\\", "/")


def _duration_table_lookup(table: dict[Any, Any], count: int) -> list[float] | None:
    if not isinstance(table, dict):
        return None
    raw = table.get(count)
    if raw is None:
        raw = table.get(str(count))
    if not isinstance(raw, list) or len(raw) != count:
        return None
    return [float(item) for item in raw]


_FLASH_CLIP_DURATIONS_BY_COUNT: dict[int, list[float]] = {
    3: [3.0, 3.0, 3.0],
    4: [2.5, 2.5, 2.5, 2.5],
    5: [2.0, 2.0, 2.0, 2.0, 2.0],
}


def _split_total_duration(total_sec: float, image_count: int) -> list[float]:
    if image_count <= 0 or total_sec <= 0:
        return []
    per = round(total_sec / image_count, 3)
    durations = [per] * image_count
    drift = round(total_sec - sum(durations), 3)
    if durations and abs(drift) >= 0.001:
        durations[-1] = round(durations[-1] + drift, 3)
    return durations


def _load_default_template() -> dict[str, Any]:
    try:
        from services.ingestion.render_templates import get_render_template

        return get_render_template(None) or {}
    except Exception:
        return {}


def resolve_ingested_clip_durations(
    image_count: int,
    template: dict[str, Any] | None = None,
) -> list[float]:
    """Per-image clip duration for ingested slideshow videos."""
    if image_count <= 0:
        return []
    spec = template if template is not None else _load_default_template()
    video = (spec or {}).get("video") or {}
    if not isinstance(video, dict):
        video = {}

    if "per_image_duration_sec" in video:
        try:
            per = float(video["per_image_duration_sec"])
            if per > 0:
                return [per] * image_count
        except (TypeError, ValueError):
            pass

    for key in ("target_content_duration_sec", "target_total_duration_sec"):
        if key not in video:
            continue
        try:
            total = float(video[key])
        except (TypeError, ValueError):
            continue
        if total > 0:
            split = _split_total_duration(total, image_count)
            if split:
                return split

    exact = _duration_table_lookup(video.get("clip_durations_by_count") or {}, image_count)
    if exact is not None:
        return exact

    if template is None and image_count in _FLASH_CLIP_DURATIONS_BY_COUNT:
        return _FLASH_CLIP_DURATIONS_BY_COUNT[image_count]

    gte = video.get("clip_sec_when_at_least") or {}
    try:
        gte_count = int(gte.get("count", 4))
        gte_sec = float(gte.get("sec", 2.0))
    except (TypeError, ValueError):
        gte_count, gte_sec = 4, 2.0
    if image_count >= gte_count:
        return [gte_sec] * image_count
    try:
        fallback = float(video.get("fallback_clip_sec", 2.5))
    except (TypeError, ValueError):
        fallback = 2.5
    return [fallback] * image_count


def ensure_min_total_duration(
    durations: list[float],
    *,
    min_total: float = MIN_VIDEO_DURATION_SEC,
) -> list[float]:
    if not durations:
        return durations
    total = sum(float(item) for item in durations)
    if total >= min_total:
        return durations
    if total <= 0:
        per = min_total / len(durations)
        return [per] * len(durations)
    scale = min_total / total
    return [round(float(item) * scale, 3) for item in durations]


def _attach_renderer_meta(result: dict[str, Any], *, renderer: str, fallback_from: str | None) -> dict[str, Any]:
    merged = dict(result)
    merged["renderer"] = renderer
    if fallback_from:
        merged["fallback_from"] = fallback_from
    return merged


def render_ingested_video(
    *,
    article_id: str,
    draft: dict[str, Any],
    image_paths: list[str],
    bgm_path: str,
    background_image: str = "static/imgs/bg.png",
    clip_duration_sec: float = 2.5,
    template: dict[str, Any] | None = None,
    renderer: str | None = None,
    clip_durations: list[float] | None = None,
) -> dict[str, Any]:
    from services.ingestion.render_image_utils import is_renderable_local_image

    renderable_paths = [
        _normalize_image_path(path)
        for path in image_paths
        if is_renderable_local_image(path)
    ]
    renderable_paths = [path for path in renderable_paths if path]
    if len(renderable_paths) < 1:
        return {
            "success": False,
            "error": "insufficient_images",
            "count": len(renderable_paths),
        }

    video_cfg = (template or {}).get("video") or {}
    try:
        min_total = float(video_cfg.get("min_duration_sec", MIN_VIDEO_DURATION_SEC))
    except (TypeError, ValueError):
        min_total = MIN_VIDEO_DURATION_SEC

    if clip_durations and len(clip_durations) == len(renderable_paths):
        durations = [float(x) for x in clip_durations]
    else:
        durations = resolve_ingested_clip_durations(len(renderable_paths), template=template)
    if len(durations) < len(renderable_paths):
        durations = durations + [clip_duration_sec] * (len(renderable_paths) - len(durations))
    durations = ensure_min_total_duration(durations, min_total=min_total)
    image_paths = renderable_paths

    cfg = load_desktop_runtime_config()
    allow_fallback = bool((cfg.get("video_renderer") or {}).get("allow_python_fallback", True))
    choice = _ingest_render_choice(renderer)
    if choice.action == "fail":
        return {
            "success": False,
            "error": choice.error or "remotion_not_ready",
        }

    fallback_from = choice.fallback_from
    if choice.action == "remotion":
        from services.ingestion.remotion_render_service import render_with_remotion

        remotion_result = render_with_remotion(
            article_id=article_id,
            draft=draft,
            image_paths=image_paths,
            bgm_path=bgm_path,
            background_image=background_image,
            durations=durations,
            template=template,
        )
        if remotion_result.get("success"):
            return _attach_renderer_meta(remotion_result, renderer="remotion", fallback_from=fallback_from)
        logger.warning(
            "Remotion render failed for article={}: {}",
            article_id,
            remotion_result.get("error"),
        )
        if not allow_fallback:
            return _attach_renderer_meta(
                {
                    "success": False,
                    "error": remotion_result.get("error") or "remotion_render_failed",
                    "detail": remotion_result,
                },
                renderer="remotion",
                fallback_from=None,
            )
        fallback_from = "remotion"

    if (template or {}).get("layout_kind") == "poster_news":
        from services.ingestion import poster_render

        result = poster_render.render_poster_video(
            article_id=article_id,
            draft=draft,
            image_paths=image_paths,
            bgm_path=bgm_path,
            template=template or {},
            durations=durations,
        )
        return _attach_renderer_meta(result, renderer="python", fallback_from=fallback_from)

    if (template or {}).get("layout_kind") == "chronicle_frame":
        from services.ingestion.chronicle_render import render_chronicle_video

        result = render_chronicle_video(
            article_id=article_id,
            draft=draft,
            image_paths=image_paths,
            bgm_path=bgm_path,
            template=template or {},
            durations=durations,
        )
        return _attach_renderer_meta(result, renderer="python", fallback_from=fallback_from)

    images = [
        ImageWithDuration(path=_normalize_image_path(p), duration=durations[index])
        for index, p in enumerate(image_paths)
    ]
    from services.ingestion.media_fonts import resolve_typography_fonts

    typo = resolve_typography_fonts((template or {}).get("typography") or {})
    video_cfg = (template or {}).get("video") or {}
    request = CreateAnimatedVideoRequest(
        summary=draft.get("summary") or "",
        images=images,
        audio_path=bgm_path,
        main_line1=draft.get("main_line1") or "",
        main_line2=draft.get("main_line2") or "",
        subtitle=draft.get("sub_title") or "",
        subtitle2=draft.get("sub_title2") or "",
        background_image_path=background_image,
        tags=draft.get("tags") or "",
        summary_highlight_keywords=draft.get("highlight_keywords") or [],
        show_summary=bool(video_cfg.get("show_summary", True)),
        summary_scroll_mode=str(video_cfg.get("summary_scroll_mode") or "line_uniform"),
        title_font_id=typo.get("title_font_id"),
        subtitle_font_id=typo.get("subtitle_font_id"),
        summary_font_id=typo.get("summary_font_id"),
        title_font_size=typo.get("title_font_size"),
        subtitle_font_size=typo.get("subtitle_font_size"),
        summary_font_size=typo.get("summary_font_size"),
        title_y_percent=typo.get("title_y_percent"),
        title_x_percent=typo.get("title_x_percent"),
        title_width_percent=typo.get("title_width_percent"),
        main_line1_color=str(typo.get("main_line1_color") or "#FFFFFF"),
        main_line2_color=str(typo.get("main_line2_color") or "#FFFFFF"),
        subtitle_bar_color=str(typo.get("subtitle_bar_color") or "#FFEB3B"),
        subtitle_text_color=str(typo.get("subtitle_text_color") or "#000000"),
    )

    from api.routes.video_routes import _create_animated_video_blocking

    try:
        result = _create_animated_video_blocking(request)
    except Exception as exc:
        logger.warning(f"render_ingested_video failed article={article_id}: {exc}")
        return {"success": False, "error": str(exc)}

    if isinstance(result, JSONResponse):
        return {"success": False, "error": "video_render_rejected"}
    if not isinstance(result, dict) or not result.get("success"):
        return {"success": False, "error": "video_render_failed", "detail": result}
    return _attach_renderer_meta(result, renderer="python", fallback_from=fallback_from)
