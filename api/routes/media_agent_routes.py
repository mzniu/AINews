"""HTTP API for the media agent workbench."""
from __future__ import annotations

import json
from functools import wraps
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from services.media_agent.drafts import (
    DRAFT_FIELDS,
    apply_generated_draft,
    load_draft,
    mark_edited,
    refresh_fact_gate,
    restore_field,
    rewrite_unedited_violations,
    switch_playbook,
)
from services.media_agent.images import set_cover, set_selected_images
from services.media_agent.paste import fetch_page, paste_url
from services.premium_video.reference import ReferenceChoice
from services.premium_video.video_recipes import RecipeChoice, resolve_reference
from services.media_agent.render import enqueue_work_render, render_action
from services.media_agent.runner import default_complete, run_turn
from services.media_agent.tool_impl import build_tools
from services.media_agent.works import (
    STATUS_LABELS,
    bind_article,
    create_work,
    get_work,
    list_works,
    open_for_article,
    refresh_status,
)
from services.premium_video.plan import DEFAULT_PRODUCTION_MODE
from src.db.models.ingestion import IngestedArticle
from src.db.models.media_agent import MediaAgentMessage, MediaAgentWork

router = APIRouter(prefix="/api/media-agent", tags=["自媒体Agent"])


def get_db():
    from src.db.engine import get_session_factory

    db = get_session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _commit_before_response(fn):
    """Commit before the handler returns.

    This FastAPI build sends the response before a yield-dependency exits, so a
    follow-up request can run before get_db() commits.
    """

    @wraps(fn)
    def wrapper(*args, **kwargs):
        db = kwargs.get("db")
        try:
            result = fn(*args, **kwargs)
            if isinstance(db, Session):
                db.commit()
            return result
        except Exception:
            if isinstance(db, Session):
                db.rollback()
            raise

    return wrapper


class ArticleBody(BaseModel):
    article_id: str


class ModeBody(BaseModel):
    mode: str


class FieldBody(BaseModel):
    field: str


class SwitchBody(BaseModel):
    keep_fields: list[str] = []
    playbook_version_id: str = ""
    generated: dict = {}


class ImagesBody(BaseModel):
    images: list[dict]


class CoverBody(BaseModel):
    local_path: str = ""
    template_id: str = ""


class PasteBody(BaseModel):
    reference: ReferenceChoice | RecipeChoice | None = None
    url: str
    work_id: str = ""
    production_mode: Literal["narrated_cut", "digital_human_news"] = DEFAULT_PRODUCTION_MODE


class MessageBody(BaseModel):
    text: str


class PlaybookBody(BaseModel):
    playbook_version_id: str = ""


