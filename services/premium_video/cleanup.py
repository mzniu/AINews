"""Remove one premium job and the files that belong only to it."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from sqlalchemy.orm import Session

from src.db.models.premium_video import PremiumVideoJob, PremiumVideoMessage


def delete_job(session: Session, job: PremiumVideoJob) -> None:
    """Stop a preview, delete this job's files, then drop the job row."""
    job_id = str(job.id)
    try:
        from services.premium_video.remotion_studio import stop_studio

        stop_studio(job_id)
    except Exception:
        pass
    from services.premium_video.qa import reserved_cuts

    _remove_job_files(job, reserved_cuts(session, job_id))
    session.query(PremiumVideoMessage).filter_by(job_id=job_id).delete()
    session.delete(job)


def _remove_job_files(job: PremiumVideoJob, reserved: set[Path] | None = None) -> None:
    from src.utils.paths import get_data_dir

    job_id = str(job.id)
    data = get_data_dir()
    _remove_remotion_project(data / "premium-remotion" / job_id)
    video = data / "premium-videos" / f"{job_id}.mp4"
    reserved = reserved or set()
    if video.resolve() not in reserved:
        video.unlink(missing_ok=True)
    video_root = (data / "premium-videos").resolve()
    versions = video_root / job_id / "cuts"
    if versions.resolve() == versions and versions.is_dir():
        for path in versions.glob("*.mp4"):
            if path.stem.isdecimal() and path.resolve() not in reserved:
                path.unlink(missing_ok=True)
    for folder in ("avatar", "cutaways", "remake"):
        media = video_root / job_id / folder
        if media.resolve() == media:
            _remove_tree(media)
    if not job.video_path or Path(job.video_path).resolve() not in reserved:
        _remove_if_inside(job.video_path, data)
    _remove_timeline_media(job)
    _remove_tree(_director_dir(job_id))
    temp = Path(tempfile.gettempdir())
    for child in temp.glob(f"premium-{job_id}-*"):
        _remove_tree(child)


def _remove_remotion_project(root: Path) -> None:
    """Drop the job project without following the shared node_modules junction."""
    link = root / "project" / "node_modules"
    if _is_reparse(link):
        _detach_link(link)
    _remove_tree(root)


def _remove_timeline_media(job: PremiumVideoJob) -> None:
    import json

    try:
        timeline = json.loads(job.timeline_json or "{}")
    except json.JSONDecodeError:
        return
    for line in timeline.get("lines") or []:
        if not isinstance(line, dict):
            continue
        for key in ("audio_path", "avatar_path"):
            _remove_temp_output(str(line.get(key) or ""))


def _remove_temp_output(raw: str) -> None:
    text = raw.strip()
    if not text:
        return
    path = Path(text)
    if not path.is_file():
        return
    temp = Path(tempfile.gettempdir()).resolve()
    parent = path.parent.resolve()
    try:
        parent.relative_to(temp)
    except ValueError:
        return
    if parent == temp:
        path.unlink(missing_ok=True)
        return
    if parent.parent == temp:
        _remove_tree(parent)
        return
    path.unlink(missing_ok=True)


def _remove_if_inside(raw: str, root: Path) -> None:
    text = str(raw or "").strip()
    if not text:
        return
    path = Path(text)
    if not path.is_file():
        return
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return
    path.unlink(missing_ok=True)


def _director_dir(job_id: str) -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / ".local" / "share")
    return Path(appdata) / "AINews" / "premium-director" / job_id


def _is_reparse(path: Path) -> bool:
    if path.is_symlink():
        return True
    if os.name != "nt" or not path.exists():
        return False
    attrs = getattr(path.lstat(), "st_file_attributes", 0)
    return bool(attrs & 0x400)


def _detach_link(path: Path) -> None:
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "rmdir", str(path)], check=False)
        return
    if path.is_symlink() or path.exists():
        path.unlink()


def _remove_tree(path: Path) -> None:
    if path.is_symlink():
        path.unlink(missing_ok=True)
        return
    if not path.exists():
        return
    shutil.rmtree(path, ignore_errors=True)
