"""Attach generated cover image as a short intro clip on rendered videos."""
from __future__ import annotations

import gc
import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np
from loguru import logger
from PIL import Image

from src.utils.config import Config
from src.utils.paths import path_relative_to_data, resolve_local_asset_path, to_data_url_path

DEFAULT_INTRO_DURATION_SEC = 1.0 / 24


def _commit_temp_video(temp_output: Path, video_file: Path) -> None:
    """Replace ``video_file`` with ``temp_output`` after MoviePy has closed all handles."""
    last: OSError | None = None
    for attempt in range(12):
        try:
            os.replace(temp_output, video_file)
            return
        except OSError as exc:
            last = exc
            winerr = getattr(exc, "winerror", None)
            retryable = winerr in (5, 32) or exc.errno in (13, 16, 32)
            if not retryable or attempt >= 11:
                raise
            time.sleep(0.12 * (attempt + 1))
            gc.collect()
    if last is not None:
        raise last


def _audio_sample_fps(audio) -> int:
    fps = int(getattr(audio, "fps", None) or 44100)
    return 44100 if fps < 1000 else fps


def _normalize_sample_block(block: np.ndarray, nchannels: int) -> np.ndarray | None:
    arr = np.asarray(block, dtype=np.float32)
    if arr.ndim == 1:
        if arr.size == nchannels:
            return arr.reshape(1, nchannels)
        if nchannels == 1:
            return arr.reshape(-1, 1)
        return None
    if arr.ndim == 2:
        if arr.shape[1] == nchannels:
            return arr
        if arr.shape[1] == 1 and nchannels > 1:
            return np.repeat(arr, nchannels, axis=1)
        if arr.shape[0] == nchannels and arr.shape[1] != nchannels:
            return arr.T
    return None


def _audio_to_samples(audio, fps: int) -> np.ndarray:
    nchannels = int(getattr(audio, "nchannels", 2) or 2)
    try:
        blocks = []
        for chunk in audio.iter_chunks(fps=fps, chunksize=max(fps, 4000), quantize=False):
            normalized = _normalize_sample_block(chunk, nchannels)
            if normalized is None or normalized.shape[0] < 2:
                raise ValueError("audio chunk is not a sample stream")
            blocks.append(normalized)
        if blocks:
            return np.vstack(blocks)
    except Exception:
        pass
    duration = float(audio.duration or 0)
    n = max(1, int(round(duration * fps)))
    rows = []
    for index in range(n):
        frame = np.atleast_1d(audio.get_frame(index / float(fps))).astype(np.float32)
        if frame.size == 1 and nchannels > 1:
            frame = np.repeat(frame, nchannels)
        elif frame.size != nchannels:
            padded = np.zeros(nchannels, dtype=np.float32)
            padded[: min(nchannels, frame.size)] = frame.reshape(-1)[:nchannels]
            frame = padded
        rows.append(frame.reshape(nchannels))
    return np.vstack(rows)


def _trim_trailing_silence(samples: np.ndarray) -> np.ndarray:
    if samples.shape[0] < 2048:
        return samples
    rms = np.sqrt(np.mean(np.square(samples), axis=1))
    peak = float(np.max(rms))
    if peak <= 0:
        return samples
    threshold = max(0.008, 0.02 * peak)
    nonzero = np.flatnonzero(rms > threshold)
    if nonzero.size == 0:
        return samples
    end = int(nonzero[-1]) + 1
    min_keep = max(int(0.5 * samples.shape[0]), 1)
    return samples[: max(end, min_keep)]


# Linear gain for template BGM (1.0 is the source file). ~0.7 is a modest drop.
BGM_VOLUME = 0.7


