"""Review visual options across a whole remake before changing any shots."""
from __future__ import annotations

from collections import defaultdict
from typing import Literal

from pydantic import Field, StrictBool

from services.premium_video import jobs, remake, remake_library, remake_media
from services.premium_video.cutaway_assets import MAX_SECONDS, asset_path
from services.premium_video.cutaways import MAX_SHOTS
from src.db.models.premium_video import RemakeLibraryItem


class Request(remake.Version):
    product_version: str = Field(default="", max_length=60)


class Choice(remake.Input):
    line_id: str = Field(min_length=1, max_length=48)
    index: int = Field(ge=0, lt=MAX_SHOTS)
    source: Literal["draft", "library"]
    id: str = Field(pattern=r"^[a-f0-9]{32}$")


class Apply(Request):
    choices: list[Choice] = Field(min_length=1, max_length=remake.MAX_PARTS * MAX_SHOTS)
    confirm: StrictBool


def _index(db, pack):
    """Read metadata once. Original derivatives and private files of other jobs are excluded."""
    entries, inverted, seen = [], defaultdict(set), set()

    def add(item, source):
        meta = item.get("library") or item
        words = remake_library.search_terms(" ".join(meta.get(k, "") for k in ("name", "tags", "product_version")))
        if not words:
            return
        visible = {k: item[k] for k in ("id", "name", "kind", "duration_sec") if k in item}
        visible.update(source=source, product_version=meta.get("product_version", ""))
        for word in words:
            inverted[word].add(len(entries))
        entries.append((visible, words))

    for item in reversed(pack.get("cutaway_assets", [])):
        if not item.get("origin"):
            add(item, "draft")
            if item.get("library"):
                seen.add(item["library"]["id"])
    catalog = db.query(RemakeLibraryItem).order_by(RemakeLibraryItem.created_at.desc(), RemakeLibraryItem.id)
    for record in catalog.yield_per(100):
        if record.id not in seen:
            add(jobs._load_json(record.body_json), "library")
    return entries, inverted


def _match(index, text, version, seconds, screen):
    words = remake_library.search_terms(text)
    entries, inverted = index
    ranked = []
    for i in set().union(*(inverted.get(w, ()) for w in words)):
        item, tags = entries[i]
        hits = tags & words
        same = bool(version and item["product_version"].casefold() == version.casefold())
        video = item["kind"] == "video"
        fits = video and item["duration_sec"] >= seconds
        reasons = ["匹配 " + remake_library.match_label(text, hits)]
        if version:
            reasons.append("版本相同" if same else "版本不同或未知，请核对")
        if video:
            reasons.append("时长充足" if fits else "短于当前镜头，播完会切回主播")
        elif screen:
            reasons.append("静态截图，请确认是否需要录屏")
        rank = (same, item["source"] == "draft", screen and video, len(hits), fits, -i)
        ranked.append((rank, {**item, "reasons": reasons}))
    ranked.sort(key=lambda hit: hit[0], reverse=True)
    return [item for _, item in ranked[:3]]


def _interval(refs, rights):
    if not rights["picture"] or len(refs) != 1:
        return None
    start = max(refs[0]["start_sec"], rights["start_sec"])
    end = min(refs[0]["end_sec"], rights["end_sec"], start + MAX_SECONDS)
    if remake_media.whole_frames(end - start) > 0:
        return {"start_sec": start, "end_sec": end}


def _advise(line, shot, refs, rights, index, version, seconds):
    result = {"presenter": shot.presenter, "interval": None, "candidates": []}
    if "picture" in line.locks:
        return dict(result, action="keep", reason="已锁定画面")
    if shot.kind != "missing" and (shot.kind != "base" or shot.presenter != "full"):
        return dict(result, action="keep", reason="保留已设置的素材、裁点或字卡")
    screen = line.role == "演示" or any(s["visual"] == "screen" for s in refs)
    if not (screen or shot.need or line.role in ("对比", "证据", "扩充")
            or any(s["visual"] in ("broll", "text_card") for s in refs)):
        return dict(result, action="host", reason="由数字人讲解，保持全屏")
    if shot.presenter == "full":
        result["presenter"] = "hidden" if screen else "pip"
    need = shot.need if shot.need != f"请补充{line.role}画面" else ""
    matches = _match(index, need or line.text, version, seconds, screen)
    # An eligible interval is only a shortcut to inspection, never an automatic copy.
    interval = _interval(refs, rights)
    reason = "演示时留出操作区" if screen else "补充对应画面，请另行核实事实依据"
    if any(s["caption"] not in ("none", "unknown") for s in refs):
        reason += "，原片可能带有旧字幕"
    result.update(candidates=matches, interval=interval, reason=reason)
    return dict(result, action="match" if matches else "inspect" if interval else "replace")


def suggest(db, job, request: Request):
    plan, pack = jobs._load_json(job.plan_json), jobs._load_json(job.materials_json)
    remake.check_version(pack, request.version)
    edit = remake.draft(plan, pack)
    source = pack["remake"]
    origins = {s["id"]: s for s in source["shots"]}
    index = _index(db, pack)
    # Match the editor's speech estimate, including the pause before the next part.
    audio = {t["id"]: t.get("duration") for t in jobs._timeline(job)["lines"]} if jobs.narration_matches_plan(job) else {}
    rows = []
    for number, line in enumerate(edit.lines, 1):
        refs = [origins[k] for k in line.shot_ids]
        footage = sum(s["end_sec"] - s["start_sec"] for s in refs)
        estimate = max(1, len(line.text) / 4.5) if line.text else footage or 1
        duration = (audio.get(line.id) or estimate) + (jobs.NARRATION_GAP_SECONDS if number < len(edit.lines) else 0)
        weight = sum(shot.weight for shot in line.shots)
        for i, shot in enumerate(line.shots):
            seconds = duration * shot.weight / weight
            suggestion = _advise(line, shot, refs, source["rights"], index, request.product_version, seconds)
            rows.append({"line_id": line.id, "index": i, "duration_sec": round(seconds, 2), **suggestion})
    return {"version": request.version, "rows": rows}


def apply(db, job, request: Apply):
    if not request.confirm:
        raise ValueError("请先确认选中的画面")
    options = {(r["line_id"], r["index"]): r for r in suggest(db, job, request)["rows"]}
    pack = jobs._load_json(job.materials_json)
    edit = remake.draft(jobs._load_json(job.plan_json), pack)
    lines = {line.id: line for line in edit.lines}
    copies = {}
    job_id = job.id
    try:
        for choice in request.choices:
            row = options.pop((choice.line_id, choice.index), None)
            if not row or not any(c["id"] == choice.id and c["source"] == choice.source for c in row["candidates"]):
                raise ValueError("镜头重复、已锁定或候选素材已变化，请刷新建议")
            key = choice.id
            if choice.source == "library":
                if key not in copies:
                    copies[key] = remake_library.use(db, job, key, request.version)
                    pack.setdefault("cutaway_assets", []).append(copies[key])
                key = copies[key]["id"]
            shots = lines[choice.line_id].shots
            old = shots[choice.index]
            shots[choice.index] = remake.Shot(kind="asset", asset_id=key, presenter=row["presenter"],
                                               position=old.position, weight=old.weight)
        jobs.update_materials(job, pack)
        remake.save(db, job, edit)
        db.commit()
    except Exception:
        db.rollback()
        for item in copies.values():
            asset_path(job_id, item).unlink(missing_ok=True)
        raise
    return {"version": request.version + 1, "applied": len(request.choices)}
