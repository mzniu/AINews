"""Validate a premium plan against loaded materials."""
from __future__ import annotations

import re

_NUMBER = re.compile(r"\d+(?:\.\d+)?")
# Filesystem-like paths only — do not match `/static/` inside article narration.
_PATH = re.compile(
    r"(?:[A-Za-z]:[\\/]|\\\\[^\\s]+|/(?:Users|home)/[^/\s]+)",
)
DEFAULT_PRODUCTION_MODE = "narrated_cut"
DIGITAL_HUMAN_NEWS_MODE = "digital_human_news"
REMAKE_MODE = "video_remake"
ARTICLE_MODES = frozenset({DEFAULT_PRODUCTION_MODE, DIGITAL_HUMAN_NEWS_MODE})
PRODUCTION_MODES = ARTICLE_MODES | {REMAKE_MODE}
DIGITAL_NEWS_CHAPTERS = (
    "opening",
    "fact",
    "evidence",
    "interpretation",
    "impact",
    "ending",
)
DIGITAL_NEWS_LINE_KINDS = frozenset({"fact", "interpretation"})
_MOTION_KINDS = frozenset({"number", "chart", "mechanism", "compare", "timeline", "quote", "list"})


def extract_numbers(text: str) -> list[str]:
    return _NUMBER.findall(text or "")


def string_has_forbidden_path(value: str) -> bool:
    return bool(_PATH.search(value or ""))


def with_full_digital_presenter(plan: dict) -> dict:
    """Digital news keeps the presenter in a separate layer for every line."""
    lines = plan.get("lines")
    if plan.get("production_mode") != DIGITAL_HUMAN_NEWS_MODE or not isinstance(lines, list):
        return plan
    return {**plan, "lines": [
        {**line, "on_camera": True} if isinstance(line, dict) else line for line in lines
    ]}


def _crop_errors(crop: object, line_number: int) -> list[str]:
    if crop is None:
        return []
    if not isinstance(crop, dict):
        return [f"第 {line_number} 句的裁切参数格式不对"]
    try:
        x = float(crop.get("x"))
        y = float(crop.get("y"))
        width = float(crop.get("width"))
        height = float(crop.get("height"))
    except (TypeError, ValueError):
        return [f"第 {line_number} 句的裁切参数必须是 0 到 1 的数字"]
    if min(x, y, width, height) < 0 or width <= 0 or height <= 0 or x + width > 1 or y + height > 1:
        return [f"第 {line_number} 句的裁切范围超出画面"]
    return []


def _plan_structural_path_errors(plan: dict) -> list[str]:
    errors: list[str] = []
    for key in ("title", "template_id"):
        if string_has_forbidden_path(str(plan.get(key) or "")):
            errors.append("计划里不能写本机路径")
            return errors
    lines = plan.get("lines")
    if not isinstance(lines, list):
        return errors
    for index, line in enumerate(lines):
        if not isinstance(line, dict):
            continue
        visual = line.get("visual") if isinstance(line.get("visual"), dict) else {}
        errors.extend(_crop_errors(visual.get("crop"), index + 1))
        image_id = str(visual.get("image_id") or "")
        if image_id and string_has_forbidden_path(image_id):
            errors.append("计划里不能写本机路径")
            return errors
        for key, raw in visual.items():
            if key in {"type", "image_id", "animation"}:
                continue
            if key.endswith("_path") or key in {"path", "local_path", "file"}:
                if string_has_forbidden_path(str(raw or "")):
                    errors.append("计划里不能写本机路径")
                    return errors
    if str(plan.get("production_mode") or DEFAULT_PRODUCTION_MODE) == DIGITAL_HUMAN_NEWS_MODE:
        bgm = plan.get("bgm")
        if bgm is not None and not isinstance(bgm, dict):
            errors.append("配乐资源标识无效")
            return errors
        asset = str((bgm or {}).get("asset") or "") if isinstance(bgm, dict) else ""
        if asset:
            from services.premium_video.bgm import is_safe_music_asset

            if not is_safe_music_asset(asset):
                errors.append("配乐资源标识无效，必须指向应用音乐库里的资源")
    return errors


