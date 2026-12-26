"""ASR + vision enrichment for viral-ref blueprints (L2). Transcript is for structure, not captions."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from loguru import logger

from src.utils.ffmpeg_bin import resolve_ffmpeg_exe
from services.viral_ref.checkpoint import AnalysisCheckpoint, AnalysisStopped
from services.viral_ref.settings import load_viral_ref_settings


def align_transcripts(
    segments: list[dict[str, Any]],
    asr_chunks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Attach ASR text whose midpoint falls inside each video segment."""
    out: list[dict[str, Any]] = []
    for seg in segments:
        start = float(seg.get("start_sec") or 0)
        end = float(seg.get("end_sec") or start)
        parts: list[str] = []
        for chunk in asr_chunks:
            try:
                c_start = float(chunk.get("start") or 0)
                c_end = float(chunk.get("end") or c_start)
            except (TypeError, ValueError):
                continue
            mid = (c_start + c_end) / 2.0
            if start <= mid < end:
                text = str(chunk.get("text") or "").strip()
                if text:
                    parts.append(text)
        item = dict(seg)
        item["transcript"] = " ".join(parts).strip()
        out.append(item)
    return out


def _extract_wav(video_path: Path) -> Path | None:
    wav = video_path.parent / "audio.wav"
    cmd = [
        resolve_ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        str(wav),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=180, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning(f"viral_ref asr extract wav failed: {exc}")
        return None
    if proc.returncode != 0 or not wav.is_file() or wav.stat().st_size < 64:
        return None
    return wav


def transcribe_video(video_path: Path) -> list[dict[str, Any]]:
    wav = _extract_wav(video_path)
    if wav is None:
        return []
    from services.model_config.speech_asr import transcribe_wav

    try:
        return transcribe_wav(wav)
    except Exception as exc:
        logger.warning(f"viral_ref asr failed: {exc}")
        return []


def _asr_chunks_from_result(result: Any) -> list[dict[str, Any]]:
    if isinstance(result, dict):
        segs = result.get("segments") or []
        full_text = str(result.get("text") or "").strip()
    else:
        segs = getattr(result, "segments", None) or []
        full_text = str(getattr(result, "text", "") or "").strip()
    chunks: list[dict[str, Any]] = []
    for item in segs:
        if isinstance(item, dict):
            text = str(item.get("text") or "").strip()
            start = float(item.get("start") or 0)
            end = float(item.get("end") or start)
        else:
            text = str(getattr(item, "text", "") or "").strip()
            start = float(getattr(item, "start", 0) or 0)
            end = float(getattr(item, "end", start) or start)
        if text:
            chunks.append({"start": start, "end": end, "text": text})
    if not chunks and full_text:
        chunks.append({"start": 0.0, "end": 1e9, "text": full_text})
    return chunks


def _describe_one_frame(client: Any, profile: dict[str, Any], image_path: Path) -> dict[str, Any]:
    from services.viral_ref.style import VISION_FIELDS
    from services.ingestion.image_score_vl import _encode_image_data_url, _load_json_payload
    from services.model_config.token_usage import complete_chat

    prompt = (
        "你在拆解短视频关键帧，供后续用自有文案和配图再创作。"
        "不要复述水印账号名。判断主体景别和口播字幕（排除标题和水印），不确定用 unknown。只输出 JSON："
        '{"visual_type":"talking_head|screen|broll|text_card|other",'
        '"framing":"close|medium|wide|screen","caption_position":"upper|middle|lower|none",'
        '"caption_look":"plate|outline|plain",'
        '"visual_intent":"8-20字配图检索短语",'
        '"on_screen_text":"画面可见大字，无则空",'
        '"content_description":"客观描述主体与场景"}'
    )
    content = [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": _encode_image_data_url(image_path, max_edge_px=768)}},
    ]
    kwargs: dict[str, Any] = {
        "model": profile["model"],
        "messages": [{"role": "user", "content": content}],
        "max_tokens": 400,
        "temperature": 0.2,
        "timeout": 60,
    }
    if profile.get("json_mode", True):
        kwargs["response_format"] = {"type": "json_object"}
    try:
        response = complete_chat(client, kind="vision", profile=profile, task="viral_ref_frame", **kwargs)
    except Exception:
        kwargs.pop("response_format", None)
        response = complete_chat(client, kind="vision", profile=profile, task="viral_ref_frame", **kwargs)
    raw = response.choices[0].message.content or ""
    data = _load_json_payload(raw) or {}
    return {
        "visual_type": str(data.get("visual_type") or "unknown")[:32],
        **{k: data[k] for k, choices in VISION_FIELDS.items() if data.get(k) in choices},
        "visual_intent": str(data.get("visual_intent") or "").strip()[:80],
        "on_screen_text": str(data.get("on_screen_text") or "").strip()[:80],
        "content_description": str(data.get("content_description") or "").strip()[:240],
    }


def describe_keyframes(segments: list[dict[str, Any]], video_path: Path, *,
                       checkpoint: AnalysisCheckpoint | None = None) -> list[dict[str, Any]]:
    from services.model_config.registry import get_vision_client
    from src.utils.paths import resolve_local_asset_path

    client, profile = get_vision_client()
    if client is None or not profile:
        return segments
    out: list[dict[str, Any]] = []
    cached = checkpoint.data["vision"] if checkpoint else {}
    if checkpoint:
        model = profile.get("model")
        if checkpoint.data.get("vision_model") != model:
            cached = {}
        checkpoint.save(vision_requested=True, vision_model=model, vision=cached)
    for i, seg in enumerate(segments):
        item = dict(seg)
        key = str(i)
        if key in cached:
            item.update(cached[key])
            out.append(item)
            continue
        rel = seg.get("keyframe_rel")
        path = None
        if rel:
            path = resolve_local_asset_path(str(rel))
        if path is None and not checkpoint:
            idx = int(seg.get("index") or 0)
            cand = video_path.parent / "frames" / f"seg_{idx:02d}.jpg"
            if cand.is_file():
                path = cand
        if path is None or not Path(path).is_file():
            out.append(item)
            continue
        if checkpoint:
            checkpoint.progress(f"分析画面 {i + 1}/{len(segments)}")
        try:
            result = _describe_one_frame(client, profile, Path(path))
        except Exception as exc:
            logger.warning(f"viral_ref keyframe VL failed: {exc}")
        else:
            item.update(result)
            if checkpoint:
                cached[key] = result
                checkpoint.save()
        out.append(item)
    return out


def enrich_blueprint(video_path: Path, blueprint: dict[str, Any], *, local_only: bool = False,
                     checkpoint: AnalysisCheckpoint | None = None) -> dict[str, Any]:
    cfg = load_viral_ref_settings().get("understand") or {}
    notes = list(blueprint.get("notes") or [])
    segments = list(blueprint.get("segments") or [])
    if cfg.get("asr", True):
        try:
            chunks = checkpoint.data.get("chunks") if checkpoint else None
            if chunks is None:
                chunks = transcribe_video(video_path)
                if checkpoint and chunks:
                    checkpoint.save(chunks=chunks)
            blueprint = {**blueprint, "transcript_chunks": chunks}
            segments = align_transcripts(segments, chunks)
            if chunks:
                notes.append("ASR 已写入各段 transcript，仅供理解结构，不成片字幕。")
            else:
                notes.append("ASR 未得到结果（未下载/未测试通过本地 Fun-ASR，或抽音失败）。")
        except Exception as exc:
            notes.append(f"ASR 跳过：{exc}")
    else:
        notes.append("ASR 已关闭。")
    if local_only:
        notes.append("本地拆解未发送画面。可选用视觉模型补充画面和屏上文字。")
    elif cfg.get("vision", True):
        if checkpoint:
            checkpoint.progress("准备分析关键帧")
        try:
            segments = (describe_keyframes(segments, video_path, checkpoint=checkpoint)
                        if checkpoint else describe_keyframes(segments, video_path))
            if any(s.get("visual_intent") or s.get("content_description") for s in segments):
                notes.append("关键帧已多模态标注 visual_intent。")
            else:
                notes.append("关键帧视觉理解未得到结果（需配置视觉模型）。")
        except AnalysisStopped:
            raise
        except Exception as exc:
            notes.append(f"关键帧视觉理解跳过：{exc}")
    blueprint = dict(blueprint)
    blueprint["version"] = max(2, int(blueprint.get("version") or 1))
    blueprint["segments"] = segments
    blueprint["segment_count"] = len(segments)
    blueprint["notes"] = notes
    base = str(blueprint.get("analyzer") or "motion_diff_v1")
    blueprint["analyzer"] = f"{base}+asr" if local_only else f"{base}+asr_vl"
    return blueprint
