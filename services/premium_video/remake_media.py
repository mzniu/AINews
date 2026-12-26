"""Local, silent derivatives and explicit changes to source permissions."""
from __future__ import annotations

import math
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import Field

from services.premium_video import remake
from services.premium_video.cutaway_assets import asset_path, MAX_SECONDS
from services.premium_video.cutaways import _line_key
from services.premium_video.jobs import _load_json, touch, update_materials, update_plan, _invalidate_render
from services.viral_ref.ffprobe_util import FfprobeError, probe_video
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe


class Extraction(remake.Version):
    kind: Literal["image", "video"]
    start_sec: float = Field(ge=0)
    end_sec: float = Field(gt=0)


class Scope(remake.Version):
    rights: remake.Rights


class ImageQuery(remake.Input):
    query: str = Field(min_length=1, max_length=100)


def allowed(snap, start, end):
    scope = snap["rights"]
    return scope["picture"] and scope["start_sec"] <= start < end <= scope["end_sec"]


def relink(job, stream):
    """Recover only this work's original. Never rewrite the shared reference library."""
    from services.viral_ref.jobs import _upload_limits

    snap = _load_json(job.materials_json)["remake"]
    folder = remake.private_folder(job.id)
    folder.mkdir(parents=True, exist_ok=True)
    limit, _ = _upload_limits()
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        copy = Path(temp) / "source.mp4"
        with copy.open("wb") as out:
            while chunk := stream.read(1024 * 1024):
                if out.tell() + len(chunk) > limit:
                    raise ValueError("原片超过本机导入上限")
                out.write(chunk)
        if not remake.matches(copy, snap["sha256"]):
            raise ValueError("与建稿时的原片不一致，请选择同一份原始文件")
        copy.replace(folder / "source.mp4")


def asset_issue(job_id: str, pack: dict, asset: dict) -> str:
    origin = asset.get("origin")
    if origin:
        snap = pack["remake"]
        if origin["sha256"] != snap["sha256"] or not allowed(snap, origin["start_sec"], origin["end_sec"]):
            return "原片画面已超出授权范围，请替换或重新确认"
    path = asset_path(job_id, asset)
    try:
        if asset.get("sha256") and remake.file_digest(path) != asset["sha256"]:
            return "素材文件内容已变化，请重新取用或上传"
    except OSError:
        return "素材文件丢失，请重新取用或上传"
    return ""


def _trim(source: Path, target: Path, data: Extraction):
    start, end = data.start_sec, data.end_sec
    # Select decoded frames in the half-open interval before fps conversion or rounding.
    # Comparing presentation timestamps avoids including a preceding key frame on VFR input.
    filters = (f"select='gte(t,{start:.9f})*lt(t,{end:.9f})',setpts=PTS-STARTPTS,"
               "scale=w='min(iw,1920)':h='min(ih,1920)':force_original_aspect_ratio=decrease:"
               "force_divisible_by=2,setsar=1")
    cmd = [resolve_ffmpeg_exe(), "-v", "error", "-nostdin", "-xerror", "-protocol_whitelist", "file",
           "-format_whitelist", "mov,matroska,webm", "-t", str(end + .2), "-i", str(source),
           "-map", "0:V:0", "-an", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1"]
    if data.kind == "image":
        cmd += ["-vf", filters, "-frames:v", "1"]
    else:
        cmd += ["-vf", filters + ",fps=24", "-frames:v", str(math.floor((end - start) * 24 + 1e-7)),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart"]
    try:
        subprocess.run([*cmd, str(target)], check=True, capture_output=True, timeout=300)
        if data.kind == "image":
            with Image.open(target) as frame:
                return {"width": frame.width, "height": frame.height}
        meta = probe_video(str(target))
        if not meta["width"] or not 0 < meta["duration_sec"] <= end - start + .001:
            raise ValueError("选定区间内没有足够的画面，请调整起止点")
        return {key: meta[key] for key in ("width", "height", "duration_sec")}
    except (OSError, subprocess.SubprocessError, FfprobeError) as exc:
        raise ValueError("无法截取画面，请核对时间范围、视频格式和本机 FFmpeg") from exc


def extract(job, data: Extraction):
    pack = _load_json(job.materials_json)
    remake.check_version(pack, data.version)
    snap = pack["remake"]
    if not allowed(snap, data.start_sec, data.end_sec):
        raise ValueError("取用区间须在原片画面授权范围内")
    length = data.end_sec - data.start_sec
    if data.kind == "video" and not 1/24 <= length <= MAX_SECONDS:
        raise ValueError(f"请截取至少一帧、最多 {MAX_SECONDS} 秒的视频")
    path = remake.source_path(snap, job.id)
    label = "静帧" if data.kind == "image" else "静音片段"
    asset = {
        "id": uuid.uuid4().hex, "kind": data.kind,
        "name": f"原片{label} · {data.start_sec:g}–{data.end_sec:g} 秒",
        "origin": {"sha256": snap["sha256"], "id": snap["id"], "revision": snap["revision"],
                   "rights": snap["rights"], "start_sec": data.start_sec, "end_sec": data.end_sec},
    }
    target = asset_path(job.id, asset)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        output = Path(tmp) / target.name
        asset.update(_trim(path, output, data))
        remake.source_path(snap, job.id)
        asset["sha256"] = remake.file_digest(output)
        output.replace(target)
    return asset


def change_scope(job, data: Scope):
    plan, pack = _load_json(job.plan_json), _load_json(job.materials_json)
    remake.check_version(pack, data.version)
    snap = pack["remake"]
    old = snap["rights"]
    new = data.rights.resolve(snap["duration_sec"])
    if old == new:
        return
    # Narrowing must still be possible offline. Expanding needs the exact analyzed revision.
    if new["script"] and (not old["script"] or new["start_sec"] < old["start_sec"]
                          or new["end_sec"] > old["end_sec"]):
        fresh = remake.snapshot(remake.CreateRemake(id=snap["id"], revision=snap["revision"], rights=data.rights))
        if fresh["sha256"] != snap["sha256"]:
            raise ValueError("原片指纹已变化，请重新建稿")
        speech = fresh["utterances"]
    else:
        speech = [u for u in snap["utterances"] if new["script"] and
                  new["start_sec"] <= u["start_sec"] < u["end_sec"] <= new["end_sec"]]
    kept = {u["id"] for u in speech}
    revoked = [u for u in snap["utterances"] if u["id"] not in kept]
    for line in plan["lines"]:
        # Only erase a directly imported line. Preserve manual rewrites for review.
        previous = [u for u in snap["utterances"] if u["shot_ids"][0] in line["shot_ids"]]
        if previous and line["text"] == "".join(u["text"] for u in previous):
            line["text"] = "".join(u["text"] for u in previous if u["id"] in kept)
            line["locks"] = [lock for lock in line["locks"] if lock != "text"]
        elif any(u["text"] in line["text"] for u in revoked):
            line["text"] = ""
            line["locks"] = [lock for lock in line["locks"] if lock != "text"]
        line["utterance_ids"] = [u["id"] for u in speech if set(line["shot_ids"]).intersection(u["shot_ids"])]
        if track := pack["cutaways"].get(line["id"]):
            track["line_key"] = _line_key(line)
    snap.update(rights=new, utterances=speech)
    pack["remake_history"] = []
    pack["remake_version"] += 1
    update_plan(job, plan)
    update_materials(job, pack)
    _invalidate_render(job)
    touch(job)
