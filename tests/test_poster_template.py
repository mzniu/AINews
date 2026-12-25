"""tech_news_poster builtin template."""
from __future__ import annotations

from services.ingestion.media_pipeline_trigger import resolve_cover_intro_duration_sec
from services.ingestion.render_template_schema import schema_for_layout
from services.ingestion.render_templates import KNOWN_LAYOUT_KINDS, get_render_template


def test_poster_news_is_a_known_layout_kind():
    assert "poster_news" in KNOWN_LAYOUT_KINDS


def test_tech_news_poster_is_builtin_9x16():
    spec = get_render_template("tech_news_poster")
    assert spec["builtin"] is True
    assert spec["layout_kind"] == "poster_news"
    assert spec["copy_profile"] == "poster_editorial"
    assert spec["copy_strategy"] == "editorial-v3"
    assert spec["canvas"] == {"width": 1080, "height": 1920, "fps": 30}
    assert spec["cover"] == {"enabled": True, "width": 1080, "height": 1920}
    assert spec["typography"]["cover_font_id"] == "poster_display"
    assert spec["typography"]["title_font_id"] == "poster_display"
    assert spec["typography"]["label_font_id"] == "space_grotesk"
    assert spec["palette"]["ice"] == "#5CE1FF"
    assert spec["palette"]["gold_a"] == "#FFDE80"
    assert not any(spec["chrome"].values())
    box = spec["layout"]
    assert box["title_top_percent"] < box["card_top_percent"] < box["card_bottom_percent"]
    assert box["card_bottom_percent"] < box["body_top_percent"] < box["body_bottom_percent"] <= 90
    assert spec["video"]["min_duration_sec"] == 8
    assert spec["video"]["topic_bgm"] is True
    assert spec["video"]["clip_durations_by_count"][4] == [3.0, 3.0, 3.0, 3.0]


def test_cover_intro_is_three_frames():
    spec = get_render_template("tech_news_poster")
    seconds = resolve_cover_intro_duration_sec(spec["video"], spec["canvas"])
    assert abs(seconds - 0.1) < 1e-9


def test_editor_schema_exposes_poster_fields():
    paths = {item["path"] for item in schema_for_layout("poster_news")["fields"]}
    for path in (
        "copy_profile",
        "copy_strategy",
        "palette.ink",
        "palette.ice",
        "palette.text",
        "chrome.badge",
        "typography.cover_font_id",
        "typography.highlight_keywords",
        "typography.label_font_id",
        "layout.card_top_percent",
        "layout.body_top_percent",
        "layout.body_bottom_percent",
        "video.long_image_scroll_ratio",
        "video.topic_bgm",
        "video.background_motion.enabled",
        "video.background_motion.cycle_sec",
        "video.background_motion.strength",
    ):
        assert path in paths, path
    assert "chrome.brand" not in paths


def test_font_collection_includes_cover_and_label_fonts():
    from services.ingestion.media_fonts import collect_typography_font_ids

    spec = get_render_template("tech_news_poster")
    ids = collect_typography_font_ids(spec["typography"])
    assert ids[0] == "poster_display"
    assert "space_grotesk" in ids
    assert ids.count("poster_display") == 1


def test_old_full_editor_saves_upgrade_without_losing_local_settings():
    from services.ingestion.render_templates import _deep_merge, _upgrade_builtin_poster_defaults

    base = get_render_template("tech_news_poster")
    for old in (True, False):
        patch = {
            "copy_profile": "poster_hype" if old else "poster_editorial",
            "canvas": {"width": 1080, "height": 1440, "fps": 24},
            "cover": {"enabled": False, "width": 1080, "height": 1440},
            "layout": {
                "title_top_percent": 8 if old else 7, "card_top_percent": 33 if old else 22,
                "card_bottom_percent": 70.5 if old else 72, "card_left_percent": 4 if old else 2.5,
                "card_right_percent": 96 if old else 97.5, "body_top_percent": 72.5 if old else 74,
                "text_width_percent": 86,
            },
            "video": {"max_selected_images": 5, "clip_durations_by_count": {5: [2.5] * 5}},
            "palette": {"ink": "#060912", "text": "#abc123"},
        }
        if not old:
            patch["copy_strategy"] = "editorial-v2"
        spec = _deep_merge(base, _upgrade_builtin_poster_defaults(base, patch))
        assert spec["canvas"] == {"width": 1080, "height": 1920, "fps": 24}
        assert spec["cover"] == {"enabled": False, "width": 1080, "height": 1920}
        assert spec["copy_strategy"] == "editorial-v3" and spec["copy_profile"] == "poster_editorial"
        assert spec["layout"]["card_top_percent"] == base["layout"]["card_top_percent"]
        assert spec["layout"]["text_width_percent"] == 86
        assert spec["palette"]["text"] == "#abc123" and spec["palette"]["ink"] == base["palette"]["ink"]
        assert spec["video"]["max_selected_images"] == 5
        assert spec["video"]["clip_durations_by_count"][5] == [2.5] * 5
        assert patch["canvas"]["height"] == 1440
    custom = {"copy_strategy": "editorial-v2", "canvas": {"width": 720, "height": 1280}}
    assert _upgrade_builtin_poster_defaults(base, custom) == custom
