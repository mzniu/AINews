"""Tests for media pipeline eligibility (S grade OR score >= 80)."""
from __future__ import annotations

from types import SimpleNamespace

from services.ingestion.media_pipeline_trigger import (
    build_manual_media_retry_config,
    load_media_pipeline_config,
    resolve_cover_intro_duration_sec,
    should_run_media_pipeline,
    viral_grade_from_article,
)


def test_load_media_pipeline_config_defaults(monkeypatch, tmp_path):
    # Exercise the shipped defaults even when a desktop user has customized a template.
    monkeypatch.setattr(
        "services.ingestion.render_templates.RENDER_TEMPLATES_LOCAL_PATH",
        tmp_path / "render_templates.local.yaml",
    )
    cfg = load_media_pipeline_config({"post_score_automation": {"media_pipeline": {}}})
    assert cfg["enabled"] is True
    assert cfg["trigger"]["min_grade"] == "S"
    assert cfg["trigger"]["min_score"] == 80
    assert cfg["trigger"]["min_viral_grade"] == "S"
    assert cfg["render_video"] is True
    assert cfg["min_selected_images"] == 3
    assert cfg["max_selected_images"] == 5
    assert cfg["background_image"] == "static/imgs/bg.png"
    assert cfg["cover_width"] == 1080
    assert cfg["cover_height"] == 1920
    assert cfg["render_template_id"] in {"flash_news_portrait", "chronicle_archive_tech_blue"}
    assert cfg["layout_kind"] in {"classic_overlay", "chronicle_frame"}
    assert cfg["auto_remove_watermark"] is True


def test_auto_remove_watermark_override():
    cfg = load_media_pipeline_config({"auto_remove_watermark": False})
    assert cfg["auto_remove_watermark"] is False


def test_poster_music_controls_survive_global_defaults_and_legacy_templates(monkeypatch):
    template = {"layout_kind": "poster_news", "video": {"random_bgm": False, "bgm_dir": "static/custom"}}
    monkeypatch.setattr("services.ingestion.media_pipeline_trigger.get_render_template", lambda _id: template)
    pipeline = {"random_bgm": True, "bgm_dir": "static/music"}
    settings = {"post_score_automation": {"media_pipeline": pipeline}}
    cfg = load_media_pipeline_config(settings)
    assert cfg["topic_bgm"] is True
    assert cfg["random_bgm"] is False
    assert cfg["bgm_dir"] == "static/custom"
    template["video"] = {"random_bgm": True, "bgm_dir": "static/music", "topic_bgm": True}
    pipeline.update(random_bgm=False, bgm_dir="static/my-music")
    cfg = load_media_pipeline_config(settings)
    assert cfg["random_bgm"] is False
    assert cfg["bgm_dir"] == "static/my-music"
    assert load_media_pipeline_config({"topic_bgm": False})["topic_bgm"] is False
    assert load_media_pipeline_config({"bgm_path": "track.mp3"})["bgm_path"] == "track.mp3"
    pipeline.update(random_bgm=True, bgm_dir="static/music")
    template.update(layout_kind="classic_overlay", video={"random_bgm": False, "bgm_dir": "static/custom"})
    cfg = load_media_pipeline_config(settings)
    assert cfg["random_bgm"] is True
    assert cfg["bgm_dir"] == "static/music"


def test_triggers_on_s_grade():
    assert should_run_media_pipeline(final_grade="S", final_total=70.0) is True


def test_triggers_on_score_80_even_if_grade_a():
    assert should_run_media_pipeline(final_grade="A", final_total=82.0) is True


def test_does_not_trigger_on_a_grade_below_80():
    assert should_run_media_pipeline(final_grade="A", final_total=75.0) is False


def test_does_not_trigger_when_neither_s_nor_score_threshold():
    assert should_run_media_pipeline(final_grade="A", final_total=75.0) is False
    assert should_run_media_pipeline(final_grade="B", final_total=60.0) is False


def test_triggers_on_viral_s_even_if_industry_below_threshold():
    assert (
        should_run_media_pipeline(
            final_grade="A",
            final_total=75.0,
            viral_grade="S",
        )
        is True
    )
    assert (
        should_run_media_pipeline(
            final_grade="B",
            final_total=60.0,
            viral_grade="S",
        )
        is True
    )


def test_viral_grade_from_article_reads_breakdown():
    article = SimpleNamespace(
        score_breakdown_json='{"final": {"viral_grade": "S"}, "viral": {"grade": "A"}}'
    )
    assert viral_grade_from_article(article) == "S"
    assert viral_grade_from_article(SimpleNamespace(score_breakdown_json=None)) == ""


def test_viral_a_does_not_trigger_when_industry_below_threshold():
    assert (
        should_run_media_pipeline(
            final_grade="A",
            final_total=75.0,
            viral_grade="A",
        )
        is False
    )


def test_score_80_triggers_without_s_grade():
    assert should_run_media_pipeline(final_grade="B", final_total=90.0) is True


def test_respects_disabled_config():
    cfg = {
        "post_score_automation": {
            "enabled": False,
            "media_pipeline": {"trigger": {"min_grade": "S", "min_score": 80}},
        }
    }
    assert should_run_media_pipeline(final_grade="S", final_total=90.0, config=cfg) is False


def test_min_grade_a_triggers_on_a_grade_even_below_score():
    cfg = {
        "post_score_automation": {
            "media_pipeline": {"trigger": {"min_grade": "A", "min_score": 80, "logic": "or"}},
        }
    }
    assert should_run_media_pipeline(final_grade="A", final_total=75.0, config=cfg) is True


def test_load_media_pipeline_honors_top_level_template_id():
    cfg = load_media_pipeline_config({"render_template_id": "chronicle_archive_tech_blue"})
    assert cfg["layout_kind"] == "chronicle_frame"
    assert cfg["render_template_id"] == "chronicle_archive_tech_blue"
    assert cfg["cover_height"] == 1920
    assert cfg["cover_width"] == 1080


def test_cover_intro_defaults_to_one_frame_at_canvas_fps():
    assert abs(resolve_cover_intro_duration_sec() - (1.0 / 24)) < 1e-9


def test_cover_intro_frames_win_over_legacy_duration():
    duration = resolve_cover_intro_duration_sec(
        video={"cover_intro_frames": 1, "cover_intro_duration_sec": 1.5},
        canvas={"fps": 24},
    )
    assert abs(duration - (1.0 / 24)) < 1e-9


def test_cover_intro_legacy_duration_when_no_frames():
    duration = resolve_cover_intro_duration_sec(
        video={"cover_intro_duration_sec": 1.5},
        canvas={"fps": 24},
    )
    assert duration == 1.5


def test_load_media_pipeline_cover_intro_is_one_frame():
    cfg = load_media_pipeline_config({})
    assert abs(cfg["cover_intro_duration_sec"] - (1.0 / 24)) < 1e-6


def test_load_chronicle_cover_intro_is_one_frame():
    cfg = load_media_pipeline_config({"render_template_id": "chronicle_archive_tech_blue"})
    assert abs(cfg["cover_intro_duration_sec"] - (1.0 / 24)) < 1e-6


def test_load_media_pipeline_honors_flat_retry_overrides():
    overrides = build_manual_media_retry_config(
        include_story_images=True, has_video_draft=True
    )
    cfg = load_media_pipeline_config(overrides)
    assert cfg["generate_content"] is False
    assert cfg["select_top_by_rank"] is True
    assert cfg["force_score_images"] is False
    assert cfg["include_story_images"] is True
    assert cfg["skip_if_done"] is False
