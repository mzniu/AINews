"""Optional image-presenter retakes. Only splice in the middle of off-camera gaps."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from services.premium_video import avatar, jobs, remake
from services.premium_video.cutaways import edit_version
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe, resolve_ffprobe_exe
from src.utils.paths import resolve_local_asset_path

FPS = 24
HANDLE = 6  # 250 ms of extra speech on either side for the inference engine.
SAMPLES = 48000 // FPS


def safe_cuts(plan, pack, clock):
    """Skip open-ended gaps and use only frames actually hidden in the approved preview."""
    if not clock or len(plan["lines"]) != len(clock):
        return []
    gaps = []
    cursor = 0
    for line, spans in zip(plan["lines"], clock):
        shots = pack["cutaways"].get(line["id"], {}).get("shots") or [{"presenter": "full"}]
        if len(shots) != len(spans):
            return []
        for shot, span in zip(shots, spans):
            start = span["from_frame"]
            if start != cursor:
                return []
            cursor = start + span["frames"]
            end = cursor - span.get("return_frames", 0)
            if not start <= end <= cursor:
                return []
            if shot["presenter"] != "hidden" or end == start:
                continue
            if gaps and gaps[-1][1] == start:
                gaps[-1][1] = end
            else:
                gaps.append([start, end])
    return [(a+b)//2 for a, b in gaps if a > 0 and b < cursor and b-a >= FPS]


def _video_info(path: Path, frames: int) -> tuple[int, int]:
    result = subprocess.run([resolve_ffprobe_exe(), "-v", "error", "-show_entries",
                             "stream=codec_type,width,height,nb_frames,avg_frame_rate,duration",
                             "-of", "json", str(path)], check=True, capture_output=True, timeout=60)
    streams = json.loads(result.stdout).get("streams") or []
    video = streams[0] if len(streams) == 1 else {}
    if (video.get("codec_type") != "video" or video.get("nb_frames") != str(frames)
            or video.get("avg_frame_rate") != "24/1"
            or abs(float(video.get("duration", 0)) * FPS - frames) > .01):
        raise RuntimeError("分段口型帧数或时长不符，请重试或改用连续口型")
    return video["width"], video["height"]


def _cached(folder: Path, key: str) -> str:
    if not re.fullmatch("[0-9a-f]{64}", key):
        return ""
    try:
        digest = (folder / (key + ".sha256")).read_text("ascii").strip()
    except (OSError, UnicodeError):
        return ""
    return digest if remake.matches(folder / (key + ".mp4"), digest) else ""


def inherit(job, child, regions):
    """Copy only checked, previously used parts. Missing parts can be regenerated."""
    source = remake.private_folder(job.id) / "regions"
    target = remake.private_folder(child.id) / "regions"
    for key in set(regions.get("keys", [])):
        if digest := _cached(source, key):
            target.mkdir(parents=True, exist_ok=True)
            clip = target / (key + ".mp4")
            shutil.copyfile(source / clip.name, clip)
            if remake.matches(clip, digest):
                clip.with_suffix(".sha256").write_text(digest, encoding="ascii")


def _generate(profile, source, pcm, head, frames, folder, key):
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        speech, raw, video = (Path(tmp) / name for name in ("input.wav", "raw.mp4", "part.mp4"))
        with wave.open(str(speech), "wb") as out:
            out.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            out.writeframes(pcm)
        avatar.production_run_ai(engine=profile.resolved_engine or "auto", avatar=str(source), audio=str(speech),
                                 batch_size=profile.batch_size or 4,
                                 use_super_resolution=bool(profile.use_super_resolution), output_path=raw)
        if avatar.production_probe_video(raw) * FPS < head + frames - .001:
            raise RuntimeError("分段口型短于对应配音，请重试或改用连续口型")
        subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-nostdin", "-i", str(raw),
                        "-map", "0:v:0", "-an", "-vf",
                        f"fps={FPS},trim=start_frame={head}:end_frame={head + frames},setpts=PTS-STARTPTS",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-bf", "0",
                        "-pix_fmt", "yuv420p", str(video)], check=True, capture_output=True, timeout=1800)
        size = _video_info(video, frames)
        digest = remake.file_digest(video)
        os.replace(video, folder / (key + ".mp4"))
        (folder / (key + ".sha256")).write_text(digest, encoding="ascii")
        return size


def render(job, profile, timeline, cuts):
    source = resolve_local_asset_path(profile.avatar_path)
    if source is None or profile.avatar_kind != "image" or not cuts:
        raise ValueError("当前形象或样片不支持分段口型")
    job.stage = "avatar"
    cache = remake.private_folder(job.id) / "regions"
    cache.mkdir(parents=True, exist_ok=True)
    if cache.resolve() != cache:
        raise ValueError("无法确认分段缓存目录")
    work = Path(tempfile.mkdtemp(prefix="track-", dir=cache))
    try:
        mix, output = work / "narration.wav", work / "avatar.mp4"
        rows = [(Path(r["audio_path"]), r["duration"]) for r in timeline["lines"]]
        seconds = jobs.narration_total_sec([duration for _, duration in rows])
        total = math.ceil(seconds * FPS)
        avatar.production_join_audio(rows, mix)
        keys, listing = [], []
        reused, start, size = 0, 0, None
        with wave.open(str(mix), "rb") as wav:
            if wav.getparams()[:3] != (1, 2, 48000) or wav.getnframes() < round(seconds * 48000):
                raise RuntimeError("分段配音与时间轴不匹配")
            for end in [*cuts, total]:
                frames, head = end - start, min(start, HANDLE)
                wav.setpos((start - head) * SAMPLES)
                count = (head + frames + HANDLE) * SAMPLES
                pcm = wav.readframes(count).ljust(count * 2, b"\0")
                key = edit_version(["retake-v1", timeline["preview"]["presenter"], head, frames,
                                    hashlib.sha256(pcm).hexdigest()])
                if _cached(cache, key):
                    reused += 1
                    part_size = _video_info(cache / (key + ".mp4"), frames)
                else:
                    part_size = _generate(profile, source, pcm, head, frames, cache, key)
                if size and size != part_size:
                    raise RuntimeError("分段口型画幅不一致，请改用连续口型")
                size = part_size
                # FFmpeg's concat demuxer reads durations in microseconds. Round endpoints once.
                micros = round(end * 1e6 / FPS) - round(start * 1e6 / FPS)
                listing.append(f"file {key}.mp4\nduration {micros / 1e6:.6f}\n")
                keys.append(key)
                start = end
        with tempfile.NamedTemporaryFile(mode="w", encoding="ascii", dir=cache, delete=False) as file:
            file.writelines(listing)
        try:
            subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-nostdin", "-f", "concat",
                            "-i", file.name, "-map", "0:v:0", "-an", "-c:v", "copy", str(output)],
                           check=True, capture_output=True, timeout=600)
        finally:
            Path(file.name).unlink(missing_ok=True)
        _video_info(output, total)
        return {"path": str(output), "audio_path": str(mix), "video_seconds": total / FPS,
                "narration_seconds": seconds, "regions": {"keys": keys, "cuts": cuts, "reused": reused}}
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise
