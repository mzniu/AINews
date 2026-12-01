from types import SimpleNamespace

from services.premium_video.publish_task import create_publish_task


def test_create_publish_task_rejects_invalid_plan_json():
    for plan_json in ("{", "[]"):
        result = create_publish_task(None, SimpleNamespace(plan_json=plan_json), {})
        assert result["ok"] is False
        assert result["jobs"] == []