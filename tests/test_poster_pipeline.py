"""media_pipeline attaches poster copy for poster templates."""
from __future__ import annotations

import json
from types import SimpleNamespace

from services.ingestion import media_pipeline


def _article():
    return SimpleNamespace(
        title="MiniMax 发布 M4",
        content_text="MiniMax 发布 M4，总参数 2.74万亿。",
        summary="",
        video_draft_json="{}",
    )


def test_attach_generates_and_persists(monkeypatch):
    seen = {}

    def fake_generate(*, title, content, draft, **kwargs):
        seen["title"] = title
        return {"cover_lines": [{"text": "x", "role": "hook"}], "fallback": False, "fact_gate_violations": []}

    monkeypatch.setattr(media_pipeline, "generate_poster_copy", fake_generate)
    article = _article()
    draft = {"main_line1": "MiniMax 发布 M4"}
    step = media_pipeline._attach_poster_copy(article, draft)
    assert seen["title"] == "MiniMax 发布 M4"
    assert step == {"fallback": False, "violations": []}
    assert json.loads(article.video_draft_json)["poster_copy"]["cover_lines"][0]["text"] == "x"


def test_attach_reuses_existing_model_copy(monkeypatch):
    def boom(**_):
        raise AssertionError("should not regenerate")

    monkeypatch.setattr(media_pipeline, "generate_poster_copy", boom)
    from services.ingestion.poster_copy import POSTER_COPY_VERSION, source_fingerprint

    draft = {
        "poster_copy": {
            "cover_lines": [{"text": "x", "role": "hook"}],
            "title_lines": ["x"],
            "body_lines": ["y"],
            "fallback": False,
            "strategy_version": POSTER_COPY_VERSION,
            "source_fingerprint": source_fingerprint(
                "MiniMax 发布 M4", "MiniMax 发布 M4，总参数 2.74万亿。"
            ),
        }
    }
    assert media_pipeline._attach_poster_copy(_article(), draft) == {"skipped": True, "reused": True}


def test_attach_regenerates_previous_fallback(monkeypatch):
    calls = []
    monkeypatch.setattr(
        media_pipeline,
        "generate_poster_copy",
        lambda **_: calls.append(1) or {"cover_lines": [], "fallback": True, "fact_gate_violations": ["9"]},
    )
    draft = {"poster_copy": {"cover_lines": [{"text": "x", "role": "hook"}], "fallback": True}}
    step = media_pipeline._attach_poster_copy(_article(), draft)
    assert calls == [1]
    assert step == {"fallback": True, "violations": ["9"]}


def test_attach_regenerates_legacy_copy_and_updates_publish_fields(monkeypatch):
    from services.ingestion.poster_copy import POSTER_COPY_VERSION, source_fingerprint

    calls = []
    monkeypatch.setattr(
        media_pipeline,
        "generate_poster_copy",
        lambda **_: calls.append(1)
        or {
            "cover_lines": [{"text": "教程上线", "role": "hook"}],
            "title_lines": ["教程上线", "开发者可直接接入"],
            "body_lines": ["官方教程说明接入步骤。"],
            "publish_caption": "官方教程上线，开发者可了解接入步骤。#AI",
            "source_label": "OFFICIAL · Test",
            "fallback": False,
        },
    )
    draft = {
        "main_line1": "旧标题",
        "poster_copy": {
            "cover_lines": [{"text": "旧标题", "role": "hook"}],
            "title_lines": ["旧标题"],
            "body_lines": ["旧正文"],
            "fallback": False,
            "strategy_version": POSTER_COPY_VERSION,
            "source_fingerprint": source_fingerprint("过期标题", "过期正文"),
        },
    }
    article = _article()
    article.content_text = "官方教程上线，开发者可了解接入步骤。"
    article.title = "官方 Agent 教程"
    step = media_pipeline._attach_poster_copy(article, draft)
    assert calls == [1]
    assert draft["main_line1"] == "教程上线"
    assert draft["poster_copy"]["strategy_version"] == POSTER_COPY_VERSION
    assert step == {"fallback": False, "violations": []}


def test_attach_preserves_manually_edited_poster_copy(monkeypatch):
    monkeypatch.setattr(
        media_pipeline,
        "generate_poster_copy",
        lambda **_: (_ for _ in ()).throw(AssertionError("manual copy should be preserved")),
    )
    draft = {
        "main_line1": "人工标题",
        "poster_copy": {"manual_edit": True, "publish_caption": "人工发布文案"},
    }
    assert media_pipeline._attach_poster_copy(_article(), draft) == {
        "skipped": True,
        "reused": True,
        "manual_edit": True,
    }


