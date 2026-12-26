from __future__ import annotations

import hashlib
import json
import threading
from contextlib import suppress
from functools import wraps
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from services.viral_ref.analyze import build_blueprint
from services.viral_ref.checkpoint import AnalysisCheckpoint, AnalysisStopped, discard_old_frames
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
from services.viral_ref.structure import ROLES, annotate, video_card
from services.viral_ref.style import describe, summarize
from src.utils.paths import path_relative_to_data, to_data_url_path

_SESSION = uuid.uuid4().hex
_lock = threading.RLock()
_worker = threading.Semaphore(1)


def _serialized(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)
    return wrapped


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
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    if data.get("status") == "analyzing" and data.get("worker") not in (None, _SESSION):
        data.update(status="failed", error="上次拆解中断，请重新拆解", progress="")
    return data


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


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
        "progress": meta.get("progress"),
        "size_bytes": meta.get("size_bytes"),
        "can_resume": False,
    }
    if include_blueprint:
        job_id = str(meta.get("id") or "")
        if kind == "video" and job_id and view["status"] != "analyzing":
            cached = AnalysisCheckpoint.read(job_path(job_id) / "checkpoint.json")
            key = cached.get("key")
            if isinstance(key, list) and len(key) >= 3 and key[2] == view["blueprint_revision"]:
                view["can_resume"] = True
                view["resume_vision"] = bool(cached.get("vision_requested"))
                view["resume_frames"] = len(cached["frames"])
                view["resume_described"] = len(cached["vision"])
        view["blueprint"] = _load_blueprint(job_id) if job_id else None
        if view["blueprint"] and "structure" not in view["blueprint"]:
            annotate(view["blueprint"])
        if view["blueprint"] and "style" not in view["blueprint"]:
            view["blueprint"]["style"] = summarize(view["blueprint"], job_path(job_id))
        if view["blueprint"]:
            view["style_notes"] = describe(view["blueprint"]["style"])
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


@_serialized
def get_job(job_id: str) -> dict[str, Any] | None:
    if not valid_job_id(job_id):
        return None
    meta = _read_json(job_meta_path(job_id))
    if not meta:
        return None
    return public_job_view(meta, include_blueprint=True)


@_serialized
def video_snapshot(job_id: str, revision: int) -> tuple[dict, str]:
    """Read the revision, analysis and original fingerprint under the same lock."""
    job = get_job(job_id)
    if not job or job["source_kind"] != "video" or job["status"] != "analyzed" or not job["blueprint"]:
        raise ValueError("请先完成视频拆解")
    if job["blueprint_revision"] != revision:
        raise ValueError("拆解版本已更新，请刷新后再选")
    return job, _read_json(job_meta_path(job_id)).get("sha256", "")


def _videos():
    for path in viral_ref_root().glob("*/job.json"):
        meta = _read_json(path)
        if valid_job_id(meta.get("id")) and _source_kind(meta) == "video":
            yield meta


def radar_references() -> dict[str, str]:
    return {key: meta["id"] for meta in _videos() for key in meta.get("radar_keys", [])}


@_serialized
def import_reference(path: Path, *, title: str, radar_key: str) -> dict:
    limit, _ = _upload_limits()
    if path.stat().st_size > limit:
        raise ValueError(f"参考视频超过 {limit // 1048576} MB，请先截取片段")
    with path.open("rb") as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    for meta in _videos():
        if meta.get("sha256") == digest.hexdigest() and job_video_path(meta["id"]).is_file():
            if radar_key not in meta.setdefault("radar_keys", []):
                meta["radar_keys"].append(radar_key)
                _write_json(job_meta_path(meta["id"]), meta)
            return public_job_view(meta)
    job_id = uuid.uuid4().hex
    root = ensure_job_dir(job_id)
    target = job_video_path(job_id)
    try:
        shutil.copyfile(path, target)
        meta = {
            "id": job_id, "title": title[:120] or "视频号参考片", "source_kind": "video",
            "source_platform": "channels", "status": "uploaded", "original_filename": "视频号下载.mp4",
            "created_at": _utc_now(), "video_rel_path": path_relative_to_data(target),
            "radar_keys": [radar_key], "sha256": digest.hexdigest(), "size_bytes": target.stat().st_size,
        }
        _write_json(job_meta_path(job_id), meta)
    except OSError:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return public_job_view(meta)


@_serialized
def create_job_from_upload(
    *,
    filename: str,
    content: bytes,
    title: str | None = None,
    source_platform: str | None = None,
    reuse: bool = False,
) -> dict[str, Any]:
    max_bytes, exts = _upload_limits()
    if len(content) > max_bytes:
        raise ValueError("视频超过 200MB 上限")
    ext = Path(filename or "").suffix.lower()
    if ext not in exts:
        raise ValueError("请上传 MP4 / MOV / WebM / MKV")

    fingerprint = hashlib.sha256(content).hexdigest()
    if reuse:
        for meta in _videos():
            if meta.get("sha256") == fingerprint and job_video_path(meta["id"]).is_file():
                return public_job_view(meta)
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
        "sha256": fingerprint,
        "size_bytes": len(content),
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


