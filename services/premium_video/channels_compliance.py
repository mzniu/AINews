"""Hard stops for WeChat Channels publish. Other platforms are untouched."""
from __future__ import annotations

AI_DISCLOSURE = "本视频含 AI 生成内容"
BANNED_PHRASES = (
    "月入",
    "躺赚",
    "保证赚",
    "日入",
    "稳赚",
    "包治",
    "治愈率",
    "药到病除",
    "必涨",
    "稳赚不赔",
    "内幕消息",
    "荐股",
)


def uses_on_camera(plan: dict) -> bool:
    return any(
        isinstance(row, dict) and bool(row.get("on_camera"))
        for row in plan.get("lines") or []
    )


def with_ai_disclosure(description: str, *, limit: int = 1000) -> str:
    text = str(description or "").strip()
    if AI_DISCLOSURE in text:
        if len(text) <= limit:
            return text
        text = text.replace(AI_DISCLOSURE, "").strip()
    suffix = f" {AI_DISCLOSURE}" if text else AI_DISCLOSURE
    room = limit - len(suffix)
    if room < 0:
        return AI_DISCLOSURE[:limit]
    return (text[:room].rstrip() + suffix).strip()


def channels_block_reason(
    plan: dict,
    *,
    platform: str,
    likeness_authorized: bool,
    title: str,
    description: str,
) -> str:
    if platform != "wechat_channels":
        return ""
    meta = plan.get("meta") if isinstance(plan.get("meta"), dict) else {}
    if bool(meta.get("uses_public_figure")):
        return "封面或出镜用了公众人物，视频号不能发。"
    if uses_on_camera(plan) and not likeness_authorized:
        return "出镜形象还没确认授权。到出镜方案里勾选「本人或已授权」再发。"
    blob = f"{title}\n{description}\n" + "\n".join(
        str(row.get("text") or "")
        for row in plan.get("lines") or []
        if isinstance(row, dict)
    )
    for word in BANNED_PHRASES:
        if word in blob:
            return f"视频号文案里有「{word}」，先改掉再发。"
    if AI_DISCLOSURE not in description:
        return "视频号描述里还没有 AI 生成声明。"
    return ""