def _work_or_404(db: Session, work_id: str) -> MediaAgentWork:
    try:
        return get_work(db, work_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _messages(db: Session, work_id: str) -> list[dict]:
    rows = db.query(MediaAgentMessage).filter_by(work_id=work_id).order_by(MediaAgentMessage.created_at.asc()).all()
    out = []
    for row in rows:
        card = {}
        if row.card_json:
            try:
                card = json.loads(row.card_json)
            except json.JSONDecodeError:
                card = {}
        out.append({"id": row.id, "role": row.role, "body": row.body, "card": card})
    return out


def _selected(article: IngestedArticle | None) -> list:
    if article is None or not article.selected_images_json:
        return []
    try:
        data = json.loads(article.selected_images_json)
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def serialize_work(db: Session, work: MediaAgentWork) -> dict:
    refresh_status(db, work)
    article = db.get(IngestedArticle, work.article_id) if work.article_id else None
    action = render_action(db, work)
    text = ""
    if article is not None:
        text = (article.content_text or "").strip() or (article.summary or "").strip()
    return {
        "id": work.id,
        "article_id": work.article_id,
        "title": article.title if article is not None else "未选素材",
        "status": work.status,
        "status_label": STATUS_LABELS.get(work.status, work.status),
        "mode": work.mode,
        "plan": json.loads(work.plan_json or "[]"),
        "edited_fields": json.loads(work.edited_fields_json or "[]"),
        "image_selection": work.image_selection,
        "fact_gate": json.loads(work.fact_gate_json or "{}"),
        "draft": load_draft(article),
        "can_draft": bool(text),
        "render_action": action,
        "selected_images": _selected(article),
        "cover_image_path": work.cover_image_path,
        "playbook_version_id": work.playbook_version_id,
        "dirty_after_render": work.dirty_after_render,
        "messages": _messages(db, work.id),
        "confirm": False,
    }


def _card(article: IngestedArticle) -> dict:
    summary = (article.summary or article.content_text or "").strip().replace("\n", " ")
    return {
        "id": article.id,
        "title": article.title,
        "source": article.source_id,
        "published_at": article.published_at.isoformat() if article.published_at else "",
        "summary": summary[:80],
    }


@router.post("/works")
@_commit_before_response
def post_work(db: Session = Depends(get_db)):
    return serialize_work(db, create_work(db))


@router.get("/works")
@_commit_before_response
def get_works(db: Session = Depends(get_db)):
    rows = []
    for work in list_works(db):
        refresh_status(db, work)
        article = db.get(IngestedArticle, work.article_id) if work.article_id else None
        rows.append(
            {
                "id": work.id,
                "title": article.title if article is not None else "未选素材",
                "status": work.status,
                "status_label": STATUS_LABELS.get(work.status, work.status),
            }
        )
    return {"works": rows}


@router.get("/works/{work_id}")
@_commit_before_response
def get_one(work_id: str, db: Session = Depends(get_db)):
    return serialize_work(db, _work_or_404(db, work_id))


@router.post("/works/open")
@_commit_before_response
def post_open(body: ArticleBody, db: Session = Depends(get_db)):
    try:
        work, created = open_for_article(db, body.article_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    payload = serialize_work(db, work)
    payload["created"] = created
    return payload


@router.post("/works/{work_id}/bind")
@_commit_before_response
def post_bind(work_id: str, body: ArticleBody, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    try:
        bound = bind_article(db, work, body.article_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return serialize_work(db, bound)


@router.post("/works/{work_id}/mode")
@_commit_before_response
def post_mode(work_id: str, body: ModeBody, db: Session = Depends(get_db)):
    if body.mode not in ("plan", "execute"):
        raise HTTPException(status_code=400, detail="模式只能是计划或执行")
    work = _work_or_404(db, work_id)
    work.mode = body.mode
    return serialize_work(db, work)


@router.post("/works/{work_id}/edited-fields")
@_commit_before_response
def post_edited(work_id: str, body: FieldBody, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    try:
        mark_edited(db, work, body.field)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    refresh_fact_gate(db, work)
    return serialize_work(db, work)


@router.post("/works/{work_id}/restore")
@_commit_before_response
def post_restore(work_id: str, body: FieldBody, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    try:
        restore_field(db, work, body.field)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return serialize_work(db, work)


@router.post("/works/{work_id}/rewrite-field")
@_commit_before_response
def post_rewrite(work_id: str, body: FieldBody, db: Session = Depends(get_db)):
    if body.field not in DRAFT_FIELDS:
        raise HTTPException(status_code=400, detail="未知字段")
    work = _work_or_404(db, work_id)
    article = db.get(IngestedArticle, work.article_id) if work.article_id else None
    if article is None:
        raise HTTPException(status_code=400, detail="还没有主素材")
    from services.content_generation_service import generate_video_content

    generated = generate_video_content(title=article.title or "", content=article.content_text or article.summary or "")
    apply_generated_draft(db, work, generated, replace_fields={body.field})
    return serialize_work(db, work)


@router.post("/works/{work_id}/switch-playbook")
@_commit_before_response
def post_switch(work_id: str, body: SwitchBody, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    generated = body.generated
    if not generated:
        article = db.get(IngestedArticle, work.article_id) if work.article_id else None
        if article is None:
            raise HTTPException(status_code=400, detail="还没有主素材")
        from services.content_generation_service import generate_video_content

        generated = generate_video_content(title=article.title or "", content=article.content_text or article.summary or "")
    note = switch_playbook(
        db,
        work,
        generated,
        keep_fields=body.keep_fields,
        playbook_version_id=body.playbook_version_id,
    )
    payload = serialize_work(db, work)
    payload["note"] = note
    return payload


@router.post("/works/{work_id}/images")
@_commit_before_response
def post_images(work_id: str, body: ImagesBody, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    try:
        set_selected_images(db, work, body.images)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return serialize_work(db, work)


@router.post("/works/{work_id}/cover")
@_commit_before_response
def post_cover(work_id: str, body: CoverBody, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    set_cover(db, work, body.local_path, body.template_id)
    return serialize_work(db, work)


@router.post("/works/{work_id}/render")
@_commit_before_response
def post_render(work_id: str, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    result = enqueue_work_render(db, work)
    payload = serialize_work(db, work)
    payload["enqueued"] = result["enqueued"]
    payload["confirm"] = False
    return payload


@router.post("/paste")
@_commit_before_response
def post_paste(body: PasteBody, db: Session = Depends(get_db)):
    try:
        reference = resolve_reference(db, body.reference)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    result = paste_url(db, body.url, fetch=fetch_page, production_mode=body.production_mode, reference=reference)
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    return {
        "job_id": result["job_id"],
        "article_id": result["article_id"],
        "created_article": result["created_article"],
    }


@router.get("/articles")
@_commit_before_response
def get_articles(q: str = "", db: Session = Depends(get_db)):
    query = db.query(IngestedArticle)
    if q:
        query = query.filter(IngestedArticle.title.contains(q))
    rows = query.order_by(IngestedArticle.created_at.desc()).limit(12).all()
    return {"articles": [_card(row) for row in rows]}


@router.get("/hot")
@_commit_before_response
def get_hot(db: Session = Depends(get_db)):
    from services.ingestion.hot_radar_service import get_hot_radar_snapshot_view

    view = get_hot_radar_snapshot_view(db)
    items = []
    for item in view.get("items") or []:
        if isinstance(item, dict) and item.get("title"):
            items.append({
                "title": item["title"],
                "url": item.get("url") or "",
                "article_id": item.get("matched_article_id") or "",
            })
    return {"items": items}


@router.post("/works/{work_id}/messages")
@_commit_before_response
def post_message(work_id: str, body: MessageBody, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    run_turn(db, work, body.text, complete=default_complete, tools=build_tools(db, work))
    return serialize_work(db, work)


@router.post("/works/{work_id}/stop")
@_commit_before_response
def post_stop(work_id: str, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    work.stop_requested = True
    return serialize_work(db, work)


@router.post("/works/{work_id}/playbook")
@_commit_before_response
def post_playbook(work_id: str, body: PlaybookBody, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    work.playbook_version_id = body.playbook_version_id
    return serialize_work(db, work)


@router.post("/works/{work_id}/fix-facts")
@_commit_before_response
def post_fix(work_id: str, body: SwitchBody, db: Session = Depends(get_db)):
    work = _work_or_404(db, work_id)
    note = rewrite_unedited_violations(db, work, body.generated)
    payload = serialize_work(db, work)
    payload["note"] = note
    return payload
