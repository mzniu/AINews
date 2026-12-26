"""Pin a reference revision to one work. No original media or transcript enters the director's workspace."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from services.viral_ref.jobs import get_job
from services.viral_ref.structure import ROLES, VISUALS
from services.viral_ref.style import PRESETS


class VideoStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: Literal["classic", "signal", "paper", "ember"] = "classic"
    caption: Literal["standard", "large"] = "standard"
    transition: Literal["cut", "soft"] = "cut"


class Direction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    opening: Literal["auto", "question", "result", "scenario"] = "auto"
    tone: Literal["auto", "calm", "brisk", "friendly"] = "auto"
    speed: Literal["auto", "slow", "fast"] = "auto"
    ending: Literal["auto", "summary", "action", "discussion"] = "auto"


_CUES = {
    "question": "用提问开场", "result": "先给有依据的结果", "scenario": "从用户场景切入",
    "calm": "沉稳讲解，重点处停顿", "brisk": "短句明快推进", "friendly": "自然亲切交流",
    "slow": "放慢讲述，减少每段字数并给重点留白", "fast": "加快讲述，压缩停顿并避免堆叠长句",
    "summary": "一句话总结", "action": "给出具体行动建议", "discussion": "用开放问题收尾",
}


def effective_style(pack: dict) -> dict:
    return pack.get("video_style") or (pack.get("reference") or {}).get("video_style") or VideoStyle().model_dump()


def style_note(style: dict) -> str:
    if style == VideoStyle().model_dump():
        return ""
    caption = "大字幕" if style.get("caption") == "large" else "标准字幕"
    transition = "柔和入场" if style.get("transition") == "soft" else "转场跟随分镜"
    return f"已选成片样式为{PRESETS[style['preset']]}、{caption}、{transition}，由内置渲染器处理。"


class ReferenceChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern="^[0-9a-f]{32}$")
    revision: int = Field(ge=1)
    target_sec: int = Field(default=45, ge=10, le=180)
    strategy: Literal["structure", "commentary"] = "structure"
    pacing: bool = True
    visuals: bool = True
    video_style: VideoStyle | None = None


def snapshot(choice: ReferenceChoice) -> dict:
    ref = get_job(choice.id)
    if not ref or ref["status"] != "analyzed" or not ref.get("blueprint"):
        raise ValueError("请先完成参考片拆解")
    if ref["blueprint_revision"] != choice.revision:
        raise ValueError("参考片已更新，请重新选择")
    bp = ref["blueprint"]
    shots = bp.get("segments") or []
    if not shots:
        raise ValueError("参考片没有可用分镜")
    durations = [max(0.0, float(s["end_sec"]) - float(s["start_sec"])) for s in shots]
    if not choice.pacing:
        durations = [1.0] * len(shots)
    total = sum(durations)
    if not total:
        raise ValueError("参考时长无效")
    timeline = []
    elapsed = 0.0
    for shot, length in zip(shots, durations):
        start = round(choice.target_sec * elapsed / total, 3)
        elapsed += length
        item = {"role": ROLES[shot["story_role"]], "start": start,
                "end": round(choice.target_sec * elapsed / total, 3)}
        if choice.visuals and shot.get("visual_type") in VISUALS:
            item["method"] = VISUALS[shot["visual_type"]]
        timeline.append(item)
    result = {
        **choice.model_dump(exclude_none=True), "title": ref["title"], "shots": timeline,
        "estimated": bp["structure"]["estimated"], "source_kind": ref["source_kind"],
    }
    speech = (bp.get("style") or {}).get("speech")
    if choice.pacing and speech:
        result["speech"] = {k: v for k, v in speech.items() if k in ("units_per_sec", "median_pause_sec")
                            and type(v) in (int, float) and 0 < v <= 30}
    return result


def locked_line_error(pack: dict, previous: dict, candidate: dict) -> str:
    locked = set(pack.get("locked_line_ids") or [])
    if not locked:
        return ""
    rows = candidate.get("lines")
    if not isinstance(rows, list):
        return "请保留已锁定的口播"
    for index, line in enumerate(previous.get("lines") or [], 1):
        if str(line.get("id")) not in locked:
            continue
        matches = [row for row in rows
                   if isinstance(row, dict) and str(row.get("id")) == str(line["id"])]
        if len(matches) != 1 or any(matches[0].get(key) != line.get(key) for key in ("text", "source_article_id")):
            return f"第 {index} 句已锁定，请保留原句编号、口播和来源，或先解锁"
    return ""


def outline(reference: dict | None, style: dict | None = None) -> str:
    if not reference:
        return style_note(style) if style else ""
    roles = []
    for shot in reference["shots"]:
        if not roles or roles[-1] != shot["role"]:
            roles.append(shot["role"])
    strategy = "借鉴表达结构，围绕新选题创作" if reference["strategy"] == "structure" else "围绕所选同题资料，提出独立观点并区分事实与解读"
    pacing = "参考各段时间占比" if reference["pacing"] else "按新文案自由调整节奏，时间仅为均分示意"
    guidance = "".join(_CUES[v] + "。" for v in (reference.get("direction") or {}).values() if v in _CUES)
    speech = reference.get("speech") or {}
    speed = (reference.get("direction") or {}).get("speed", "auto")
    if speed == "auto" and reference["pacing"] and speech.get("units_per_sec"):
        guidance += f"参考语速约每秒 {speech['units_per_sec']:g} 字（英文按词），按新稿调整。"
        if speech.get("median_pause_sec"):
            guidance += f"句间停顿参考 {speech['median_pause_sec']:g} 秒。"
    return (
        f"本作品参考目标约 {reference['target_sec']} 秒。{strategy}。{pacing}。"
        f"结构建议：{' → '.join(roles[:18])}。"
        f"{guidance}{style_note(style or effective_style({'reference': reference}))}"
        "生成或修改口播前读 material/reference/VIDEO.md 与 material/reference/timeline.json。"
        "参考只决定表达方式。事实、数字、证据和配图须来自本作品的已装入资料。"
        "可以合并短镜头，按配音校正时长，遵守当前模式的章节与证据要求。缺少素材时列明缺口。"
    )


def write_reference(workspace: Path, pack: dict) -> None:
    reference = pack.get("reference")
    if not reference:
        return
    folder = workspace / "material" / "reference"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "VIDEO.md").write_text("# 原创制作参考\n\n" + outline(reference, effective_style(pack)), encoding="utf-8")
    (folder / "timeline.json").write_text(json.dumps(reference["shots"], ensure_ascii=False), encoding="utf-8")
