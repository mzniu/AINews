"""Premium line narration. Callers inject the speech and transcript backends."""
from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy.orm import Session

from src.db.models.premium_video import PresenterProfile, PremiumVideoJob


def _compact(text: str) -> str:
    return "".join(str(text or "").split())


def _transcript_text(value) -> str:
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                parts.append(str(item.get("text") or ""))
            else:
                parts.append(str(item))
        return "".join(parts)
    return str(value or "")


def _words(value, text: str, duration: float) -> list[dict]:
    if isinstance(value, list) and value:
        words = []
        for item in value:
            if isinstance(item, dict) and "start" in item and "end" in item:
                words.append({"text": item.get("text") or "", "start": item["start"], "end": item["end"]})
        if words:
            return words
    return [{"text": text, "start": 0.0, "end": float(duration or 0)}]


def synthesize_lines(lines, profile, *, preset_tts, clone_tts, transcribe) -> list[dict]:
    voice_kind = str((profile or {}).get("voice_kind") or "preset")
    rows = []
    for line in lines or []:
        text = str(line.get("text") or "")
        row = {"id": line.get("id"), "audio_path": "", "duration": 0, "words": [], "error": ""}
        if voice_kind == "clone":
            spoken = clone_tts(text, (profile or {}).get("reference_audio_path") or "")
            heard = transcribe(spoken.get("audio_path") or "")
            if not _compact(_transcript_text(heard)) or _compact(_transcript_text(heard)) != _compact(text):
                row["error"] = "转写和口播不一致"
            else:
                row["audio_path"] = spoken.get("audio_path") or ""
                row["duration"] = spoken.get("duration") or 0
                row["words"] = _words(heard, text, row["duration"])
        else:
            spoken = preset_tts(text, (profile or {}).get("preset_voice_id") or "zh-CN-YunyangNeural")
            row["audio_path"] = spoken.get("audio_path") or ""
            row["duration"] = spoken.get("duration") or 0
            row["words"] = spoken.get("words") or _words(None, text, row["duration"])
        rows.append(row)
    return rows


def edge_rate_for_plan(plan: dict) -> str:
    from services.premium_video.channels_plan import channels_target
    return "-15%" if channels_target(plan) else "+0%"


def production_backends(rate: str = "+0%") -> dict:
    def preset_tts(text: str, voice: str) -> dict:
        import asyncio
        import tempfile

        import edge_tts

        path = Path(tempfile.mkdtemp()) / "line.mp3"
        words: list[dict] = []

        async def _run() -> None:
            communicate = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
            audio = bytearray()
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    audio.extend(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    start = float(chunk["offset"]) / 10_000_000
                    end = start + float(chunk["duration"]) / 10_000_000
                    words.append({"text": chunk["text"], "start": start, "end": end})
            path.write_bytes(bytes(audio))

        asyncio.run(_run())
        duration = words[-1]["end"] if words else 0
        return {"audio_path": str(path), "duration": duration, "words": words}

    def clone_tts(text: str, ref: str) -> dict:
        import tempfile
        import wave

        from services.github_voiceover_service import _synthesize_indextts_segments_blocking

        work = Path(tempfile.mkdtemp())
        paths = _synthesize_indextts_segments_blocking([text], work, voice_clone_audio_path=ref or None)
        audio = Path(paths[0])
        with wave.open(str(audio), "rb") as handle:
            duration = handle.getnframes() / float(handle.getframerate() or 1)
        return {"audio_path": str(audio), "duration": duration}

    def transcribe(path: str):
        from services.funasr_local.infer import run_local_transcribe

        return run_local_transcribe(Path(path))

    return {"preset_tts": preset_tts, "clone_tts": clone_tts, "transcribe": transcribe}


def apply_narration(session: Session, job: PremiumVideoJob) -> None:
    plan = json.loads(job.plan_json or "{}")
    profile = {}
    if job.profile_id:
        row = session.get(PresenterProfile, job.profile_id)
        if row is not None:
            profile = {
                "voice_kind": row.voice_kind,
                "reference_audio_path": row.reference_audio_path,
                "preset_voice_id": row.preset_voice_id,
            }
    rows = synthesize_lines(
        plan.get("lines") or [], profile, **production_backends(rate=edge_rate_for_plan(plan))
    )
    from services.premium_video.jobs import narration_input_signature, plan_signature

    job.timeline_json = json.dumps(
        {
            "lines": rows,
            "plan_sig": plan_signature(plan),
            "narration_sig": narration_input_signature(plan),
        },
        ensure_ascii=False,
    )
    errors = [row["error"] for row in rows if row.get("error")]
    if errors:
        job.stage = "narration"
        job.error = "；".join(errors)
        return
    from services.premium_video.plan_provenance import attach_narration_to_job_plan

    attach_narration_to_job_plan(session, job)
