from services.premium_video.content_studio_brief import suggest_content_studio_actions


def test_suggest_research_when_no_lines():
    payload = suggest_content_studio_actions({})
    assert payload["phase"] == "research"
    assert payload["next"]["skill"] == "open_article"


def test_suggest_wechat_when_copy_missing():
    plan = {
        "lines": [{"text": "口播"}],
        "chapters": [{"title": "章", "copy": "章节文案"}],
        "playbook": {"name": "测试打法"},
        "viral_copy_draft": {},
        "meta": {"copy_style": "khazix"},
    }
    payload = suggest_content_studio_actions(plan, stage="plan", user_phrase="卡兹克公号")
    assert payload["phase"] == "copy"
    assert payload["next"]["tool"] == "premium_write_wechat"
    first = payload["suggested_actions"][0]
    assert first["params_hint"] == {"wechat.style": "khazix"}


def test_suggest_enqueue_hint():
    payload = suggest_content_studio_actions({"lines": [{"text": "x"}]})
    assert "不要自动执行" in payload["enqueue_hint"]