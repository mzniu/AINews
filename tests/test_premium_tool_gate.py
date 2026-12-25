import json

from services.premium_video.tool_gate import block_reason
from src.db.models.premium_video import PremiumVideoJob


def test_open_material_always_allowed():
    job = PremiumVideoJob(stage="plan", mode="plan", status="active", entry_article_id="a", plan_json="{}")
    assert block_reason(job, "open_article") == ""
    assert block_reason(job, "avatar") == ""


def test_narrate_blocked_without_lines():
    job = PremiumVideoJob(stage="plan", mode="plan", status="active", entry_article_id="a", plan_json="{}")
    assert block_reason(job, "narrate")


def test_narrate_allowed_with_lines():
    plan = json.dumps({"lines": [{"id": "l1", "text": "测试口播"}]})
    job = PremiumVideoJob(stage="plan", mode="plan", status="active", entry_article_id="a", plan_json=plan)
    assert block_reason(job, "narrate") == ""


def test_render_blocked_without_narration():
    plan = json.dumps({"lines": [{"id": "l1", "text": "测试"}]})
    job = PremiumVideoJob(
        stage="narration",
        mode="plan",
        status="active",
        entry_article_id="a",
        plan_json=plan,
        timeline_json="{}",
    )
    assert block_reason(job, "render")