def test_poster_template_generates_specialized_copy_without_generic_draft(monkeypatch):
    from services.ingestion.render_templates import get_render_template

    copy = {
        "cover_lines": [{"text": "官方教程上线", "role": "result"}],
        "title_lines": ["官方教程上线"],
        "body_lines": ["开发者可以按步骤接入工作流。"],
        "publish_caption": "官方教程上线，开发者可以按步骤接入工作流。#AI",
        "source_label": "OFFICIAL · Test",
    }
    monkeypatch.setattr(media_pipeline, "generate_poster_copy", lambda **_: copy)
    monkeypatch.setattr(
        media_pipeline,
        "generate_video_content",
        lambda **_: (_ for _ in ()).throw(AssertionError("generic copy should not run")),
    )
    draft = media_pipeline._generate_pipeline_draft(
        session=None,
        article=_article(),
        content_text="官方教程上线，开发者可以按步骤接入工作流。",
        cfg={"render_template": get_render_template("tech_news_poster")},
    )
    assert draft["poster_copy"]["publish_caption"].startswith("官方教程上线")
    assert draft["main_line1"] == "官方教程上线"


def test_rank_prefers_demonstrations_over_high_scores_and_drops_filler():
    from services.ingestion.video_image_selection import rank_poster_images

    pool = [
        {"source_id": str(i), "caption": text, "selection_tier": "own"}
        for i, text in enumerate(["公司标志", "广告片", "窗口", "办公场景", "街景", "FeatureX 波形", "FeatureX 解码"])
    ]
    pool.append({"source_id": "x", "caption": "FeatureX 素材", "selection_tier": "library"})
    poster = {"shot_ids": ["5", "6", "4"], "title_lines": ["FeatureX 声音解码", "浏览器播放"]}
    first = rank_poster_images(pool, poster, min_count=len(pool), max_count=len(pool))
    assert len(first) == len(pool)
    chosen = rank_poster_images(first[:5], poster, min_count=2, max_count=5)
    assert [item["source_id"] for item in chosen] == ["5", "6"]
    assert len(rank_poster_images(pool, poster, min_count=4, max_count=5)) >= 4
    assert pool[0]["source_id"] == "0"


def test_poster_with_own_valid_evidence_skips_unrelated_library(monkeypatch):
    from services.ingestion import video_image_selection as selection

    own = [
        {"source_id": key, "local_path": key, "caption": key, "selection_tier": "own"}
        for key in ("illustration", "demo", "chart")
    ]
    monkeypatch.setattr(selection, "_own_grade_pool", lambda session, article_id, grade: own if grade == "A" else [])
    monkeypatch.setattr(selection, "is_renderable_local_image", lambda path: path != "illustration")
    monkeypatch.setattr(selection, "dedupe_image_entries", lambda entries, **_: entries)
    monkeypatch.setattr(selection, "_grade_pools_for_article", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError()))
    result = selection.select_video_flash_images(
        None, SimpleNamespace(id="a"), max_count=5, min_count=2,
        poster_copy={"shot_ids": ["chart", "demo"], "title_lines": ["标题"]},
    )
    assert result.ok and [img["local_path"] for img in result.images] == ["chart", "demo"]


def test_library_search_uses_subject_shared_by_headlines_and_source_illustration():
    from services.ingestion.video_image_selection import _poster_topic_terms

    terms = _poster_topic_terms(
        {"title_lines": ["企业甲内存份额预计上升", "DRAM营收排名变化"]},
        [{"caption": "研究机构预测企业甲DRAM营收份额"}],
    )
    assert "dram" in terms and "预计" not in terms and "份额" not in terms
    assert "机构" not in terms


def test_regenerate_uses_selected_poster_for_nonposter_draft(monkeypatch):
    from services.ingestion import video_draft_regenerate as regen
    from services.ingestion.render_templates import get_render_template

    spec = get_render_template("tech_news_poster")
    monkeypatch.setattr(regen, "load_media_pipeline_config", lambda: {"render_template": spec})
    seen = []

    def generate(**kwargs):
        seen.append(kwargs["strategy_version"])
        return {"title_lines": ["游戏助手", "侧栏提问", "不用切屏"], "body_lines": ["示例。"]}

    monkeypatch.setattr(regen, "generate_poster_copy", generate)
    session = SimpleNamespace(commit=lambda: None, refresh=lambda _: None)
    article = _article()
    regen.regenerate_video_draft_content(session, article)
    assert seen == ["editorial-v3"]
    assert json.loads(article.video_draft_json)["sub_title"] == "不用切屏"
