"""VideoStudio MOSS text-to-image (moss_image_v1). See https://videostudio.alading.tech/api"""
from __future__ import annotations

import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import requests
from loguru import logger

from services.cover_image_settings import load_merged_cover_image_config, resolve_videostudio_api_key
from services.videostudio_client import VideoStudioClient, VideoStudioError, normalize_base_url


def _v1_url(cfg: dict[str, Any], suffix: str) -> str:
    block = cfg.get("videostudio") if isinstance(cfg.get("videostudio"), dict) else {}
    base = str(block.get("api_base") or "https://videostudio.alading.tech/api").strip()
    root = normalize_base_url(base)
    path = suffix if suffix.startswith("/") else f"/{suffix}"
    if not path.startswith("/v1/"):
        path = f"/v1{path}" if path.startswith("/") else f"/v1/{path}"
    return f"{root}{path}"


def _headers(api_key: str) -> dict[str, str]:
    return {"X-API-Key": api_key, "Content-Type": "application/json", "Accept": "application/json"}


def videostudio_health() -> dict[str, Any]:
    cfg = load_merged_cover_image_config()
    key = resolve_videostudio_api_key(cfg)
    if not key:
        return {"success": False, "error": "未配置 VideoStudio API Key"}
    block = cfg.get("videostudio") if isinstance(cfg.get("videostudio"), dict) else {}
    base = str(block.get("api_base") or "https://videostudio.alading.tech/api").strip()
    try:
        client = VideoStudioClient(api_key=key, base_url=base, timeout=20)
        status = client.health()
        url = f"{client.base_url}/v1/health"
        return {"success": True, "status": status, "url": url}
    except VideoStudioError as exc:
        return {"success": False, "error": str(exc)}
    except requests.RequestException as exc:
        return {"success": False, "error": str(exc)}


def _save_png(content: bytes) -> str:
    if len(content) < 32:
        raise ValueError("下载的图片过小或为空")
    upload_dir = Path("data/local_uploads") / datetime.now().strftime("%Y%m%d")
    upload_dir.mkdir(parents=True, exist_ok=True)
    file_path = upload_dir / f"{uuid.uuid4()}.png"
    file_path.write_bytes(content)
    rel = str(file_path.relative_to(Path("."))).replace("\\", "/")
    return f"/{rel}"


def generate_moss_cover_image(
    prompt: str,
    *,
    aspect_ratio: str = "",
    megapixels: float | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Submit moss_image_v1, poll job, download PNG to local_uploads."""
    cfg = load_merged_cover_image_config()
    block = cfg.get("videostudio") if isinstance(cfg.get("videostudio"), dict) else {}
    api_key = resolve_videostudio_api_key(cfg)
    if not api_key:
        return {"success": False, "error": "未配置 VideoStudio API Key（系统配置 → 封面生图）"}

    prompt = (prompt or "").strip()
    if not prompt:
        return {"success": False, "error": "prompt 为空"}

    workflow = str(block.get("workflow") or "moss_image_v1").strip()
    ratio = (aspect_ratio or str(block.get("aspect_ratio") or "9:16 (Vertical)")).strip()
    mp = float(megapixels if megapixels is not None else block.get("megapixels") or 1.5)
    seed = int(block.get("seed") if block.get("seed") is not None else -1)
    poll = float(block.get("poll_interval_sec") or 2.0)
    job_timeout = float(timeout if timeout is not None else block.get("job_timeout_sec") or 180.0)

    submit_url = _v1_url(cfg, "/jobs")
    body = {
        "workflow": workflow,
        "params": {
            "4:text": prompt[:4000],
            "8:aspect_ratio": ratio,
            "8:megapixels": mp,
            "39:seed": seed,
        },
    }
    headers = _headers(api_key)
    try:
        r = requests.post(submit_url, headers=headers, json=body, timeout=60)
        data = r.json() if r.content else {}
        if not r.ok:
            return {"success": False, "error": f"提交任务失败 HTTP {r.status_code}: {data}"}
        job_id = str(data.get("job_id") or data.get("id") or "").strip()
        if not job_id:
            return {"success": False, "error": f"未返回 job_id: {data}"}
    except requests.RequestException as exc:
        logger.exception("MOSS 提交任务失败")
        return {"success": False, "error": str(exc)}

    deadline = time.monotonic() + job_timeout
    poll_url = _v1_url(cfg, f"/jobs/{job_id}")
    media_rel: str | None = None
    while time.monotonic() < deadline:
        try:
            pr = requests.get(poll_url, headers=headers, timeout=30)
            pdata = pr.json() if pr.content else {}
        except requests.RequestException as exc:
            return {"success": False, "error": f"轮询失败: {exc}"}
        if not pr.ok:
            return {"success": False, "error": f"轮询 HTTP {pr.status_code}: {pdata}"}
        status = str(pdata.get("status") or "").lower()
        if status == "done":
            media_rel = str(pdata.get("media_url") or "").strip()
            break
        if status == "failed":
            return {"success": False, "error": str(pdata.get("error") or "MOSS 任务失败")}
        time.sleep(max(0.5, poll))
    else:
        return {"success": False, "error": f"MOSS 任务超时（{int(job_timeout)}s）"}

    if not media_rel:
        return {"success": False, "error": "任务完成但没有 media_url"}

    if media_rel.startswith("http://") or media_rel.startswith("https://"):
        media_url = media_rel
    else:
        media_url = urljoin(_api_root(cfg) + "/", media_rel.lstrip("/"))

    try:
        mr = requests.get(media_url, headers={"X-API-Key": api_key, "Accept": "image/png,*/*"}, timeout=120)
        if not mr.ok:
            return {"success": False, "error": f"下载成片 HTTP {mr.status_code}"}
        image_path = _save_png(mr.content)
        return {
            "success": True,
            "image_path": image_path,
            "provider": "moss",
            "job_id": job_id,
            "media_url": media_url,
        }
    except (requests.RequestException, ValueError) as exc:
        return {"success": False, "error": str(exc)}