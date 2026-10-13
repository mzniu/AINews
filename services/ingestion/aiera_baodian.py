"""Parse and fetch 新智元 ASI 爆点榜 (homepage `var BOARD = [...]`)."""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlparse

from services.ingestion.http_client import get_text
from src.utils.config import Config

_BOARD_ASSIGN = re.compile(r"var\s+BOARD\s*=")
_DEFAULT_LIST_URL = "https://aiera.com.cn/"


def _extract_board_array_text(html: str) -> str:
    match = _BOARD_ASSIGN.search(html)
    if not match:
        raise ValueError("BOARD 数组未找到")
    index = match.end()
    while index < len(html) and html[index].isspace():
        index += 1
    if index >= len(html) or html[index] != "[":
        raise ValueError("BOARD 数组未找到")
    depth = 0
    in_str = False
    escape = False
    quote = ""
    for cursor in range(index, len(html)):
        char = html[cursor]
        if in_str:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == quote:
                in_str = False
            continue
        if char in "\"'":
            in_str = True
            quote = char
            continue
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return html[index : cursor + 1]
    raise ValueError("BOARD 数组未找到")


def parse_aiera_board_html(html: str) -> list[dict[str, Any]]:
    from services.ingestion.hot_radar_service import parse_chinese_heat

    payload = json.loads(_extract_board_array_text(html))
    if not isinstance(payload, list):
        raise ValueError("BOARD 数组未找到")
    items: list[dict[str, Any]] = []
    for index, raw in enumerate(payload, start=1):
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("t") or "").strip()
        if not title:
            continue
        quote = raw.get("q") if isinstance(raw.get("q"), dict) else {}
        url = str((quote or {}).get("u") or "").strip()
        heat_label = str(raw.get("rd") or "").strip() or None
        external_id = None
        if url:
            tail = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
            external_id = tail or None
        items.append(
            {
                "rank": index,
                "title": title,
                "url": url,
                "heat_label": heat_label,
                "heat_value": parse_chinese_heat(heat_label),
                "external_id": external_id,
            }
        )
    return items


def fetch_aiera_baodian_items(*, list_url: str | None = None, config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    del config
    url = (list_url or _DEFAULT_LIST_URL).strip() or _DEFAULT_LIST_URL
    html = get_text(url, headers={"User-Agent": Config.USER_AGENT})
    return parse_aiera_board_html(html)
