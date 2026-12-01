from services.premium_video.channels_compliance import (
    AI_DISCLOSURE,
    channels_block_reason,
    uses_on_camera,
    with_ai_disclosure,
)


def _plan(on_camera=False, public=False):
    return {
        "meta": {"platform": "wechat_channels", "uses_public_figure": public},
        "lines": [{"text": "对账会先被拿走。", "on_camera": on_camera}],
    }


def test_douyin_is_not_blocked():
    assert channels_block_reason(
        _plan(on_camera=True),
        platform="douyin",
        likeness_authorized=False,
        title="月入十万",
        description="",
    ) == ""


def test_unauthorized_on_camera_blocks():
    reason = channels_block_reason(
        _plan(on_camera=True),
        platform="wechat_channels",
        likeness_authorized=False,
        title="对账",
        description=AI_DISCLOSURE,
    )
    assert "授权" in reason


def test_authorized_on_camera_passes():
    assert channels_block_reason(
        _plan(on_camera=True),
        platform="wechat_channels",
        likeness_authorized=True,
        title="对账",
        description=AI_DISCLOSURE,
    ) == ""


def test_income_and_public_figure_block():
    assert "月入" in channels_block_reason(
        _plan(), platform="wechat_channels", likeness_authorized=True,
        title="月入十万", description=AI_DISCLOSURE,
    )
    assert "公众人物" in channels_block_reason(
        _plan(public=True), platform="wechat_channels", likeness_authorized=True,
        title="对账", description=AI_DISCLOSURE,
    )


def test_disclosure_is_appended_and_kept_inside_the_limit():
    assert with_ai_disclosure("今天的对账").endswith(AI_DISCLOSURE)
    assert with_ai_disclosure(f"已经有了。{AI_DISCLOSURE}").count(AI_DISCLOSURE) == 1
    packed = with_ai_disclosure("字" * 1000, limit=1000)
    assert len(packed) <= 1000
    assert packed.endswith(AI_DISCLOSURE)
    over_limit = with_ai_disclosure("字" * 990 + f"。{AI_DISCLOSURE}", limit=1000)
    assert len(over_limit) <= 1000
    assert over_limit.endswith(AI_DISCLOSURE)
    assert over_limit.count(AI_DISCLOSURE) == 1


def test_on_camera_reads_plan_lines():
    assert uses_on_camera(_plan(on_camera=True)) is True
    assert uses_on_camera(_plan(on_camera=False)) is False