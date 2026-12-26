"""Quality check for a finished premium video. A failed check still keeps the file."""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from services.premium_video.render_props import (
    attach_image_paths,
    build_digital_human_news_props,
    build_narrated_cut_props,
    build_remake_props,
    render_narrated_cut,
)
from services.premium_video.plan import DIGITAL_HUMAN_NEWS_MODE, REMAKE_MODE
from src.utils.audio_loudness import measure_loudness as _production_loudness
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe, resolve_ffprobe_exe
from src.db.models.premium_video import PremiumVideoJob


def target_lufs_from_plan(plan: dict | None) -> float:
    """Resolve integrated loudness target from plan.delivery or plan.meta.platform."""
    if not isinstance(plan, dict):
        return -16.0
    delivery = plan.get("delivery") if isinstance(plan.get("delivery"), dict) else {}
    raw = delivery.get("lufs")
    if raw is not None:
        try:
            return float(raw)
        except (TypeError, ValueError):
            pass
    meta = plan.get("meta") if isinstance(plan.get("meta"), dict) else {}
    platform = str(meta.get("platform") or "").strip().lower()
    if platform in ("douyin", "抖音", "tiktok"):
        return -14.0
    if platform in ("wechat_channels", "视频号", "channels", "shipinhao"):
        return -16.0
    return -16.0


def assess(
    path,
    *,
    probe,
    silence,
    loudness,
    target_lufs: float | None = None,
    profile: str = "standard",
    production_mode: str = "narrated_cut",
    target_sec: int | None = None,
    strict_duration: bool = False,
) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    target = float(-16.0 if target_lufs is None else target_lufs)
    measured: float | None = None
    try:
        info = probe(path) or {}
    except Exception:
        return {
            "ok": False,
            "errors": ["无法解码"],
            "warnings": [],
            "profile": profile,
            "target_lufs": target,
            "measured_lufs": None,
            "releaseReady": False,
        }
    if int(info.get("width") or 0) != 1080 or int(info.get("height") or 0) != 1920:
        errors.append("画面不是 1080x1920")
    if float(info.get("fps") or 0) != 24:
        errors.append("帧率不是 24")
    duration = float(info.get("duration") or 0)
    continuous = production_mode in {DIGITAL_HUMAN_NEWS_MODE, REMAKE_MODE}
    if production_mode == REMAKE_MODE:
        if not math.isfinite(duration) or duration <= 0:
            errors.append("未检测到有效成片时长")
        elif target_sec and strict_duration and abs(duration - target_sec) > 1 / 24:
            errors.append(f"成片 {duration:.2f} 秒，未达到严格目标 {target_sec} 秒")
    elif production_mode == DIGITAL_HUMAN_NEWS_MODE and (duration < 35 or duration > 55):
        errors.append("数字人口播时长不在 35 到 55 秒")
    elif duration < 30 or duration > 60:
        warnings.append("时长不在 30 到 60 秒")
    if silence(path):
        errors.append("成片是静音")
    try:
        measured = float(loudness(path))
        if continuous and not math.isfinite(measured):
            raise ValueError("无效响度")
        if abs(measured - target) > 3:
            warnings.append(f"响度 {measured} LUFS 偏离目标 {target:g}")
    except Exception:
        message = "Loudness measurement is unavailable"
        if continuous:
            errors.append(message)
        else:
            warnings.append(message)
    if continuous and "audio_streams" in info:
        if int(info.get("audio_streams") or 0) < 1:
            errors.append("The rendered video has no audio stream")
    if continuous and measured is not None and abs(measured - target) > 3:
        errors.append(f"Digital human loudness {measured} LUFS is outside the {target:g} LUFS release range")
        warnings = [item for item in warnings if "LUFS" not in item]
    ok = not errors
    release_ready = ok and not warnings
    return {
        "ok": ok,
        "errors": errors,
        "warnings": warnings,
        "profile": profile,
        "target_lufs": target,
        "measured_lufs": measured,
        "releaseReady": release_ready,
    }


def apply_assessment(job: PremiumVideoJob, result: dict) -> None:
    job.qa_json = json.dumps(result, ensure_ascii=False)
    job.status = "ready" if result.get("ok") else "qa_failed"


