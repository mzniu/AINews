"""TopHub node directory: fetch, cache, and stale fallback."""
from __future__ import annotations

import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from src.utils.paths import get_data_dir

_CACHE_FILENAME = "tophub_nodes.json"
_TTL_SECONDS = 24 * 60 * 60
# TopHub returns up to 100 nodes per page (was 20 in older API docs).
_PAGE_SIZE = 100
_REQUEST_TIMEOUT_SEC = (5, 15)
_WALL_CLOCK_SEC = 30
_MAX_PAGES = 80
_PARALLEL_BATCH = 8


class TophubAuthError(Exception):
    """Raised when the TopHub API key is missing or rejected."""


class TophubCatalogError(Exception):
    """Raised when the catalog cannot be fetched and no cache exists."""


@dataclass(frozen=True)
class TophubNodeCatalog:
    items: list[dict[str, Any]]
    stale: bool
    fetched_at: str


def _cache_path() -> Path:
    return get_data_dir() / "cache" / _CACHE_FILENAME


def _public_item(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "hashid": str(raw.get("hashid") or "").strip(),
        "name": str(raw.get("name") or "").strip(),
        "display": str(raw.get("display") or "").strip(),
        "domain": str(raw.get("domain") or "").strip(),
        "logo": str(raw.get("logo") or "").strip(),
    }


def _read_cache() -> dict[str, Any] | None:
    path = _cache_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None
    return data


def _write_cache(items: list[dict[str, Any]], fetched_at: str) -> None:
    path = _cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"fetched_at": fetched_at, "items": items}
    fd, tmp_name = tempfile.mkstemp(prefix="tophub_nodes_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _catalog_from_cache(cache: dict[str, Any], *, stale: bool) -> TophubNodeCatalog:
    items = [_public_item(row) for row in cache.get("items") or [] if isinstance(row, dict)]
    items = [row for row in items if row["hashid"]]
    return TophubNodeCatalog(
        items=items,
        stale=stale,
        fetched_at=str(cache.get("fetched_at") or ""),
    )


def _payload_error_message(payload: dict[str, Any]) -> str | None:
    error = payload.get("error")
    status = payload.get("status")
    if error is True or status in (100201, "100201"):
        return str(payload.get("msg") or "TopHub 返回错误").strip() or "TopHub 返回错误"
    return None


def _rows_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows = payload.get("data")
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _fetch_page(*, base: str, headers: dict[str, str], page: int) -> dict[str, Any]:
    response = requests.get(
        f"{base}/nodes",
        params={"p": page},
        headers=headers,
        timeout=_REQUEST_TIMEOUT_SEC,
    )
    response.raise_for_status()
    payload = response.json() or {}
    return payload if isinstance(payload, dict) else {}


def _append_unique(
    items: list[dict[str, Any]],
    seen: set[str],
    rows: list[dict[str, Any]],
) -> None:
    for raw in rows:
        item = _public_item(raw)
        hashid = item["hashid"]
        if not hashid or hashid in seen:
            continue
        seen.add(hashid)
        items.append(item)


def _consume_payload(
    payload: dict[str, Any],
    *,
    items: list[dict[str, Any]],
    seen: set[str],
) -> str:
    """Ingest one page. Return 'more', 'last', or 'empty'."""
    message = _payload_error_message(payload)
    if message:
        if items:
            return "empty"
        if payload.get("status") in (100201, "100201") or "授权" in message:
            raise TophubAuthError(message)
        raise TophubCatalogError(message)
    rows = _rows_from_payload(payload)
    if not rows:
        return "empty"
    _append_unique(items, seen, rows)
    if len(rows) < _PAGE_SIZE:
        return "last"
    return "more"


def _fetch_all_pages(*, access_key: str, api_base_url: str) -> list[dict[str, Any]]:
    base = str(api_base_url or "").rstrip("/")
    headers = {"Authorization": access_key}
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    deadline = time.monotonic() + _WALL_CLOCK_SEC

    def request_page(page: int) -> dict[str, Any]:
        return _fetch_page(base=base, headers=headers, page=page)

    try:
        first = request_page(1)
    except TophubAuthError:
        raise
    except Exception as exc:
        raise TophubCatalogError(str(exc) or "TopHub 目录拉取失败") from exc

    state = _consume_payload(first, items=items, seen=seen)
    if state != "more":
        return items

    page = 2
    while page <= _MAX_PAGES:
        if time.monotonic() >= deadline:
            return items
        batch_end = min(page + _PARALLEL_BATCH - 1, _MAX_PAGES)
        pages = list(range(page, batch_end + 1))
        results: dict[int, dict[str, Any] | Exception] = {}
        with ThreadPoolExecutor(max_workers=min(len(pages), _PARALLEL_BATCH)) as pool:
            futures = {pool.submit(request_page, number): number for number in pages}
            for future in as_completed(futures):
                number = futures[future]
                try:
                    results[number] = future.result()
                except Exception as exc:
                    results[number] = exc

        stop = False
        for number in pages:
            result = results.get(number)
            if isinstance(result, Exception):
                if items:
                    return items
                raise TophubCatalogError(str(result) or "TopHub 目录拉取失败") from result
            try:
                state = _consume_payload(result or {}, items=items, seen=seen)
            except (TophubAuthError, TophubCatalogError):
                if items:
                    return items
                raise
            if state != "more":
                stop = True
                break
        if stop:
            break
        page = batch_end + 1
    return items


def list_tophub_nodes(
    *,
    refresh: bool = False,
    access_key: str,
    api_base_url: str,
) -> TophubNodeCatalog:
    key = str(access_key or "").strip()
    if not key:
        raise TophubAuthError("TopHub API Key 未配置，请在系统配置或环境变量 TOPHUB_ACCESS_KEY 中设置")

    cached = _read_cache()
    if cached and not refresh:
        fetched_at = str(cached.get("fetched_at") or "")
        try:
            stamp = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
            age = datetime.now(timezone.utc) - stamp.astimezone(timezone.utc)
            if age.total_seconds() < _TTL_SECONDS:
                return _catalog_from_cache(cached, stale=False)
        except ValueError:
            pass

    try:
        items = _fetch_all_pages(access_key=key, api_base_url=api_base_url)
        if not items:
            raise TophubCatalogError("TopHub 目录为空")
        fetched_at = datetime.now(timezone.utc).isoformat()
        _write_cache(items, fetched_at)
        return TophubNodeCatalog(items=items, stale=False, fetched_at=fetched_at)
    except TophubAuthError:
        raise
    except Exception as exc:
        if cached:
            return _catalog_from_cache(cached, stale=True)
        raise TophubCatalogError(str(exc) or "TopHub 目录拉取失败") from exc
