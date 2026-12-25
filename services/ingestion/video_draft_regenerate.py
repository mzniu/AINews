"""Regenerate ingested article copy using its saved poster or general profile."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from services.content_generation_service import generate_video_content
from services.ingestion.media_pipeline import _poster_context, load_media_pipeline_config
from services.ingestion.poster_copy import (
    POSTER_COPY_VERSION,
    generate_poster_copy,
    poster_copy_to_video_draft,
    template_uses_poster_copy,
)
from services.ingestion.render_templates import get_render_template
from src.db.models.ingestion import IngestedArticle


def regenerate_video_draft_content(session: Session, article: IngestedArticle) -> IngestedArticle:
    content = (article.content_text or article.summary or "").strip()
    if not content:
        raise ValueError("文章内容为空，无法重新生成文案")

    cfg = load_media_pipeline_config()
    vmin = int(cfg.get("voiceover_min_chars", 70))
    vmax = int(cfg.get("voiceover_max_chars", 90))

    try:
        existing_draft = json.loads(article.video_draft_json or "{}")
    except json.JSONDecodeError:
        existing_draft = {}
    if not isinstance(existing_draft, dict):
        existing_draft = {}

    poster_template = cfg.get("render_template") or {}
    if not template_uses_poster_copy(poster_template) and isinstance(existing_draft.get("poster_copy"), dict):
        poster_template = get_render_template("tech_news_poster")
    if template_uses_poster_copy(poster_template):
        version = str(poster_template.get("copy_strategy") or POSTER_COPY_VERSION)
        poster_copy = generate_poster_copy(
            title=article.title or "",
            content=content,
            draft=existing_draft,
            **_poster_context(session, article, version),
        )
        draft = poster_copy_to_video_draft(
            poster_copy,
            title=article.title or "",
            content=content,
            base_draft=existing_draft,
            strategy_version=version,
        )
    else:
        draft = generate_video_content(
            title=article.title or "",
            content=content,
            voiceover_min_chars=vmin,
            voiceover_max_chars=vmax,
        )
    if not isinstance(draft, dict):
        raise ValueError("文案生成结果无效")
    draft["playbook_attribution"] = "regenerated"
    draft.pop("playbook_version_id", None)
    draft.pop("copy_draft_id", None)

    article.video_draft_json = json.dumps(draft, ensure_ascii=False)
    article.video_draft_generated_at = datetime.utcnow()
    session.commit()
    session.refresh(article)
    return article
