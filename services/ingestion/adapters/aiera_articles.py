"""新智元启示录 adapter: WordPress REST list + cached content."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urljoin, urlparse

from bs4 import BeautifulSoup

from services.ingestion.adapters.base import ArticleDetail, ArticleRef
from services.ingestion.http_client import get_text
from services.ingestion.url_utils import canonicalize_url
from src.utils.beijing_time import BEIJING_TZ
from src.utils.config import Config

_KEYWORDS = ["AI", "人工智能", "新智元"]
_POST_FIELDS = "id,date,date_gmt,link,slug,title,excerpt,content,featured_media,_embedded"
_SKIP_IMAGE = ("data:", "1x1", "pixel", "emoji", ".svg")


class AieraArticlesAdapter:
    adapter_id = "aiera_articles"

    def __init__(
        self,
        source_id: str,
        base_url: str,
        list_referer: str | None = None,
        **_: object,
    ) -> None:
        self.source_id = source_id
        self.base_url = (base_url or "https://aiera.com.cn").rstrip("/")
        self.list_referer = list_referer or f"{self.base_url}/"

    def _headers(self, *, accept: str = "application/json") -> dict[str, str]:
        return {
            "User-Agent": Config.USER_AGENT,
            "Referer": self.list_referer,
            "Accept": accept,
        }

    def discover_list(self, list_url: str) -> list[ArticleRef]:
        page = self._page_from_list_url(list_url)
        return self.parse_list_payload(self.fetch_list_payload(page))

    def fetch_list_payload(self, page: int = 1) -> list[dict[str, Any]]:
        url = (
            f"{self.base_url}/wp-json/wp/v2/posts"
            f"?per_page=20&page={max(1, page)}"
            f"&_embed=wp:featuredmedia&_fields={_POST_FIELDS}"
        )
        payload = json.loads(get_text(url, headers=self._headers()))
        if isinstance(payload, dict):
            raise RuntimeError(payload.get("message") or "启示录列表 API 失败")
        if not isinstance(payload, list):
            raise RuntimeError("启示录列表 API 返回异常")
        return payload

    def parse_list_payload(self, payload: list[dict[str, Any]] | dict[str, Any]) -> list[ArticleRef]:
        rows = payload if isinstance(payload, list) else payload.get("posts") or payload.get("data") or []
        items: list[ArticleRef] = []
        seen: set[str] = set()
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            post_id = raw.get("id")
            if post_id is None:
                continue
            title = _wp_text(
                (raw.get("title") or {}).get("rendered") if isinstance(raw.get("title"), dict) else raw.get("title")
            )
            if not title:
                continue
            url = canonicalize_url(f"{self.base_url}/asi-post.html?id={post_id}")
            if url in seen:
                continue
            seen.add(url)
            content_html = ""
            content = raw.get("content")
            if isinstance(content, dict):
                content_html = str(content.get("rendered") or "")
            excerpt = raw.get("excerpt")
            summary = _wp_text(excerpt.get("rendered") if isinstance(excerpt, dict) else excerpt)
            images = _images_from_html(content_html, self.base_url)
            cover = _featured_media_url(raw) or (images[0] if images else None)
            items.append(
                ArticleRef(
                    url=url,
                    title=title,
                    summary=summary or None,
                    published_at=_parse_gmt(raw.get("date_gmt") or raw.get("date")),
                    theme="AI",
                    keywords=list(_KEYWORDS),
                    cover_image_url=cover,
                    extra={
                        "post_id": post_id,
                        "slug": raw.get("slug"),
                        "content_html": content_html,
                    },
                )
            )
        return items

    def fetch_detail(self, ref: ArticleRef) -> ArticleDetail:
        extra = ref.extra or {}
        content_html = str(extra.get("content_html") or "")
        if content_html.strip():
            return self._detail_from_fields(
                url=ref.url,
                title=ref.title,
                content_html=content_html,
                summary=ref.summary,
                published_at=ref.published_at,
                cover=ref.cover_image_url,
            )
        post_id = extra.get("post_id") or _post_id_from_url(ref.url)
        if post_id:
            raw = self._fetch_post(int(post_id))
            parsed = self.parse_list_payload([raw])
            if parsed:
                return self.fetch_detail(parsed[0])
        raise RuntimeError("启示录正文不可用")

    def _fetch_post(self, post_id: int) -> dict[str, Any]:
        url = (
            f"{self.base_url}/wp-json/wp/v2/posts/{post_id}"
            f"?_embed=wp:featuredmedia&_fields={_POST_FIELDS}"
        )
        payload = json.loads(get_text(url, headers=self._headers()))
        if not isinstance(payload, dict) or not payload.get("id"):
            raise RuntimeError("启示录文章 API 返回异常")
        return payload

    def _detail_from_fields(
        self,
        *,
        url: str,
        title: str,
        content_html: str,
        summary: str | None,
        published_at: datetime | None,
        cover: str | None,
    ) -> ArticleDetail:
        images = _images_from_html(content_html, self.base_url)
        if cover and cover not in images:
            images.insert(0, cover)
        return ArticleDetail(
            url=canonicalize_url(url),
            title=title,
            content_text=_wp_text(content_html),
            content_html=content_html or None,
            summary=summary,
            published_at=published_at,
            theme="AI",
            keywords=list(_KEYWORDS),
            images=images,
            cover_image_url=cover or (images[0] if images else None),
        )

    def _page_from_list_url(self, list_url: str) -> int:
        parsed = urlparse(list_url or "")
        pairs = dict(parse_qsl(parsed.query, keep_blank_values=True))
        raw = pairs.get("page", "1")
        try:
            return max(1, int(raw))
        except (TypeError, ValueError):
            return 1


def _post_id_from_url(url: str) -> int | None:
    parsed = urlparse(url or "")
    pairs = dict(parse_qsl(parsed.query, keep_blank_values=True))
    raw = str(pairs.get("id") or "").strip()
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _wp_text(html: str | None) -> str:
    soup = BeautifulSoup(html or "", "lxml")
    for tag in soup.select("script, style, noscript"):
        tag.decompose()
    return soup.get_text("\n", strip=True)


def _parse_gmt(raw: str | None) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    text = text.replace("Z", "")
    if "T" not in text:
        return None
    stamp = text[:19]
    try:
        moment = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return moment.astimezone(BEIJING_TZ).replace(tzinfo=None)


def _featured_media_url(raw: dict[str, Any]) -> str | None:
    embedded = raw.get("_embedded")
    if not isinstance(embedded, dict):
        return None
    media = embedded.get("wp:featuredmedia") or []
    if not isinstance(media, list) or not media:
        return None
    first = media[0]
    if not isinstance(first, dict):
        return None
    url = str(first.get("source_url") or "").strip()
    return url or None


def _images_from_html(html: str, base_url: str) -> list[str]:
    soup = BeautifulSoup(html or "", "lxml")
    images: list[str] = []
    seen: set[str] = set()
    for img in soup.select("img"):
        src = (img.get("src") or img.get("data-src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        if any(marker in src.lower() for marker in _SKIP_IMAGE):
            continue
        if src.startswith("//"):
            src = "https:" + src
        elif src.startswith("/"):
            src = urljoin(base_url + "/", src)
        if src in seen:
            continue
        seen.add(src)
        images.append(src)
    return images