def validate_plan(
    plan: dict,
    *,
    loaded_article_text: dict[str, str],
    image_ids: set[str],
    passed_profile_ids: set[str],
    voice_only_profile_ids: set[str] | None = None,
) -> list[str]:
    plan = with_full_digital_presenter(plan)
    errors: list[str] = []
    errors.extend(_plan_structural_path_errors(plan))
    production_mode = str(plan.get("production_mode") or DEFAULT_PRODUCTION_MODE)
    if production_mode not in ARTICLE_MODES:
        errors.append("生产模式标识无效")
    lines = plan.get("lines")
    if not isinstance(lines, list) or not lines:
        errors.append("计划至少要有一句")
        return errors
    profile_id = str(plan.get("profile_id") or "")
    on_camera = production_mode == DIGITAL_HUMAN_NEWS_MODE or any(
        bool(line.get("on_camera")) for line in lines if isinstance(line, dict)
    )
    voice_only = voice_only_profile_ids or set()
    if on_camera and profile_id in voice_only:
        errors.append("这份方案只有配音，出镜句需要带形象并且试听通过的方案")
    elif on_camera and profile_id not in passed_profile_ids:
        errors.append("有出镜句时必须选择试听已通过的方案")
    digital_chapters: set[str] = set()
    evidence_lines = 0
    for index, line in enumerate(lines):
        if not isinstance(line, dict):
            errors.append(f"第 {index + 1} 句不是对象")
            continue
        text = str(line.get("text") or "")
        source_id = str(line.get("source_article_id") or "")
        visual = line.get("visual") if isinstance(line.get("visual"), dict) else {}
        if not line.get("id") or not text or not source_id:
            errors.append(f"第 {index + 1} 句缺少编号、口播或来源稿")
        source = loaded_article_text.get(source_id)
        if source is None:
            errors.append(f"第 {index + 1} 句的来源稿不在已装入正文里")
            source = ""
        if production_mode == DIGITAL_HUMAN_NEWS_MODE:
            chapter = str(line.get("chapter") or "")
            kind = str(line.get("kind") or "")
            if chapter not in DIGITAL_NEWS_CHAPTERS:
                errors.append(f"第 {index + 1} 句缺少有效的视频章节")
            else:
                digital_chapters.add(chapter)
            if kind not in DIGITAL_NEWS_LINE_KINDS:
                errors.append(f"第 {index + 1} 句必须标记为事实或解读")
            source_quote = str(line.get("source_quote") or "").strip()
            if source_quote and source_quote not in source:
                errors.append(f"第 {index + 1} 句的来源原文不在来源稿中")
            evidence_id = str(line.get("evidence_asset_id") or "")
            if evidence_id and evidence_id not in image_ids:
                errors.append(f"第 {index + 1} 句引用的证据素材不存在")
            if chapter == "evidence":
                evidence_lines += 1
                if not evidence_id or evidence_id not in image_ids:
                    errors.append(f"第 {index + 1} 句的证据画面必须关联有效证据素材")
            if evidence_id and evidence_id in image_ids:
                if visual.get("type") != "image" or str(visual.get("image_id") or "") != evidence_id:
                    errors.append(f"第 {index + 1} 句的证据素材必须与实际显示的配图一致")
        fields = [text]
        if production_mode == DIGITAL_HUMAN_NEWS_MODE:
            visual_kind = str(visual.get("type") or "")
            if visual_kind == "image":
                if str(visual.get("image_id") or "") not in image_ids:
                    errors.append(f"第 {index + 1} 句的图片不在素材包里")
            elif visual_kind == "card":
                card_text = str(visual.get("text") or "")
                if not card_text:
                    errors.append(f"第 {index + 1} 句的数据卡没有文字")
                fields.extend([card_text, str(visual.get("value") or "")])
            elif visual_kind == "motion":
                if str(visual.get("kind") or "") not in _MOTION_KINDS:
                    errors.append(f"第 {index + 1} 句的小动画类型不对")
                fields.append(str(visual.get("caption") or ""))
            else:
                errors.append(f"第 {index + 1} 句的主画面必须是配图、数据卡或小动画")
        elif line.get("on_camera"):
            if visual.get("type") != "avatar":
                errors.append(f"第 {index + 1} 句出镜时画面必须是数字人")
        else:
            kind = visual.get("type")
            if kind == "image":
                if str(visual.get("image_id") or "") not in image_ids:
                    errors.append(f"第 {index + 1} 句的图片不在素材包里")
            elif kind == "card":
                card_text = str(visual.get("text") or "")
                if not card_text:
                    errors.append(f"第 {index + 1} 句的数据卡没有文字")
                fields.extend([card_text, str(visual.get("value") or "")])
            elif kind == "motion":
                if str(visual.get("kind") or "") not in _MOTION_KINDS:
                    errors.append(f"第 {index + 1} 句的小动画类型不对")
                fields.append(str(visual.get("caption") or ""))
            else:
                errors.append(f"第 {index + 1} 句不出镜时画面必须是配图或数据卡")
        for number in extract_numbers(" ".join(fields)):
            if number not in source:
                errors.append(f"第 {index + 1} 句的数字 {number} 不在来源稿正文里")
    if production_mode == DIGITAL_HUMAN_NEWS_MODE:
        title_lines = plan.get("title_lines")
        if title_lines is not None:
            clean_title_lines = [
                item.strip()
                for item in title_lines
                if isinstance(item, str) and item.strip()
            ] if isinstance(title_lines, list) else []
            if len(clean_title_lines) != 3:
                errors.append("数字人口播标题必须正好有三行")
        missing_chapters = [chapter for chapter in DIGITAL_NEWS_CHAPTERS if chapter not in digital_chapters]
        if missing_chapters:
            errors.append("数字人口播计划缺少章节：" + "、".join(missing_chapters))
        if evidence_lines < 2:
            errors.append("数字人口播计划至少需要两段证据画面")
    return errors
