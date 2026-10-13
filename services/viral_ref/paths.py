from __future__ import annotations

from pathlib import Path

from src.utils.paths import get_data_dir


def viral_ref_root() -> Path:
    root = get_data_dir() / "viral_ref" / "jobs"
    root.mkdir(parents=True, exist_ok=True)
    return root


def job_path(job_id: str) -> Path:
    return viral_ref_root() / job_id


def ensure_job_dir(job_id: str) -> Path:
    path = job_path(job_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def job_meta_path(job_id: str) -> Path:
    return job_path(job_id) / "job.json"


def job_video_path(job_id: str) -> Path:
    return job_path(job_id) / "source.mp4"


def job_script_path(job_id: str) -> Path:
    return job_path(job_id) / "source_script.txt"


def job_blueprint_path(job_id: str) -> Path:
    return job_path(job_id) / "blueprint.json"
