"""AI 封面图：VideoStudio MOSS / Seedance + 入库到 data/local_uploads"""
from __future__ import annotations

import asyncio
from typing import Any, Dict

from fastapi import APIRouter, HTTPException
from loguru import logger

from api.routes.image_search_routes import api_import_remote_image
from api.schemas.request_models import GenerateCoverImageRequest, ImportRemoteImageRequest
from services.cover_image_generate import generate_cover_image
from services.cover_image_settings import public_cover_image_settings, save_cover_image_settings
from services.seedance_image_service import build_cover_prompt_from_content
from services.videostudio_moss_service import videostudio_health

router = APIRouter(prefix="/api", tags=["封面图"])


@router.get("/cover-image/settings")
def get_cover_image_settings():
    return {"success": True, **public_cover_image_settings()}


@router.put("/cover-image/settings")
def update_cover_image_settings(body: dict):
    try:
        settings = save_cover_image_settings(body or {})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "message": "封面生图配置已保存", **settings}


@router.post("/cover-image/settings/test")
async def test_cover_image_settings():
    result = await asyncio.to_thread(videostudio_health)
    if not result.get("success"):
        raise HTTPException(status_code=503, detail=result.get("error") or "连接失败")
    status = result.get("status") or {}
    msg = (
        f"已连接 VideoStudio（{result.get('url')}），"
        f"status={status.get('status')}, workflows_loaded={status.get('workflows_loaded')}"
    )
    return {"success": True, "message": msg, **result}


@router.post("/generate-cover-image")
async def api_generate_cover_image(body: GenerateCoverImageRequest) -> Dict[str, Any]:
    """
    根据正文（与可选标题）调用文生图 API，将结果下载到本地并返回与 /upload-local-image 一致的 image_path。
    优先使用系统配置中的 VideoStudio MOSS；可回退 Seedance/火山 Ark 环境变量。
    """
    custom = (body.prompt or "").strip()
    if custom:
        prompt = custom[:2000]
    else:
        prompt = build_cover_prompt_from_content(
            body.content or "",
            body.title or "",
            body.extra_hint or "",
        )

    logger.info(f"封面生图 prompt 长度={len(prompt)}")

    gen = await asyncio.to_thread(generate_cover_image, prompt)
    if not gen.get("success"):
        msg = gen.get("error") or "生图失败"
        raise HTTPException(status_code=503, detail=msg)

    if gen.get("image_path"):
        return {
            "success": True,
            "message": "图片已保存",
            "image_path": gen["image_path"],
            "prompt_used": prompt,
            "provider": gen.get("provider", "moss"),
            "job_id": gen.get("job_id"),
        }

    image_url = gen["image_url"]
    saved = await api_import_remote_image(
        ImportRemoteImageRequest(
            url=image_url,
            referer="https://ark.volces.com/",
        )
    )
    if isinstance(saved, dict):
        saved["prompt_used"] = prompt
        saved["source_url"] = image_url
        saved["provider"] = "seedance"
    return saved