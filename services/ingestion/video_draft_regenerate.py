"""Regenerate ingested article video_draft via constitutional LLM (title prompts)."""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy.orm import Session

from services.content_generation_service import generate_video_content
from services.ingestion.media_pipeline import load_media_pipeline_config
from src.db.models.ingestion import IngestedArticle


def regenerate_video_draft_content(session: Session, article: IngestedArticle) -> IngestedArticle:
    content = (article.content_text or article.summary or "").strip()
    if not content:
        raise ValueError("文章内容为空，无法重新生成文案")

    cfg = load_media_pipeline_config()
    vmin = int(cfg.get("voiceover_min_chars", 70))
    vmax = int(cfg.get("voiceover_max_chars", 90))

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
