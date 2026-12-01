from services.premium_video.cover_brief import build_cover_brief
from services.premium_video.channels_plan import channels_plan_warnings


def test_channels_cover_uses_meta_text():
    plan = {
        "title": "AI先动的是加班",
        "meta": {"platform": "wechat_channels", "cover_text": "饭碗要变", "series": "周一清单"},
        "lines": [],
    }
    cover = build_cover_brief(plan, job_id="job-1")["channels_cover"]
    assert cover["cover_text"] == "饭碗要变"
    assert cover["cover_style"] == "dark_bold"
    assert cover["series_badge"] == "周一清单"
    assert "AI 人脸" in cover["avoid"]


def test_cover_text_falls_back_to_six_characters():
    plan = {"title": "对账岗位在收缩", "meta": {"platform": "wechat_channels"}, "lines": []}
    cover = build_cover_brief(plan, job_id="job-2")["channels_cover"]
    assert cover["cover_text"] == "对账岗位在收"
    assert len(cover["cover_text"]) <= 6


def test_cover_matching_the_title_warns():
    plan = {
        "meta": {
            "platform": "wechat_channels",
            "cover_text": "对账",
            "angle": {"quadrant": "life_impact", "audience": "会计", "impact": "对账", "source_quote": "原文"},
            "template": "list3",
            "share_line": "对账会先被拿走",
            "forward_reason": "转给同事",
        },
        "title": "对账",
        "lines": [{"text": "对账会先被拿走。"}],
    }
    assert any("cover_text" in item for item in channels_plan_warnings(plan))