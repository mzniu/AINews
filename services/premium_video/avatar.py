"""Lip-sync a presenter track for digital news, or individual narrated-cut shots."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

from sqlalchemy.orm import Session

from services.premium_video.jobs import NARRATION_GAP_SECONDS, narration_matches_plan, narration_total_sec
from services.premium_video.plan import DIGITAL_HUMAN_NEWS_MODE
from src.db.models.premium_video import PresenterProfile, PremiumVideoJob
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe, resolve_ffprobe_exe
from src.utils.paths import get_data_dir, resolve_local_asset_path

_SAMPLE_RATE = 48_000
_LIP_SYNC_TAIL_SECONDS = 0.24


class _SilentProgress:
    """Progress target for render paths that do not expose UI progress."""

    def update(self, **_values) -> None:
        return None


def render_avatar_lines(lines, timeline, profile, *, run_ai, probe_duration, trim) -> list[dict]:
    spoken = {row.get("id"): row for row in (timeline or {}).get("lines") or []}
    rows = []
    for line in lines or []:
        if not line.get("on_camera"):
            continue
        audio = spoken.get(line.get("id")) or {}
        raw = run_ai(
            engine=(profile or {}).get("resolved_engine") or "",
            avatar=(profile or {}).get("avatar_path") or "",
            audio=audio.get("audio_path") or "",
            batch_size=(profile or {}).get("batch_size") or 4,
            use_super_resolution=bool((profile or {}).get("use_super_resolution")),
        )
        needed = float(audio.get("duration") or 0)
        clipped = trim(raw, needed)
        if float(probe_duration(clipped)) < needed:
            rows.append({"id": line.get("id"), "avatar_path": "", "error": "口型短于配音"})
        else:
            rows.append({"id": line.get("id"), "avatar_path": clipped, "error": ""})
    return rows


def production_run_ai(
    *, engine: str, avatar: str, audio: str, batch_size: int,
    use_super_resolution: bool, output_path: Path | None = None,
) -> str:
    from services.lip_sync.engine_manager import lip_sync_engine_manager

    output = output_path if output_path is not None else Path(tempfile.mkdtemp()) / "avatar.mp4"
    lip_sync_engine_manager.run_ai(
        avatar_path=Path(avatar),
        audio_path=Path(audio),
        output_path=output,
        task=_SilentProgress(),
        batch_size=int(batch_size or 4),
        use_super_resolution=bool(use_super_resolution),
        engine_preference=engine or "auto",
    )
    return str(output)


def production_trim(src: str, seconds: float) -> str:
    dest = Path(tempfile.mkdtemp()) / "trim.mp4"
    subprocess.run(
        [resolve_ffmpeg_exe(), "-y", "-i", src, "-t", f"{float(seconds):.3f}", "-c", "copy", str(dest)],
        check=True,
        capture_output=True,
    )
    return str(dest)


def production_probe_duration(path: str) -> float:
    result = subprocess.run(
        [resolve_ffprobe_exe(), "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip() or 0)


def production_join_audio(segments: list[tuple[Path, float]], output: Path) -> None:
    """Fit each recording to its timeline slot and leave the same pauses as the edit."""
    ffmpeg = resolve_ffmpeg_exe()
    cursor = 0.0
    with wave.open(str(output), "wb") as wav:
        wav.setparams((1, 2, _SAMPLE_RATE, 0, "NONE", "not compressed"))
        for index, (path, duration) in enumerate(segments):
            end = cursor + duration
            samples = round(end * _SAMPLE_RATE) - round(cursor * _SAMPLE_RATE)
            result = subprocess.run([
                ffmpeg, "-v", "error", "-nostdin", "-i", str(path), "-map", "0:a:0",
                "-af", f"aformat=sample_rates={_SAMPLE_RATE}:channel_layouts=mono,"
                f"apad=whole_len={samples},atrim=end_sample={samples}",
                "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1",
            ], check=True, capture_output=True)
            if len(result.stdout) != samples * 2:
                raise RuntimeError(f"第 {index + 1} 句口播音频无法对齐时间轴")
            wav.writeframesraw(result.stdout)
            cursor = end
            if index < len(segments) - 1:
                cursor += NARRATION_GAP_SECONDS
                wav.writeframesraw(bytes(2 * (round(cursor * _SAMPLE_RATE) - round(end * _SAMPLE_RATE))))
        # The inference engines quantize audio to their own frame rate. Keep the
        # last picture available when Remotion samples the end of the narration.
        wav.writeframesraw(bytes(2 * round(_LIP_SYNC_TAIL_SECONDS * _SAMPLE_RATE)))


def production_probe_video(path: Path) -> float:
    result = subprocess.run([
        resolve_ffprobe_exe(), "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=duration", "-of", "default=nw=1:nk=1", str(path),
    ], check=True, capture_output=True, text=True)
    value = result.stdout.strip()
    return float(value) if value and value != "N/A" else 0.0


def _prepare_musetalk_video(source: Path, output: Path) -> None:
    # A 324px circular crop needs the face detail, but not the full camera raster.
    # A constant frame rate also keeps MuseTalk's frame and audio clocks aligned.
    subprocess.run([
        resolve_ffmpeg_exe(), "-v", "error", "-nostdin", "-i", str(source), "-map", "0:v:0", "-an",
        "-vf", "scale=w='min(iw,960)':h='min(ih,960)':force_original_aspect_ratio=decrease:force_divisible_by=2,fps=24",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(output),
    ], check=True, capture_output=True)


def render_continuous_avatar(lines, timeline, profile, work: Path, *, join_audio, run_ai, probe_video) -> dict:
    avatar = resolve_local_asset_path(profile.get("avatar_path"))
    if avatar is None:
        raise RuntimeError("数字人形象文件找不到，请检查已试听通过的头像方案。")
    spoken = {row.get("id"): row for row in timeline.get("lines") or []}
    segments = []
    for index, line in enumerate(lines, 1):
        row = spoken.get(line.get("id")) or {}
        audio = resolve_local_asset_path(row.get("audio_path"))
        duration = float(row.get("duration") or 0)
        if audio is None or not math.isfinite(duration) or duration <= 0:
            raise RuntimeError(f"第 {index} 句没有可用配音，请先生成配音。")
        segments.append((audio, duration))
    if not segments:
        raise RuntimeError("还没有口播句子，请先写计划并配音。")
    narration_seconds = narration_total_sec([seconds for _, seconds in segments])
    audio_path = work / "narration.wav"
    video_path = work / "avatar.mp4"
    join_audio(segments, audio_path)
    run_ai(
        engine=profile.get("resolved_engine") or "auto", avatar=str(avatar), audio=str(audio_path),
        batch_size=profile.get("batch_size") or 4,
        use_super_resolution=bool(profile.get("use_super_resolution")), output_path=video_path,
    )
    video_seconds = probe_video(video_path)
    if not math.isfinite(video_seconds) or video_seconds < narration_seconds:
        raise RuntimeError(f"口型视频短于全片配音（{video_seconds:.2f} 秒 / {narration_seconds:.2f} 秒）。")
    return {"path": str(video_path), "audio_path": str(audio_path),
            "video_seconds": video_seconds, "narration_seconds": narration_seconds}


def continuous_avatar_ready(job: PremiumVideoJob) -> bool:
    try:
        timeline = json.loads(job.timeline_json or "{}")
        track = timeline.get("avatar") if isinstance(timeline, dict) else None
        if not isinstance(track, dict):
            return False
        seconds = float(track.get("narration_seconds") or 0)
        video_seconds = float(track.get("video_seconds") or 0)
    except (ValueError, TypeError):
        return False
    return (
        math.isfinite(video_seconds) and 0 < seconds <= video_seconds
        and resolve_local_asset_path(track.get("path")) is not None
        and resolve_local_asset_path(track.get("audio_path")) is not None
    )


def _run_full_news_avatar(job: PremiumVideoJob, plan: dict, timeline: dict, profile: dict) -> None:
    if not narration_matches_plan(job):
        job.error = "请先按当前计划生成配音。"
        return
    if continuous_avatar_ready(job):
        job.error = ""
        return
    folder = get_data_dir() / "premium-videos" / str(job.id) / "avatar"
    folder.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="avatar-", dir=folder))
    try:
        source = resolve_local_asset_path(profile.get("avatar_path"))
        prepared = None
        if profile.get("resolved_engine") == "musetalk" and source is not None:
            prepared = work / "presenter-source.mp4"
            _prepare_musetalk_video(source, prepared)
            profile = {**profile, "avatar_path": str(prepared)}
        timeline["avatar"] = render_continuous_avatar(
            plan.get("lines") or [], timeline, profile, work, join_audio=production_join_audio,
            run_ai=production_run_ai, probe_video=production_probe_video,
        )
        if prepared is not None:
            prepared.unlink(missing_ok=True)
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise
    for line in timeline.get("lines") or []:
        line.pop("avatar_path", None)
        line.pop("avatar_error", None)
    job.timeline_json = json.dumps(timeline, ensure_ascii=False)
    job.error = ""


def apply_avatar(session: Session, job: PremiumVideoJob) -> None:
    plan = json.loads(job.plan_json or "{}")
    timeline = json.loads(job.timeline_json or "{}")
    row = session.get(PresenterProfile, job.profile_id) if job.profile_id else None
    profile = {
        "avatar_path": row.avatar_path,
        "resolved_engine": row.resolved_engine,
        "batch_size": row.batch_size,
        "use_super_resolution": row.use_super_resolution,
    } if row is not None else {}
    from services.premium_video.plan import REMAKE_MODE

    if plan.get("production_mode") in {DIGITAL_HUMAN_NEWS_MODE, REMAKE_MODE}:
        from services.premium_video.profiles import is_voice_only

        job.stage = "avatar"
        if plan.get("production_mode") == REMAKE_MODE and (row is None or not row.likeness_authorized):
            job.error = "请先确认数字人形象授权。"
            return
        if row is None or row.test_status != "passed" or is_voice_only(row) or plan.get("profile_id") != row.id:
            job.error = "数字人口播需要已试听通过的头像方案。"
            return
        try:
            _run_full_news_avatar(job, plan, timeline, profile)
        except subprocess.CalledProcessError as exc:
            detail = exc.stderr or ""
            if isinstance(detail, bytes):
                detail = detail.decode("utf-8", errors="replace")
            job.error = f"数字人音视频处理失败：{detail.strip()[-300:] or exc.returncode}"
        except (OSError, RuntimeError, ValueError) as exc:
            job.error = str(exc)
        return
    rendered = render_avatar_lines(
        plan.get("lines") or [],
        timeline,
        profile,
        run_ai=production_run_ai,
        probe_duration=production_probe_duration,
        trim=production_trim,
    )
    by_id = {row["id"]: row for row in rendered}
    for line in timeline.get("lines") or []:
        match = by_id.get(line.get("id"))
        if match is None:
            continue
        line["avatar_path"] = match["avatar_path"]
        line["avatar_error"] = match["error"]
    job.timeline_json = json.dumps(timeline, ensure_ascii=False)
    errors = [row["error"] for row in rendered if row.get("error")]
    if errors:
        job.stage = "avatar"
        job.error = "；".join(errors)
