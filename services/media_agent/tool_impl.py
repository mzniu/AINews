"""Production tool implementations. Tests inject their own tools."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from services.media_agent.drafts import DRAFT_FIELDS, apply_generated_draft, refresh_fact_gate
from src.db.models.ingestion import IngestedArticle
from src.db.models.media_agent import MediaAgentWork


def build_tools(session: Session, work: MediaAgentWork) -> dict:
    def search_articles(q: str = ""):
        query = session.query(IngestedArticle)
        if q:
            query = query.filter(IngestedArticle.title.contains(q))
        rows = query.order_by(IngestedArticle.created_at.desc()).limit(8).all()
        return {"items": [{"id": row.id, "title": row.title} for row in rows], "detail": f"找到 {len(rows)} 条"}

    def open_article(article_id: str = ""):
        article = session.get(IngestedArticle, article_id)
        if article is None:
            return {"detail": "没有这篇文章"}
        return {"detail": article.title, "id": article.id, "content": article.content_text or ""}

    def search_hot(title: str = ""):
        from services.ingestion.hot_radar_service import get_hot_radar_snapshot_view

        if title:
            rows = session.query(IngestedArticle).filter(IngestedArticle.title.contains(title)).limit(8).all()
            detail = "" if rows else "没有对应资讯"
            return {"items": [{"id": row.id, "title": row.title} for row in rows], "detail": detail or f"找到 {len(rows)} 条"}
        view = get_hot_radar_snapshot_view(session)
        titles = []
        for view_item in view.get("items") or []:
            if isinstance(view_item, dict) and view_item.get("title"):
                titles.append({"title": view_item["title"]})
        return {"items": titles, "detail": f"热榜 {len(titles)} 条"}

    def rank_playbook():
        from services.copy_agent.settings_store import get_settings

        settings = get_settings(session)
        work.playbook_version_id = settings.current_playbook_version_id or ""
        return {"detail": "已记下当前打法"}

    def draft_copy(fields=None, overwrite=False):
        from services.content_generation_service import generate_video_content

        article = session.get(IngestedArticle, work.article_id)
        if article is None:
            raise ValueError("还没有主素材")
        generated = generate_video_content(title=article.title or "", content=article.content_text or article.summary or "")
        wanted = set(fields or DRAFT_FIELDS)
        if not overwrite:
            edited = set(json.loads(work.edited_fields_json or "[]"))
            wanted -= edited
        apply_generated_draft(session, work, generated, replace_fields=wanted)
        return {"detail": "已写文案"}

    def fact_check():
        gate = refresh_fact_gate(session, work)
        return {"detail": "事实校验通过" if gate.get("passed") else "事实校验未通过"}

    def pick_images():
        from services.ingestion.video_image_selection import select_video_flash_images

        article = session.get(IngestedArticle, work.article_id)
        if article is None:
            raise ValueError("还没有主素材")
        selection = select_video_flash_images(session, article, max_count=5, min_count=1)
        if work.image_selection != "user":
            return {"detail": f"候选 {len(selection.images)} 张", "images": selection.images}
        return {"detail": "已保留你点选的图", "images": selection.images}

    def render_cover():
        from services.ingestion.cover_picker import pick_best_cover_image
        from services.ingestion.cover_render_service import render_article_cover

        article = session.get(IngestedArticle, work.article_id)
        if article is None:
            raise ValueError("还没有主素材")
        path = (work.cover_image_path or "").strip()
        if not path:
            picked = pick_best_cover_image(session, article.id) or {}
            path = picked.get("local_path") or ""
        if not path:
            raise ValueError("没有封面底图")
        draft = json.loads(article.video_draft_json or "{}")
        result = render_article_cover(article_id=article.id, draft=draft, image_path=path)
        if result.get("success") and result.get("cover_path"):
            article.generated_cover_path = result["cover_path"]
        return {"detail": "封面已生成" if result.get("success") else str(result.get("error") or "封面生成失败")}

    return {
        "search_articles": search_articles,
        "open_article": open_article,
        "search_hot": search_hot,
        "rank_playbook": rank_playbook,
        "draft_copy": draft_copy,
        "fact_check": fact_check,
        "pick_images": pick_images,
        "render_cover": render_cover,
    }