def fit_audio_to_duration(audio, duration: float, *, speed: float = 1.0):
    """Build a PCM audio clip that lasts exactly ``duration`` seconds.

    Loops source samples if needed so BGM covers the full video, including
    extra cover-intro time. Optional ``speed`` skips through the source
    (1.1 keeps the existing flash-news BGM pacing).
    """
    from moviepy.audio.AudioClip import AudioArrayClip

    fps = _audio_sample_fps(audio)
    samples = _audio_to_samples(audio, fps)
    if samples.ndim == 1:
        samples = samples.reshape(-1, 1)
    samples = _trim_trailing_silence(samples)
    need = max(1, int(round(float(duration) * fps)))
    nchannels = samples.shape[1]
    if samples.shape[0] == 0:
        return AudioArrayClip(np.zeros((need, nchannels), dtype=np.float32), fps=fps)
    speed = float(speed) if speed and speed > 0 else 1.0
    idx = (np.arange(need) * speed).astype(np.int64) % samples.shape[0]
    fitted = samples[idx]
    if BGM_VOLUME < 0.999:
        fitted = fitted * BGM_VOLUME
    return AudioArrayClip(fitted, fps=fps)


def shift_audio_for_cover_intro(audio, intro_duration: float):
    """Extend BGM so it covers the original video plus the cover intro."""
    total = float(audio.duration or 0) + float(intro_duration)
    return fit_audio_to_duration(audio, total)


def fit_audio_clip_to_duration(audio_clip, duration: float, *, volume: float = BGM_VOLUME):
    """Trim or loop audio to match video duration (MoviePy 2.x clip)."""
    target = max(0.01, float(duration))
    try:
        audio_dur = float(audio_clip.duration or 0)
    except (TypeError, ValueError, AttributeError):
        audio_dur = 0.0
    if audio_dur > target:
        audio_clip = audio_clip.subclipped(0, target)
    elif 0 < audio_dur < target:
        from moviepy import concatenate_audioclips

        loops = []
        remaining = target
        while remaining > 0:
            chunk = min(audio_dur, remaining)
            loops.append(audio_clip.subclipped(0, chunk))
            remaining -= chunk
        audio_clip = concatenate_audioclips(loops)
    if audio_clip is None or volume >= 0.999:
        return audio_clip
    return audio_clip.with_volume_scaled(volume)


def fit_rgba_within_box(image: Image.Image, max_w: int, max_h: int) -> Image.Image:
    """Scale image to fit inside max_w x max_h (long edge limited), preserving aspect."""
    img = image.convert("RGBA")
    src_w, src_h = img.size
    max_w = max(1, int(max_w))
    max_h = max(1, int(max_h))
    if src_w <= 0 or src_h <= 0:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    scale = min(max_w / src_w, max_h / src_h)
    new_w = max(1, int(src_w * scale))
    new_h = max(1, int(src_h * scale))
    if (new_w, new_h) == (src_w, src_h):
        return img
    return img.resize((new_w, new_h), Image.Resampling.LANCZOS)


def letterbox_image_on_canvas(
    image: Image.Image,
    canvas_w: int,
    canvas_h: int,
    *,
    bg_color: tuple[int, int, int] = (0, 0, 0),
) -> Image.Image:
    canvas = Image.new("RGB", (canvas_w, canvas_h), bg_color)
    src_w, src_h = image.size
    if src_w <= 0 or src_h <= 0:
        return canvas
    scale = min(canvas_w / src_w, canvas_h / src_h)
    new_w = max(1, int(src_w * scale))
    new_h = max(1, int(src_h * scale))
    resized = image.resize((new_w, new_h), Image.Resampling.LANCZOS)
    x = (canvas_w - new_w) // 2
    y = (canvas_h - new_h) // 2
    canvas.paste(resized, (x, y))
    return canvas


def _resolve_media_path(raw: str) -> Path:
    resolved = resolve_local_asset_path(raw)
    if resolved is None:
        cleaned = str(raw or "").strip().lstrip("/").replace("\\", "/")
        return (Config.ROOT_DIR / cleaned).resolve()
    return resolved


