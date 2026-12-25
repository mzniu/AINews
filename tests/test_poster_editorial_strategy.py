"""TDD coverage for the editorial poster-news production path."""
from __future__ import annotations

from services.ingestion.poster_copy import (
    POSTER_COPY_VERSION,
    build_poster_messages,
    is_current_poster_copy,
    poster_copy_to_video_draft,
    source_fingerprint,
)
from services.ingestion.video_draft_patch import apply_video_draft_patch


def _copy():
    return {
        "editorial_angle": "practical_tutorial",
        "cover_lines": [
            {"text": "Anthropic发布新工具", "role": "hook"},
            {"text": "开发者可直接调用", "role": "subject"},
            {"text": "官方教程上线", "role": "result"},
        ],
        "cover_emphasis": "官方教程上线",
        "title_lines": [
            "Anthropic发布新工具",
            "开发者可直接调用",
            "官方教程上线",
        ],
        "body_lines": [
            "Anthropic公布了Managed Agent教程。",
            "开发者可以按步骤接入自己的工作流。",
            "官方文档还给出了完整示例。",
        ],
        "publish_caption": "Anthropic发布Managed Agent教程，开发者可按步骤接入工作流。#AI #开发者",
        "source_label": "OFFICIAL · Anthropic",
    }


def test_poster_copy_has_version_and_source_fingerprint():
    copy = _copy()
    draft = poster_copy_to_video_draft(
        copy,
        title="Anthropic Managed Agent教程上线",
        content="Anthropic公布了Managed Agent教程。开发者可以按步骤接入自己的工作流。",
    )
    assert draft["poster_copy"]["strategy_version"] == POSTER_COPY_VERSION
    assert draft["poster_copy"]["source_fingerprint"] == source_fingerprint(
        "Anthropic Managed Agent教程上线",
        "Anthropic公布了Managed Agent教程。开发者可以按步骤接入自己的工作流。",
    )
    assert draft["main_line1"] == "Anthropic发布新工具"
    assert draft["summary"] == "Anthropic公布了Managed Agent教程。开发者可以按步骤接入自己的工作流。官方文档还给出了完整示例。"
    assert draft["tags"] == "#AI #开发者"


def test_poster_copy_drops_stale_playbook_lineage():
    draft = poster_copy_to_video_draft(
        _copy(),
        title="标题",
        content="正文",
        base_draft={
            "main_line1": "旧稿",
            "playbook_attribution": "playbook",
            "playbook_version_id": "old-version",
            "copy_draft_id": "old-draft",
        },
    )
    assert draft["playbook_attribution"] == "regenerated"
    assert draft["playbook_version_id"] is None
    assert draft["copy_draft_id"] is None


def test_old_or_changed_poster_copy_is_not_current():
    copy = _copy()
    assert not is_current_poster_copy(copy, "原标题", "正文")
    copy["strategy_version"] = POSTER_COPY_VERSION
    copy["source_fingerprint"] = source_fingerprint("原标题", "正文")
    assert is_current_poster_copy(copy, "原标题", "正文")
    assert not is_current_poster_copy(copy, "原标题", "正文发生变化")


def test_prompt_uses_shareable_news_angles_without_hype_requirements():
    messages = build_poster_messages(title="标题", content="正文", draft={})
    instructions = messages[1]["content"]
    for angle in ("技术结果", "产品可用", "人物观点", "实用教程", "反常事件"):
        assert angle in instructions
    assert "没有数字钩子时可以不用数字" in instructions
    assert "至少一个具体数字" not in instructions


def test_manual_edit_marks_poster_copy_for_base_field_rendering():
    draft = {
        "main_line1": "旧标题",
        "poster_copy": {
            "strategy_version": POSTER_COPY_VERSION,
            "cover_lines": [{"text": "旧标题", "role": "hook"}],
            "title_lines": ["旧标题"],
            "body_lines": ["旧正文"],
        },
    }
    apply_video_draft_patch(draft, {"main_line1": "人工修改后的标题"})
    assert draft["poster_copy"]["manual_edit"] is True


