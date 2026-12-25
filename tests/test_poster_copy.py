"""poster_copy: normalization, fallback, fact check."""
from __future__ import annotations

from services.ingestion.poster_copy import (
    build_poster_messages,
    check_poster_facts,
    fallback_poster_copy,
    generate_poster_copy,
    normalize_poster_copy,
    poster_copy_complete,
    resolve_poster_copy,
    template_uses_poster_copy,
)

MODEL_COPY = {
    "editorial_angle": "technical_result",
    "cover_lines": [
        {"text": "国产AI扔出重磅炸弹！", "role": "hook"},
        {"text": "MiniMax祭出", "role": "subject"},
        {"text": "2.74万亿参数开源巨兽M4！", "role": "number"},
        {"text": "多项评测登顶开源第一！", "role": "result"},
    ],
    "cover_emphasis": "M4！",
    "title_lines": ["国产AI扔出重磅炸弹！", "MiniMax祭出2.74万亿参数开源巨兽M4！", "多项评测登顶开源第一"],
    "body_lines": ["国产AI再迎重大突破！", "拥有2.74万亿总参数"],
    "publish_caption": "开源大模型排行榜又刷新了！ #MiniMax",
    "source_label": "OFFICIAL · MiniMax",
}

BASE_DRAFT = {
    "main_line1": "MiniMax 发布 M4",
    "main_line2": "参数到了2.74万亿",
    "sub_title": "开源榜单再刷新",
    "sub_title2": "",
    "summary": "小牛说：MiniMax 发布开源模型 M4，总参数 2.74 万亿。多项评测领先，已适配国产芯片。",
    "highlight_keywords": ["2.74万亿", "国产芯片"],
}


def test_template_uses_poster_copy():
    assert template_uses_poster_copy({"copy_profile": "poster_editorial"}) is True
    assert template_uses_poster_copy({"copy_profile": "poster_hype"}) is True
    assert template_uses_poster_copy({"copy_profile": ""}) is False
    assert template_uses_poster_copy(None) is False


def test_normalize_keeps_model_copy():
    copy = normalize_poster_copy(MODEL_COPY)
    assert [line["role"] for line in copy["cover_lines"]] == ["hook", "subject", "number", "result"]
    assert copy["cover_emphasis"] == "M4！"
    assert copy["source_label"] == "OFFICIAL · MiniMax"
    assert copy["fallback"] is False
    assert poster_copy_complete(copy) is True


def test_normalize_fills_missing_roles_and_caps_lines():
    copy = normalize_poster_copy(
        {"cover_lines": ["一", {"text": "二", "role": "bogus"}, "三", "四", "五"], "title_lines": ["a"] * 6}
    )
    assert [line["role"] for line in copy["cover_lines"]] == ["hook", "subject", "number", "result"]
    assert len(copy["title_lines"]) == 4


def test_concrete_cover_role_maps_to_existing_visual_number_role():
    copy = normalize_poster_copy(
        {"cover_lines": [{"text": "官方教程", "role": "concrete"}]}
    )
    assert copy["cover_lines"][0]["role"] == "number"


def test_emphasis_must_sit_in_a_number_or_result_line():
    raw = dict(MODEL_COPY, cover_emphasis="MiniMax")
    assert normalize_poster_copy(raw)["cover_emphasis"] == ""


def test_body_lines_drop_prefix_and_split_long_lines():
    long_line = "MiniMax正式发布开源旗舰M4，拥有2.74万亿总参数，支持百万Token上下文及原生多模态能力"
    copy = normalize_poster_copy({"body_lines": ["小牛说：国产AI再迎重大突破！", long_line]})
    assert copy["body_lines"][0] == "国产AI再迎重大突破！"
    assert len(copy["body_lines"]) >= 3
    assert "".join(copy["body_lines"][1:]) == long_line


def test_body_line_without_punctuation_is_split_to_fit_layout():
    long_line = "AgentWorkflow" * 8
    copy = normalize_poster_copy({"body_lines": [long_line]})
    assert len(copy["body_lines"]) > 1
    assert "".join(copy["body_lines"]) == long_line
    assert all(len(line) <= 44 for line in copy["body_lines"])


