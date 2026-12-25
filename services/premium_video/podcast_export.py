"""Package narration audio as a simple podcast folder (audio-only deliverable)."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from src.db.models.premium_video import PremiumVideoJob


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _text(value) -> str:
    return str(value or "").strip()


def podcast_dir(job_id: str) -> Path:
    from src.utils.paths import get_data_dir

    folder = get_data_dir() / "premium-videos" / str(job_id) / "podcast"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def export_podcast(session: Session | None, job: PremiumVideoJob, params: dict | None) -> dict:
    params = params or {}
    timeline = _load(job.timeline_json)
    plan = _load(job.plan_json)
    lines = {str(row.get("id")): row for row in plan.get("lines") or [] if isinstance(row, dict)}
    spoken = []
    total = 0.0
    for row in timeline.get("lines") or []:
        if not isinstance(row, dict):
            continue
        line_id = str(row.get("id") or "")
        audio = _text(row.get("audio_path"))
        duration = float(row.get("duration") or 0)
        if not audio:
            continue
        path = Path(audio)
        if not path.is_file():
            return {"ok": False, "note": f"配音还不完整：{line_id or '某句'}缺少音频。"}
        spoken.append({
            "line_id": line_id,
            "text": _text((lines.get(line_id) or {}).get("text")),
            "audio_path": str(path),
            "duration": duration,
        })
        total += duration
    if not spoken:
        return {"ok": False, "note": "还没有配音。先 narrate 再导出播客。"}

    folder = podcast_dir(str(job.id))
    if folder.exists():
        for child in folder.iterdir():
            if child.is_file():
                child.unlink()
    assets = folder / "tracks"
    assets.mkdir(parents=True, exist_ok=True)
    manifest_tracks = []
    for index, row in enumerate(spoken, start=1):
        src = Path(row["audio_path"])
        dest = assets / f"{index:02d}_{row['line_id'] or 'line'}{src.suffix.lower() or '.wav'}"
        shutil.copy2(src, dest)
        manifest_tracks.append({
            "index": index,
            "line_id": row["line_id"],
            "text": row["text"],
            "file": str(dest.relative_to(folder).as_posix()),
            "duration_sec": row["duration"],
        })

    title = _text(params.get("title")) or _text(plan.get("title"))
    if not title and session is not None:
        from src.db.models.ingestion import IngestedArticle

        article = session.get(IngestedArticle, job.entry_article_id)
        if article is not None:
            title = _text(article.title)
    if not title:
        title = "资讯播客"

    manifest = {
        "title": title,
        "job_id": str(job.id),
        "track_count": len(manifest_tracks),
        "duration_sec": round(total, 2),
        "tracks": manifest_tracks,
        "notes": "按句分轨；如需合并单文件可用外部工具拼接 tracks/。",
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    plan["podcast"] = {"dir": str(folder), "manifest": str(folder / "manifest.json")}
    from services.premium_video.jobs import update_plan

    update_plan(job, plan)
    if session is not None:
        session.add(job)
    return {
        "ok": True,
        "note": f"已导出播客包 {len(manifest_tracks)} 轨，总时长约 {manifest['duration_sec']} 秒。目录：{folder}",
        "dir": str(folder),
    }
