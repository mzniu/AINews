"""Paste a URL into the library and open its premium job."""
from __future__ import annotations

from sqlalchemy.orm import Session

from services.ingestion.url_utils import canonicalize_url
from services.premium_video.jobs import open_or_create
from services.premium_video.plan import DEFAULT_PRODUCTION_MODE
from src.db.models.ingestion import ArticleImage, IngestedArticle, IngestionSource

PASTE_SOURCE_ID = "media_agent_paste"


def _ensure_source(session: Session) -> IngestionSource:
    source = session.get(IngestionSource, PASTE_SOURCE_ID)
    if source is None:
        source = IngestionSource(
            id=PASTE_SOURCE_ID,
            slug=PASTE_SOURCE_ID,
            display_name="粘贴链接",
            adapter_class="manual",
            enabled=False,
            schedule_cron="",
        )
        session.add(source)
        session.flush()
    return source


def paste_url(session: Session, url: str, *, fetch, production_mode: str = DEFAULT_PRODUCTION_MODE,
              reference: dict | None = None) -> dict:
    canonical = canonicalize_url(url)
    existing = (
        session.query(IngestedArticle)
        .filter(IngestedArticle.canonical_url == canonical)
        .order_by(IngestedArticle.created_at.desc())
        .first()
    )
    created_article = False
    if existing is None:
        try:
            fetched = fetch(canonical)
        except Exception as exc:
            return {"error": str(exc)}
        _ensure_source(session)
        existing = IngestedArticle(
            source_id=PASTE_SOURCE_ID,
            canonical_url=canonical,
            title=str((fetched or {}).get("title") or canonical),
            content_text=str((fetched or {}).get("content_text") or ""),
        )
        session.add(existing)
        session.flush()
        for index, image in enumerate((fetched or {}).get("images") or []):
            original = str(image.get("original_url") or image.get("url") or "")
            if not original:
                continue
            session.add(
                ArticleImage(
                    article_id=existing.id,
                    original_url=original,
                    local_path=image.get("local_path") or None,
                    sort_order=int(image.get("sort_order") or index),
                    download_status=str(image.get("download_status") or "stored"),
                )
            )
        session.flush()
        created_article = True
    job = open_or_create(session, existing.id, production_mode=production_mode, reference=reference)
    return {
        "article_id": existing.id,
        "job_id": job.id,
        "created_article": created_article,
        "error": "",
    }


def fetch_page(url: str) -> dict:
    import asyncio

    from bs4 import BeautifulSoup

    from services.crawler_service import CrawlerService

    html, _final = asyncio.run(CrawlerService.get_page_content(url))
    extracted = CrawlerService.extract_content(html, url)
    soup = BeautifulSoup(html, "lxml")
    title = soup.title.get_text(strip=True) if soup.title else url
    images = []
    for index, image in enumerate(extracted.get("images") or []):
        if not isinstance(image, dict):
            continue
        original = image.get("url") or image.get("original_url") or ""
        if not original:
            continue
        images.append(
            {
                "original_url": original,
                "local_path": image.get("local_path") or "",
                "sort_order": index,
                "download_status": "stored" if image.get("local_path") else "pending",
            }
        )
    return {"title": title, "content_text": extracted.get("content") or "", "images": images}
