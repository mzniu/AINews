"""Route cover generation to VideoStudio MOSS or Seedance."""
from __future__ import annotations

from typing import Any

from services.cover_image_settings import resolve_cover_provider
from services.seedance_image_service import generate_cover_image_url
from services.videostudio_moss_service import generate_moss_cover_image


def generate_cover_image(
    prompt: str,
    *,
    aspect_ratio: str = "",
    megapixels: float | None = None,
) -> dict[str, Any]:
    provider = resolve_cover_provider()
    if not provider:
        return {
            "success": False,
            "error": "未配置封面生图：请在「系统配置 → 封面生图」填写 VideoStudio API Key，或设置 SEEDANCE_API_KEY / ARK_API_KEY",
        }
    if provider == "moss":
        return generate_moss_cover_image(prompt, aspect_ratio=aspect_ratio, megapixels=megapixels)
    return generate_cover_image_url(prompt)