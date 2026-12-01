from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.viral_ref.analyze import build_blueprint
from services.viral_ref.script_analyze import build_script_blueprint, validate_script_text
from services.viral_ref.understand import enrich_blueprint
from services.viral_ref.paths import (
    ensure_job_dir,
    job_blueprint_path,
    job_meta_path,
    job_path,
    job_script_path,
    job_video_path,
    viral_ref_root,
)
from services.viral_ref.settings import load_viral_ref_settings
from services.viral_ref.share_card import attach_share_card
from src.utils.paths import path_relative_to_data, to_data_url_path

_JOB_ID_RE = re.compile(r"^[a-f0-9]{32}$")


class ConcurrentAnalyzeError(ValueError):
    def __init__(self) -> None:
        super().__init__("正在拆解")


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def valid_job_id(job_id: str) -> bool:
    return bool(_JOB_ID_RE.match(job_id or ""))


def _upload_limits() -> tuple[int, set[str]]:
    cfg = load_viral_ref_settings().get("upload") or {}
    max_bytes = int(cfg.get("max_bytes") or 200 * 1024 * 1024)
    exts = {str(x).lower() for x in (cfg.get("allowed_ext") or [".mp4", ".mov", ".webm", ".mkv"])}
    return max_bytes, exts


def _load_blueprint(job_id: str) -> dict[str, Any] | None:
    data = _read_json(job_blueprint_path(job_id))
    return data or None


def _source_kind(meta: dict[str, Any]) -> str:
    kind = str(meta.get("source_kind") or "").strip().lower()
    if kind in {"video", "script"}:
        return kind
    if meta.get("script_rel_path"):
        return "script"
    return "video"


def public_job_view(meta: dict[str, Any], *, include_blueprint: bool = False) -> dict[str, Any]:
    video_rel = meta.get("video_rel_path") or ""
    kind = _source_kind(meta)
    view = {
        "id": meta.get("id"),
        "title": meta.get("title") or "",
        "source_kind": kind,
        "source_platform": meta.get("source_platform") or "other",
        "status": meta.get("status") or "uploaded",
        "original_filename": meta.get("original_filename") or "",
        "created_at": meta.get("created_at"),
        "analyzed_at": meta.get("analyzed_at"),
        "blueprint_revision": int(meta.get("blueprint_revision") or 0),
        "duration_sec": meta.get("duration_sec"),
        "segment_count": meta.get("segment_count"),
        "video_url": to_data_url_path(video_rel) if video_rel else None,
        "error": meta.get("error"),
    }
    if include_blueprint:
        job_id = str(meta.get("id") or "")
        view["blueprint"] = _load_blueprint(job_id) if job_id else None
        script_path = job_script_path(job_id) if job_id else None
        if script_path and script_path.is_file():
            view["script_text"] = script_path.read_text(encoding="utf-8")
        else:
            view["script_text"] = None
    return view


def list_jobs(limit: int = 50) -> list[dict[str, Any]]:
    root = viral_ref_root()
    jobs: list[dict[str, Any]] = []
    for child in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not child.is_dir():
            continue
        meta = _read_json(child / "job.json")
        if meta:
            jobs.append(public_job_view(meta, include_blueprint=False))
        if len(jobs) >= limit:
            break
    return jobs


def get_job(job_id: str) -> dict[str, Any] | None:
    if not valid_job_id(job_id):
        return None
    meta = _read_json(job_meta_path(job_id))
    if not meta:
        return None
    return public_job_view(meta, include_blueprint=True)


def create_job_from_upload(
    *,
    filename: str,
    content: bytes,
    title: str | None = None,
    source_platform: str | None = None,
) -> dict[str, Any]:
    max_bytes, exts = _upload_limits()
    if len(content) > max_bytes:
        raise ValueError("视频超过 200MB 上限")
    ext = Path(filename or "").suffix.lower()
    if ext not in exts:
        raise ValueError("请上传 MP4 / MOV / WebM / MKV")

    job_id = uuid.uuid4().hex
    ensure_job_dir(job_id)
    video_path = job_video_path(job_id)
    video_path.write_bytes(content)

    rel = path_relative_to_data(video_path)

    meta = {
        "id": job_id,
        "title": (title or Path(filename).stem or "参考爆款").strip()[:120],
        "source_kind": "video",
        "source_platform": (source_platform or "other").strip()[:32],
        "status": "uploaded",
        "original_filename": Path(filename).name,
        "video_rel_path": rel.replace("\\", "/"),
        "created_at": _utc_now(),
        "analyzed_at": None,
        "blueprint_revision": 0,
        "duration_sec": None,
        "segment_count": None,
        "error": None,
    }
    _write_json(job_meta_path(job_id), meta)
    return public_job_view(meta, include_blueprint=False)


