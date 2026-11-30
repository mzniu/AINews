from services.premium_video.channels_plan import channels_plan_warnings, channels_target


def _plan(**meta):
    meta.setdefault("platform", "wechat_channels")
    return {"meta": meta, "lines": [{"text": "对账会先被拿走。"}, {"text": "转给同事。"}]}


def test_other_platforms_get_no_warnings():
    plan = {"meta": {"platform": "douyin"}, "lines": []}
    assert channels_target(plan) is False
    assert channels_plan_warnings(plan) == []


def test_missing_share_fields_warn_but_stay_a_list():
    warnings = channels_plan_warnings(_plan())
    assert any("angle" in item for item in warnings)
    assert any("share_line" in item for item in warnings)
    assert any("forward_reason" in item for item in warnings)


def test_one_person_without_quote_warns():
    warnings = channels_plan_warnings(_plan(
        template="one_person",
        angle={"quadrant": "life_impact", "audience": "会计", "impact": "对账", "source_quote": ""},
        share_line="对账会先被拿走",
        forward_reason="转给同事",
    ))
    assert any("source_quote" in item for item in warnings)


def test_long_sentence_and_slang_warn():
    plan = _plan(
        angle={"quadrant": "life_impact", "audience": "会计", "impact": "对账", "source_quote": "原文"},
        template="list3",
        share_line="对账会先被拿走",
        forward_reason="转给同事",
    )
    plan["lines"] = [{"text": "这件事情真的是太绝了我们一定要马上搞清楚它到底影响谁的饭碗。"}]
    warnings = channels_plan_warnings(plan)
    assert any("20" in item for item in warnings)
    assert any("绝了" in item for item in warnings)


def test_complete_plan_has_no_warnings():
    plan = _plan(
        angle={
            "quadrant": "life_impact",
            "audience": "做财务的上班族",
            "impact": "对账会先被接手",
            "source_quote": "对账岗位在收缩",
        },
        template="list3",
        share_line="对账会先被拿走",
        forward_reason="转给那个天天对账的同事",
    )
    assert channels_plan_warnings(plan) == []


def test_viral_saved_summary_includes_channels_warnings():
    from services.premium_video.content_studio_brief import _studio_summary_text

    plan = {
        "viral_copy": {"dir": "x"},
        "meta": {"platform": "wechat_channels"},
        "lines": [{"text": "口播"}],
    }
    summary = _studio_summary_text(plan)
    assert "视频号提醒" in summary
    assert "share_line" in summary