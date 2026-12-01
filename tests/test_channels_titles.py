from services.premium_video.title_suggestions import annotate_title, build_title_suggestions


def test_formula_priority():
    assert annotate_title("做财务的注意了")["formula"] == "identity_call"
    assert annotate_title("3个工具省一半")["formula"] == "number_promise"
    assert annotate_title("AI先取代的不是工人")["formula"] == "counter_intuitive"
    assert annotate_title("这事大厂没告诉你")["formula"] == "suspense_gap"
    assert annotate_title("同样加班他更早走")["formula"] == "comparison"


def test_channels_lint_flags_length_slang_and_income():
    long = annotate_title("这是一个明显超过十二个字的标题", platform_id="wechat_channels")
    assert any("12" in item for item in long["lint"])
    shock = annotate_title("震惊市场", platform_id="wechat_channels")
    assert any("震惊" in item for item in shock["lint"])
    money = annotate_title("月入三万", platform_id="wechat_channels")
    assert any("月入" in item for item in money["lint"])
    assert annotate_title("月入三万", platform_id="douyin")["lint"] == []


def test_channels_candidates_put_clean_titles_first():
    plan = {
        "viral_copy_draft": {
            "channels": {
                "title": "震惊这是一个很长的标题啊",
                "hook": "做财务的注意",
            }
        }
    }
    payload = build_title_suggestions(plan)
    row = next(item for item in payload["by_platform"] if item["platform_id"] == "wechat_channels")
    assert row["candidates"][0]["lint"] == []
    assert row["candidates"][0]["formula"] == "identity_call"