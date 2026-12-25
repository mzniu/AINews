"""Platform capability helpers from publishing_platforms.yaml."""
from __future__ import annotations

from typing import Any

from services.publishing.registry import PlatformNotFoundError, get_platform_config


def get_capabilities(
    platform_id: str,
    *,
    platform_config: dict[str, Any] | None = None,
) -> dict:
    if platform_config is None:
        try:
            platform_config = get_platform_config(platform_id)
        except PlatformNotFoundError:
            return {}
    return dict(platform_config.get("capabilities") or {})


def can_account_login(
    platform_id: str,
    *,
    platform_config: dict[str, Any] | None = None,
) -> bool:
    return bool(
        get_capabilities(platform_id, platform_config=platform_config).get("account_login")
    )


def can_video_publish(platform_id: str) -> bool:
    return bool(get_capabilities(platform_id).get("video_publish"))


def can_post_first_comment(platform_id: str) -> bool:
    return bool(get_capabilities(platform_id).get("first_comment"))


def get_platform_limits(platform_id: str) -> dict:
    try:
        cfg = get_platform_config(platform_id)
    except PlatformNotFoundError:
        return {}
    return dict(cfg.get("limits") or {})
