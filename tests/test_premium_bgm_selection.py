from types import SimpleNamespace

from services.premium_video.bgm import choose_digital_news_bgm


def test_talking_news_route_uses_the_energetic_historical_profile():
    job = SimpleNamespace(entry_article_id="news-bgm-test")
    plan = {
        "template_id": "flash_news_portrait",
        "meta": {"route": "talking_news"},
        "title": "OpenAI 发布新模型",
        "lines": [{"text": "OpenAI 发布新模型"}],
    }
    materials = {
        "articles": [
            {"id": "news-bgm-test", "title": "OpenAI 发布新模型", "text": "模型正式上线"}
        ]
    }

    selected = choose_digital_news_bgm(job, plan, materials)

    assert selected["profile"] == "news_energetic"
    assert selected["asset"].endswith(
        (
            "REVENGE.mp3",
            "Overturn(funk).mp3",
            "Levels-JordanBeats.mp3",
            "DeathIsNoMore.mp3",
            "起势了.mp3",
            "AINews-Ignition.mp3",
            "AINews-Ignition-B.mp3",
            "AINews-Accelerate.mp3",
            "AINews-Accelerate-B.mp3",
            "AINews-Quickcut.mp3",
            "AINews-Quickcut-B.mp3",
        )
    )


def test_non_news_route_keeps_the_balanced_profile():
    job = SimpleNamespace(entry_article_id="balanced-bgm-test")
    plan = {
        "template_id": "flash_news_portrait",
        "meta": {"route": "explainer_light"},
        "title": "模型基准测试结果",
        "lines": [{"text": "模型基准测试结果"}],
    }
    materials = {
        "articles": [
            {"id": "balanced-bgm-test", "title": "模型基准测试结果", "text": "实测结果"}
        ]
    }

    selected = choose_digital_news_bgm(job, plan, materials)

    assert selected["profile"] == "balanced"


def test_digital_news_respects_explicit_music_and_silence(monkeypatch):
    video = {"bgm_path": "static/music/Memories.mp3"}
    monkeypatch.setattr(
        "services.ingestion.render_templates.get_render_template",
        lambda _id: {"layout_kind": "poster_news", "video": video},
    )
    job = SimpleNamespace(entry_article_id="manual-choice")
    plan = {"title": "公司开源新模型", "template_id": "tech_news_poster"}
    assert choose_digital_news_bgm(job, plan, {})["asset"] == video["bgm_path"]
    plan["bgm"] = {"mode": "fixed", "asset": "static/music/Overturn.mp3"}
    chosen = choose_digital_news_bgm(job, plan, {})
    assert chosen["mode"] == "fixed"
    assert chosen["asset"] == "static/music/Overturn.mp3"
    plan["bgm"] = {"mode": "off"}
    assert choose_digital_news_bgm(job, plan, {})["asset"] == ""
    video.clear()
    video["random_bgm"] = False
    plan.pop("bgm")
    assert choose_digital_news_bgm(job, plan, {})["mode"] == "off"


def test_missing_fixed_asset_never_substitutes_an_automatic_track():
    job = SimpleNamespace(entry_article_id="fixed-missing")
    plan = {"title": "新模型发布", "bgm": {"mode": "fixed", "asset": ""}}
    assert choose_digital_news_bgm(job, plan, {})["mode"] == "off"
    plan["bgm"]["asset"] = "data/music/missing-selected-track.mp3"
    choice = choose_digital_news_bgm(job, plan, {})
    assert choice["mode"] == "fixed"
    assert choice["asset"] == plan["bgm"]["asset"]
    assert "不存在" in choice["reason"]
