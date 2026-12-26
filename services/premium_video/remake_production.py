"""Explicit audition, still-presenter preview and confirmed full-quality render."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps
from pydantic import Field, StrictBool
from sqlalchemy.orm import object_session

from services.premium_video import avatar, jobs, narration, qa, remake, remake_regions, render_props
from services.premium_video.cutaways import edit_version
from services.premium_video.reference import effective_style
from src.utils import paths
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe


class Production(remake.Version):
    action: Literal["narrate", "preview", "export"]
    preview_id: str = Field(default="", max_length=32)
    regional: StrictBool = False


def _folder(job):
    return remake.private_folder(job.id)


def presenter_key(profile):
    source = paths.resolve_local_asset_path(profile.avatar_path)
    if source is None:
        return ""
    try:
        fingerprint = remake.file_digest(source)
    except OSError:
        return ""
    return edit_version([profile.id, profile.avatar_kind, fingerprint, profile.engine, profile.resolved_engine,
                         profile.mode, profile.use_super_resolution, profile.use_action_generalization])


def image_digests(db, pack):
    selected = {s["image_id"] for t in pack["cutaways"].values() for s in t["shots"] if s.get("image_id")}
    result = {}
    for image in pack["images"]:
        if image["id"] in selected:
            path = render_props.resolve_image_path(db, image["id"], render_props.preferred_image_path(image))
            try:
                result[image["id"]] = remake.file_digest(Path(path)) if path else ""
            except OSError:
                result[image["id"]] = ""
    return result


def _signature(plan, pack, timeline, presenter):
    return edit_version([pack["remake_version"], effective_style(pack), presenter,
                         jobs.narration_input_signature(plan), timeline.get("lines", [])])


def status(job, plan, pack):
    timeline = jobs._timeline(job)
    rows = timeline["lines"]
    ready = (jobs.narration_matches_plan(job) and len(rows) == len(plan["lines"]) and
             all(r.get("duration") and r.get("audio_path") and remake.matches(Path(r["audio_path"]), r.get("digest"))
                 for r in rows))
    sample, track = timeline.get("preview") or {}, timeline.get("avatar") or {}
    profile = None
    presenter = ""
    if ready and object_session(job) is not None:
        try:
            profile = remake.presenter(object_session(job), plan.get("profile_id"))
            ready = remake.voice_key(profile) == plan["voice_key"]
            if ready and (sample or track):
                presenter = presenter_key(profile)
        except ValueError:
            ready = False
    current = (ready and presenter and sample.get("signature") == _signature(plan, pack, timeline, presenter)
               and sample.get("images") == image_digests(object_session(job), pack)
               and remake.matches(_folder(job) / "preview.mp4", sample.get("digest")))
    cuts = (remake_regions.safe_cuts(plan, pack, sample.get("clock"))
            if current and profile.avatar_kind == "image" else [])
    regions = track.get("regions")
    avatar_ok = bool(ready and presenter and track.get("presenter") == presenter and
                     (not regions or (cuts and regions["cuts"] == cuts)) and
                     avatar.continuous_avatar_ready(job) and
                     remake.matches(Path(track["path"]), track.get("digest")) and
                     remake.matches(Path(track["audio_path"]), track.get("mix_digest")))
    key = sample["id"] if current else ""
    return {
        "audio_ready": ready, "avatar_ready": avatar_ok,
        "regional_parts": len(cuts) + 1 if cuts and (not avatar_ok or regions) else 0,
        "duration_sec": round(jobs.narration_total_sec([r["duration"] for r in rows]), 4) if ready else None,
        "preview_id": key, "preview_url": f"/api/premium-videos/{job.id}/remake/preview/{key}" if key else "",
    }


def preview_file(job, key):
    if not key or key != status(job, jobs._load_json(job.plan_json), jobs._load_json(job.materials_json))["preview_id"]:
        raise ValueError("样片已过期，请按当前分镜重新生成")
    return _folder(job) / "preview.mp4"


def _speak(job, plan, profile):
    """One cache entry per actual voice/text input, local to this work only."""
    folder = _folder(job) / "speech"
    folder.mkdir(parents=True, exist_ok=True)
    backends = narration.production_backends(rate=narration.edge_rate_for_plan(plan))
    voice = {k: getattr(profile, k) for k in ("voice_kind", "preset_voice_id", "reference_audio_path")}
    rows = []
    for index, line in enumerate(plan["lines"], 1):
        key = edit_version([plan["voice_key"], narration.edge_rate_for_plan(plan), line["text"]])
        info = folder / (key + ".json")
        audio = folder / (key + (".wav" if profile.voice_kind == "clone" else ".mp3"))
        cached = jobs._load_json(info.read_text("utf-8")) if info.is_file() and audio.is_file() else {}
        if not cached or cached.get("digest") != remake.file_digest(audio):
            row = narration.synthesize_lines([line], voice, **backends)[0]
            length = float(row.get("duration") or 0)
            if row.get("error") or not Path(row["audio_path"]).is_file() or not math.isfinite(length) or length <= 0:
                raise RuntimeError(f"第 {index} 段 · " + (row.get("error") or "配音失败，请检查音色和语音服务"))
            shutil.copyfile(row["audio_path"], audio)
            cached = {"duration": length, "words": row["words"], "digest": remake.file_digest(audio)}
            info.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
        rows.append({"id": line["id"], **cached, "audio_path": str(audio), "error": ""})
    jobs._save_timeline(job, {"lines": rows, "narration_sig": jobs.narration_input_signature(plan),
                              "plan_sig": jobs.plan_signature(plan)})
    job.stage = "narration"


def _poster(profile, target):
    source = paths.resolve_local_asset_path(profile.avatar_path)
    if source is None:
        raise ValueError("找不到形象文件，请到数字人页面重新试播")
    if profile.avatar_kind == "image":
        with Image.open(source) as image:
            still = ImageOps.exif_transpose(image).convert("RGB")
            still.thumbnail((1080, 1920))
            still.save(target)
    else:
        subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-nostdin", "-i", str(source),
                        "-an", "-frames:v", "1", str(target)], check=True, timeout=60, capture_output=True)
    if not target.is_file():
        raise ValueError("未能读取形象首帧，请重新选择数字人")


def shot_clock(props):
    """The same 24 fps boundaries and exhausted-recording behavior as VideoRemake.tsx."""
    starts = [math.floor(c["start"] * 24 + .5) for c in props["clips"]]
    starts.append(math.floor(props["duration"] * 24 + .5))
    clock = []
    for i, clip in enumerate(props["clips"]):
        spans = clip.get("cutaways") or [{"from_frame": starts[i], "frames": starts[i+1]-starts[i]}]
        shots = []
        for span in spans:
            visual = span.get("visual", {})
            returned = 0
            if visual.get("type") == "video":
                returned = max(0, span["frames"] - (visual["source_frames"] - visual["trim_frames"]))
            shots.append({"from_frame": span["from_frame"], "frames": span["frames"], "return_frames": returned})
        clock.append(shots)
    return clock


def _preview(db, job, plan, pack, profile):
    timeline = jobs._timeline(job)
    images = image_digests(db, pack)
    presenter = presenter_key(profile)
    if not presenter:
        raise ValueError("找不到形象文件，请到数字人页面重新试播")
    folder = _folder(job)
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        poster, voice, output = (Path(tmp) / name for name in ("poster.png", "mix.wav", "sample.mp4"))
        _poster(profile, poster)
        avatar.production_join_audio([(Path(r["audio_path"]), r["duration"]) for r in timeline["lines"]], voice)
        props = render_props.build_remake_props(job, preview={"path": str(poster), "audio_path": str(voice)})
        render_props.attach_image_paths(db, props)
        render_props.render_narrated_cut(props, output, job_id=job.id, composition="VideoRemake")
        qa.normalize_render_loudness(output, -16, voice_track=str(voice),
                                     seconds=math.floor(props["duration"] * 24 + .5) / 24)
        os.replace(output, folder / "preview.mp4")
    timeline["preview"] = {"id": uuid.uuid4().hex, "signature": _signature(plan, pack, timeline, presenter),
                           "presenter": presenter, "images": images, "clock": shot_clock(props),
                           "digest": remake.file_digest(folder / "preview.mp4")}
    jobs._save_timeline(job, timeline)


def _manifest(job, plan, pack, duration, props):
    source = pack["remake"]
    tracks = pack["cutaways"]
    used = {s["asset_id"] for t in tracks.values() for s in t["shots"] if s.get("asset_id")}
    timeline = jobs._timeline(job)
    preview = timeline["preview"]
    regions = timeline["avatar"].get("regions")
    assets = [asset for asset in pack.get("cutaway_assets", []) if asset["id"] in used]
    by_id = {a["id"]: a for a in assets}
    lines, shown, total = [], 0, math.floor(props["duration"] * 24 + .5)
    originals = {"audio": 0, "image": 0, "video": 0, "script": 0}
    clock = shot_clock(props)
    for index, (line, clip) in enumerate(zip(plan["lines"], props["clips"], strict=True)):
        shots = tracks.get(line["id"], {}).get("shots", [{"kind": "base", "presenter": "full"}])
        timed = []
        for shot, span in zip(shots, clock[index], strict=True):
            shown += span["return_frames"] if shot["presenter"] == "hidden" else span["frames"]
            if shot.get("asset_id") and (asset := by_id[shot["asset_id"]]).get("origin"):
                originals[asset["kind"]] += 1
            timed.append({**shot, **span})
        lines.append({**line, "duration_sec": clip["duration"], "shots": timed})
    script = "".join(line["text"] for line in lines)
    originals["script"] = sum(u["text"] in script for u in source["utterances"] if u["text"])
    return {
        "version": pack["remake_version"], "source_id": source["id"], "source_sha256": source["sha256"],
        "source_revision": source["revision"], "rights": source["rights"], "duration_sec": duration,
        "target_sec": plan["target_sec"], "style": effective_style(pack), "profile_id": plan["profile_id"],
        "writing": plan.get("writing", {}), "parent": pack.get("remake_parent"),
        "personal_style": plan.get("personal_style"),
        "lip_sync": ({"mode": "regional", "parts": len(regions["keys"]), "reused": regions["reused"]}
                     if regions else {"mode": "continuous", "parts": 1}),
        "used_assets": assets, "images": preview["images"], "presenter": preview["presenter"],
        "cut_digest": remake.file_digest(Path(job.video_path)), "direct_use": originals,
        "on_camera_ratio": round(shown / total, 4), "skipped_shot_ids": pack.get("skipped_shot_ids", []),
        "lines": lines,
    }


def produce(db, job, data: Production):
    plan, pack = jobs._load_json(job.plan_json), jobs._load_json(job.materials_json)
    remake.check_version(pack, data.version)
    profile = remake.presenter(db, job.profile_id)
    if profile.id != plan.get("profile_id") or remake.voice_key(profile) != plan["voice_key"]:
        raise ValueError("数字人或音色已变化，请重新选择并保存")
    if profile.voice_kind == "clone" and not paths.resolve_local_asset_path(profile.reference_audio_path):
        raise ValueError("找不到音色参考音频，请到数字人页面重新试播")
    problems = remake.issues(job, plan, pack)
    if problems:
        issue = problems[0]
        n = next((i for i, p in enumerate(plan["lines"], 1) if p["id"] == issue["id"]), None)
        raise ValueError((f"第 {n} 段 · " if n else "") + issue["message"])
    job.error = ""
    jobs.touch(job)
    current = status(job, plan, pack)
    if data.action == "export":
        if not data.preview_id or data.preview_id != current["preview_id"]:
            raise ValueError("样片已过期，请按当前分镜重新生成")
        duration = current["duration_sec"]
        if plan.get("strict_duration") and abs(duration - plan["target_sec"]) > 1/24:
            raise ValueError(f"配音时长 {duration:g} 秒，严格目标 {plan['target_sec']} 秒，请调整未锁定的口播")
        timeline = jobs._timeline(job)
        regional = data.regional and current["regional_parts"] > 1
        inherited = timeline.get("avatar", {}).get("regions")
        if not current["avatar_ready"] or (inherited and not regional):
            timeline.pop("avatar", None)
            jobs._save_timeline(job, timeline)
            if regional:
                cuts = remake_regions.safe_cuts(plan, pack, timeline["preview"]["clock"])
                timeline["avatar"] = remake_regions.render(job, profile, timeline, cuts)
            else:
                avatar.apply_avatar(db, job)
                if job.error:
                    raise RuntimeError(job.error)
                timeline = jobs._timeline(job)
            track = timeline["avatar"]
            track.update(presenter=timeline["preview"]["presenter"], digest=remake.file_digest(Path(track["path"])),
                         mix_digest=remake.file_digest(Path(track["audio_path"])))
            jobs._save_timeline(job, timeline)
        elif inherited:
            inherited["reused"] = len(inherited["keys"])
            jobs._save_timeline(job, timeline)
        job.stage = "render"
        props = qa.apply_render(db, job)
        result = jobs._load_json(job.qa_json)
        result["remake"] = _manifest(job, plan, pack, duration, props)
        job.qa_json = json.dumps(result, ensure_ascii=False)
    else:
        if not current["audio_ready"]:
            _speak(job, plan, profile)
        if data.action == "preview":
            _preview(db, job, plan, pack, profile)