def create_job_from_script(
    *,
    text: str,
    title: str | None = None,
    source_platform: str | None = None,
) -> dict[str, Any]:
    cleaned = validate_script_text(text)
    job_id = uuid.uuid4().hex
    ensure_job_dir(job_id)
    script_path = job_script_path(job_id)
    script_path.write_text(cleaned, encoding="utf-8")
    rel = path_relative_to_data(script_path)
    first_line = cleaned.split("\n", 1)[0].strip()
    meta = {
        "id": job_id,
        "title": (title or first_line or "粘贴文案").strip()[:120],
        "source_kind": "script",
        "source_platform": (source_platform or "other").strip()[:32],
        "status": "uploaded",
        "original_filename": "source_script.txt",
        "script_rel_path": rel.replace("\\", "/"),
        "video_rel_path": None,
        "created_at": _utc_now(),
        "analyzed_at": None,
        "blueprint_revision": 0,
        "duration_sec": None,
        "segment_count": None,
        "error": None,
    }
    _write_json(job_meta_path(job_id), meta)
    return public_job_view(meta, include_blueprint=False)


def _analyze_video_blueprint(job_id: str) -> dict[str, Any]:
    video_path = job_video_path(job_id)
    if not video_path.is_file():
        raise ValueError("源视频文件缺失")
    blueprint = build_blueprint(video_path)
    try:
        blueprint = enrich_blueprint(video_path, blueprint)
    except Exception as exc:
        notes = list(blueprint.get("notes") or [])
        notes.append(f"语音/关键帧理解跳过：{exc}")
        blueprint = dict(blueprint)
        blueprint["notes"] = notes
    return blueprint


def _analyze_script_blueprint(job_id: str) -> dict[str, Any]:
    script_path = job_script_path(job_id)
    if not script_path.is_file():
        raise ValueError("源文案文件缺失")
    return build_script_blueprint(script_path.read_text(encoding="utf-8"))


def analyze_job(job_id: str) -> dict[str, Any]:
    if not valid_job_id(job_id):
        raise ValueError("任务不存在")
    meta_path = job_meta_path(job_id)
    meta = _read_json(meta_path)
    if not meta:
        raise ValueError("任务不存在")
    if meta.get("status") == "analyzing":
        raise ConcurrentAnalyzeError()

    meta["status"] = "analyzing"
    meta["error"] = None
    _write_json(meta_path, meta)

    try:
        if _source_kind(meta) == "script":
            blueprint = _analyze_script_blueprint(job_id)
        else:
            blueprint = _analyze_video_blueprint(job_id)
    except ValueError as exc:
        meta["status"] = "failed"
        meta["error"] = str(exc)
        _write_json(meta_path, meta)
        raise

    blueprint = attach_share_card(blueprint)
    _write_json(job_blueprint_path(job_id), blueprint)
    meta["status"] = "analyzed"
    meta["analyzed_at"] = _utc_now()
    meta["error"] = None
    meta["blueprint_revision"] = int(meta.get("blueprint_revision") or 0) + 1
    meta["duration_sec"] = blueprint.get("duration_sec")
    meta["segment_count"] = blueprint.get("segment_count")
    _write_json(meta_path, meta)
    return public_job_view(meta, include_blueprint=True)


def patch_job(
    job_id: str,
    *,
    title: str | None = None,
    source_platform: str | None = None,
    segments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if not valid_job_id(job_id):
        raise ValueError("任务不存在")
    meta_path = job_meta_path(job_id)
    meta = _read_json(meta_path)
    if not meta:
        raise ValueError("任务不存在")

    if title is not None:
        meta["title"] = title.strip()[:120] or meta.get("title") or "参考爆款"
    if source_platform is not None:
        meta["source_platform"] = source_platform.strip()[:32] or "other"

    if segments is not None:
        blueprint = _load_blueprint(job_id)
        if not blueprint:
            raise ValueError("尚未拆解，无法修改分镜")
        existing = list(blueprint.get("segments") or [])
        by_index = {int(s.get("index")): s for s in existing if s.get("index") is not None}
        for patch in segments:
            idx = patch.get("index")
            if idx is None or int(idx) not in by_index:
                raise ValueError("分镜序号无效")
            if patch.get("role"):
                by_index[int(idx)]["role"] = str(patch["role"])[:32]
        blueprint["segments"] = [by_index[i] for i in sorted(by_index)]
        _write_json(job_blueprint_path(job_id), blueprint)
        meta["blueprint_revision"] = int(meta.get("blueprint_revision") or 0) + 1

    _write_json(meta_path, meta)
    return public_job_view(meta, include_blueprint=True)


def delete_job(job_id: str) -> None:
    if not valid_job_id(job_id):
        raise ValueError("任务不存在")
    path = job_path(job_id)
    if not job_meta_path(job_id).is_file():
        raise ValueError("任务不存在")
    shutil.rmtree(path)
