"""WeChat Channels first comment, group share blurbs, and series metadata."""
from __future__ import annotations

import json

_EMPTY_KIT = {"first_comment": "", "group_share_texts": [], "series": {}}

_SERIES_KEYS = ("name", "badge", "opening", "closing")

_GROUP_TEMPLATES = (
    "这条我讲得对不对：{forward_reason}",
    "想转给具体的人：{forward_reason}",
    "你们那边是不是也这样？{forward_reason}",
)


def parse_series(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _plan_meta(plan: dict) -> dict:
    meta = plan.get("meta")
    return meta if isinstance(meta, dict) else {}


def _series_from_plan(meta: dict) -> dict:
    raw = meta.get("series")
    if isinstance(raw, dict):
        name = str(raw.get("name") or "").strip()
        if name:
            return {k: str(raw.get(k) or "").strip() for k in _SERIES_KEYS if str(raw.get(k) or "").strip()}
        return parse_series(json.dumps(raw, ensure_ascii=False)) if raw else {}
    if isinstance(raw, str) and raw.strip():
        return {"name": raw.strip()}
    return {}


def build_channels_kit(plan: dict) -> dict:
    meta = _plan_meta(plan)
    platform = str(meta.get("platform") or "").strip()
    if platform != "wechat_channels":
        return dict(_EMPTY_KIT)

    forward_reason = str(meta.get("forward_reason") or "").strip()
    first_comment = str(meta.get("comment_question") or "").strip()
    group_share_texts = [tpl.format(forward_reason=forward_reason) for tpl in _GROUP_TEMPLATES]
    series = _series_from_plan(meta)
    return {
        "first_comment": first_comment,
        "group_share_texts": group_share_texts,
        "series": series,
    }


def set_account_series(session, account_id: str, series: dict) -> dict:
    from src.db.models.publishing import PublisherAccount

    account = session.get(PublisherAccount, account_id)
    if account is None:
        raise ValueError("账号不存在")
    name = str((series or {}).get("name") or "").strip()
    if not name:
        account.series_json = "{}"
        return {}
    kept = {
        key: str(series.get(key) or "").strip()
        for key in _SERIES_KEYS
        if str(series.get(key) or "").strip()
    }
    account.series_json = json.dumps(kept, ensure_ascii=False)
    return kept


_NEXT_HOOK_PREFIX = "下一条可以用这条评论开场："


def next_hook_from_comments(texts: list[str]) -> str:
    if not texts:
        return ""
    return _NEXT_HOOK_PREFIX + str(texts[0])[:40]