def digital_render_asset_errors(props: dict) -> list[str]:
    errors: list[str] = []
    if not Path(str(props.get("avatar_path") or "")).is_file():
        errors.append("全片数字人视频不存在，请先生成口型。")
    elif not 0 < float(props.get("narration_seconds") or 0) <= float(props.get("avatar_seconds") or 0):
        errors.append("数字人视频短于全片口播。")
    if not Path(str(props.get("narration_path") or "")).is_file():
        errors.append("全片口播音频不存在，请重新生成数字人。")
    for index, clip in enumerate(props.get("clips") or [], start=1):
        if not isinstance(clip, dict):
            continue
        visual = clip.get("visual") if isinstance(clip.get("visual"), dict) else {}
        if visual.get("type") == "image" and not Path(str(visual.get("path") or "")).is_file():
            errors.append(f"第 {index} 镜证据图片不存在")
        if visual.get("type") == "motion" and not Path(str(visual.get("path") or "")).is_file():
            errors.append(f"第 {index} 镜小动画文件不存在")
    return errors


def _tool(path: str, label: str) -> str:
    if Path(path).is_file():
        return path
    raise RuntimeError(f"没有找到{label}。")


def _production_probe(path: str) -> dict:
    result = subprocess.run(
        [
            _tool(resolve_ffprobe_exe(), "视频信息工具"),
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height,r_frame_rate",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            path,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(result.stdout or "{}")
    streams = payload.get("streams") or []
    stream = next((row for row in streams if row.get("codec_type") == "video"), {})
    rate = str(stream.get("r_frame_rate") or "0/1")
    num, den = rate.split("/")
    fps = float(num) / float(den or 1)
    return {
        "width": stream.get("width"),
        "height": stream.get("height"),
        "fps": fps,
        "duration": float((payload.get("format") or {}).get("duration") or 0),
        "audio_streams": sum(1 for row in streams if row.get("codec_type") == "audio"),
    }


def _production_silence(path: str) -> bool:
    # A sentence break is expected. Check the peak of the entire first audio
    # stream instead of rejecting a film on the first half-second of silence.
    result = subprocess.run(
        [_tool(resolve_ffmpeg_exe(), "视频处理工具"), "-hide_banner", "-nostdin", "-i", path,
         "-map", "0:a:0", "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    peak = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", result.stderr or "")
    return peak is None or float(peak[1]) <= -50


def normalize_render_loudness(path: str | Path, target_lufs: float, *, voice_track: str = "",
                              seconds: float | None = None) -> Path:
    """Normalize the finished voice and music mix, then replace the uncalibrated render."""
    source = Path(path)
    temporary = source.with_name(f"{source.stem}.normalized{source.suffix}")
    # A remake has no mixed-in sources. Use its single PCM master so AAC padding
    # and the extra lip-sync tail cannot extend the actual video clock.
    trim = f"atrim=end={seconds}," if seconds else ""
    command = [
        _tool(resolve_ffmpeg_exe(), "视频处理工具"),
        "-y",
        "-i",
        str(source),
        *(["-i", voice_track] if voice_track else []),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0" if voice_track else "0:a:0",
        "-c:v",
        "copy",
        "-af",
        f"{trim}loudnorm=I={float(target_lufs):g}:TP=-1.5:LRA=11",
        *(["-ar", "48000", "-t", str(seconds)] if seconds else []),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(temporary),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise RuntimeError("Loudness normalization did not produce a video file")
        os.replace(temporary, source)
    finally:
        temporary.unlink(missing_ok=True)
    return source


def cut_file(job_id: str) -> Path:
    from src.utils.paths import get_data_dir

    folder = get_data_dir() / "premium-videos"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{job_id}.mp4"


def reserved_cuts(session, job_id: str) -> set[Path]:
    """Files still referenced by the publishing center (including previous releases)."""
    from src.db.models.publishing import PublishJob
    from src.utils.paths import resolve_data_path

    if session is None:
        return set()
    rows = session.query(PublishJob.video_path).filter_by(source_type="premium_video", source_id=job_id)
    return {resolve_data_path(raw).resolve() for (raw,) in rows.all() if raw}


def _render_path(session, job_id: str) -> Path:
    # Reuse unqueued slots. Preserve the familiar filename for the first export.
    default = cut_file(job_id)
    reserved = reserved_cuts(session, job_id)
    if default.resolve() not in reserved:
        return default
    versions = default.parent / job_id / "cuts"
    if versions.resolve() != default.parent.resolve() / job_id / "cuts":
        raise ValueError("无法确认成片目录")
    versions.mkdir(parents=True, exist_ok=True)
    slot = 1
    while (versions / f"{slot}.mp4").resolve() in reserved:
        slot += 1
    return versions / f"{slot}.mp4"


def publish_cut(job: PremiumVideoJob) -> Path | None:
    """Keep the finished cut under the data directory and return that file."""
    from src.utils.paths import resolve_data_path

    durable = cut_file(str(job.id))
    raw = str(job.video_path or "").strip()
    # Edits deliberately clear the draft's path. Only recover a legacy output
    # by its filename when the database still records a completed render.
    if not raw and job.status not in {"ready", "qa_failed"}:
        return None
    source = Path(raw) if raw else None
    if raw:
        resolved = resolve_data_path(raw).resolve()
        if resolved.parent == durable.parent.resolve() / str(job.id) / "cuts":
            if not resolved.is_file() or resolved.suffix.lower() != ".mp4":
                return None
            job.video_path = str(resolved)
            return resolved
    if source is not None and not source.is_file() and raw:
        resolved = resolve_data_path(raw)
        source = resolved if resolved.is_file() else None
    if durable.is_file() and (source is None or source.resolve() == durable.resolve()):
        job.video_path = str(durable)
        return durable
    if source is None or not source.is_file():
        return None
    if source.resolve() != durable.resolve():
        from sqlalchemy.orm import object_session

        durable = _render_path(object_session(job), str(job.id))
        shutil.copyfile(source, durable)
    job.video_path = str(durable)
    return durable


def _load_plan(job: PremiumVideoJob) -> dict:
    try:
        data = json.loads(job.plan_json or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def apply_render(session, job: PremiumVideoJob) -> dict | None:
    from services.premium_video.cutaways import render_issue

    issue = render_issue(job)
    if issue:
        raise RuntimeError(issue)
    plan = _load_plan(job)
    digital_human_news = str(plan.get("production_mode") or "narrated_cut") == "digital_human_news"
    remake = plan.get("production_mode") == REMAKE_MODE
    render_spec = plan.get("render") if isinstance(plan.get("render"), dict) else {}
    custom_comp = str(render_spec.get("composition") or "").strip()
    props_rel = str(render_spec.get("props_path") or "").strip()
    output = _render_path(session, str(job.id))
    normalization_error = ""
    if digital_human_news or remake:
        props = attach_image_paths(session, build_remake_props(job) if remake else build_digital_human_news_props(job))
        asset_errors = digital_render_asset_errors(props)
        if asset_errors:
            raise RuntimeError("数字人口播素材缺失：" + "；".join(asset_errors))
        with tempfile.TemporaryDirectory(prefix="render-", dir=output.parent) as work:
            rendered = Path(work) / output.name
            render_narrated_cut(props, rendered, job_id=str(job.id),
                                composition="VideoRemake" if remake else "DigitalHumanNews")
            try:
                mix = {"voice_track": props["narration_path"],
                       "seconds": math.floor(props["duration"] * 24 + .5) / 24} if remake else {}
                normalize_render_loudness(rendered, target_lufs_from_plan(plan), **mix)
            except Exception as exc:
                normalization_error = f"Loudness normalization failed: {exc}"
            os.replace(rendered, output)
    elif custom_comp and props_rel:
        from services.premium_video.reference import VideoStyle, effective_style
        from services.premium_video.remotion_workspace import ensure_job_remotion

        if effective_style(json.loads(getattr(job, "materials_json", "") or "{}")) != VideoStyle().model_dump():
            raise RuntimeError("自定义出片工程不支持内置样式，请恢复默认样式或使用内置出片。")
        project = ensure_job_remotion(str(job.id))
        props_file = (project / props_rel).resolve()
        if not props_file.is_file() or project not in props_file.parents:
            raise RuntimeError("自定义出片参数文件不存在或不在本任务的出片工程里。")
        props = json.loads(props_file.read_text(encoding="utf-8-sig"))
        render_narrated_cut(
            props,
            output,
            job_id=str(job.id),
            composition=custom_comp,
            project_dir=project,
        )
    else:
        props = attach_image_paths(session, build_narrated_cut_props(job))
        render_narrated_cut(props, output, job_id=str(job.id))
    job.video_path = str(output)
    result = assess(
        str(output),
        probe=_production_probe,
        silence=_production_silence,
        loudness=_production_loudness,
        target_lufs=target_lufs_from_plan(plan),
        profile="standard",
        production_mode=REMAKE_MODE if remake else DIGITAL_HUMAN_NEWS_MODE if digital_human_news else "narrated_cut",
        **({"target_sec": plan["target_sec"], "strict_duration": plan.get("strict_duration", False)} if remake else {}),
    )
    result["clean_notes"] = props.get("clean_notes") or []
    if normalization_error:
        result["errors"] = [*(result.get("errors") or []), normalization_error]
        result["ok"] = False
        result["releaseReady"] = False
    apply_assessment(job, result)
    return props if remake else None
