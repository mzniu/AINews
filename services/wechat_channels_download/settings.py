"""Environment-backed settings for the WeChat Channels download API."""
from __future__ import annotations

import os
from functools import lru_cache

from src.utils.config import Config

SHARE_URL_PREFIX = "https://weixin.qq.com/sph/"

DEFAULT_TIKHUB_BASE = "https://api.tikhub.io"
KEYSTREAM_SIZE = 131072


@lru_cache(maxsize=1)
def get_service_api_keys() -> frozenset[str]:
    raw = (os.getenv("WECHAT_CHANNELS_DOWNLOAD_API_KEYS") or "").strip()
    if not raw:
        single = (os.getenv("WECHAT_CHANNELS_DOWNLOAD_API_KEY") or "").strip()
        if single:
            return frozenset({single})
        return frozenset()
    keys = {part.strip() for part in raw.split(",") if part.strip()}
    return frozenset(keys)


def get_tikhub_api_key() -> str:
    return (os.getenv("TIKHUB_API_KEY") or os.getenv("WECHAT_CHANNELS_TIKHUB_API_KEY") or "").strip()


def get_tikhub_base_url() -> str:
    return (os.getenv("TIKHUB_BASE_URL") or DEFAULT_TIKHUB_BASE).rstrip("/")


def get_keystream_api_base() -> str:
    return (os.getenv("WECHAT_CHANNELS_KEYSTREAM_API_URL") or "").rstrip("/")


def get_cache_dir():
    path = Config.DATA_DIR / "wechat_channels_download"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_download_link_ttl_seconds() -> int:
    try:
        return max(60, int(os.getenv("WECHAT_CHANNELS_DOWNLOAD_LINK_TTL", "3600")))
    except ValueError:
        return 3600


def get_cache_ttl_seconds() -> int:
    try:
        return max(300, int(os.getenv("WECHAT_CHANNELS_CACHE_TTL", "86400")))
    except ValueError:
        return 86400


def get_signing_secret() -> str:
    secret = (os.getenv("WECHAT_CHANNELS_DOWNLOAD_SIGNING_SECRET") or "").strip()
    if secret:
        return secret
    keys = get_service_api_keys()
    if keys:
        return next(iter(keys))
    return "ainews-wechat-channels-download-dev-only"
