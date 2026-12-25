"""华尔街见闻 adapter（官方 information-flow + articles API）。"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, List
from bs4 import BeautifulSoup

from services.ingestion.adapters.base import ArticleDetail, ArticleRef
from services.ingestion.http_client import get_text
from services.ingestion.url_utils import canonicalize_url
from src.utils.config import Config

_ARTICLE_ID_RE = re.compile(r"/articles/(\d+)")
_DEFAULT_API_BASE = "https://api-one.wallstcn.com/apiv1"
_DEFAULT_KEYWORDS = ["宏观", "财经", "华尔街见闻"]
_SKIP_IMAGE = ("data:", "1x1", "pixel", "emoji", ".svg")


class WallstreetcnNewsAdapter:
    adapter_id = "wallstreetcn_news"

    def __init__(
        self,
        source_id: str,
        base_url: str,
        list_referer: str | None = None,
        **kwargs: object,
    ) -> None:
        self.source_id = source_id
        self.base_url = (base_url or "https://wallstreetcn.com").rstrip("/")
        self.api_base = str(kwargs.get("api_base_url") or _DEFAULT_API_BASE).rstrip("/")
        self.list_referer = list_referer or f"{self.base_url}/"

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": Config.USER_AGENT,
            "Referer": self.list_referer,
            "Accept": "application/json",
        }

    def discover_list(self, list_url: str) -> List[ArticleRef]:
        raw = get_text(list_url, headers=self._headers())
        payload = json.loads(raw)
        return self.parse_list_payload(payload)

    def parse_list_payload(self, payload: dict[str, Any]) -> List[ArticleRef]:
        data = payload.get("data") if isinstance(payload, dict) else None
        rows = (data or {}).get("items") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            return []
        items: List[ArticleRef] = []
        seen: set[str] = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            if row.get("resource_type") not in (None, "article"):
                continue
            resource = row.get("resource")
            if not isinstance(resource, dict):
                continue
            if resource.get("type") == "live" or resource.get("resource_type") == "ad":
                continue
            article_id = resource.get("id")
            uri = (resource.get("uri") or "").strip()
            if article_id is None and uri:
                match = _ARTICLE_ID_RE.search(uri)
                if match:
                    article_id = int(match.group(1))
            if article_id is None:
                continue
            if resource.get("is_priced") or "/member/" in uri:
                continue
            title = (resource.get("title") or "").strip()
            if not title:
                continue
            if not uri:
                uri = f"{self.base_url}/articles/{article_id}"
            url = canonicalize_url(uri)
            if url in seen:
                continue
            seen.add(url)
            summary = (resource.get("content_short") or "").strip() or None
            author = (resource.get("author") or {}).get("display_name")
            cover = None
            image = resource.get("image")
            if isinstance(image, dict) and image.get("uri"):
                cover = str(image["uri"])
            published = _unix_to_dt(resource.get("display_time"))
            extra: dict[str, Any] = {"wallstreetcn_id": article_id}
            if author:
                extra["author"] = author
            items.append(
                ArticleRef(
                    url=url,
                    title=title,
                    summary=summary,
                    published_at=published,
                    theme="宏观财经",
                    keywords=list(_DEFAULT_KEYWORDS),
                    cover_image_url=cover,
                    extra=extra,
                )
            )
        return items

    def fetch_detail(self, ref: ArticleRef) -> ArticleDetail:
        article_id = _article_id_from_ref(ref)
        url = f"{self.api_base}/content/articles/{article_id}?extract=0"
        raw = get_text(url, headers=self._headers())
        payload = json.loads(raw)
        return self.parse_detail_payload(payload, ref_url=ref.url)

    def parse_detail_payload(
        self,
        payload: dict[str, Any],
        *,
        ref_url: str,
    ) -> ArticleDetail:
        if payload.get("code") not in (20000, 200, None):
            raise RuntimeError(payload.get("message") or "华尔街见闻文章 API 失败")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise RuntimeError("华尔街见闻文章数据缺失")
        if data.get("is_priced") or data.get("is_need_pay"):
            raise RuntimeError("paywalled: 付费文章跳过")
        title = (data.get("title") or "").strip()
        if not title:
            raise RuntimeError("华尔街见闻文章无标题")
        content_html = data.get("content") or ""
        content_text, images = _html_to_text_and_images(str(content_html))
        if len(content_text.strip()) < 80:
            short = (data.get("content_short") or "").strip()
            if short:
                content_text = short
            else:
                raise RuntimeError("华尔街见闻正文过短")
        author = (data.get("author") or {}).get("display_name")
        summary = (data.get("content_short") or "").strip() or None
        published = _unix_to_dt(data.get("display_time"))
        cover = None
        image = data.get("image")
        if isinstance(image, dict) and image.get("uri"):
            cover = str(image["uri"])
        pageviews = data.get("pageviews")
        view_count = int(pageviews) if isinstance(pageviews, (int, float)) else None
        article_url = ref_url
        aid = data.get("id")
        if aid:
            article_url = canonicalize_url(f"{self.base_url}/articles/{aid}")
        return ArticleDetail(
            url=article_url,
            title=title,
            content_text=content_text,
            content_html=content_html or None,
            summary=summary,
            author=author,
            published_at=published,
            theme="宏观财经",
            keywords=list(_DEFAULT_KEYWORDS),
            images=images,
            cover_image_url=cover,
            view_count=view_count,
        )


def _article_id_from_ref(ref: ArticleRef) -> int:
    extra_id = ref.extra.get("wallstreetcn_id") if ref.extra else None
    if extra_id is not None:
        return int(extra_id)
    match = _ARTICLE_ID_RE.search(ref.url)
    if not match:
        raise RuntimeError(f"无法解析华尔街见闻文章 ID: {ref.url}")
    return int(match.group(1))


def _unix_to_dt(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        ts = int(value)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def _html_to_text_and_images(html: str) -> tuple[str, list[str]]:
    if not html.strip():
        return "", []
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.select("script, style"):
        tag.decompose()
    images: list[str] = []
    for img in soup.find_all("img"):
        src = (img.get("src") or "").strip()
        if not src or any(marker in src.lower() for marker in _SKIP_IMAGE):
            continue
        if src.startswith("//"):
            src = "https:" + src
        images.append(src)
    text = soup.get_text("\n", strip=True)
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(lines), images
