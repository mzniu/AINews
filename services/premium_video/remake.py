"""A versioned, video-first work. Reading a source never grants reuse rights."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from services.premium_video.jobs import _load_json, touch
from services.premium_video.plan import REMAKE_MODE
from services.premium_video.profiles import is_voice_only
from services.viral_ref import jobs as viral
from services.viral_ref.paths import job_video_path
from services.viral_ref.structure import ROLES, VISUALS
from src.db.models.premium_video import PremiumVideoJob, PresenterProfile


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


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


def source_path(snapshot: dict) -> Path:
    key = snapshot["id"]
    if not viral.valid_job_id(key):
        raise ValueError("原片编号无效")
    path = job_video_path(key)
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


def _shots(bp, duration):
    result = []
    for i, seg in enumerate(bp.get("segments") or [], 1):
        start, end = float(seg["start_sec"]), float(seg["end_sec"])
        if not 0 <= start < end <= duration + .001:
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
    # Never use midpoint-aligned segment text as a fallback for a partially allowed ASR chunk.
    chunks = bp.get("transcript_chunks") or [
        {"start": s["start_sec"], "end": s["end_sec"], "text": s.get("transcript")}
        for s in bp["segments"]
    ]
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
        lines.append({
            "id": f"part-{index}", "role": shot["role"], "shot_ids": [shot["id"]],
            "utterance_ids": [u["id"] for u in speech], "text": text,
            "on_camera": True, "visual": {"type": "avatar"}, "locks": [],
        })
    return lines


def create(db, request: CreateRemake) -> PremiumVideoJob:
    snap = snapshot(request)
    if request.profile_id:
        presenter(db, request.profile_id)
    plan = {
        "production_mode": REMAKE_MODE, "title": "复刻 · " + snap["title"],
        "target_sec": request.target_sec or min(1800, max(1, round(snap["duration_sec"]))),
        "profile_id": request.profile_id or None, "lines": _initial_lines(snap),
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


def state(job):
    pack = _load_json(job.materials_json)
    return {"version": pack["remake_version"], "source_url": f"/api/premium-videos/{job.id}/remake/source"}
