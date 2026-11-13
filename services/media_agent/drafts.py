"""Hand edits, fact gate, and draft rewrites for a media-agent work."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from services.copy_agent.fact_gate import fact_gate
from services.media_agent.works import add_message, refresh_status
from src.db.models.ingestion import IngestedArticle
from src.db.models.media_agent import MediaAgentWork

DRAFT_FIELDS = (
    "main_line1",
    "main_line2",
    "short_title",
    "sub_title",
    "sub_title2",
    "summary",
    "tags",
    "first_comment",
)

FIELD_LABELS = {
    "main_line1": "主标题第一行",
    "main_line2": "主标题第二行",
    "short_title": "短标题",
    "sub_title": "副标题",
    "sub_title2": "副标题第二行",
    "summary": "口播",
    "tags": "标签",
    "first_comment": "首评",
}

_GATE_FIELDS = ("main_line1", "main_line2", "sub_title", "sub_title2", "summary")


def _load_list(raw: str | None) -> list:
    try:
        data = json.loads(raw or "[]")
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _load_dict(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def load_draft(article: IngestedArticle | None) -> dict:
    if article is None:
        return {}
    return _load_dict(article.video_draft_json)


def save_draft(article: IngestedArticle, draft: dict) -> None:
    article.video_draft_json = json.dumps(draft, ensure_ascii=False)


def note_user_edit(work: MediaAgentWork) -> None:
    if work.render_requested_at is not None:
        work.dirty_after_render = True
    from datetime import datetime

    work.updated_at = datetime.utcnow()


def mark_edited(session: Session, work: MediaAgentWork, field: str) -> None:
    if field not in DRAFT_FIELDS:
        raise ValueError("未知字段")
    fields = _load_list(work.edited_fields_json)
    if field not in fields:
        fields.append(field)
    work.edited_fields_json = json.dumps(fields, ensure_ascii=False)
    note_user_edit(work)
    session.flush()


def refresh_fact_gate(session: Session, work: MediaAgentWork) -> dict:
    article = session.get(IngestedArticle, work.article_id) if work.article_id else None
    draft = load_draft(article)
    text = "\n".join(str(draft.get(name) or "").strip() for name in _GATE_FIELDS if str(draft.get(name) or "").strip())
    source = ""
    if article is not None:
        source = (article.content_text or "").strip() or (article.summary or "")
    gate = fact_gate(text, source)
    violations = []
    for item in gate.get("violations") or []:
        matched = False
        for name in _GATE_FIELDS:
            if item and str(item) in str(draft.get(name) or ""):
                violations.append({"field": name, "text": item})
                matched = True
        if not matched:
            violations.append({"field": "", "text": item})
    result = {"passed": bool(gate.get("passed")), "violations": violations}
    work.fact_gate_json = json.dumps(result, ensure_ascii=False)
    session.flush()
    return result


def apply_generated_draft(session: Session, work: MediaAgentWork, generated: dict, *, replace_fields) -> dict:
    article = session.get(IngestedArticle, work.article_id) if work.article_id else None
    if article is None:
        raise ValueError("稿件不存在")
    draft = load_draft(article)
    prev = _load_dict(work.field_prev_json)
    edited = _load_list(work.edited_fields_json)
    for field in replace_fields:
        if field not in DRAFT_FIELDS:
            continue
        prev[field] = draft.get(field, "")
        draft[field] = generated.get(field, "")
        if field in edited:
            edited.remove(field)
    work.field_prev_json = json.dumps(prev, ensure_ascii=False)
    work.edited_fields_json = json.dumps(edited, ensure_ascii=False)
    save_draft(article, draft)
    refresh_fact_gate(session, work)
    refresh_status(session, work)
    note_user_edit(work)
    session.flush()
    return draft


def restore_field(session: Session, work: MediaAgentWork, field: str) -> str:
    prev = _load_dict(work.field_prev_json)
    if field not in prev:
        raise ValueError("没有上一版")
    article = session.get(IngestedArticle, work.article_id) if work.article_id else None
    if article is None:
        raise ValueError("稿件不存在")
    draft = load_draft(article)
    draft[field] = prev[field]
    save_draft(article, draft)
    mark_edited(session, work, field)
    refresh_fact_gate(session, work)
    refresh_status(session, work)
    return str(draft.get(field) or "")


def switch_playbook(session: Session, work: MediaAgentWork, generated: dict, *, keep_fields, playbook_version_id: str) -> str:
    if playbook_version_id:
        work.playbook_version_id = playbook_version_id
    edited = set(_load_list(work.edited_fields_json))
    keep = [field for field in keep_fields if field in edited]
    replace_fields = [field for field in DRAFT_FIELDS if field not in keep]
    apply_generated_draft(session, work, generated, replace_fields=replace_fields)
    if not keep:
        note = "已按新打法重写全文"
    else:
        names = "、".join(FIELD_LABELS[field] for field in keep)
        note = f"已按新打法重写，保留了{names}"
    add_message(session, work, "system", note)
    return note


def rewrite_unedited_violations(session: Session, work: MediaAgentWork, generated: dict) -> str:
    gate = _load_dict(work.fact_gate_json)
    edited = set(_load_list(work.edited_fields_json))
    fields = []
    for item in gate.get("violations") or []:
        field = item.get("field") if isinstance(item, dict) else ""
        if field and field not in edited and field not in fields:
            fields.append(field)
    if not fields:
        return "这些字段是手改的，仍要出片或重写这一段"
    apply_generated_draft(session, work, generated, replace_fields=set(fields))
    return "已按原文改"