def test_generated_copy_caps_body_at_seven_lines():
    from services.ingestion.poster_copy import normalize_poster_copy

    copy = normalize_poster_copy({"body_lines": [f"第{i}段正文内容" for i in range(10)]})
    assert len(copy["body_lines"]) == 7


def _mobile_copy():
    return {
        "editorial_angle": "product_availability",
        "cover_lines": [{"text": "读屏助手", "role": "subject"}, {"text": "游戏不用暂停", "role": "concrete"},
                        {"text": "边玩边问攻略", "role": "result"}],
        "title_lines": ["助手读取游戏画面", "攻略显示在侧栏", "提问无需切换窗口"],
        "body_lines": ["分屏后，一侧可以查看攻略。", "主屏继续运行游戏。", "助手可以看到当前画面。", "请先安装桌面软件。"],
        "publish_caption": "试玩前需要安装桌面软件。相关话题：游戏、读屏助手",
        "shot_order": [2, 1, 2, 0, -1, 7, "bad", True],
        "source_label": "OFFICIAL · 虚构来源",
    }


def test_editorial_shots_are_bound_to_supplied_assets_and_source():
    from services.ingestion.poster_copy import generate_poster_copy

    shots = [{"source_id": "a", "caption": "主机"}, {"source_id": "b", "caption": "分屏演示"}]

    def generate(messages):
        assert "分屏演示" in messages[1]["content"]
        return _mobile_copy()

    copy = generate_poster_copy(
        title="读屏助手", content="分屏查看游戏攻略，需安装桌面软件。",
        source_url="https://example.net/article?x=4", draft={}, visuals=shots, complete=generate,
    )
    assert not copy["fallback"]
    assert copy["shot_ids"] == ["b", "a"]
    assert copy["source_label"] == "SOURCE · example.net"
    draft = poster_copy_to_video_draft(copy, title="读屏助手", content="正文")
    assert draft["poster_copy"]["shot_ids"] == ["b", "a"]
    assert draft["tags"] == "#游戏 #读屏助手"


def test_wrong_units_and_digit_substrings_never_pass():
    from services.ingestion.poster_copy import check_poster_facts

    source = "约1500美元，预计增长4个百分点。采样率16 kHz。"
    for claim in ("1500万", "150元", "150", "4%", "16Hz", "1500欧元"):
        assert not check_poster_facts({"body_lines": [claim]}, source)["passed"]
    assert check_poster_facts({"body_lines": ["约1500美元，4个百分点，16kHz"]}, source)["passed"]


def test_repeated_title_reprompts_then_accepts_correction():
    from services.ingestion.poster_copy import generate_poster_copy

    calls = []

    def complete(messages):
        calls.append(messages[1]["content"])
        if len(calls) == 1:
            return dict(_mobile_copy(), title_lines=["读屏助手！", "读屏助手"])
        return _mobile_copy()

    copy = generate_poster_copy(title="读屏助手", content="游戏中可问攻略。", draft={}, complete=complete)
    assert len(calls) == 2 and "重复" in calls[-1]
    assert not copy["fallback"]


def test_forecast_cannot_be_presented_as_a_result_or_wrong_margin():
    from services.ingestion.poster_copy import generate_poster_copy

    raw = dict(_mobile_copy(), title_lines=["甲公司占比38%", "反超乙公司28%"])
    result = generate_poster_copy(
        title="市场份额预计变化", content="甲公司预计占38%，乙公司预计占28%。",
        draft={}, complete=lambda _: raw,
    )
    assert result["fallback"]
    assert "不确定性" in result["generation_error"] and "领先幅度" in result["generation_error"]


