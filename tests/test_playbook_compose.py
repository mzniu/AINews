"""Playbook text is appended to the user message, never the system role."""
from __future__ import annotations

from services.copy_agent.compose import compose_copy_messages
from services.copy_agent.default_playbook import load_default_playbook_body


def test_compose_uses_default_playbook_when_none():
    msgs = compose_copy_messages(
        methodology_user="USER", playbook_body=None, system_role="SYS"
    )
    assert msgs[0]["content"] == "SYS"
    assert msgs[1]["content"].startswith("USER")
    default_body = load_default_playbook_body()
    assert default_body
    assert msgs[1]["content"].startswith(f"USER\n\n【默认打法】\n{default_body}\n\n")


def test_compose_omits_playbook_when_explicit_empty():
    msgs = compose_copy_messages(
        methodology_user="USER", playbook_body="", system_role="SYS"
    )
    assert msgs[1]["content"] == "USER"


def test_compose_appends_playbook_to_user_only():
    msgs = compose_copy_messages(
        methodology_user="USER", playbook_body="对照放前三秒", system_role="SYS"
    )
    assert msgs[0]["content"] == "SYS"
    assert msgs[1]["content"].startswith("USER")
    assert "\n\n【打法】\n对照放前三秒\n\n" in msgs[1]["content"]
    assert msgs[1]["content"].rstrip().endswith("标题五行以宪法为准") or "标题五行以宪法为准" in msgs[1]["content"].split("【打法】", 1)[-1]


def test_generate_video_content_leaves_constitution_message_unchanged(monkeypatch):
    from types import SimpleNamespace

    from services.content_generation_service import generate_video_content

    captured = {}

    def fake_invoke(**kwargs):
        captured["messages"] = kwargs["messages"]
        return {"main_line1": "标题"}, SimpleNamespace(tokens_used=1, to_dict=lambda: {})

    monkeypatch.setattr(
        "services.content_generation_service.invoke_json_llm_with_compliance",
        fake_invoke,
    )
    monkeypatch.setattr(
        "services.content_generation_service._build_openai_client",
        lambda: (None, "deepseek-chat", "", {}),
    )
    generate_video_content(title="原标题", content="正文", playbook_body="")
    constitution = captured["messages"][1]["content"]
    system = captured["messages"][0]["content"]
    generate_video_content(title="原标题", content="正文")
    assert "【默认打法】" in captured["messages"][1]["content"]
    generate_video_content(title="原标题", content="正文", playbook_body="对照放前三秒")
    assert captured["messages"][0]["content"] == system
    played = captured["messages"][1]["content"]
    assert played.startswith(constitution + "\n\n【打法】\n对照放前三秒")
    assert played.index("【打法】") < played.index("标题五行以宪法为准")