def test_fallback_builds_from_base_draft():
    copy = fallback_poster_copy(BASE_DRAFT)
    assert copy["fallback"] is True
    assert copy["title_lines"] == ["MiniMax 发布 M4", "参数到了2.74万亿", "开源榜单再刷新"]
    assert [line["role"] for line in copy["cover_lines"]] == ["hook", "subject", "number"]
    assert copy["body_lines"][0].startswith("MiniMax 发布开源模型 M4")
    assert not any(line.startswith("小牛说") for line in copy["body_lines"])
    assert copy["cover_emphasis"] == ""


def test_resolve_prefers_stored_complete_copy():
    draft = dict(BASE_DRAFT, poster_copy=MODEL_COPY)
    assert resolve_poster_copy(draft)["cover_emphasis"] == "M4！"
    draft_without = dict(BASE_DRAFT, poster_copy={"cover_lines": []})
    assert resolve_poster_copy(draft_without)["fallback"] is True


def test_fact_check_flags_numbers_missing_from_source():
    copy = normalize_poster_copy(MODEL_COPY)
    ok = check_poster_facts(copy, "MiniMax 发布 M4，总参数 2.74万亿。")
    assert ok["passed"] is True
    bad = check_poster_facts(copy, "MiniMax 发布 M4。")
    assert bad["passed"] is False
    assert "2.74" in bad["violations"]


def test_fact_check_covers_caption_and_source_label():
    copy = normalize_poster_copy(dict(MODEL_COPY, publish_caption="开源榜单前99名全刷新！"))
    result = check_poster_facts(copy, "MiniMax 发布 M4，总参数 2.74万亿。")
    assert result["passed"] is False
    assert result["violations"] == ["99"]
    labeled = normalize_poster_copy(dict(MODEL_COPY, source_label="OFFICIAL · 2077"))
    assert "2077" in check_poster_facts(labeled, "MiniMax 发布 M4，总参数 2.74万亿。")["violations"]


def test_text_lines_take_dict_text_and_skip_other_items():
    copy = normalize_poster_copy(
        {"title_lines": [{"text": "标题一"}, 42, None, ["x"], "标题二"], "body_lines": [{"text": "正文", "role": "hook"}]}
    )
    assert copy["title_lines"] == ["标题一", "标题二"]
    assert copy["body_lines"] == ["正文"]


SOURCE_TITLE = "MiniMax 发布开源模型 M4"
SOURCE_BODY = "MiniMax 今日发布开源模型 M4，总参数 2.74万亿，多项评测开源第一。"


def test_build_messages_carries_rules_and_source():
    messages = build_poster_messages(title=SOURCE_TITLE, content=SOURCE_BODY, draft=BASE_DRAFT)
    assert messages[0]["role"] == "system"
    assert "cover_lines" in messages[1]["content"]
    assert SOURCE_BODY in messages[1]["content"]
    assert "MiniMax 发布 M4" in messages[1]["content"]


def test_legacy_strategy_returns_model_copy_when_facts_pass():
    calls = []

    def complete(messages):
        calls.append(messages)
        return MODEL_COPY

    copy = generate_poster_copy(title=SOURCE_TITLE, content=SOURCE_BODY, draft=BASE_DRAFT, complete=complete, strategy_version="editorial-v1")
    assert len(calls) == 1
    assert copy["fallback"] is False
    assert copy["cover_emphasis"] == "M4！"


def test_generate_retries_then_falls_back_on_fact_violation():
    invented = dict(MODEL_COPY, body_lines=["参数暴涨到99万亿"])
    calls = []

    def complete(messages):
        calls.append(messages)
        return invented

    copy = generate_poster_copy(title=SOURCE_TITLE, content=SOURCE_BODY, draft=BASE_DRAFT, complete=complete)
    assert len(calls) == 2
    assert "99" in calls[1][1]["content"]
    assert "重新检查" in calls[1][1]["content"]
    assert copy["fallback"] is True
    assert "99" in copy["fact_gate_violations"]


def test_generate_falls_back_when_call_raises():
    def complete(messages):
        raise RuntimeError("no key")

    copy = generate_poster_copy(title=SOURCE_TITLE, content=SOURCE_BODY, draft=BASE_DRAFT, complete=complete)
    assert copy["fallback"] is True
    assert copy["title_lines"][0] == "MiniMax 发布 M4"
