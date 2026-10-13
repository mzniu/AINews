"""新智元秒追 adapter: feed.json + interactions heat."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from urllib.parse import parse_qsl, urljoin, urlparse

from services.ingestion.adapters.base import ArticleDetail, ArticleRef
from services.ingestion.http_client import get_text
from services.ingestion.url_utils import canonicalize_url
from src.utils.config import Config

_KEYWORDS = ["AI", "人工智能", "新智元"]
_ITEM_PATH = "/asi-item.html"


class AieraAsiAdapter:
    adapter_id = "aiera_asi"

    def __init__(
        self,
        source_id: str,
        base_url: str,
        list_referer: str | None = None,
        **_: object,
    ) -> None:
        self.source_id = source_id
        self.base_url = (base_url or "https://aiera.com.cn").rstrip("/")
        self.list_referer = list_referer or f"{self.base_url}/feed.json"
        self._feed_cache: dict[str, Any] | None = None

    def _headers(self, *, accept: str = "application/json") -> dict[str, str]:
        return {
            "User-Agent": Config.USER_AGENT,
            "Referer": self.list_referer,
            "Accept": accept,
        }

    def discover_list(self, list_url: str) -> list[ArticleRef]:
        feed = self.fetch_feed(list_url or f"{self.base_url}/feed.json")
        item_ids = [str(key) for key, raw in feed.items() if isinstance(raw, dict) and str(raw.get("t") or "").strip()]
        heats = self._fetch_heats(item_ids)
        return self.parse_feed(feed, heats=heats)

    def fetch_feed(self, list_url: str | None = None) -> dict[str, Any]:
        if self._feed_cache is not None:
            return self._feed_cache
        url = (list_url or f"{self.base_url}/feed.json").strip() or f"{self.base_url}/feed.json"
        payload = json.loads(get_text(url, headers=self._headers()))
        if not isinstance(payload, dict):
            raise RuntimeError("秒追 feed.json 返回异常")
        self._feed_cache = payload
        return payload

    def parse_feed(
        self,
        feed: dict[str, Any],
        *,
        heats: dict[str, int | None] | None = None,
    ) -> list[ArticleRef]:
        heat_map = heats or {}
        rows: list[tuple[datetime | None, ArticleRef]] = []
        for item_id, raw in feed.items():
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("t") or "").strip()
            if not title:
                continue
            published_at = _parse_published_at(raw)
            summary_parts = raw.get("d") if isinstance(raw.get("d"), list) else []
            summary = "\n".join(str(part).strip() for part in summary_parts if str(part).strip()) or None
            content_text, content_html, images = _render_body(raw, summary_parts, self.base_url)
            view_count = heat_map.get(str(item_id))
            url = canonicalize_url(f"{self.base_url}{_ITEM_PATH}?id={item_id}")
            rows.append(
                (
                    published_at,
                    ArticleRef(
                        url=url,
                        title=title,
                        summary=summary,
                        published_at=published_at,
                        theme="AI",
                        keywords=list(_KEYWORDS),
                        cover_image_url=images[0] if images else None,
                        view_count=view_count,
                        extra={
                            "item_id": str(item_id),
                            "content_text": content_text,
                            "content_html": content_html,
                            "images": images,
                            "view_count": view_count,
                        },
                    ),
                )
            )
        rows.sort(key=lambda pair: pair[0] or datetime.min, reverse=True)
        return [ref for _, ref in rows]

    def fetch_detail(self, ref: ArticleRef) -> ArticleDetail:
        extra = ref.extra or {}
        if extra.get("content_text") is not None or extra.get("images"):
            return self._detail_from_ref(ref)
        item_id = str(extra.get("item_id") or _item_id_from_url(ref.url) or "").strip()
        if not item_id:
            raise RuntimeError("秒追条目缺少 id")
        feed = self.fetch_feed()
        raw = feed.get(item_id)
        if not isinstance(raw, dict):
            raise RuntimeError(f"秒追 feed 中找不到条目 {item_id}")
        heats = self._fetch_heats([item_id])
        parsed = self.parse_feed({item_id: raw}, heats=heats)
        if not parsed:
            raise RuntimeError(f"秒追条目无法解析 {item_id}")
        return self._detail_from_ref(parsed[0])

    def _detail_from_ref(self, ref: ArticleRef) -> ArticleDetail:
        extra = ref.extra or {}
        images = [str(url) for url in (extra.get("images") or []) if url]
        content_text = str(extra.get("content_text") or ref.summary or "")
        view_count = extra.get("view_count")
        if view_count is None:
            view_count = ref.view_count
        return ArticleDetail(
            url=canonicalize_url(ref.url),
            title=ref.title,
            content_text=content_text,
            content_html=str(extra.get("content_html") or "") or None,
            summary=ref.summary,
            published_at=ref.published_at,
            theme=ref.theme or "AI",
            keywords=list(ref.keywords or _KEYWORDS),
            images=images,
            cover_image_url=ref.cover_image_url or (images[0] if images else None),
            view_count=int(view_count) if view_count is not None else None,
        )

    def _fetch_heats(self, item_ids: list[str]) -> dict[str, int | None]:
        if not item_ids:
            return {}
        ids = ",".join(f"asi:{item_id}" for item_id in item_ids)
        url = f"{self.base_url}/wp-json/aiera/v1/interactions?ids={ids}"
        try:
            payload = json.loads(get_text(url, headers=self._headers()))
        except Exception:
            return {item_id: None for item_id in item_ids}
        if not isinstance(payload, dict):
            return {item_id: None for item_id in item_ids}
        heats: dict[str, int | None] = {}
        for item_id in item_ids:
            row = payload.get(f"asi:{item_id}")
            heat = row.get("heat") if isinstance(row, dict) else None
            try:
                heats[item_id] = int(heat) if heat is not None else None
            except (TypeError, ValueError):
                heats[item_id] = None
        return heats


def _item_id_from_url(url: str) -> str | None:
    parsed = urlparse(url or "")
    pairs = dict(parse_qsl(parsed.query, keep_blank_values=True))
    item_id = str(pairs.get("id") or "").strip()
    return item_id or None


def _parse_published_at(raw: dict[str, Any]) -> datetime | None:
    ymd = str(raw.get("ymd") or "").strip()
    hm = str(raw.get("hm") or "").strip() or "00:00"
    if not ymd:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(f"{ymd} {hm}", fmt)
        except ValueError:
            continue
    try:
        return datetime.strptime(ymd, "%Y-%m-%d")
    except ValueError:
        return None


def _abs_url(base_url: str, href: str) -> str:
    src = str(href or "").strip()
    if not src:
        return ""
    if src.startswith("//"):
        return "https:" + src
    if src.startswith("http://") or src.startswith("https://"):
        return src
    return urljoin(base_url.rstrip("/") + "/", src.lstrip("/"))


def _render_body(raw: dict[str, Any], summary_parts: list[Any], base_url: str) -> tuple[str, str, list[str]]:
    blocks = raw.get("b") if isinstance(raw.get("b"), list) else []
    if not blocks:
        text = "\n".join(str(part).strip() for part in summary_parts if str(part).strip())
        return text, "", []
    texts: list[str] = []
    html_parts: list[str] = []
    images: list[str] = []
    seen: set[str] = set()
    for block in blocks:
        if not isinstance(block, list) or len(block) < 2:
            continue
        kind = str(block[0] or "").strip().lower()
        payload = block[1]
        if kind == "i":
            image_url = _abs_url(base_url, str(payload or ""))
            if image_url and image_url not in seen:
                seen.add(image_url)
                images.append(image_url)
            continue
        text = str(payload or "").strip()
        if not text:
            continue
        texts.append(text)
        tag = "h3" if kind == "h" else "p"
        html_parts.append(f"<{tag}>{text}</{tag}>")
    return "\n".join(texts), "".join(html_parts), images
