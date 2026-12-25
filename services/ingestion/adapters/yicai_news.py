"""第一财经资讯 adapter（getlatest JSON 列表 + 详情页 .m-txt）。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, List
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from services.ingestion.adapters.base import ArticleDetail, ArticleRef
from services.ingestion.http_client import get_text
from services.ingestion.url_utils import canonicalize_url
from src.utils.config import Config

_NEWS_PATH = re.compile(r"^/news/\d+\.html$", re.I)
_BRIEF_PATH = re.compile(r"^/brief/\d+\.html$", re.I)
_DEFAULT_KEYWORDS = ["财经", "第一财经", "宏观"]
_MIN_DETAIL_CHARS = 80
_MIN_BRIEF_CHARS = 12
_SKIP_IMAGE = ("data:", "1x1", "pixel", "emoji", ".svg")


class YicaiNewsAdapter:
    adapter_id = "yicai_news"

    def __init__(
        self,
        source_id: str,
        base_url: str,
        list_referer: str | None = None,
        list_theme: str | None = None,
        list_keywords: list[str] | None = None,
        list_mode: str | None = None,
        **_: object,
    ) -> None:
        self.source_id = source_id
        self.base_url = (base_url or "https://www.yicai.com").rstrip("/")
        self.list_mode = (list_mode or "news").strip().lower() or "news"
        if self.list_mode == "brief":
            self.list_referer = list_referer or f"{self.base_url}/brief/"
        else:
            self.list_referer = list_referer or f"{self.base_url}/news/"
        self.list_theme = (list_theme or "宏观财经").strip() or "宏观财经"
        base_kw = list_keywords if list_keywords else list(_DEFAULT_KEYWORDS)
        self.list_keywords = [str(k).strip() for k in base_kw if str(k).strip()] or list(
            _DEFAULT_KEYWORDS
        )

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": Config.USER_AGENT,
            "Referer": self.list_referer,
            "Accept": "application/json,text/html,application/xhtml+xml",
        }

    def discover_list(self, list_url: str) -> List[ArticleRef]:
        raw = get_text(list_url, headers=self._headers())
        payload = json.loads(raw)
        return self.parse_list_payload(payload)

    def parse_list_payload(
        self, payload: list[dict[str, Any]] | dict[str, Any]
    ) -> List[ArticleRef]:
        rows: list[dict[str, Any]]
        if isinstance(payload, dict):
            rows = payload.get("list") or payload.get("data") or []
        else:
            rows = payload
        if not isinstance(rows, list):
            return []
        if self.list_mode == "brief":
            return self._parse_brief_list(rows)
        return self._parse_news_list(rows)

    def _parse_news_list(self, rows: list[dict[str, Any]]) -> List[ArticleRef]:
        items: List[ArticleRef] = []
        seen: set[str] = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            rel = (row.get("url") or row.get("NewsUrl") or "").strip()
            if not rel or not _NEWS_PATH.match(rel.split("?")[0]):
                continue
            title = (row.get("NewsTitle") or "").strip()
            if not title:
                continue
            url = canonicalize_url(self._abs_url(rel))
            if url in seen:
                continue
            seen.add(url)
            summary = (row.get("NewsNotes") or "").strip() or None
            published = _parse_api_datetime(row.get("CreateDate") or row.get("LastDate"))
            news_id = row.get("NewsID")
            cover = None
            thumb = (row.get("NewsThumbs1") or row.get("NewsThumbs") or "").strip()
            if thumb:
                cover = self._abs_url(thumb)
            hot = row.get("NewsHot")
            view_count = int(hot) if isinstance(hot, (int, float)) and hot > 0 else None
            extra: dict[str, Any] = {}
            if news_id is not None:
                extra["yicai_news_id"] = int(news_id)
            items.append(
                ArticleRef(
                    url=url,
                    title=title,
                    summary=summary,
                    published_at=published,
                    theme=self.list_theme,
                    keywords=list(self.list_keywords),
                    cover_image_url=cover,
                    view_count=view_count,
                    extra=extra or None,
                )
            )
        return items

    def _parse_brief_list(self, rows: list[dict[str, Any]]) -> List[ArticleRef]:
        items: List[ArticleRef] = []
        seen: set[str] = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            if row.get("LiveType") == 1:
                continue
            rel = (row.get("url") or "").strip()
            if not rel or not _BRIEF_PATH.match(rel.split("?")[0]):
                continue
            body = (row.get("LiveContent") or row.get("newcontent") or "").strip()
            title = (row.get("LiveTitle") or row.get("NewsTitle") or row.get("indexTitle") or "").strip()
            if not title and body:
                title = body.split("。", 1)[0].strip() or body[:48]
            if not title:
                continue
            url = canonicalize_url(self._abs_url(rel))
            if url in seen:
                continue
            seen.add(url)
            summary = body or title
            published = _parse_api_datetime(row.get("CreateDate"))
            cover = None
            if row.get("hasimage") and row.get("LiveImages"):
                cover = self._abs_url(str(row["LiveImages"]))
            hot = row.get("NewsHot")
            view_count = int(hot) if isinstance(hot, (int, float)) and hot > 0 else None
            brief_id = row.get("id") or row.get("LiveID")
            extra: dict[str, Any] = {"yicai_brief": True, "live_content": body}
            if brief_id is not None:
                extra["yicai_brief_id"] = int(brief_id)
            items.append(
                ArticleRef(
                    url=url,
                    title=title,
                    summary=summary,
                    published_at=published,
                    theme=self.list_theme,
                    keywords=list(self.list_keywords) + ["快讯"],
                    cover_image_url=cover,
                    view_count=view_count,
                    extra=extra,
                )
            )
        return items

    def fetch_detail(self, ref: ArticleRef) -> ArticleDetail:
        if self.list_mode == "brief" or (ref.extra and ref.extra.get("yicai_brief")):
            return self._detail_from_brief_ref(ref)
        html = get_text(ref.url, headers=self._headers())
        detail = self.parse_detail_html(html, url=ref.url)
        if not detail.summary and ref.summary:
            detail.summary = ref.summary
        if not detail.author and ref.extra and ref.extra.get("author"):
            detail.author = str(ref.extra.get("author"))
        if not detail.published_at and ref.published_at:
            detail.published_at = ref.published_at
        if detail.view_count is None and ref.view_count is not None:
            detail.view_count = ref.view_count
        if not detail.cover_image_url and ref.cover_image_url:
            detail.cover_image_url = ref.cover_image_url
        return detail

    def _detail_from_brief_ref(self, ref: ArticleRef) -> ArticleDetail:
        extra = ref.extra or {}
        body = str(extra.get("live_content") or ref.summary or "").strip()
        title = (ref.title or "").strip()
        if body and title and body.startswith(title):
            content_text = body
        elif body:
            content_text = f"{title}\n{body}" if title else body
        else:
            content_text = title
        if len(content_text.strip()) < _MIN_BRIEF_CHARS:
            raise RuntimeError("第一财经快讯正文过短")
        images: list[str] = []
        if ref.cover_image_url:
            images.append(ref.cover_image_url)
        return ArticleDetail(
            url=canonicalize_url(ref.url),
            title=title,
            content_text=content_text,
            content_html=None,
            summary=body or title,
            author=None,
            published_at=ref.published_at,
            theme=self.list_theme,
            keywords=list(ref.keywords) if ref.keywords else list(self.list_keywords),
            images=images,
            cover_image_url=ref.cover_image_url,
            view_count=ref.view_count,
        )

    def _abs_url(self, href: str) -> str:
        if href.startswith("//"):
            return "https:" + href
        if href.startswith("http"):
            return href
        return urljoin(self.base_url + "/", href.lstrip("/"))

    def parse_detail_html(self, html: str, *, url: str) -> ArticleDetail:
        soup = BeautifulSoup(html, "lxml")
        if soup.select_one(".m-txt .lockbox, .m-txt .norights"):
            raise RuntimeError("paywalled: 第一财经 VIP 文章跳过")
        title_el = soup.select_one("h1") or soup.select_one(".m-title h1")
        title = title_el.get_text(strip=True) if title_el else ""
        if not title:
            meta = soup.select_one('meta[name="description"]')
            title = (meta.get("content") or "").strip() if meta else ""
        content_el = soup.select_one("div.m-txt")
        if not content_el:
            raise RuntimeError("第一财经正文区域未找到")
        content_html = str(content_el)
        content_text = content_el.get_text("\n", strip=True)
        if len(content_text) < _MIN_DETAIL_CHARS:
            raise RuntimeError("第一财经正文过短")
        images: list[str] = []
        for img in content_el.select("img[src], img[data-src]"):
            src = (img.get("data-src") or img.get("src") or "").strip()
            if not src or any(marker in src.lower() for marker in _SKIP_IMAGE):
                continue
            images.append(self._abs_url(src))
        summary_el = soup.select_one('meta[name="description"]')
        summary = summary_el.get("content", "").strip() if summary_el else None
        published_at = _parse_detail_datetime(soup)
        author = None
        author_el = soup.select_one(".m-author") or soup.select_one(".author")
        if author_el:
            author = author_el.get_text(strip=True)
        cover = images[0] if images else None
        og = soup.select_one('meta[property="og:image"]')
        if og and og.get("content"):
            cover = self._abs_url(og["content"])
        keywords = list(self.list_keywords)
        for tag in soup.select(".m-tags a, .tags a"):
            text = tag.get_text(strip=True)
            if text and text not in keywords:
                keywords.append(text)
        return ArticleDetail(
            url=canonicalize_url(url),
            title=title,
            content_text=content_text,
            content_html=content_html,
            summary=summary,
            author=author,
            published_at=published_at,
            theme=self.list_theme,
            keywords=keywords,
            images=images,
            cover_image_url=cover,
        )


def _parse_api_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    raw = str(value).strip()
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
    return None


def _parse_detail_datetime(soup: BeautifulSoup) -> datetime | None:
    time_el = soup.select_one("time[datetime]") or soup.select_one(".m-time")
    if time_el:
        raw = (time_el.get("datetime") or time_el.get_text(strip=True) or "").strip()
        parsed = _parse_api_datetime(raw)
        if parsed:
            return parsed
    meta = soup.select_one('meta[property="article:published_time"]')
    if meta and meta.get("content"):
        return _parse_api_datetime(meta["content"])
    return None
