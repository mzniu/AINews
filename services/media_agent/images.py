"""User-picked images and cover path for a media-agent work."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from services.ingestion.render_image_utils import filter_renderable_image_dicts
from services.media_agent.drafts import note_user_edit
from src.db.models.ingestion import IngestedArticle
from src.db.models.media_agent import MediaAgentWork

MAX_SELECTED_IMAGES = 5


def set_selected_images(session: Session, work: MediaAgentWork, images: list[dict]) -> list[dict]:
    if len(images) > MAX_SELECTED_IMAGES:
        raise ValueError("入选已满，最多 5 张")
    article = session.get(IngestedArticle, work.article_id) if work.article_id else None
    if article is None:
        raise ValueError("稿件不存在")
    kept = filter_renderable_image_dicts(images)
    if not kept:
        raise ValueError("没有可渲染的图")
    article.selected_images_json = json.dumps(kept, ensure_ascii=False)
    work.image_selection = "user"
    note_user_edit(work)
    session.flush()
    return kept


def set_cover(session: Session, work: MediaAgentWork, local_path: str, template_id: str = "") -> None:
    work.cover_image_path = (local_path or "").strip()
    if template_id:
        work.cover_template_id = template_id
    elif not work.cover_image_path:
        work.cover_template_id = ""
    note_user_edit(work)
    session.flush()
