"""Attach a playbook to the user message. The system role stays the constitution."""
from __future__ import annotations

from services.copy_agent.default_playbook import load_default_playbook_body

PLAYBOOK_HEADER = "【打法】"
DEFAULT_PLAYBOOK_HEADER = "【默认打法】"
TITLE_CONTRACT_FOOTER = """【标题五行以宪法为准】
打法只约束口播 voiceover_script。main_line1、short_title、main_line2、sub_title、sub_title2 不按打法改写。
main_line2 有可反驳的点就必须以「网友：」开头，不要改成第二条事实。
sub_title 禁止「外行看」。sub_title2 没有可回答的争议就留空，不要默认写求证句。"""


def resolve_playbook_attachment(playbook_body: str | None) -> tuple[str, str]:
    """Return (header, body). Explicit None uses built-in default playbook."""
    if playbook_body is not None:
        body = (playbook_body or "").strip()
        return (PLAYBOOK_HEADER, body)
    body = load_default_playbook_body()
    return (DEFAULT_PLAYBOOK_HEADER, body)


def append_playbook_to_user_message(methodology_user: str, playbook_body: str | None) -> str:
    header, body = resolve_playbook_attachment(playbook_body)
    if not body:
        return methodology_user
    return f"{methodology_user}\n\n{header}\n{body}\n\n{TITLE_CONTRACT_FOOTER}"


def compose_copy_messages(
    *,
    methodology_user: str,
    playbook_body: str | None,
    system_role: str,
) -> list[dict]:
    user = append_playbook_to_user_message(methodology_user, playbook_body)
    return [
        {"role": "system", "content": system_role},
        {"role": "user", "content": user},
    ]
