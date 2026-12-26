"""Re-usable video direction and picture timing, independent of copy playbooks."""
from __future__ import annotations

import json
import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from services.premium_video.cutaways import edit_version, editor_rows
from services.premium_video.reference import Direction, ReferenceChoice, VideoStyle, snapshot
from services.viral_ref.structure import ROLES, VISUALS
from src.db.models.premium_video import PremiumVideoJob, VideoRecipeVersion

_ID = "^[a-f0-9]{32}$"


class RecipeChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipe_id: str = Field(pattern=_ID)
    target_sec: int | None = Field(default=None, ge=10, le=180)


class RecipeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=60, pattern=r"^[^\r\n\t]+$")
    target_sec: int = Field(default=45, ge=10, le=180)
    direction: Direction = Field(default_factory=Direction)
    video_style: VideoStyle = Field(default_factory=VideoStyle)
    weights: list[Annotated[float, Field(gt=0, le=100000, strict=True)]] | None = None


class RecipeSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference: ReferenceChoice | None = None
    work_id: str | None = Field(default=None, pattern=_ID)

    @model_validator(mode="after")
    def check_source(self):
        if bool(self.reference) == bool(self.work_id):
            raise ValueError("请选择一份拆解或一部作品")
        return self


class NewRecipe(RecipeSource, RecipeSettings):
    work_version: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")


class WorkPreviewChanged(ValueError):
    pass


def _adjust(body: dict, target: int, weights: list[float] | None = None) -> dict:
    # Preserve the original ratios across duration changes. Round only for display / the director.
    body = dict(body)
    if weights is not None:
        if len(weights) != len(body["shots"]):
            raise ValueError("镜头数量已变化，请重新查看分段")
        body["pacing"] = True
        body["_weights"] = weights
    ratios = body.setdefault("_weights", [row["end"] - row["start"] for row in body["shots"]])
    total, elapsed = sum(ratios), 0
    shots = []
    for row, ratio in zip(body["shots"], ratios):
        start = round(target * elapsed / total, 3)
        elapsed += ratio
        end = round(target * elapsed / total, 3)
        if start >= end:
            raise ValueError("有分段时长太短，请调整时间占比")
        shots.append({**row, "start": start, "end": end})
    return {**body, "target_sec": target, "shots": shots}


def _public(body: dict) -> dict:
    return {k: v for k, v in body.items() if not k.startswith("_")}


def _from_work(job: PremiumVideoJob) -> dict:
    """Project reviewed picture weights onto the same speech clock as the shot editor."""
    plan = json.loads(job.plan_json or "{}")
    lines = [line for line in plan.get("lines") or [] if isinstance(line, dict)]
    if not lines:
        raise ValueError("请先生成分镜，或直接从参考片保存打法")
    rows = editor_rows(job)
    shots = []
    elapsed = 0.0
    for i, (line, row) in enumerate(zip(lines, rows)):
        if row["requires_confirmation"]:
            raise ValueError(f"第 {i+1} 句有改动，请先确认镜头")
        chapter = line.get("chapter")
        role = {"opening": "hook", "ending": "cta", "evidence": "evidence"}.get(chapter)
        visual = line.get("visual") or {}
        kind = visual.get("type") if isinstance(visual, dict) else ""
        if not role:
            role = ("evidence" if line.get("evidence_asset_id") else "hook" if not i else
                    "cta" if i == len(rows) - 1 else "compare" if kind == "compare" else "body")
        base = "talking_head" if line.get("on_camera") else "text_card" if kind in ("card", "motion") else "broll"
        track = row["shots"] or [{"kind": "base", "weight": 1}]
        total = sum(s["weight"] for s in track)
        for cut in track:
            method = VISUALS[base] if cut["kind"] == "base" else VISUALS["broll"]
            if cut["kind"] == "missing" and cut.get("need") == VISUALS["screen"]:
                method = VISUALS["screen"]
            end = elapsed + row["duration_sec"] * cut["weight"] / total
            shots.append({"start": elapsed, "end": end, "role": ROLES[role], "method": method})
            elapsed = end
    if not elapsed:
        raise ValueError("作品没有可用时长")
    return {"target_sec": elapsed, "shots": shots, "strategy": "structure", "pacing": True,
            "visuals": True, "estimated": any(row["estimated"] for row in rows)}


def _view(row: VideoRecipeVersion) -> dict:
    return {"id": row.id, "series_id": row.series_id, "name": row.name, "revision": row.revision,
            **_public(json.loads(row.body_json))}


def list_recipes(db: Session) -> list[dict]:
    query = db.query(VideoRecipeVersion).filter(VideoRecipeVersion.active_name.isnot(None))
    return [_view(row) for row in query.order_by(VideoRecipeVersion.created_at.desc(), VideoRecipeVersion.id)]


def _current(db: Session, key: str) -> VideoRecipeVersion:
    row = db.get(VideoRecipeVersion, key)
    if not row or not row.active_name:
        raise ValueError("打法已更新或移除，请重新选择")
    return row


def resolve_reference(db: Session, choice: ReferenceChoice | RecipeChoice | None) -> dict | None:
    if isinstance(choice, RecipeChoice):
        row = _current(db, choice.recipe_id)
        body = json.loads(row.body_json)
        return {
            **_public(_adjust(body, choice.target_sec or body["target_sec"])), "source_kind": "recipe",
            "recipe_id": row.id, "series_id": row.series_id, "title": row.name, "revision": row.revision,
        }
    return snapshot(choice) if choice else None


def retire(db: Session, key: str) -> None:
    result = db.execute(update(VideoRecipeVersion).where(
        VideoRecipeVersion.id == key, VideoRecipeVersion.active_name.isnot(None)
    ).values(active_name=None))
    if result.rowcount != 1:
        raise ValueError("打法已更新或移除，请重新选择")


def preview_source(db: Session, form: RecipeSource) -> dict:
    if form.reference:
        ref = snapshot(form.reference)
        return {k: ref[k] for k in ("target_sec", "shots", "strategy", "pacing", "visuals", "estimated", "speech")
                if k in ref}
    job = db.get(PremiumVideoJob, form.work_id)
    if not job:
        raise LookupError("作品不存在")
    source = _from_work(job)
    return {**source, "work_version": edit_version(source)}


def save_recipe(db: Session, form: RecipeSettings, *, previous: str | None = None) -> dict:
    if previous:
        old = _current(db, previous)
        source = json.loads(old.body_json)
        series_id, revision = old.series_id, old.revision + 1
    else:
        assert isinstance(form, NewRecipe)
        source = preview_source(db, form)
        # Same-length edits can still reorder shots. Never apply the old weights to a different timeline.
        current = source.pop("work_version", None)
        if form.work_version is not None and form.work_version != current:
            raise WorkPreviewChanged("作品的镜头安排已变化。重新读取会重置分段权重，保留其他设置。")
        series_id, revision = uuid.uuid4().hex, 1

    body = _adjust(source, form.target_sec, form.weights)
    body.update(video_style=form.video_style.model_dump(), direction=form.direction.model_dump())
    if previous:
        retire(db, previous)
    row = VideoRecipeVersion(series_id=series_id, revision=revision, name=form.name,
                             active_name=form.name.casefold(), body_json=json.dumps(body, ensure_ascii=False))
    db.add(row)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ValueError("已有同名打法，请换个名称或编辑已有版本") from exc
    return _view(row)
