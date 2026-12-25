"""TikHub adapter for the documented WeChat Channels V2 endpoints."""
from __future__ import annotations

import logging
import time
from typing import Any

import httpx

from services.channel_radar.contracts import ProviderError, ProviderPage
from services.channel_radar.secret_store import get_provider_api_key

BASE_URL = "https://api.tikhub.io"
logger = logging.getLogger(__name__)


def _items(value: Any) -> list[dict[str, Any]] | None:
    if isinstance(value, list):
        rows = [item for item in value if isinstance(item, dict)]
        return rows if rows or not value else None
    if not isinstance(value, dict):
        return None
    for key in ("items", "videos", "list", "aweme_list", "object_list", "feeds"):
        candidate = value.get(key)
        if isinstance(candidate, list):
            return [item for item in candidate if isinstance(item, dict)]
    for key in ("data", "result", "payload", "content"):
        candidate = _items(value.get(key))
        if candidate is not None:
            return candidate
    return None


def _nested_shape(item: dict[str, Any]) -> dict[str, Any]:
    shape: dict[str, Any] = {}
    for key in (
        "jumpInfo", "jump_info", "author", "account", "metrics", "statistics",
        "media", "object_desc", "objectDesc",
    ):
        value = item.get(key)
        if isinstance(value, dict):
            shape[key] = {"type": "object", "keys": sorted(str(child) for child in value)[:40]}
            nested = value.get("extInfo") or value.get("ext_info")
            if isinstance(nested, dict):
                shape[f"{key}.extInfo"] = {
                    "type": "object",
                    "keys": sorted(str(child) for child in nested)[:40],
                }
            elif nested is not None:
                shape[f"{key}.extInfo"] = {"type": type(nested).__name__}
        elif value is not None:
            shape[key] = {"type": type(value).__name__}
    return shape