def _run_ffmpeg(args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _probe_media(path: Path) -> dict[str, object]:
    from src.utils.ffmpeg_bin import resolve_ffprobe_exe

    proc = _run_ffmpeg(
        [
            resolve_ffprobe_exe(),
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            "-show_format",
            str(path),
        ],
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "ffprobe failed").strip()[-400:])
    payload = json.loads(proc.stdout or "{}")
    video = next((item for item in payload.get("streams") or [] if item.get("codec_type") == "video"), None)
    audio = next((item for item in payload.get("streams") or [] if item.get("codec_type") == "audio"), None)
    if not isinstance(video, dict):
        raise RuntimeError("video stream missing")
    rate = str(video.get("avg_frame_rate") or video.get("r_frame_rate") or "30/1")
    num, _, den = rate.partition("/")
    try:
        fps = float(num) / float(den or 1)
    except (TypeError, ValueError, ZeroDivisionError):
        fps = 30.0
    if fps <= 0:
        fps = 30.0
    try:
        duration = float((payload.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    return {
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": fps,
        "time_base": str(video.get("time_base") or ""),
        "full_range": video.get("color_range") == "pc",
        "duration": duration,
        "has_audio": audio is not None,
        "sample_rate": int((audio or {}).get("sample_rate") or 44100),
    }


def _ffmpeg_error(proc: subprocess.CompletedProcess[str]) -> str:
    text = (proc.stderr or proc.stdout or "ffmpeg failed").strip()
    return text[-500:]


def _encode_cover_intro(
    *,
    ffmpeg: str,
    cover_file: Path,
    intro_file: Path,
    meta: dict[str, object],
    intro_duration: float,
) -> None:
    width = int(meta["width"])
    height = int(meta["height"])
    fps = float(meta["fps"])
    color_range = "pc" if meta.get("full_range") else "tv"
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease:out_range={color_range},"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"fps={fps:.6f},format=yuv420p"
    )
    args = [
        ffmpeg,
        "-y",
        "-loop",
        "1",
        "-framerate",
        f"{fps:.6f}",
        "-t",
        f"{intro_duration:.6f}",
        "-i",
        str(cover_file),
    ]
    if meta["has_audio"]:
        rate = int(meta["sample_rate"])
        args.extend(
            [
                "-f",
                "lavfi",
                "-t",
                f"{intro_duration:.6f}",
                "-i",
                f"anullsrc=channel_layout=stereo:sample_rate={rate}",
            ]
        )
    args.extend(
        [
            "-vf",
            vf,
            "-r",
            f"{fps:.6f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
        ]
    )
    if meta["has_audio"]:
        args.extend(["-c:a", "aac", "-shortest"])
    else:
        args.append("-an")
    # The concat demuxer expects both video tracks to use the same clock.
    num, _, den = str(meta.get("time_base") or "").partition("/")
    if num == "1" and den.isdigit() and int(den) > 0:
        args.extend(["-video_track_timescale", den])
    args.extend(["-color_range", color_range])
    args.append(str(intro_file))
    proc = _run_ffmpeg(args, timeout=60)
    if proc.returncode != 0 or not intro_file.is_file():
        raise RuntimeError(_ffmpeg_error(proc))


def _concat_copy(
    *, ffmpeg: str, intro_file: Path, video_file: Path, output: Path, audio_delay: float = 0,
) -> bool:
    listing = output.with_suffix(".concat.txt")
    lines = []
    for path in (intro_file, video_file):
        escaped = path.resolve().as_posix().replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        proc = _run_ffmpeg(
            [
                ffmpeg,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(listing),
                # Keep a single continuous AAC stream. Joining two separately primed
                # tracks creates overlapping packets at very short cover boundaries.
                *(["-itsoffset", f"{audio_delay:.6f}", "-i", str(video_file),
                   "-map", "0:v:0", "-map", "1:a:0"] if audio_delay else []),
                "-c",
                "copy",
                str(output),
            ],
            timeout=60,
        )
    finally:
        listing.unlink(missing_ok=True)
    return proc.returncode == 0 and output.is_file() and output.stat().st_size > 0


def _concat_reencode(
    *,
    ffmpeg: str,
    cover_file: Path,
    video_file: Path,
    output: Path,
    meta: dict[str, object],
    intro_duration: float,
) -> None:
    width = int(meta["width"])
    height = int(meta["height"])
    fps = float(meta["fps"])
    scale = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"fps={fps:.6f},format=yuv420p,setsar=1"
    )
    if meta["has_audio"]:
        rate = int(meta["sample_rate"])
        filter_complex = (
            f"[0:v]{scale}[iv];"
            f"[iv][2:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]"
        )
        args = [
            ffmpeg,
            "-y",
            "-loop",
            "1",
            "-t",
            f"{intro_duration:.6f}",
            "-i",
            str(cover_file),
            "-i",
            str(video_file),
            "-f",
            "lavfi",
            "-t",
            f"{intro_duration:.6f}",
            "-i",
            f"anullsrc=channel_layout=stereo:sample_rate={rate}",
            "-filter_complex",
            filter_complex,
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(output),
        ]
    else:
        filter_complex = f"[0:v]{scale}[iv];[iv][1:v]concat=n=2:v=1:a=0[v]"
        args = [
            ffmpeg,
            "-y",
            "-loop",
            "1",
            "-t",
            f"{intro_duration:.6f}",
            "-i",
            str(cover_file),
            "-i",
            str(video_file),
            "-filter_complex",
            filter_complex,
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-an",
            str(output),
        ]
    proc = _run_ffmpeg(args, timeout=180)
    if proc.returncode != 0 or not output.is_file():
        raise RuntimeError(_ffmpeg_error(proc))


