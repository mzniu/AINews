from services.premium_video.narration import edge_rate_for_plan


def test_channels_voice_is_slower():
    assert edge_rate_for_plan({"meta": {"platform": "wechat_channels"}}) == "-15%"


def test_other_platforms_keep_the_default_rate():
    assert edge_rate_for_plan({"meta": {"platform": "douyin"}}) == "+0%"
    assert edge_rate_for_plan({}) == "+0%"