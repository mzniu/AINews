"""Derive an editable, source-free production outline from observed shots."""
from __future__ import annotations

import re
from statistics import median

ROLES = {
    "hook": "开场", "problem": "问题", "demo": "演示", "evidence": "证据",
    "compare": "对比", "body": "讲解", "cta": "收尾",
}
VISUALS = {
    "talking_head": "自选主播或旁白", "screen": "补充自制录屏或操作截图",
    "text_card": "原创数据卡", "broll": "自有配图或授权素材",
}


def _infer(seg: dict, i: int, count: int) -> tuple[str, str]:
    if seg.get("reviewed") and seg.get("role") in ROLES:
        return seg["role"], "人工标注"
    if i == 0:
        return "hook", "位于开头"
    text = " ".join(str(seg.get(k) or "") for k in ("transcript", "speech_text", "on_screen_text"))
    if i == count - 1 and (count > 2 or seg.get("role") == "cta"):
        return "cta", "位于结尾"
    for pattern, role, reason in (
        ("对比|相比|分别是|区别|之前.*现在", "compare", "出现比较表达"),
        ("为什么|怎么|难道|[?？]", "problem", "出现疑问句"),
        ("点击|打开|选择|输入|第一步", "demo", "出现操作提示"),
        ("数据显示|报告|实测|根据|[0-9]+%", "evidence", "出现数据或引用提示，需核实"),
    ):
        if re.search(pattern, text):
            return role, reason
    if seg.get("visual_type") == "screen":
        return "demo", "模型识别为屏幕画面"
    role = seg.get("role")
    return (role if role in ROLES else "body"), "按所在位置估计"


def annotate(bp: dict) -> dict:
    segments = bp.get("segments") or []
    beats = []
    lengths = []
    for i, seg in enumerate(segments):
        role, reason = _infer(seg, i, len(segments))
        start, end = float(seg["start_sec"]), float(seg["end_sec"])
        lengths.append(max(0, end - start))
        method = VISUALS.get(seg.get("visual_type"), "按新稿选择画面")
        seg.update(story_role=role, story_reason=reason, production_hint=method)
        if beats and beats[-1]["role"] == role:
            beats[-1]["end"] = end
            beats[-1]["shots"] += 1
        else:
            beats.append({"role": role, "label": ROLES[role], "start": start, "end": end, "shots": 1})
    bp["structure"] = {
        "estimated": str(bp.get("analyzer", "")).startswith(("fixed_chunk", "script")),
        "median_sec": round(median(lengths), 2) if lengths else 0,
        "beats": beats,
    }
    return bp


def video_card(bp: dict) -> str:
    info = bp["structure"]
    title = "估算分段" if info["estimated"] else "分镜"
    lines = ["# 参考作品结构", "", f"{title} · 时长中位数 {info['median_sec']} 秒",
             "以下叙事作用为结构推测或人工标注，仅供原创策划。", "", "## 时间线"]
    for beat in info["beats"]:
        lines.append(f"- {beat['start']:g}–{beat['end']:g} 秒　{beat['label']} · {beat['shots']} 段")
    return "\n".join(lines) + "\n"
