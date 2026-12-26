"""Put the finished premium cut onto the publish queue."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from services.publishing.compliance import validate_publish_payload
from services.publishing.path_guard import PathGuardError, resolve_video_path, to_relative_posix
from services.publishing.platform_capabilities import can_video_publish
from services.publishing.registry import PlatformNotFoundError, get_platform_config
from src.db.models.ingestion import IngestedArticle
from src.db.models.premium_video import PremiumVideoJob
from src.db.models.publishing import PublishJob, PublisherAccount

_SOURCE = "premium_video"
_BEIJING = timezone(timedelta(hours=8))


def create_publish_task(session: Session, job: PremiumVideoJob, params: dict | None) -> dict:
    """Create or update one pending publish job for this cut.

    ``scheduled_at`` without a timezone is Beijing local time. A value with
    ``Z`` or an offset is converted to UTC. The queue stores naive UTC.
    """
    params = params or {}
    try:
        plan = json.loads(job.plan_json or "{}")
    except json.JSONDecodeError:
        return _fail("发布计划的 JSON 无法读取")
    if not isinstance(plan, dict):
        return _fail("发布计划不是对象")

    from services.premium_video.qa import publish_cut

    video = publish_cut(job)
    if video is None:
        return _fail("成片还没有，先出片再创建发布任务")
    from services.premium_video.plan import REMAKE_MODE

    if plan.get("production_mode") == REMAKE_MODE:
        from services.premium_video.remake_release import validate_request

        try:
            validate_request(session, job, params, video)
        except ValueError as exc:
            return _fail(str(exc))
    try:
        stored = to_relative_posix(resolve_video_path(str(video)))
    except PathGuardError as exc:
        return _fail(str(exc))

    accounts = _eligible_accounts(session)
    if not accounts:
        return _fail("还没有可发布的账号，先到账号绑定里登录")
    chosen, note = _choose_account(accounts, params)
    if chosen is None:
        failed = note.startswith("技能没有完成")
        return {"ok": not failed, "note": note, "jobs": []}

    title = str(params.get("title") or "").strip() or _default_title(session, job)
    if not title:
        return _fail("发布标题还没有，先定一个标题")
    description = str(params.get("description") or "").strip() or None
    tags = _tags(params.get("tags"))
    compliance = validate_publish_payload(title, description, tags)
    if not compliance.ok:
        words = "、".join(item.matched for item in compliance.violations)
        return _fail(f"发布内容命中禁限词：{words}")

    from services.premium_video.channels_compliance import (
        channels_block_reason,
        with_ai_disclosure,
    )

    if chosen.platform == "wechat_channels":
        description = with_ai_disclosure(description or "")
        authorized = False
        if job.profile_id:
            from src.db.models.premium_video import PresenterProfile
            host = session.get(PresenterProfile, job.profile_id)
            authorized = bool(host and host.likeness_authorized)
        blocked = channels_block_reason(
            plan,
            platform=chosen.platform,
            likeness_authorized=authorized,
            title=title,
            description=description,
        )
        if blocked:
            return _fail(blocked)

    channels_first_comment = ""
    if chosen.platform == "wechat_channels":
        from services.premium_video.channels_kit import build_channels_kit

        channels_first_comment = (build_channels_kit(plan).get("first_comment") or "").strip()

    try:
        scheduled = _parse_schedule(params.get("scheduled_at"))
    except ValueError as exc:
        return _fail(str(exc))

    existing = (
        session.query(PublishJob)
        .filter_by(source_type=_SOURCE, source_id=str(job.id), account_id=chosen.id, status="pending")
        .one_or_none()
    )
    if existing is None:
        existing = PublishJob(
            account_id=chosen.id,
            video_path=stored,
            title=title,
            description=description,
            tags_json=json.dumps(tags, ensure_ascii=False),
            source_type=_SOURCE,
            source_id=str(job.id),
            status="pending",
            scheduled_at=scheduled,
            comment_status="none",
        )
        session.add(existing)
        session.flush()
        verb = "已创建发布任务"
    else:
        existing.video_path = stored
        existing.title = title
        existing.description = description
        existing.tags_json = json.dumps(tags, ensure_ascii=False)
        existing.scheduled_at = scheduled
        session.add(existing)
        session.flush()
        verb = "已更新待发布任务"

    if channels_first_comment and not (existing.first_comment_text or "").strip():
        existing.first_comment_text = channels_first_comment
        session.add(existing)
        session.flush()

    from services.premium_video.video_review import record_release

    record_release(session, job, existing)
    return {
        "ok": True,
        "note": f"{verb} {existing.id}。{_account_label(chosen)}。{_when(scheduled)}",
        "jobs": [{"id": existing.id, "account_id": chosen.id, "scheduled_at": _when(scheduled)}],
    }


def _fail(note: str) -> dict:
    text = note if note.startswith("技能没有完成") else f"技能没有完成：{note}"
    return {"ok": False, "note": text, "jobs": []}


def account_options(session: Session) -> list[dict]:
    return [{"id": a.id, "name": _account_label(a), "platform": a.platform} for a in _eligible_accounts(session)]


def _eligible_accounts(session: Session) -> list[PublisherAccount]:
    rows = session.query(PublisherAccount).filter_by(status="active").all()
    return [row for row in rows if can_video_publish(row.platform)]


def _choose_account(accounts: list[PublisherAccount], params: dict) -> tuple[PublisherAccount | None, str]:
    account_id = str(params.get("account_id") or "").strip()
    platform = str(params.get("platform") or "").strip()
    if account_id:
        chosen = next((row for row in accounts if row.id == account_id), None)
        if chosen is None:
            return None, "技能没有完成：没有这个发布账号。\n" + _account_lines(accounts)
        return chosen, ""
    if platform:
        chosen = [row for row in accounts if _platform_matches(row.platform, platform)]
        if not chosen:
            return None, "技能没有完成：这个平台没有已登录且可以发视频的账号。\n" + _account_lines(accounts)
        if len(chosen) > 1:
            return None, "这个平台有多个账号，告诉我用哪一个。\n" + _account_lines(chosen)
        return chosen[0], ""
    if len(accounts) == 1:
        return accounts[0], ""
    return None, "有多个已登录账号，告诉我发到哪一个。\n" + _account_lines(accounts)


def _platform_matches(platform_id: str, query: str) -> bool:
    text = query.strip().lower()
    if not text:
        return False
    names = {platform_id.lower()}
    try:
        display = str(get_platform_config(platform_id).get("display_name") or "")
    except PlatformNotFoundError:
        display = ""
    if display:
        names.add(display.lower())
    if text in names:
        return True
    return bool(display) and text in display.lower() and len(text) >= 2


def _account_lines(accounts: list[PublisherAccount]) -> str:
    return "\n".join(f"- {_account_label(row)} account_id={row.id}" for row in accounts)


def _account_label(account: PublisherAccount) -> str:
    try:
        display = str(get_platform_config(account.platform).get("display_name") or account.platform)
    except PlatformNotFoundError:
        display = account.platform
    nickname = (account.nickname or "").strip() or "未命名"
    return f"{display} / {nickname}"


def _default_title(session: Session, job: PremiumVideoJob) -> str:
    try:
        plan = json.loads(job.plan_json or "{}")
    except json.JSONDecodeError:
        plan = {}
    if isinstance(plan, dict):
        title = str(plan.get("title") or "").strip()
        if title:
            return title
    article = session.get(IngestedArticle, job.entry_article_id)
    if article is not None and (article.title or "").strip():
        return article.title.strip()
    return ""


def _tags(raw) -> list[str]:
    if isinstance(raw, str):
        items = [part for part in raw.replace("，", ",").split(",")]
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    cleaned: list[str] = []
    for item in items:
        text = str(item).strip().lstrip("#")
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned[:20]


def _parse_schedule(raw) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    text = text.replace(" ", "T")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("定时发布时间要写成北京时间，例如 2026-11-16T08:00:00") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_BEIJING)
    utc = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    if utc <= datetime.utcnow():
        raise ValueError("定时发布时间必须晚于当前时间")
    return utc


def _when(scheduled: datetime | None) -> str:
    if scheduled is None:
        return "没有指定时间，队列会尽快发布。"
    local = scheduled.replace(tzinfo=timezone.utc).astimezone(_BEIJING)
    return f"定时：北京时间 {local.strftime('%Y-%m-%d %H:%M')}。"
