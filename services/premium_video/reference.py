"""Pin a reference revision to one work. No original media or transcript enters the director's workspace."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from services.viral_ref.jobs import get_job
from services.viral_ref.structure import ROLES, VISUALS


class ReferenceChoice(BaseModel):
    id: str = Field(pattern="^[0-9a-f]{32}$")
    revision: int = Field(ge=1)
    target_sec: int = Field(default=45, ge=10, le=180)
    strategy: Literal["structure", "commentary"] = "structure"
    pacing: bool = True
    visuals: bool = True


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
    return {
        **choice.model_dump(), "title": ref["title"], "shots": timeline,
        "estimated": bp["structure"]["estimated"], "source_kind": ref["source_kind"],
    }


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


def outline(reference: dict | None) -> str:
    if not reference:
        return ""
    roles = []
    for shot in reference["shots"]:
        if not roles or roles[-1] != shot["role"]:
            roles.append(shot["role"])
    strategy = "借鉴表达结构，围绕新选题创作" if reference["strategy"] == "structure" else "围绕所选同题资料，提出独立观点并区分事实与解读"
    pacing = "参考各段时间占比" if reference["pacing"] else "按新文案自由调整节奏，时间仅为均分示意"
    return (
        f"本作品参考目标约 {reference['target_sec']} 秒。{strategy}。{pacing}。"
        f"结构建议：{' → '.join(roles[:18])}。"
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
    (folder / "VIDEO.md").write_text("# 原创制作参考\n\n" + outline(reference), encoding="utf-8")
    (folder / "timeline.json").write_text(json.dumps(reference["shots"], ensure_ascii=False), encoding="utf-8")