def _analyze_video_blueprint(job_id: str, *, local_only: bool, revision: int, resume: bool) -> dict[str, Any]:
    video_path = job_video_path(job_id)
    if not video_path.is_file():
        raise ValueError("源视频文件缺失")
    checkpoint = AnalysisCheckpoint(video_path, revision, lambda label: _progress(job_id, label), resume=resume)
    blueprint = build_blueprint(video_path, checkpoint=checkpoint)
    _progress(job_id, "识别本地语音" if local_only else "识别语音与关键帧")
    try:
        blueprint = enrich_blueprint(video_path, blueprint, local_only=local_only, checkpoint=checkpoint)
    except AnalysisStopped:
        raise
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


@_serialized
def _editable(job_id: str) -> dict:
    meta = _read_json(job_meta_path(job_id)) if valid_job_id(job_id) else {}
    if not meta:
        raise ValueError("任务不存在")
    if meta.get("status") == "analyzing":
        raise ConcurrentAnalyzeError()
    return meta


@_serialized
def reserve_job(job_id: str) -> dict:
    meta = _editable(job_id)
    meta.update(status="analyzing", error=None, worker=_SESSION, progress="排队中", cancelled=False)
    _write_json(job_meta_path(job_id), meta)
    return public_job_view(meta)


@_serialized
def cancel_job(job_id: str) -> dict:
    meta = _read_json(job_meta_path(job_id)) if valid_job_id(job_id) else {}
    if meta.get("status") != "analyzing":
        raise ValueError("任务未在拆解")
    meta.update(cancelled=True, progress="正在停止，等待当前步骤结束")
    _write_json(job_meta_path(job_id), meta)
    return public_job_view(meta)


@_serialized
def _progress(job_id: str, progress: str) -> dict:
    meta = _read_json(job_meta_path(job_id))
    if meta.get("cancelled"):
        raise AnalysisStopped("已停止拆解")
    meta["progress"] = progress
    _write_json(job_meta_path(job_id), meta)
    return meta


def _save_blueprint(job_id: str, bp: dict) -> None:
    annotate(bp)
    if "style" not in bp:
        bp["style"] = summarize(bp, job_path(job_id))
    _write_json(job_path(job_id) / "style.json", bp["style"])
    (job_path(job_id) / "VIDEO.md").write_text(video_card(bp), encoding="utf-8")
    _write_json(job_blueprint_path(job_id), bp)


def run_reserved(job_id: str, local_only: bool = True, resume: bool = True) -> dict:
    with _worker:
        try:
            meta = _progress(job_id, "分析结构与关键帧")
            if _source_kind(meta) == "script":
                blueprint = _analyze_script_blueprint(job_id)
            else:
                blueprint = _analyze_video_blueprint(
                    job_id, local_only=local_only, revision=int(meta.get("blueprint_revision") or 0), resume=resume,
                )
            blueprint = attach_share_card(blueprint)
            with _lock:
                meta = _progress(job_id, "保存结果")
                _save_blueprint(job_id, blueprint)
                meta.update(status="analyzed", analyzed_at=_utc_now(), error=None, progress="",
                            blueprint_revision=int(meta.get("blueprint_revision") or 0) + 1,
                            duration_sec=blueprint.get("duration_sec"), segment_count=blueprint.get("segment_count"))
                _write_json(job_meta_path(job_id), meta)
                if _source_kind(meta) == "video":
                    with suppress(OSError):
                        (job_path(job_id) / "checkpoint.json").unlink(missing_ok=True)
                        discard_old_frames(job_video_path(job_id), meta["blueprint_revision"])
                return public_job_view(meta, include_blueprint=True)
        except Exception as exc:
            with _lock:
                meta = _read_json(job_meta_path(job_id))
                message = str(exc) if isinstance(exc, ValueError) else "拆解失败，请检查视频和本机环境后重试"
                meta.update(status="analyzed" if _load_blueprint(job_id) else "failed", error=message, progress="")
                _write_json(job_meta_path(job_id), meta)
                return public_job_view(meta, include_blueprint=True)


def analyze_job(job_id: str) -> dict:
    reserve_job(job_id)
    result = run_reserved(job_id, local_only=False)
    if result["error"]:
        raise ValueError(result["error"])
    return result


@_serialized
def patch_job(
    job_id: str,
    *,
    title: str | None = None,
    source_platform: str | None = None,
    segments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    meta = _editable(job_id)
    meta_path = job_meta_path(job_id)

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
            if not isinstance(idx, int) or idx not in by_index:
                raise ValueError("分镜序号无效")
            if patch.get("role"):
                if not isinstance(patch["role"], str) or patch["role"] not in ROLES:
                    raise ValueError("分镜作用无效")
                by_index[int(idx)].update(role=patch["role"], reviewed=True)
        blueprint["segments"] = [by_index[i] for i in sorted(by_index)]
        _save_blueprint(job_id, blueprint)
        meta["blueprint_revision"] = int(meta.get("blueprint_revision") or 0) + 1

    _write_json(meta_path, meta)
    return public_job_view(meta, include_blueprint=True)


@_serialized
def delete_job(job_id: str) -> None:
    _editable(job_id)
    if not valid_job_id(job_id):
        raise ValueError("任务不存在")
    path = job_path(job_id)
    if not job_meta_path(job_id).is_file():
        raise ValueError("任务不存在")
    shutil.rmtree(path)
