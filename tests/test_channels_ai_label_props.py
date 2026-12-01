from types import SimpleNamespace

from services.premium_video.render_props import build_narrated_cut_props
from services.premium_video.channels_compliance import AI_DISCLOSURE


def _job(platform):
    import json
    plan = {"meta": {"platform": platform}, "lines": [{"id": "l1", "text": "对账会先被拿走。"}]}
    return SimpleNamespace(plan_json=json.dumps(plan), timeline_json="{}", materials_json="{}")


def test_channels_props_carry_the_disclosure():
    assert build_narrated_cut_props(_job("wechat_channels"))["aiDisclosure"] == AI_DISCLOSURE


def test_other_platforms_leave_the_label_blank():
    assert build_narrated_cut_props(_job("douyin"))["aiDisclosure"] == ""