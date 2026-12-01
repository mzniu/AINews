"""Props for the narrated composition. Output path is chosen by the caller."""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from services.premium_video.channels_compliance import AI_DISCLOSURE
from services.premium_video.channels_plan import channels_target


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def build_narrated_cut_props(job) -> dict:
    plan = _load(getattr(job, "plan_json", None))
    timeline = _load(getattr(job, "timeline_json", None))
    materials = _load(getattr(job, "materials_json", None))
    spoken = {row.get("id"): row for row in timeline.get("lines") or [] if isinstance(row, dict)}
    images = {row.get("id"): row for row in materials.get("images") or [] if isinstance(row, dict)}
    lines = [row for row in plan.get("lines") or [] if isinstance(row, dict)]
    clips = []
    clean_notes = []
    cursor = 0.0
    for index, line in enumerate(lines):
        audio = spoken.get(line.get("id")) or {}
        duration = float(audio.get("duration") or 0)
        visual = dict(line.get("visual") or {})
        if visual.get("type") == "image":
            image = images.get(visual.get("image_id")) or {}
            clean = image.get("clean") if isinstance(image.get("clean"), dict) else {}
            status = clean.get("status")
            if status == "cleaned" and clean.get("cleaned_path"):
                visual["path"] = clean["cleaned_path"]
            else:
                visual["path"] = image.get("local_path") or image.get("path") or ""
                if status in {"failed", "skipped"}:
                    clean_notes.append({
                        "image_id": image.get("id") or visual.get("image_id"),
                        "status": status,
                        "reason": clean.get("reason") or "",
                    })
        caption = str(line.get("text") or "")
        if visual.get("type") == "card":
            caption = " ".join(part for part in (str(visual.get("text") or ""), str(visual.get("value") or "")) if part)
        clips.append({
            "id": line.get("id"),
            "start": cursor,
            "duration": duration,
            "text": line.get("text") or "",
            "caption": caption,
            "visual": visual,
            "audio_path": audio.get("audio_path") or "",
            "avatar_path": audio.get("avatar_path") or "",
        })
        cursor += duration
        if index < len(lines) - 1:
            cursor += 0.2
    return {
        "composition": "NarratedCut",
        "width": 1080,
        "height": 1920,
        "fps": 24,
        "duration": cursor,
        "clips": clips,
        "duck": {"db": -20, "fade": 0.2},
        "clean_notes": clean_notes,
        "aiDisclosure": AI_DISCLOSURE if channels_target(plan) else "",
    }


def render_narrated_cut(props: dict, output_path) -> None:
    props_path = Path(tempfile.mkdtemp()) / "props.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    remotion_root = Path(__file__).resolve().parents[2] / "remotion"
    subprocess.run(
        [
            "npx",
            "remotion",
            "render",
            "src/Root.tsx",
            "NarratedCut",
            str(output_path),
            "--props",
            str(props_path),
        ],
        cwd=str(remotion_root),
        check=True,
    )
