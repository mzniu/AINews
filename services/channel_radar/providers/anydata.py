"""AnyData adapter. Only normalized public metadata leaves this module."""
from __future__ import annotations

from typing import Any

import httpx

from services.channel_radar.contracts import ProviderError, ProviderPage
from services.channel_radar.secret_store import get_provider_api_key

BASE_URL = "https://api.getanydata.com/v1/wechat_channels"


def _amount(body: dict[str, Any]) -> float | None:
    value = ((body.get("meta") or {}).get("billing") or {}).get("amount")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class AnyDataProvider:
    provider_id = "anydata"

    def __init__(self, *, timeout: float = 25) -> None:
        token = get_provider_api_key("anydata")
        if not token:
            raise ProviderError("credential_missing", "尚未配置 AnyData API Key")
        self._client = httpx.Client(
            base_url=BASE_URL,
            timeout=timeout,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )

    def close(self) -> None:
        self._client.close()

    def _get(self, endpoint: str, params: dict[str, Any]) -> ProviderPage:
        try:
            response = self._client.get(endpoint, params=params)
        except httpx.TimeoutException as exc:
            raise ProviderError("timeout", "AnyData 请求超时，费用状态待确认") from exc
        except httpx.HTTPError as exc:
            raise ProviderError("network_error", "AnyData 网络请求失败，费用状态待确认") from exc

        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderError(
                "invalid_json",
                "AnyData 返回格式无法识别，费用状态待确认",
                http_status=response.status_code,
            ) from exc
        if not isinstance(body, dict):
            raise ProviderError("invalid_response", "AnyData 返回格式无法识别", http_status=response.status_code)

        charged = body.get("charged") if isinstance(body.get("charged"), bool) else None
        billed_amount = _amount(body)
        if response.status_code >= 400 or body.get("code") != "ok":
            code = str(body.get("code") or f"http_{response.status_code}")[:80]
            message = str(body.get("message") or "AnyData 请求失败")[:400]
            raise ProviderError(
                code,
                message,
                http_status=response.status_code,
                billed_amount=billed_amount,
                charged=charged,
            )

        data = body.get("data") or {}
        rows = data.get("items") if isinstance(data, dict) else None
        if rows is None and isinstance(data, dict) and isinstance(data.get("item"), dict):
            rows = [data["item"]]
        if not isinstance(rows, list):
            raise ProviderError(
                "invalid_response",
                "AnyData 返回成功，但没有可识别的结果列表",
                http_status=response.status_code,
                billed_amount=billed_amount,
                charged=charged,
            )
        meta = body.get("meta") if isinstance(body.get("meta"), dict) else {}
        raw_unavailable = meta.get("unavailable")
        unavailable: dict[str, str] = {}
        if isinstance(raw_unavailable, dict):
            for key, value in raw_unavailable.items():
                if isinstance(value, dict):
                    reason = value.get("reason") or value.get("code") or "not_returned"
                else:
                    reason = value or "not_returned"
                unavailable[str(key)] = str(reason)
        elif isinstance(raw_unavailable, list):
            for item in raw_unavailable:
                if isinstance(item, dict):
                    key = item.get("field") or item.get("path") or item.get("name")
                    reason = item.get("reason") or item.get("code") or "not_returned"
                    if key:
                        unavailable[str(key)] = str(reason)
                elif isinstance(item, str):
                    unavailable[item] = "not_returned"
        return ProviderPage(
            items=[row for row in rows if isinstance(row, dict)],
            http_status=response.status_code,
            billed_amount=billed_amount,
            charged=charged,
            currency=str((meta.get("billing") or {}).get("currency") or "USD"),
            unavailable_fields=unavailable,
        )

    def search_accounts(self, query: str) -> ProviderPage:
        return self._get("/users/search", {"query": query, "view": "compact"})

    def search_videos(self, query: str, *, limit: int = 10) -> ProviderPage:
        # The source returns one page of about ten items. No pagination is used in the pilot.
        return self._get("/videos/search", {"query": query, "sort": "latest", "view": "compact"})

    def list_account_videos(self, account_ref: str, *, limit: int = 15) -> ProviderPage:
        return self._get("/users/videos/list", {"id": account_ref, "view": "compact"})
