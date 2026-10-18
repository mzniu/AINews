"""Tests for image scoring local overrides."""
from __future__ import annotations

import yaml

from services.ingestion.image_scoring_settings import (
    IMAGE_SCORING_BASE_PATH,
    IMAGE_SCORING_LOCAL_PATH,
    get_image_scoring_criteria_settings,
    load_merged_image_scoring_config,
    save_image_scoring_criteria_settings,
)


def _write_base(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.dump(
            {
                "profile": "short_video_clip",
                "scorer_version": "2.0",
                "editorial_weights": {
                    "topic_relevance": 0.55,
                    "info_value": 0.30,
                    "compliance": 0.15,
                },
                "weights": {
                    "topic_relevance": 0.55,
                    "info_value": 0.30,
                    "visual_quality": 0.0,
                    "flash_fit": 0.0,
                    "cover_fit": 0.0,
                    "figure_prominence": 0.0,
                    "compliance": 0.15,
                },
                "grades": {"A": 80, "B": 60, "C": 40},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )


def test_save_custom_weights_persists_local(tmp_path, monkeypatch):
    base_path = tmp_path / "config" / "image_scoring.yaml"
    local_path = tmp_path / "config" / "image_scoring.local.yaml"
    _write_base(base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_LOCAL_PATH", local_path)

    settings = get_image_scoring_criteria_settings()
    assert settings["profile"] == "short_video_clip"
    assert abs(settings["editorial_weights"]["topic_relevance"] - 0.55) < 0.02

    save_image_scoring_criteria_settings(
        profile="custom",
        editorial_weights={
            "topic_relevance": 0.40,
            "info_value": 0.40,
            "compliance": 0.20,
        },
    )
    assert local_path.exists()
    merged = load_merged_image_scoring_config()
    assert merged["profile"] == "custom"
    assert abs(merged["editorial_weights"]["topic_relevance"] - 0.40) < 0.01


def test_save_preset_applies_weights(tmp_path, monkeypatch):
    base_path = tmp_path / "config" / "image_scoring.yaml"
    local_path = tmp_path / "config" / "image_scoring.local.yaml"
    _write_base(base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_LOCAL_PATH", local_path)

    save_image_scoring_criteria_settings(profile="figure_focus")
    settings = get_image_scoring_criteria_settings()
    assert settings["profile"] == "figure_focus"
    assert settings["editorial_weights"]["topic_relevance"] >= 0.45
    assert settings["profile"] == "figure_focus"


def test_load_merged_used_by_image_scorer(tmp_path, monkeypatch):
    base_path = tmp_path / "config" / "image_scoring.yaml"
    local_path = tmp_path / "config" / "image_scoring.local.yaml"
    _write_base(base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_LOCAL_PATH", local_path)

    local_path.write_text(
        yaml.dump({"grades": {"A": 85, "B": 65, "C": 45}}, allow_unicode=True),
        encoding="utf-8",
    )

    from services.ingestion.image_scorer import load_image_scoring_config

    cfg = load_image_scoring_config()
    assert cfg["grades"]["A"] == 85
    assert abs(cfg["editorial_weights"]["topic_relevance"] - 0.55) < 0.02


def test_save_prefer_gif_boost_persists_local(tmp_path, monkeypatch):
    base_path = tmp_path / "config" / "image_scoring.yaml"
    local_path = tmp_path / "config" / "image_scoring.local.yaml"
    _write_base(base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_LOCAL_PATH", local_path)

    settings = get_image_scoring_criteria_settings()
    assert settings["prefer_gif_boost"] is False
    assert settings["gif_boost_points"] == 25

    save_image_scoring_criteria_settings(prefer_gif_boost=True)
    settings = get_image_scoring_criteria_settings()
    assert settings["prefer_gif_boost"] is True
    merged = load_merged_image_scoring_config()
    assert merged["prefer_gif_boost"] is True


def test_save_video_include_asset_library_persists_local(tmp_path, monkeypatch):
    base_path = tmp_path / "config" / "image_scoring.yaml"
    local_path = tmp_path / "config" / "image_scoring.local.yaml"
    _write_base(base_path)
    base_path.write_text(
        base_path.read_text(encoding="utf-8")
        + yaml.dump({"video_selection": {"include_asset_library": True}}, allow_unicode=True),
        encoding="utf-8",
    )
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_LOCAL_PATH", local_path)

    assert get_image_scoring_criteria_settings()["video_include_asset_library"] is True

    save_image_scoring_criteria_settings(video_include_asset_library=False)
    settings = get_image_scoring_criteria_settings()
    assert settings["video_include_asset_library"] is False
    merged = load_merged_image_scoring_config()
    assert merged["video_selection"]["include_asset_library"] is False


def test_save_video_selection_block_persists_local(tmp_path, monkeypatch):
    base_path = tmp_path / "config" / "image_scoring.yaml"
    local_path = tmp_path / "config" / "image_scoring.local.yaml"
    _write_base(base_path)
    base_path.write_text(
        base_path.read_text(encoding="utf-8")
        + yaml.dump(
            {
                "video_selection": {
                    "include_asset_library": True,
                    "library_sort_mode": "relevance_first",
                }
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_LOCAL_PATH", local_path)

    save_image_scoring_criteria_settings(
        video_selection={
            "library_sort_mode": "score_first",
            "library_min_relevance_score": 55,
            "library_usage_cooldown_days": 3,
            "library_mmr_enabled": False,
        }
    )
    settings = get_image_scoring_criteria_settings()
    assert settings["video_selection"]["library_sort_mode"] == "score_first"
    assert settings["video_selection"]["library_min_relevance_score"] == 55
    merged = load_merged_image_scoring_config()
    assert merged["video_selection"]["library_min_score"] == 55


def test_save_video_selection_keeps_handwritten_verdict_gate_false(tmp_path, monkeypatch):
    base_path = tmp_path / "config" / "image_scoring.yaml"
    local_path = tmp_path / "config" / "image_scoring.local.yaml"
    _write_base(base_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_text(
        yaml.dump(
            {"video_selection": {"library_admit_by_verdict": False, "library_sort_mode": "relevance_first"}},
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_LOCAL_PATH", local_path)
    save_image_scoring_criteria_settings(
        video_selection={"library_sort_mode": "score_first", "library_min_relevance_score": 55}
    )
    saved = yaml.safe_load(local_path.read_text(encoding="utf-8"))
    assert saved["video_selection"]["library_admit_by_verdict"] is False
    assert saved["video_selection"]["library_sort_mode"] == "score_first"


def test_save_library_min_cosine_syncs_image_search_local(tmp_path, monkeypatch):
    from services.ingestion.image_search.config import (
        IMAGE_SEARCH_LOCAL_PATH,
        load_image_search_config,
    )

    base_path = tmp_path / "config" / "image_scoring.yaml"
    local_path = tmp_path / "config" / "image_scoring.local.yaml"
    search_local = tmp_path / "config" / "image_search.local.yaml"
    _write_base(base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_LOCAL_PATH", local_path)
    monkeypatch.setattr("services.ingestion.image_search.config.IMAGE_SEARCH_LOCAL_PATH", search_local)

    save_image_scoring_criteria_settings(video_selection={"library_min_cosine": 0.61})
    settings = get_image_scoring_criteria_settings()
    assert settings["video_selection"]["library_min_cosine"] == 0.61
    assert settings["image_search_min_cosine"] == 0.61
    assert search_local.is_file()
    merged_search = load_image_search_config()
    assert float(merged_search["search"]["min_cosine"]) == 0.61
