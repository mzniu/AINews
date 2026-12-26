"""Editable picture track. A speech clip always owns its own audio and captions."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from services.premium_video.cutaway_assets import asset_path
from services.premium_video.plan import DIGITAL_HUMAN_NEWS_MODE, REMAKE_MODE
from services.viral_ref.structure import VISUALS

DIGITAL_PLAYBACK_RATE = 1.15
MAX_SHOTS = 12
_MIN_BEAT = 0.65


class Insert(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    kind: Literal["base", "asset", "image", "missing"]
    weight: float = Field(default=1, gt=0, le=10000)
    asset_id: str = Field(default="", max_length=64)
    image_id: str = Field(default="", max_length=128)
    trim_sec: float = Field(default=0, ge=0, le=180)
    need: str = Field(default="", max_length=100)

    @model_validator(mode="after")
    def check_source(self):
        if (bool(self.asset_id) != (self.kind == "asset")
                or bool(self.image_id) != (self.kind == "image")
                or bool(self.need) != (self.kind == "missing")
                or self.trim_sec and self.kind != "asset"):
            raise ValueError("每个镜头只能指定一种画面来源")
        return self

    def to_dict(self) -> dict:
        return {key: value for key, value in self.model_dump().items() if value}


class CutawayEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_id: str = Field(min_length=1)
    version: str
    shots: list[Insert] = Field(max_length=MAX_SHOTS)


def edit_version(data) -> str:
    """Compare editor inputs without sending source content back on save."""
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _line_key(line: dict) -> str:
    return edit_version([line.get("text"), line.get("source_article_id")])


def _restrictions(plan: dict, line: dict) -> str:
    if plan.get("production_mode") == REMAKE_MODE:
        return ""
    digital = plan.get("production_mode") == DIGITAL_HUMAN_NEWS_MODE
    if line.get("evidence_asset_id") or (digital and line.get("chapter") == "evidence"):
        return "证据句保留已核实的原配图"
    if isinstance(line.get("visual"), dict) and line["visual"].get("type") == "motion":
        return "小动画需要完整播放"
    if not digital:
        if line.get("on_camera"):
            return "出镜句保留完整的主播画面"
        render = plan.get("render") or {}
        if isinstance(render, dict) and render.get("composition") and render.get("props_path"):
            return "自定义出片工程未启用逐句混剪"
    return ""


def _suggest(reference: dict, start: float, duration: float, total: float) -> list[dict]:
    """Project reference beats onto speech, absorbing very short flashes into neighbors."""
    target = reference.get("target_sec")
    if not target or not reference.get("pacing") or not total:
        return []
    scale = total / target
    beats = []
    for row in reference.get("shots") or []:
        overlap = min(start + duration, row["end"] * scale) - max(start, row["start"] * scale)
        if overlap > 1e-6:
            beats.append([overlap, row])
    if not beats:
        return []
    merged = []
    carry = 0
    for length, row in beats:
        if length < _MIN_BEAT and merged:
            merged[-1][0] += length
        elif length < _MIN_BEAT and len(beats) > 1:
            carry += length
        else:
            merged.append([length + carry, row])
            carry = 0
    if not merged:
        merged = [[duration, max(beats, key=lambda pair: pair[0])[1]]]
    if len(merged) > MAX_SHOTS:
        merged[MAX_SHOTS - 1][0] += sum(length for length, _ in merged[MAX_SHOTS:])
    shots = []
    for length, row in merged[:MAX_SHOTS]:
        method = row.get("method") if reference.get("visuals") else None
        weight = max(.01, round(length, 2))
        if method in (VISUALS["screen"], VISUALS["broll"]):
            shots.append({"kind": "missing", "need": method, "weight": weight})
        elif shots and shots[-1]["kind"] == "base":
            shots.append({"kind": "missing", "need": f"为「{row['role']}」补充原创画面", "weight": weight})
        else:
            shots.append({"kind": "base", "weight": weight})
    return shots if any(s["kind"] != "base" for s in shots) else []


def material_issue(job, pack: dict, shot: dict, *, asset_checks: dict[str, str] | None = None) -> str:
    if shot["kind"] == "missing":
        return shot["need"]
    if shot["kind"] == "image":
        from sqlalchemy import inspect
        from services.premium_video.render_props import preferred_image_path, resolve_image_path

        image = next((row for row in pack.get("images") or []
                      if isinstance(row, dict) and row.get("id") == shot["image_id"]), None)
        if not image:
            return "配图不在本作品资料中"
        # Offline prop builders can attach library paths later. Attached drafts can check them now.
        session = getattr(inspect(job, raiseerr=False), "session", None)
        if session is not None and not resolve_image_path(session, shot["image_id"], preferred_image_path(image)):
            return "配图文件丢失，请替换或重新上传"
    if shot["kind"] == "asset":
        asset = next((a for a in pack.get("cutaway_assets") or [] if a["id"] == shot["asset_id"]), None)
        if not asset:
            return "素材不在本作品中"
        if not asset_path(str(job.id), asset).is_file():
            return "素材文件丢失，请重新上传"
        if pack.get("remake"):
            from services.premium_video.remake_media import asset_issue

            # One check per private file in a single pass. Trim checks below are per shot.
            key = asset["id"]
            if asset_checks is None:
                issue = asset_issue(str(job.id), pack, asset)
            else:
                if key not in asset_checks:
                    asset_checks[key] = asset_issue(str(job.id), pack, asset)
                issue = asset_checks[key]
            if issue:
                return issue
        if shot.get("trim_sec", 0) and (
            asset["kind"] != "video" or shot["trim_sec"] >= asset["duration_sec"]
        ):
            return "仅视频可设置起点，起点必须早于视频结束"
    return ""


def editor_rows(job) -> list[dict]:
    from services.premium_video.jobs import _load_json, narration_matches_plan

    plan = _load_json(job.plan_json)
    pack = _load_json(getattr(job, "materials_json", None))
    timeline = _load_json(getattr(job, "timeline_json", None))
    timing = {str(row.get("id")): float(row.get("duration") or 0)
              for row in timeline.get("lines") or [] if isinstance(row, dict)} if narration_matches_plan(job) else {}
    rate = DIGITAL_PLAYBACK_RATE if plan.get("production_mode") == DIGITAL_HUMAN_NEWS_MODE else 1
    lines = [row for row in plan.get("lines") or [] if isinstance(row, dict)]
    counts = Counter(str(row.get("id") or "") for row in lines)
    durations = [(timing.get(str(row.get("id"))) or max(1, len(str(row.get("text") or "")) / 4.5)) / rate
                 for row in lines]
    total = sum(durations)
    cursor = 0.0
    rows = []
    asset_checks = {}
    for line, duration in zip(lines, durations):
        key = str(line.get("id") or "")
        track = (pack.get("cutaways") or {}).get(key) or {}
        restricted = _restrictions(plan, line) if key and counts[key] == 1 else "口播编号缺失或重复"
        issues = []
        shot_issues = []
        changed = bool(track and track["line_key"] != _line_key(line))
        if track:
            if restricted:
                issues.append(restricted + "，请恢复主画面")
            if changed:
                issues.append("口播或来源已更改，请重新确认镜头")
            for index, shot in enumerate(track["shots"], 1):
                issue = material_issue(job, pack, shot, asset_checks=asset_checks)
                shot_issues.append(issue)
                if issue:
                    issues.append(f"镜头 {index} · {issue}")
        suggested = [] if restricted else _suggest(pack.get("reference") or {}, cursor, duration, total)
        need = line.get("visual_need")
        if not restricted and isinstance(need, str) and need.strip():
            first = next((s for s in suggested if s["kind"] == "missing"), None)
            if first:
                first["need"] = need.strip()[:100]
            else:
                suggested = [{"kind": "missing", "need": need.strip()[:100], "weight": 1}]
        rows.append({
            "id": key, "version": edit_version([line, track, restricted]),
            "restricted": restricted, "duration_sec": round(duration, 3), "estimated": not timing.get(key),
            "shots": track.get("shots", []), "issues": issues,
            "shot_issues": shot_issues, "requires_confirmation": changed,
            "suggestion": suggested,
        })
        cursor += duration
    return rows


def save_edit(job, edit: CutawayEdit) -> None:
    from services.premium_video.jobs import _load_json, update_materials

    rows = editor_rows(job)
    found = [i for i, row in enumerate(rows) if row["id"] == edit.line_id]
    if len(found) != 1 or rows[found[0]]["version"] != edit.version:
        raise LookupError("当前句子或镜头已变更，请刷新后再试")
    index = found[0]
    previous_issue = _first_issue(rows)
    shots = [item.to_dict() for item in edit.shots]
    if all(item["kind"] == "base" for item in shots):
        shots = []
    if shots and rows[index]["restricted"]:
        raise ValueError(rows[index]["restricted"])
    pack = _load_json(job.materials_json)
    for i, shot in enumerate(shots, 1):
        if shot["kind"] != "missing":
            issue = material_issue(job, pack, shot)
            if issue:
                raise ValueError(f"镜头 {i} · {issue}")
    tracks = pack.setdefault("cutaways", {})
    if shots:
        line = _load_json(job.plan_json)["lines"][index]
        tracks[edit.line_id] = {"line_key": _line_key(line), "shots": shots}
    else:
        tracks.pop(edit.line_id, None)
    update_materials(job, pack)
    if previous_issue and getattr(job, "error", "") == previous_issue:
        job.error = render_issue(job)


def _first_issue(rows: list[dict]) -> str:
    for index, row in enumerate(rows, 1):
        if row["issues"]:
            return f"第 {index} 句 · {row['issues'][0]}"
    return ""


def render_issue(job) -> str:
    from services.premium_video.jobs import _load_json

    if not _load_json(getattr(job, "materials_json", None)).get("cutaways"):
        return ""
    return _first_issue(editor_rows(job))
