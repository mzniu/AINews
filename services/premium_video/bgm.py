"""Select and persist a topic-matched, app-managed music asset."""
from __future__ import annotations

from pathlib import PurePosixPath


_ASSET_PREFIXES = ("static/music/", "data/music/")


def _safe_music_asset(value: str) -> str:
    asset = str(value or "").strip().replace("\\", "/")
    path = PurePosixPath(asset)
    if (
        not asset.startswith(_ASSET_PREFIXES)
        or path.is_absolute()
        or len(path.parts) < 3
        or path.suffix.lower() != ".mp3"
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        return ""
    return path.as_posix()


def choose_digital_news_bgm(job, plan: dict, materials: dict) -> dict:
    from services.ingestion.bgm_picker import is_energetic_news, select_bgm
    from services.ingestion.render_templates import get_builtin_default_template_id, get_render_template

    choice = plan.get("bgm") if isinstance(plan.get("bgm"), dict) else {}
    if choice.get("source") == "template":
        choice = {}
    if choice.get("mode") == "off":
        return {"mode": "off", "asset": "", "reason": "已关闭配乐"}

    article_rows = [row for row in materials.get("articles") or [] if isinstance(row, dict)]
    article = next(
        (row for row in article_rows if str(row.get("id") or "") == str(getattr(job, "entry_article_id", ""))),
        {},
    )
    lines = [row for row in plan.get("lines") or [] if isinstance(row, dict)]
    title = str(plan.get("title") or article.get("title") or "")
    headlines = [title]
    for line in lines[:4]:
        visual = line.get("visual") if isinstance(line.get("visual"), dict) else {}
        headlines.extend((str(line.get("text") or ""), str(visual.get("text") or "")))
    draft = {
        "main_line1": title,
        "main_line2": " ".join(part for part in headlines[1:] if part),
    }
    if not title and lines:
        draft["main_line1"] = str(lines[0].get("text") or "")
    poster_copy = plan.get("poster_copy")
    if isinstance(poster_copy, dict):
        draft["poster_copy"] = poster_copy

    template_id = str(plan.get("template_id") or get_builtin_default_template_id())
    try:
        template = get_render_template(template_id)
    except ValueError:
        template = get_render_template(get_builtin_default_template_id())
    video = template.get("video") if isinstance(template.get("video"), dict) else {}
    bgm_dir = str(video.get("bgm_dir") or "static/music").replace("\\", "/")
    if not bgm_dir.startswith(("static/music", "data/music")):
        bgm_dir = "static/music"
    bgm_config = {
        **video,
        # A digital presenter uses the poster's silence behavior when disabled.
        "layout_kind": "poster_news",
        "bgm_dir": bgm_dir,
    }
    plan_meta = plan.get("meta") if isinstance(plan.get("meta"), dict) else {}
    route = str(plan_meta.get("route") or "talking_news")
    if not bgm_config.get("news_energy") and route == "talking_news":
        bgm_config["news_energy"] = "high"
    manual = choice.get("mode") == "fixed"
    fixed = choice.get("asset") if manual else video.get("bgm_path")
    if manual or fixed:
        asset = _safe_music_asset(fixed)
        if not asset:
            return {"mode": "off", "asset": "", "reason": "配乐资源标识无效"}
        bgm_config["bgm_path"] = asset

    picked = select_bgm(
        bgm_config,
        article_id=str(getattr(job, "entry_article_id", "") or ""),
        title=title,
        draft=draft,
        summary=str(article.get("text") or article.get("raw_text") or ""),
        theme=str(plan_meta.get("theme") or ""),
    )
    asset = _safe_music_asset(str(picked.get("path") or ""))
    if picked.get("mode") == "fixed" and not asset:
        # Keep the selected ID so restoring a missing file also restores the music.
        asset = bgm_config["bgm_path"]
    result = {
        "mode": str(picked.get("mode") or "off") if asset else "off",
        "asset": asset,
        "name": str(picked.get("name") or "") if asset else "",
        "topic": str(picked.get("topic") or "") if asset else "",
        "reason": str(picked.get("reason") or "未找到可用的题材配乐"),
        "profile": "news_energetic" if is_energetic_news(bgm_config) else "balanced",
    }
    if result["mode"] in {"fixed", "off"} and not manual:
        result["source"] = "template"
    return result


def is_safe_music_asset(value: str) -> bool:
    return bool(_safe_music_asset(value))
