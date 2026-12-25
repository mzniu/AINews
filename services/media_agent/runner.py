"""One closed-tool turn for a media-agent work."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from services.media_agent.render import enqueue_work_render, render_action
from services.media_agent.works import add_message, bind_article
from src.db.models.media_agent import MediaAgentMessage, MediaAgentWork

TOOL_NAMES = (
    "search_articles",
    "open_article",
    "search_hot",
    "rank_playbook",
    "draft_copy",
    "fact_check",
    "pick_images",
    "render_cover",
    "start_video",
    "ask_user",
)

CONFIRM_WORDS = {"确认", "同意", "出片"}


def default_complete(messages: list) -> str:
    try:
        from services.content_generation_service import _build_openai_client
        from services.model_config.token_usage import complete_chat

        client, model, _base_url, profile = _build_openai_client()
        response = complete_chat(
            client,
            kind="language",
            profile=profile,
            task="media_agent",
            model=model,
            messages=messages,
            temperature=0.2,
        )
        content = (response.choices[0].message.content or "").strip()
        if content.startswith("```"):
            content = content.strip("`")
            if content.lower().startswith("json"):
                content = content[4:].strip()
        if not content:
            raise RuntimeError("模型没有返回内容")
        return content
    except Exception as exc:
        return json.dumps({"say": f"模型没有接通：{exc}", "plan": [], "tool": None}, ensure_ascii=False)


def _model_messages(work: MediaAgentWork, text: str) -> list[dict]:
    names = "、".join(TOOL_NAMES)
    system = (
        "你是口播成片助手。只输出一个 JSON 对象，不要 markdown。"
        '格式 {"say":"给用户的一句话","plan":[],"tool":null}。'
        f"执行模式的 tool.name 只能是：{names}。没有动作时 tool 为 null。"
        "arguments：search_articles 用 q，open_article 用 article_id，search_hot 用 title，"
        "draft_copy 用 fields 和 overwrite，ask_user 用 question，其余为 {}。"
        "用户要写或改口播、文案时用 draft_copy。用户要出片时用 start_video，不要声称已经出片。"
        "用户要找资讯时用 search_articles。计划模式只填 3 到 7 步的 plan，tool 为 null。"
        "不要只回复收到。"
    )
    bound = "已有主素材" if work.article_id else "还没有主素材"
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": f"模式={work.mode}。{bound}。用户说：{text}"},
    ]


def _edited(work: MediaAgentWork) -> set[str]:
    try:
        data = json.loads(work.edited_fields_json or "[]")
    except json.JSONDecodeError:
        return set()
    return set(data) if isinstance(data, list) else set()


def _awaiting(session: Session, work: MediaAgentWork) -> bool:
    row = (
        session.query(MediaAgentMessage)
        .filter(MediaAgentMessage.work_id == work.id, MediaAgentMessage.role == "agent")
        .order_by(MediaAgentMessage.created_at.desc())
        .first()
    )
    if row is None or not row.card_json:
        return False
    try:
        card = json.loads(row.card_json)
    except json.JSONDecodeError:
        return False
    return bool(card.get("awaiting_render_confirm"))


def _detail(result) -> str:
    if isinstance(result, dict):
        detail = result.get("detail") or ""
        if detail:
            return str(detail)
        items = result.get("items") or []
        if items:
            return f"找到 {len(items)} 条"
    return "完成"


def run_turn(session: Session, work: MediaAgentWork, text: str, *, complete, tools) -> list[dict]:
    written: list[MediaAgentMessage] = []
    cleaned = (text or "").strip()
    if cleaned:
        written.append(add_message(session, work, "user", cleaned))
    if cleaned in CONFIRM_WORDS and _awaiting(session, work):
        result = enqueue_work_render(session, work)
        body = "已加入出片任务" if result.get("enqueued") else (result.get("reason") or "未能出片")
        written.append(add_message(session, work, "agent", body))
        return [_public(row) for row in written]

    raw = complete(_model_messages(work, cleaned))
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {"say": raw, "plan": [], "tool": None}
    if work.mode == "plan":
        plan = data.get("plan") or []
        if not (isinstance(plan, list) and 3 <= len(plan) <= 7 and all(isinstance(item, str) for item in plan)):
            written.append(add_message(session, work, "agent", "计划需要 3 到 7 步"))
            return [_public(row) for row in written]
        work.plan_json = json.dumps(plan, ensure_ascii=False)
        written.append(add_message(session, work, "agent", str(data.get("say") or "先看计划")))
        return [_public(row) for row in written]

    say = str(data.get("say") or "")
    if say:
        written.append(add_message(session, work, "agent", say))
    tool = data.get("tool")
    if not tool:
        return [_public(row) for row in written]
    name = str(tool.get("name") or "")
    args = tool.get("arguments") or {}
    if name not in TOOL_NAMES:
        written.append(add_message(session, work, "agent", "我只能做这几件事：" + "、".join(TOOL_NAMES)))
        return [_public(row) for row in written]
    if name == "ask_user":
        written.append(add_message(session, work, "agent", str(args.get("question") or "需要你补充一下")))
        return [_public(row) for row in written]
    if name == "draft_copy":
        fields = set(args.get("fields") or [])
        if not args.get("overwrite") and _edited(work).intersection(fields):
            written.append(add_message(session, work, "agent", "这些字段已改过，是否覆盖？"))
            return [_public(row) for row in written]
    if name == "start_video":
        action = render_action(session, work)
        card = json.dumps(
            {"name": "start_video", "state": "pending", "awaiting_render_confirm": True, "detail": action["summary"]},
            ensure_ascii=False,
        )
        written.append(add_message(session, work, "agent", action["summary"], card))
        return [_public(row) for row in written]

    fn = (tools or {}).get(name)
    if fn is None:
        written.append(add_message(session, work, "agent", "我只能做这几件事：" + "、".join(TOOL_NAMES)))
        return [_public(row) for row in written]
    result = None
    error = None
    for _attempt in range(2):
        try:
            result = fn(**args)
            error = None
            break
        except Exception as exc:
            error = exc
    if error is not None:
        card = json.dumps({"name": name, "state": "error", "detail": str(error)}, ensure_ascii=False)
        written.append(add_message(session, work, "agent", str(error), card))
        return [_public(row) for row in written]
    if name in ("search_articles", "search_hot") and isinstance(result, dict):
        items = result.get("items") or []
        if len(items) == 1 and items[0].get("id"):
            bind_article(session, work, items[0]["id"])
        if not items and result.get("detail"):
            detail = str(result["detail"])
        else:
            detail = _detail(result)
    else:
        detail = _detail(result)
    card = json.dumps({"name": name, "state": "done", "detail": detail}, ensure_ascii=False)
    written.append(add_message(session, work, "agent", detail, card))
    if work.stop_requested:
        work.stop_requested = False
    return [_public(row) for row in written]


def _public(row: MediaAgentMessage) -> dict:
    card = {}
    if row.card_json:
        try:
            card = json.loads(row.card_json)
        except json.JSONDecodeError:
            card = {}
    return {"role": row.role, "body": row.body, "card": card}