def test_bad_unit_in_one_caption_sentence_does_not_discard_verified_draft():
    from services.ingestion.poster_copy import generate_poster_copy

    first = "用户在游戏中可以一边查看敌人的状态，一边在侧边栏提出问题，助手能够结合实时画面作答。"
    last = "系统要求安装桌面客户端，首次启动前需要配置好对应服务的接口。"
    result = generate_poster_copy(
        title="读屏助手", content=first + "价格为1500美元。" + last, draft={}, attempts=1,
        complete=lambda _: dict(_mobile_copy(), publish_caption=first + "课程成本为1500万。" + last + " #游戏"),
    )
    assert result["fallback"] is False
    assert result["publish_caption"] == first + last + " #游戏"


def test_portrait_hints_survive_save_but_cannot_inject_or_replace_edited_text():
    from services.ingestion.poster_copy import generate_poster_copy, resolve_poster_copy

    raw = dict(_mobile_copy(), title_highlights=["助手", "99%"], cover_highlights=["读屏助手", {"text": "假词"}])
    copy = generate_poster_copy(title="游戏助手", content="提问", draft={}, complete=lambda _: raw)
    assert not copy["fallback"]
    draft = poster_copy_to_video_draft(copy, title="游戏助手", content="提问")
    assert draft["poster_copy"]["title_highlights"] == ["助手", ""]
    assert draft["poster_copy"]["cover_highlights"] == ["", ""]
    apply_video_draft_patch(draft, {"main_line1": "玩家可以直接提问"})
    edited = resolve_poster_copy(draft)
    assert "助手" not in edited["title_highlights"]
    assert edited["title_lines"][0] == "玩家可以直接提问"


def test_portrait_prompt_and_explicit_v2_are_separate():
    from services.ingestion.poster_copy import generate_poster_copy

    default = build_poster_messages(title="标题", content="正文", draft={})
    assert "9:16" in default[1]["content"] and "三行" in default[1]["content"]
    assert "3:4" not in default[0]["content"]
    legacy = build_poster_messages(title="标题", content="正文", draft={}, strategy_version="editorial-v2")
    assert "固定两行" in legacy[1]["content"]
    raw = _mobile_copy()
    raw.update(cover_lines=raw["cover_lines"][:2], title_lines=raw["title_lines"][:2], body_lines=raw["body_lines"][:2])
    v2 = generate_poster_copy(
        title="游戏助手", content="提问", draft={}, strategy_version="editorial-v2",
        complete=lambda _: raw, visuals=[{"source_id": "shot", "caption": "分屏"}],
    )
    assert not v2["fallback"] and v2["shot_ids"] == ["shot"]


def test_portrait_rejects_decorative_dates_and_domains_but_keeps_durations():
    from services.ingestion.poster_copy import generate_poster_copy, resolve_poster_copy

    raw = _mobile_copy()
    raw["body_lines"][0] = "示例中，助手可在4.57秒内分析画面并给出路线建议。"
    for bad in ("网址example.net", "来源：某媒体", "2026.12.18", "12月18日"):
        answers = iter([dict(raw, title_lines=[bad, *raw["title_lines"][1:]]), raw])
        copy = generate_poster_copy(
            title="游戏助手", content="2026年12月18日，约4.57秒内给出建议。", draft={}, complete=lambda _: next(answers),
        )
        assert not copy["fallback"] and copy["title_lines"] == raw["title_lines"]
        draft = poster_copy_to_video_draft(copy, title="游戏助手", content="正文")
        assert resolve_poster_copy(draft)["body_lines"][0] == raw["body_lines"][0].replace("4.57", "约4.57")


def test_portrait_forecast_requires_qualifier_in_body_too():
    from services.ingestion.poster_copy import generate_poster_copy

    raw = _mobile_copy()
    raw["cover_lines"][0]["text"] = "预计推出助手"
    raw["title_lines"][0] = "预计新增助手"
    raw["publish_caption"] = "预计会有新助手。"
    result = generate_poster_copy(
        title="助手预计推出", content="预计推出游戏助手。", draft={}, attempts=1, complete=lambda _: raw,
    )
    assert result["fallback"] and "正文须保留原文中的不确定性" in result["generation_error"]
