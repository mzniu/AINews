"""Choose a playbook for one premium film. It shapes narration only."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from services.copy_agent.drafts import NoPlaybook
from services.copy_agent.pattern_ranking import (
    build_ranking_candidates,
    production_rank_complete,
    rank_playbook_for_material,
)
from services.copy_agent.settings_store import get_settings
from src.db.models.ingestion import IngestedArticle
from src.db.models.playbook import PlaybookVersion
from src.db.models.premium_video import PremiumVideoJob


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def playbook_block(plan: dict) -> dict:
    block = plan.get("playbook")
    return block if isinstance(block, dict) else {}


def material_for_ranking(session: Session, job: PremiumVideoJob) -> tuple[str, str]:
    pack = _load(job.materials_json)
    articles = [row for row in pack.get("articles") or [] if isinstance(row, dict)]
    chosen = next((row for row in articles if row.get("id") == job.entry_article_id and row.get("text")), None)
    if chosen is None:
        chosen = next((row for row in articles if row.get("loaded") and row.get("text")), None)
    title = str((chosen or {}).get("title") or "")
    content = str((chosen or {}).get("text") or "")
    article = session.get(IngestedArticle, job.entry_article_id) if job.entry_article_id else None
    if article is not None:
        title = title or (article.title or "")
        content = content or (article.content_text or article.summary or "")
    return title, content


def retain_playbook(plan: dict, previous: dict, stamped: dict | None = None) -> dict:
    """Keep a chosen playbook when a later plan edit omits it."""
    current = playbook_block(plan)
    if str(current.get("version_id") or "").strip():
        return plan
    incoming = stamped if isinstance(stamped, dict) else {}
    if not str(incoming.get("version_id") or "").strip():
        incoming = playbook_block(previous)
    version_id = str(incoming.get("version_id") or "").strip()
    if not version_id:
        return plan
    kept = dict(plan)
    kept["playbook"] = {
        "version_id": version_id,
        "name": str(incoming.get("name") or ""),
        "reason": str(incoming.get("reason") or ""),
        "confidence": str(incoming.get("confidence") or ""),
        "fallback": bool(incoming.get("fallback")),
    }
    return kept


def read_stamped_playbook(workspace) -> dict | None:
    path = workspace / "drafts" / "playbook.json"
    if not path.is_file():
        return None
    data = _load(path.read_text(encoding="utf-8"))
    return data or None


def publish_playbook_file(session: Session, workspace, job: PremiumVideoJob) -> None:
    block = playbook_block(_load(job.plan_json))
    version_id = str(block.get("version_id") or "").strip()
    if not version_id:
        return
    version = session.get(PlaybookVersion, version_id)
    body = (version.body if version is not None else "") or ""
    drafts = workspace / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    (drafts / "playbook.json").write_text(json.dumps(block, ensure_ascii=False), encoding="utf-8")
    if body.strip():
        (drafts / "playbook.md").write_text(body, encoding="utf-8")


def _stamp(job: PremiumVideoJob, block: dict) -> None:
    plan = _load(job.plan_json)
    plan["playbook"] = block
    from services.premium_video.jobs import update_plan

    update_plan(job, plan)
    from services.premium_video.dsh_bridge import active_workspace

    workspace = active_workspace(str(job.id))
    if workspace is None:
        return
    drafts = workspace / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    (drafts / "playbook.json").write_text(json.dumps(block, ensure_ascii=False), encoding="utf-8")


def _write_body(job: PremiumVideoJob, body: str) -> None:
    from services.premium_video.dsh_bridge import active_workspace

    workspace = active_workspace(str(job.id))
    if workspace is None or not body.strip():
        return
    drafts = workspace / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    (drafts / "playbook.md").write_text(body, encoding="utf-8")


def _block_from_version(version: PlaybookVersion, *, name: str, reason: str, confidence: str, fallback: bool) -> dict:
    return {
        "version_id": version.id,
        "name": name or "打法",
        "reason": reason,
        "confidence": confidence,
        "fallback": fallback,
    }


def _note(name: str, reason: str, *, fallback: bool) -> str:
    if fallback:
        lead = f"打法用了当前发布的「{name}」。推荐不明显。"
    else:
        lead = f"打法用了「{name}」。"
    extra = f"{reason}。" if reason else ""
    return f"{lead}{extra}口播按这个写，资讯库文案不动。"


def _named_version(session: Session, raw: str) -> tuple[PlaybookVersion | None, str, str]:
    text = (raw or "").strip()
    direct = session.get(PlaybookVersion, text)
    if direct is not None and (direct.body or "").strip():
        return direct, text, ""
    matches = []
    for row in build_ranking_candidates(session):
        name = str(row.get("pattern_name") or "")
        key = str(row.get("cluster_key") or "")
        if text == name or text == key or (text and text in name):
            matches.append(row)
    if len(matches) > 1:
        names = "、".join(str(row.get("pattern_name") or "") for row in matches[:8])
        return None, "", f"有多个打法对得上「{text}」：{names}。告诉我用哪一个。"
    if len(matches) == 1:
        version = session.get(PlaybookVersion, str(matches[0].get("representative_version_id") or ""))
        if version is not None and (version.body or "").strip():
            return version, str(matches[0].get("pattern_name") or text), ""
    return None, "", f"没有找到打法「{text}」。"


def select_playbook(session: Session, job: PremiumVideoJob, params: dict | None = None, *, complete_rank=None) -> dict:
    params = params or {}
    requested = str(params.get("name") or params.get("playbook_version_id") or "").strip()
    if requested:
        version, name, error = _named_version(session, requested)
        if error:
            missing = error.startswith("没有找到")
            return {"ok": not missing, "note": error if not missing else f"技能没有完成：{error}", "playbook": None}
        assert version is not None
        if name == version.id:
            name = "指定打法"
        block = _block_from_version(version, name=name, reason="用户指定", confidence="high", fallback=False)
        _stamp(job, block)
        _write_body(job, version.body or "")
        return {"ok": True, "note": _note(block["name"], "用户指定", fallback=False), "playbook": {**block, "body": version.body or ""}}

    settings = get_settings(session)
    title, content = material_for_ranking(session, job)
    try:
        selection = rank_playbook_for_material(
            session,
            title=title,
            content=content,
            complete_rank=complete_rank or production_rank_complete,
            adaptive=True,
            current_version_id=settings.current_playbook_version_id,
            max_candidates=int(settings.ranking_max_candidates or 40),
            article_id=job.entry_article_id or None,
            use_selection_cache=True,
        )
    except NoPlaybook:
        return {"ok": True, "note": "这次没有打法，按文章写口播。", "playbook": None}

    version = session.get(PlaybookVersion, str(selection.get("playbook_version_id") or ""))
    if version is None or not (version.body or "").strip():
        return {"ok": True, "note": "这次没有打法，按文章写口播。", "playbook": None}
    name = str(selection.get("pattern_name") or "").strip() or "当前打法"
    reason = str(selection.get("reason") or "").strip()
    fallback = bool(selection.get("fallback"))
    block = _block_from_version(
        version,
        name=name,
        reason=reason,
        confidence=str(selection.get("confidence") or ""),
        fallback=fallback,
    )
    _stamp(job, block)
    _write_body(job, version.body or "")
    return {"ok": True, "note": _note(name, reason, fallback=fallback), "playbook": {**block, "body": version.body or ""}}
