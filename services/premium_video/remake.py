"""A versioned, video-first work. Reading a source never grants reuse rights."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from services.premium_video.cutaways import Insert, MAX_SHOTS, edit_version, material_issue, _line_key
from services.premium_video.jobs import _load_json, touch, update_plan, update_materials
from services.premium_video.plan import REMAKE_MODE, extract_numbers, string_has_forbidden_path
from services.premium_video.profiles import is_voice_only
from services.premium_video.reference import VideoStyle, effective_style
from services.viral_ref import jobs as viral
from services.viral_ref.paths import job_video_path
from services.viral_ref.structure import ROLES, VISUALS
from src.db.models.premium_video import PremiumVideoJob, PresenterProfile
from src.utils import paths

MAX_PARTS = 1000
MAX_PART_TEXT = 2000


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


def contains_path(value: str) -> bool:
    # Ignore the scheme only. A link may still contain a private path in its query.
    value = re.sub(r"(?i)https?://", "", value)
    return "\\\\" in value or "file:/" in value.lower() or string_has_forbidden_path(value)


class Rights(Input):
    basis: Literal["structure", "owned", "licensed"] = "structure"
    picture: StrictBool = False
    script: StrictBool = False
    start_sec: float = Field(default=0, ge=0)
    end_sec: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def check_scope(self):
        if self.basis == "structure" and (self.picture or self.script):
            raise ValueError("只参考结构时不可使用原片画面或口播")
        if self.basis != "structure" and not (self.picture or self.script):
            raise ValueError("请选择允许使用的画面或口播")
        if self.end_sec is not None and self.start_sec >= self.end_sec:
            raise ValueError("使用范围的结束时间须晚于起点")
        return self

    def resolve(self, duration: float) -> dict:
        end = self.end_sec if self.end_sec is not None else duration
        if self.start_sec >= end or end > duration:
            raise ValueError("使用范围超出原片时长")
        return {**self.model_dump(), "end_sec": end}


class CreateRemake(Input):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(ge=1)
    rights: Rights = Field(default_factory=Rights)
    profile_id: str = Field(default="", max_length=32)
    target_sec: int | None = Field(default=None, ge=1, le=1800)


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def private_folder(job_id: str) -> Path:
    base = (paths.get_data_dir() / "premium-videos").resolve()
    folder = base / job_id / "remake"
    if folder.resolve() != folder or folder.parent.parent != base:
        raise ValueError("无法确认草稿目录")
    return folder


def matches(path: Path, digest: str) -> bool:
    try:
        return bool(digest and path.resolve() == path.absolute() and file_digest(path) == digest)
    except OSError:
        return False


def source_path(snapshot: dict, job_id: str = "") -> Path:
    key = snapshot["id"]
    if not viral.valid_job_id(key):
        raise ValueError("原片编号无效")
    local = private_folder(job_id) / "source.mp4" if job_id else None
    path = local if local and local.is_file() else job_video_path(key)
    try:
        if path.resolve() != path.absolute() or file_digest(path) != snapshot["sha256"]:
            raise ValueError("原片内容已变化，请重新关联匹配的文件")
    except OSError as exc:
        raise ValueError("原片已移走，仍可使用已取用的私有素材") from exc
    return path


def presenter(db, profile_id: str):
    row = db.get(PresenterProfile, profile_id) if profile_id else None
    if not row or row.test_status != "passed" or not row.likeness_authorized or is_voice_only(row):
        raise ValueError("请选择已授权、试播通过且带形象的数字人")
    return row


def voice_key(row):
    if not row:
        return ""
    fields = [row.voice_kind, row.preset_voice_id, row.reference_audio_path]
    if row.voice_kind == "clone":
        path = paths.resolve_local_asset_path(row.reference_audio_path)
        try:
            fields.append(file_digest(path) if path else "")
        except OSError:
            fields.append("")
    return edit_version(fields)


def _shots(bp, duration):
    result = []
    segments = bp.get("segments") or []
    if len(segments) > MAX_PARTS:
        raise ValueError(f"原片镜头超过 {MAX_PARTS} 个，请先截取要复刻的部分")
    for i, seg in enumerate(segments, 1):
        start, end = float(seg["start_sec"]), float(seg["end_sec"])
        if not 0 <= start < min(end, duration) or not end <= duration + .001:
            raise ValueError(f"原片第 {i} 个镜头的时间码不正确，请重新拆解")
        visual = seg.get("visual_type")
        result.append({
            "id": f"shot-{i}", "start_sec": start, "end_sec": min(end, duration),
            "role": ROLES.get(seg.get("story_role"), "讲解"),
            "reviewed": bool(seg.get("reviewed")), "visual": visual if visual in VISUALS else "unknown",
            "caption": seg.get("caption_position") if seg.get("caption_position") in
                       ("upper", "middle", "lower", "none") else "unknown",
        })
    if not result:
        raise ValueError("原片尚无有效分镜，请重新拆解")
    return result


def _utterances(bp, shots, rights):
    if not rights["script"]:
        return []
    # Segment transcripts are assigned by midpoint. Only complete ASR intervals
    # can prove that a sentence falls entirely inside the permitted range.
    chunks = bp.get("transcript_chunks") or []
    result = []
    for i, chunk in enumerate(chunks, 1):
        try:
            start, end = float(chunk["start"]), float(chunk["end"])
        except (ValueError, TypeError, KeyError):
            continue
        text = str(chunk.get("text") or "").strip()
        if not text or not rights["start_sec"] <= start < end <= rights["end_sec"]:
            continue
        overlap = [s["id"] for s in shots if s["start_sec"] < end and s["end_sec"] > start]
        if overlap:
            result.append({"id": f"speech-{i}", "start_sec": start, "end_sec": end,
                           "shot_ids": overlap, "text": text})
    return result


def snapshot(request: CreateRemake) -> dict:
    job, digest = viral.video_snapshot(request.id, request.revision)
    bp = job["blueprint"]
    duration = float(bp.get("duration_sec") or job.get("duration_sec") or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("原片时长无效，请重新拆解")
    rights = request.rights.resolve(duration)
    shots = _shots(bp, duration)
    snap = {
        "schema": 1, "id": request.id, "revision": request.revision, "sha256": digest,
        "source_kind": "video", "title": job["title"], "platform": job["source_platform"],
        "duration_sec": duration, "rights": rights, "shots": shots,
        "estimated": bool((bp.get("structure") or {}).get("estimated")),
        "utterances": _utterances(bp, shots, rights),
    }
    source_path(snap)
    return snap


def _initial_lines(snap):
    lines = []
    for index, shot in enumerate(snap["shots"], 1):
        speech = [u for u in snap["utterances"] if u["shot_ids"][0] == shot["id"]]
        text = "".join(u["text"] for u in speech)
        if len(text) > MAX_PART_TEXT:
            raise ValueError(f"第 {index} 段口播超过 {MAX_PART_TEXT} 字，请缩小使用范围，或取消勾选口播文案后手动填写")
        lines.append({
            "id": f"part-{index}", "role": shot["role"], "shot_ids": [shot["id"]],
            "utterance_ids": [u["id"] for u in speech], "text": text,
            "on_camera": True, "visual": {"type": "avatar"}, "locks": [],
        })
    return lines


def create(db, request: CreateRemake) -> PremiumVideoJob:
    snap = snapshot(request)
    profile = presenter(db, request.profile_id) if request.profile_id else None
    plan = {
        "production_mode": REMAKE_MODE, "title": "复刻 · " + snap["title"],
        "target_sec": request.target_sec or min(1800, max(1, round(snap["duration_sec"]))),
        "profile_id": request.profile_id or None, "voice_key": voice_key(profile), "lines": _initial_lines(snap),
    }
    pack = {"remake": snap, "remake_version": 1, "articles": [], "images": [], "cutaways": {}}
    # Existing installations require a non-null article key. An empty key has no article relationship.
    job = PremiumVideoJob(entry_article_id="", status="active", stage="plan", mode="execute",
                          profile_id=plan["profile_id"], plan_json=json.dumps(plan, ensure_ascii=False),
                          materials_json=json.dumps(pack, ensure_ascii=False))
    touch(job)
    db.add(job)
    db.flush()
    return job


class Version(Input):
    version: int = Field(ge=1)


class Shot(Insert):
    presenter: Literal["full", "pip", "hidden"] = "full"
    position: Literal["left", "right"] = "right"
    licensed: StrictBool = False

    @model_validator(mode="after")
    def validate_layout(self):
        if self.presenter == "full" and self.kind != "base":
            raise ValueError("使用其他画面时请选择小窗或仅旁白")
        return self


class Part(Input):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,48}$")
    role: str = Field(default="扩充", min_length=1, max_length=20)
    text: str = Field(default="", max_length=MAX_PART_TEXT)
    shot_ids: list[str] = Field(default_factory=list, max_length=500)
    source_note: str = Field(default="", max_length=3000)
    locks: list[Literal["text", "picture", "order"]] = Field(default_factory=list, max_length=3)
    shots: list[Shot] = Field(default_factory=lambda: [Shot(kind="base")], min_length=1, max_length=MAX_SHOTS)


class Writing(Input):
    style_id: str = Field(default="", max_length=32)
    playbook_id: str = Field(default="", max_length=32)
    preference: str = Field(default="", max_length=40)
    instruction: str = Field(default="", max_length=1500)


class Edit(Version):
    writing: Writing = Field(default_factory=Writing)
    video_style: VideoStyle = Field(default_factory=VideoStyle)
    title: str = Field(min_length=1, max_length=160)
    profile_id: str = Field(default="", max_length=32)
    target_sec: int = Field(ge=1, le=1800)
    strict_duration: StrictBool = False
    lines: list[Part] = Field(min_length=1, max_length=MAX_PARTS)


def draft(plan, pack) -> Edit:
    parts = []
    for line in plan["lines"]:
        track = pack["cutaways"].get(line["id"])
        parts.append(Part(id=line["id"], role=line["role"], text=line["text"],
                          source_note=line.get("source_note", ""), shot_ids=line["shot_ids"],
                          locks=line["locks"], shots=track["shots"] if track else [Shot(kind="base")]))
    return Edit(version=pack["remake_version"], title=plan["title"], target_sec=plan["target_sec"],
                writing=plan.get("writing", {}),
                video_style=effective_style(pack),
                strict_duration=plan.get("strict_duration", False),
                profile_id=plan.get("profile_id") or "", lines=parts)


def _check_locks(old: Edit, new: Edit):
    current = {p.id: p for p in new.lines}
    before = [p.id for p in old.lines if p.id in current]
    after = [p.id for p in new.lines if p.id in before]
    for prev in old.lines:
        if not prev.locks:
            continue
        part = current.get(prev.id)
        if part is None:
            raise ValueError(f"「{prev.role}」已锁定，请先解锁再删除")
        if "text" in prev.locks and (prev.text, prev.source_note) != (part.text, part.source_note):
            raise ValueError(f"「{prev.role}」文案已锁定")
        if "picture" in prev.locks and (prev.shots, prev.shot_ids) != (part.shots, part.shot_ids):
            raise ValueError(f"「{prev.role}」画面已锁定")
        if "order" in prev.locks and set(before[:before.index(prev.id)]) != set(after[:after.index(prev.id)]):
            raise ValueError(f"「{prev.role}」顺序已锁定")


def check_version(pack, version):
    if pack["remake_version"] != version:
        raise ValueError("另一窗口已修改此作品，请刷新后再试")


def save(db, job, data: Edit, *, undo=False):
    plan, pack = _load_json(job.plan_json), _load_json(job.materials_json)
    check_version(pack, data.version)
    previous = draft(plan, pack)
    if not undo:
        _check_locks(previous, data)
    if len({part.id for part in data.lines}) != len(data.lines):
        raise ValueError("段落编号重复")
    if any(contains_path(value) for value in [data.title, *data.writing.model_dump().values()]):
        raise ValueError("标题和口播偏好不可使用本机路径")
    if data.writing.style_id:
        from services.premium_video.remake_styles import get_style

        style = get_style(db, data.writing.style_id)
        plan["personal_style"] = {k: style[k] for k in ("id", "account_id", "name", "revision", "series_id")}
    else:
        plan.pop("personal_style", None)
    profile = presenter(db, data.profile_id) if data.profile_id else None
    snap = pack["remake"]
    valid = {s["id"] for s in snap["shots"]}
    used = set()
    lines, tracks = [], {}
    asset_checks = {}
    for number, part in enumerate(data.lines, 1):
        if any(contains_path(value) for value in (part.text, part.role, part.source_note)):
            raise ValueError(f"第 {number} 段不可使用本机路径")
        if not valid.issuperset(part.shot_ids) or len(set(part.shot_ids)) != len(part.shot_ids):
            raise ValueError(f"第 {number} 段引用了无效的原片镜头")
        used.update(part.shot_ids)
        speech = [u["id"] for u in snap["utterances"] if set(u["shot_ids"]).intersection(part.shot_ids)]
        line = {**part.model_dump(exclude={"shots"}), "utterance_ids": speech, "on_camera": True,
                "visual": {"type": "avatar"}}
        shots = [shot.to_dict() for shot in part.shots]
        existing = list(pack["cutaways"].get(part.id, {}).get("shots", []))
        for shot in shots:
            # Keep existing broken references editable so a user can first save an
            # unlock, then replace them. issues() still blocks production and release.
            if shot in existing:
                existing.remove(shot)
                continue
            if shot["kind"] not in ("base", "missing"):
                issue = material_issue(job, pack, shot, asset_checks=asset_checks)
                if issue:
                    raise ValueError(f"第 {number} 段 · {issue}")
        tracks[part.id] = {"line_key": _line_key(line), "shots": shots}
        lines.append(line)
    history = pack.setdefault("remake_history", [])
    if undo:
        history.pop()
    else:
        history.append(previous.model_dump())
        del history[:-12]
    pack.update(cutaways=tracks, remake_version=data.version + 1, video_style=data.video_style.model_dump(),
                skipped_shot_ids=[s["id"] for s in snap["shots"] if s["id"] not in used])
    plan.update(lines=lines, title=data.title, target_sec=data.target_sec, strict_duration=data.strict_duration,
                writing=data.writing.model_dump(),
                profile_id=data.profile_id or None, voice_key=voice_key(profile))
    update_plan(job, plan)
    update_materials(job, pack)
    job.profile_id = plan["profile_id"]
    job.error = ""
    touch(job)


def rollback(db, job, version: int):
    pack = _load_json(job.materials_json)
    check_version(pack, version)
    history = pack.get("remake_history")
    if not history:
        raise ValueError("没有可撤销的修改")
    save(db, job, Edit.model_validate({**history[-1], "version": version}), undo=True)


def issues(job, plan, pack):
    result = []
    asset_checks = {}
    if not plan.get("profile_id"):
        result.append({"id": "", "message": "请选择试播通过的数字人"})
    for line in plan["lines"]:
        problems = []
        if not line["text"].strip():
            problems.append("补充自己的口播，或合并到相邻段落")
        source = [line.get("source_note", "")]
        source.extend(u["text"] for u in pack["remake"]["utterances"] if u["id"] in line["utterance_ids"])
        missing = set(extract_numbers(line["text"])) - set(extract_numbers(" ".join(source)))
        if missing:
            problems.append("补充数字出处 · " + "、".join(sorted(missing)))
        for shot in (pack["cutaways"].get(line["id"]) or {}).get("shots", []):
            problem = material_issue(job, pack, shot, asset_checks=asset_checks)
            if problem:
                problems.append(problem)
            if shot["kind"] == "image" and not shot.get("licensed"):
                problems.append("请确认有权使用这张图库图片")
        result.extend({"id": line["id"], "message": msg} for msg in problems)
    return result


def state(job):
    from services.premium_video.remake_production import status

    plan, pack = _load_json(job.plan_json), _load_json(job.materials_json)
    return {"version": pack["remake_version"], "source_url": f"/api/premium-videos/{job.id}/remake/source",
            "edit": draft(plan, pack).model_dump(), "can_undo": bool(pack.get("remake_history")),
            "issues": issues(job, plan, pack), **status(job, plan, pack)}
