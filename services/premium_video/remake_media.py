"""Local, silent derivatives and explicit changes to source permissions."""
from __future__ import annotations

import base64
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


class Inspection(Extraction):
    kind: Literal["video"] = "video"


class Scope(remake.Version):
    rights: remake.Rights


class ImageQuery(remake.Input):
    query: str = Field(min_length=1, max_length=100)


def allowed(snap, start, end):
    scope = snap["rights"]
    return scope["picture"] and scope["start_sec"] <= start < end <= scope["end_sec"]


def whole_frames(duration):
    # Subtracting two timestamps can lose a fraction of an ulp. Never relax the permission check.
    return math.floor(duration * 24 + 1e-7)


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


def _trim(source: Path, target: Path, data: Extraction, *, max_edge=1920):
    start, end = data.start_sec, data.end_sec
    # Select decoded frames in the half-open interval before fps conversion or rounding.
    # Comparing presentation timestamps avoids including a preceding key frame on VFR input.
    filters = (f"select='gte(t,{start:.17g})*lt(t,{end:.17g})',setpts=PTS-STARTPTS,"
               f"scale=w='min(iw,{max_edge})':h='min(ih,{max_edge})':force_original_aspect_ratio=decrease:"
               "force_divisible_by=2,setsar=1")
    cmd = [resolve_ffmpeg_exe(), "-v", "error", "-nostdin", "-xerror", "-protocol_whitelist", "file",
           "-format_whitelist", "mov,matroska,webm", "-t", str(end + .2), "-i", str(source),
           "-map", "0:V:0", "-an", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1"]
    if data.kind == "image":
        cmd += ["-vf", filters, "-frames:v", "1"]
    else:
        cmd += ["-vf", filters + ",fps=24", "-frames:v", str(whole_frames(end - start)),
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


def _checked_source(job, data: Extraction):
    pack = _load_json(job.materials_json)
    remake.check_version(pack, data.version)
    snap = pack["remake"]
    if not allowed(snap, data.start_sec, data.end_sec):
        raise ValueError("取用区间须在原片画面授权范围内")
    length = data.end_sec - data.start_sec
    if data.kind == "video" and (whole_frames(length) < 1 or length > MAX_SECONDS):
        raise ValueError(f"请截取至少一帧、最多 {MAX_SECONDS} 秒的视频")
    return snap, remake.source_path(snap, job.id)


def inspect_interval(job, data: Inspection):
    """Inspect the frames that the same authorized trim would use, without keeping a clip."""
    snap, source = _checked_source(job, data)
    folder = remake.private_folder(job.id)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        video = Path(tmp) / "check.mp4"
        info = _trim(source, video, data, max_edge=480)
        count = max(1, round(info["duration_sec"] * 24))
        offsets = sorted({0, count // 2, count - 1})
        select = "+".join(f"eq(n,{frame})" for frame in offsets)
        try:
            subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-nostdin", "-i", str(video),
                            "-vf", f"select='{select}'", "-fps_mode", "passthrough", "-q:v", "3",
                            str(Path(tmp) / "%d.jpg")], check=True, capture_output=True, timeout=120)
            samples = [{"frame": frame, "jpeg": base64.b64encode((Path(tmp) / f"{i}.jpg").read_bytes()).decode("ascii")}
                       for i, frame in enumerate(offsets, 1)]
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("未能读取检查画面，请核对裁点或重新选择片段") from exc
        remake.source_path(snap, job.id)
        return {"samples": samples, "frames": count}


def extract(job, data: Extraction):
    snap, path = _checked_source(job, data)
    start, end = data.start_sec, data.end_sec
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


def _withdraw_quotes(lines, revoked, retained):
    """Remove only withdrawn verbatim passages, even after splitting a sentence across parts."""
    def compact(text):
        return "".join(text.split())

    quotes = {compact(u["text"]) for u in revoked} - {compact(u["text"]) for u in retained}
    if not quotes:
        return
    script = "".join(line["text"] for line in lines)
    offsets = [i for i, c in enumerate(script) if not c.isspace()]
    text = compact(script)
    removed = bytearray(len(script))
    for quote in quotes:
        if not quote:
            continue
        start = text.find(quote)
        while start >= 0:
            left, right = offsets[start], offsets[start + len(quote) - 1] + 1
            removed[left:right] = b"\x01" * (right - left)
            start = text.find(quote, start + 1)
    offset = 0
    for line in lines:
        original = line["text"]
        mask = removed[offset:offset + len(original)]
        offset += len(original)
        if any(mask):
            line["text"] = "".join(c for c, drop in zip(original, mask) if not drop).strip()
            line["locks"] = [lock for lock in line["locks"] if lock != "text"]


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
    _withdraw_quotes(plan["lines"], revoked, speech)
    for line in plan["lines"]:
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
