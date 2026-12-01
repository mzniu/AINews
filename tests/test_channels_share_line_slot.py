from services.premium_video.channels_plan import share_line_warning


def test_share_line_in_the_last_third_is_quiet():
    plan = {
        "meta": {"platform": "wechat_channels", "share_line": "对账会先被拿走"},
        "lines": [
            {"text": "开头", "duration": 10},
            {"text": "中间", "duration": 10},
            {"text": "对账会先被拿走", "duration": 10},
            {"text": "结尾", "duration": 5},
        ],
    }
    assert share_line_warning(plan) == ""


def test_share_line_in_the_opening_warns():
    plan = {
        "meta": {"platform": "wechat_channels", "share_line": "对账会先被拿走"},
        "lines": [
            {"text": "对账会先被拿走", "duration": 5},
            {"text": "后面还有很多", "duration": 30},
        ],
    }
    assert "60%" in share_line_warning(plan)


def test_non_channels_plan_is_quiet():
    plan = {"meta": {"platform": "douyin", "share_line": "对账会先被拿走"}, "lines": [{"text": "对账会先被拿走"}]}
    assert share_line_warning(plan) == ""