class TikHubProvider:
    provider_id = "tikhub"

    def __init__(self, *, timeout: float = 30) -> None:
        token = get_provider_api_key("tikhub")
        if not token:
            raise ProviderError("credential_missing", "尚未配置 TikHub API Key")
        self._client = httpx.Client(
            base_url=BASE_URL,
            timeout=timeout,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )

    def close(self) -> None:
        self._client.close()

    def _post(self, path: str, payload: dict[str, Any], *, allow_single: bool = False) -> ProviderPage:
        started = time.monotonic()
        safe_lengths = {
            f"{key}_length": len(str(payload[key]))
            for key in ("keyword", "username", "channel_id", "export_id", "object_nonce_id")
            if payload.get(key) is not None
        }
        logger.info(
            "TikHub request started endpoint=%s payload_fields=%s value_lengths=%s",
            path,
            sorted(payload),
            safe_lengths,
        )
        try:
            response = self._client.post(path, json=payload)
        except httpx.TimeoutException as exc:
            logger.warning(
                "TikHub request timed out endpoint=%s elapsed_ms=%d",
                path,
                int((time.monotonic() - started) * 1000),
            )
            raise ProviderError("timeout", "TikHub 请求超时，费用状态待确认") from exc
        except httpx.HTTPError as exc:
            logger.warning(
                "TikHub network request failed endpoint=%s error_type=%s elapsed_ms=%d",
                path,
                type(exc).__name__,
                int((time.monotonic() - started) * 1000),
            )
            raise ProviderError("network_error", "TikHub 网络请求失败，费用状态待确认") from exc
        try:
            body = response.json()
        except ValueError as exc:
            logger.warning(
                "TikHub returned invalid JSON endpoint=%s http_status=%s content_type=%s body_bytes=%s",
                path,
                response.status_code,
                response.headers.get("content-type"),
                len(response.content),
            )
            raise ProviderError(
                "invalid_json",
                "TikHub 返回格式无法识别，费用状态待确认",
                http_status=response.status_code,
            ) from exc
        if not isinstance(body, dict):
            logger.warning(
                "TikHub returned unexpected JSON type endpoint=%s http_status=%s body_type=%s",
                path,
                response.status_code,
                type(body).__name__,
            )
            raise ProviderError(
                "invalid_response", "TikHub 返回格式无法识别", http_status=response.status_code
            )
        code = body.get("code")
        if response.status_code >= 400 or (code not in (None, 0, "0", 200, "200", "success")):
            message = str(body.get("message") or body.get("msg") or "TikHub 请求失败")[:400]
            logger.warning(
                "TikHub request returned error endpoint=%s http_status=%s provider_code=%s top_level_keys=%s elapsed_ms=%d",
                path,
                response.status_code,
                str(code)[:80] if code is not None else None,
                sorted(str(key) for key in body)[:40],
                int((time.monotonic() - started) * 1000),
            )
            raise ProviderError(
                f"tikhub_{code or response.status_code}",
                message,
                http_status=response.status_code,
                charged=None,
            )
        data = body.get("data", body)
        rows = _items(data)
        if rows is None and allow_single and isinstance(data, dict):
            rows = [data]
        if rows is None:
            data_keys = sorted(str(key) for key in data)[:40] if isinstance(data, dict) else []
            logger.warning(
                "TikHub response had no recognized item list endpoint=%s http_status=%s top_level_keys=%s data_type=%s data_keys=%s elapsed_ms=%d",
                path,
                response.status_code,
                sorted(str(key) for key in body)[:40],
                type(data).__name__,
                data_keys,
                int((time.monotonic() - started) * 1000),
            )
            raise ProviderError(
                "invalid_response",
                "TikHub 返回成功，但没有可识别的结果列表",
                http_status=response.status_code,
            )
        sample_items = [item for item in rows[:3] if isinstance(item, dict)]
        response_shape = {
            "top_level_keys": sorted(str(key) for key in body)[:40],
            "data_type": type(data).__name__,
            "data_keys": sorted(str(key) for key in data)[:40] if isinstance(data, dict) else [],
            "item_keys": sorted({str(key) for item in sample_items for key in item})[:80],
            "sample_nested_shapes": [_nested_shape(item) for item in sample_items],
            "item_count": len(rows),
        }
        logger.info(
            "TikHub response received endpoint=%s http_status=%s provider_code=%s elapsed_ms=%d response_shape=%s",
            path,
            response.status_code,
            str(code)[:80] if code is not None else None,
            int((time.monotonic() - started) * 1000),
            response_shape,
        )
        return ProviderPage(
            items=rows,
            http_status=response.status_code,
            charged=None,
            response_shape=response_shape,
        )

    def search_accounts(self, query: str) -> ProviderPage:
        raise ProviderError("unsupported", "TikHub 适配器尚未提供按名称搜索账号的能力")

    def search_videos(self, query: str, *, limit: int = 10) -> ProviderPage:
        return self._post(
            "/api/v1/wechat_search/v2/fetch_search_videos",
            # TikHub defaults to relevance. The radar is looking for breakout
            # candidates, so ask the upstream search endpoint for most-liked
            # results explicitly.
            {"keyword": query, "sort": "hot", "raw": False},
        )

    def fetch_video_detail(self, *, export_id: str, feed_nonce_id: str | None = None) -> ProviderPage:
        """Fetch one Channels result's detail using its short-lived search reference."""
        if not export_id:
            raise ProviderError("missing_detail_reference", "搜索结果缺少 TikHub exportId", charged=False)
        payload: dict[str, Any] = {"export_id": export_id, "raw": False}
        if feed_nonce_id:
            payload["object_nonce_id"] = feed_nonce_id
        return self._post(
            "/api/v1/wechat_channels/v2/fetch_video_detail",
            payload,
            allow_single=True,
        )

    def list_account_videos(self, account_ref: str, *, limit: int = 10) -> ProviderPage:
        return self._post(
            "/api/v1/wechat_channels/v2/fetch_user_videos",
            {"username": account_ref, "raw": False},
        )

    def resolve_channel_id(self, channel_id: str) -> ProviderPage:
        return self._post(
            "/api/v1/wechat_channels/v2/fetch_channel_id_to_username",
            {"channel_id": channel_id, "raw": False},
        )
