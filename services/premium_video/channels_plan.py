"""Soft checks for a WeChat Channels plan. Never a publish or narrate gate."""
from __future__ import annotations

import re

QUADRANTS = frozenset({
    "tech_breakthrough",
    "industry_judgment",
    "term_explainer",
    "life_impact",
})
TEMPLATES = frozenset({"list3", "news_translate", "one_person"})
SLANG = ("yyds", "绝了", "破防", "卷")
_SENTENCE = re.compile(r"[^。！？!?]+[。！？!?]?")


def _text(value) -> str:
    return str(value or "").strip()


def _meta(plan: dict) -> dict:
    meta = plan.get("meta") if isinstance(plan.get("meta"), dict) else {}
    return meta


def channels_target(plan: dict) -> bool:
    return str(_meta(plan).get("platform") or "") == "wechat_channels"


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.findall(text or "") if part.strip()]


def _channels_title_full_texts(plan: dict) -> set[str]:
    from services.premium_video.title_suggestions import build_title_suggestions

    suggestions = build_title_suggestions(plan)
    texts: set[str] = set()
    for row in suggestions.get("candidates") or []:
        if isinstance(row, dict):
            text = str(row.get("text") or "").strip()
            if text:
                texts.add(text)
    for block in suggestions.get("by_platform") or []:
        if str(block.get("platform_id") or "") != "wechat_channels":
            continue
        for cand in block.get("candidates") or []:
            if isinstance(cand, dict):
                text = str(cand.get("text") or "").strip()
                if text:
                    texts.add(text)
    return texts


def channels_plan_warnings(plan: dict) -> list[str]:
    if not channels_target(plan):
        return []
    meta = _meta(plan)
    warnings: list[str] = []
    angle = meta.get("angle") if isinstance(meta.get("angle"), dict) else {}
    if not angle:
        warnings.append("还没有 angle。先写这篇文章影响谁。")
    else:
        quadrant = str(angle.get("quadrant") or "")
        if quadrant not in QUADRANTS:
            warnings.append("angle.quadrant 要是 tech_breakthrough、industry_judgment、term_explainer 或 life_impact。")
        if not str(angle.get("audience") or "").strip():
            warnings.append("angle.audience 还空着。")
        if not str(angle.get("impact") or "").strip():
            warnings.append("angle.impact 还空着。")
    template = str(meta.get("template") or "list3")
    if template not in TEMPLATES:
        warnings.append("template 要是 list3、news_translate 或 one_person。")
    if template == "one_person" and not str(angle.get("source_quote") or "").strip():
        warnings.append("one_person 需要 angle.source_quote。文章里没有真人就改用 list3。")
    share = str(meta.get("share_line") or "").strip()
    if not share:
        warnings.append("还没有 share_line。")
    elif len(share) > 25:
        warnings.append("share_line 超过 25 字。")
    else:
        spoken = "\n".join(
            str(row.get("text") or "")
            for row in plan.get("lines") or []
            if isinstance(row, dict)
        )
        if share not in spoken:
            warnings.append("share_line 没有出现在口播里。")
    if not str(meta.get("forward_reason") or "").strip():
        warnings.append("还没有 forward_reason。结尾要说转给谁。")
    for row in plan.get("lines") or []:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "")
        for sentence in _sentences(text):
            if len(sentence) > 20:
                warnings.append(f"有一句超过 20 字：{sentence[:20]}")
                break
        for word in SLANG:
            if word in text:
                warnings.append(f"口播里有网络梗「{word}」。")
    meta_cover = str(meta.get("cover_text") or "").strip()
    plan_title = str(plan.get("title") or "").strip()
    if meta_cover:
        if len(meta_cover) > 6:
            warnings.append("cover_text 超过 6 字。")
        if meta_cover == plan_title or meta_cover in _channels_title_full_texts(plan):
            warnings.append("cover_text 与标题或视频号标题候选相同。")
    else:
        from services.premium_video.cover_brief import build_cover_brief

        effective_cover = _text(
            (build_cover_brief(plan, job_id="warn").get("channels_cover") or {}).get("cover_text")
        )
        if effective_cover and (
            effective_cover == plan_title or effective_cover in _channels_title_full_texts(plan)
        ):
            warnings.append("cover_text 与标题或视频号标题候选相同。")
    return warnings


def share_line_warning(plan: dict) -> str:
    if not channels_target(plan):
        return ""
    share = str(_meta(plan).get("share_line") or "").strip()
    if not share:
        return ""
    lines = [row for row in plan.get("lines") or [] if isinstance(row, dict)]
    if not lines:
        return ""
    idx = None
    for i, row in enumerate(lines):
        if share in str(row.get("text") or ""):
            idx = i
            break
    if idx is None:
        return ""
    weights: list[float] = []
    for row in lines:
        duration = row.get("duration")
        if duration is not None:
            try:
                weights.append(float(duration))
            except (TypeError, ValueError):
                weights.append(1.0)
        else:
            weights.append(1.0)
    total = sum(weights)
    if total <= 0:
        return ""
    start = sum(weights[:idx])
    mid = start + weights[idx] / 2
    ratio = mid / total
    if 0.6 <= ratio <= 0.8:
        return ""
    return "share_line 不在全片 60% 到 80% 之间。"