def prepend_cover_intro_to_video(
    *,
    video_path: str,
    cover_path: str,
    intro_duration: float = DEFAULT_INTRO_DURATION_SEC,
    preserve_body_audio: bool = False,
) -> dict[str, object]:
    """Prepend a short cover still with ffmpeg. The body is not decoded in Python."""
    video_file = _resolve_media_path(video_path)
    cover_file = _resolve_media_path(cover_path)
    if not video_file.is_file():
        return {"success": False, "error": f"video_missing: {video_path}"}
    if not cover_file.is_file():
        return {"success": False, "error": f"cover_missing: {cover_path}"}
    if intro_duration <= 0:
        return {"success": False, "error": "invalid_intro_duration"}

    from src.utils.ffmpeg_bin import resolve_ffmpeg_exe

    ffmpeg = resolve_ffmpeg_exe()
    intro_file = video_file.with_name(f"{video_file.stem}.cover_intro_clip.mp4")
    temp_output = video_file.with_suffix(".cover_intro.tmp.mp4")
    method = "copy"
    try:
        meta = _probe_media(video_file)
        if int(meta["width"]) <= 0 or int(meta["height"]) <= 0:
            return {"success": False, "error": "video_size_missing"}
        delay = 0.0
        if preserve_body_audio and meta["has_audio"]:
            fps = float(meta["fps"])
            delay = max(1, round(float(intro_duration) * fps)) / fps
        _encode_cover_intro(
            ffmpeg=ffmpeg,
            cover_file=cover_file,
            intro_file=intro_file,
            meta={**meta, "has_audio": False} if delay else meta,
            intro_duration=delay or float(intro_duration),
        )
        copied = _concat_copy(
            ffmpeg=ffmpeg,
            intro_file=intro_file,
            video_file=video_file,
            output=temp_output,
            audio_delay=delay,
        )
        if copied:
            try:
                joined = _probe_media(temp_output)
            except Exception:
                joined = {"duration": 0.0}
            body_duration = float(meta["duration"] or 0)
            if float(joined.get("duration") or 0) + 0.05 < body_duration + float(intro_duration) * 0.5:
                copied = False
                temp_output.unlink(missing_ok=True)
        if not copied:
            method = "reencode"
            _concat_reencode(
                ffmpeg=ffmpeg,
                cover_file=cover_file,
                video_file=video_file,
                output=temp_output,
                meta=meta,
                intro_duration=float(intro_duration),
            )
    except Exception as exc:
        temp_output.unlink(missing_ok=True)
        logger.warning(f"prepend cover intro failed: {exc}")
        return {"success": False, "error": str(exc)}
    finally:
        intro_file.unlink(missing_ok=True)

    if not temp_output.is_file():
        return {"success": False, "error": "intro_render_missing_output"}

    try:
        _commit_temp_video(temp_output, video_file)
    except OSError as exc:
        temp_output.unlink(missing_ok=True)
        logger.warning(f"prepend cover intro replace failed: {exc}")
        return {"success": False, "error": str(exc)}

    rel = to_data_url_path(path_relative_to_data(video_file))
    logger.info(f"Prepended cover intro to video: {rel} ({intro_duration}s, {method})")
    return {
        "success": True,
        "video_path": rel,
        "intro_duration": intro_duration,
        "cover_path": cover_path,
        "method": method,
    }
