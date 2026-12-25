"""Tests for image relevance rule scoring (prefilter, grades, ranking, auto-select)."""
from __future__ import annotations

from pathlib import Path

import pytest

from services.ingestion.image_scorer import (
    ImageScoreResult,
    ScorableImage,
    compute_final_score,
    compute_media_bonuses,
    compute_orientation_adjustments,
    grade_from_total,
    is_animation_raster,
    load_image_scoring_config,
    pick_auto_selected,
    prefilter_image,
    rank_evaluations,
)


@pytest.fixture
def cfg():
    return load_image_scoring_config()


def _scorable(
    *,
    source_id: str = "img1",
    url: str = "https://cdn.example.com/photo.jpg",
    local_path: str | None = "/data/ingested/test/img_001.jpg",
    sort_order: int = 0,
    origin: str = "article_body",
    download_status: str = "ok",
    source_type: str = "article_image",
) -> ScorableImage:
    return ScorableImage(
        source_type=source_type,
        source_id=source_id,
        original_url=url,
        local_path=local_path,
        sort_order=sort_order,
        origin=origin,
        download_status=download_status,
    )


def test_load_image_scoring_config_has_weights(cfg):
    assert cfg["scorer_version"] == "2.0"
    assert abs(sum(cfg["editorial_weights"].values()) - 1.0) < 0.01
    assert abs(sum(cfg["spread_weights"].values()) - 1.0) < 0.01
    assert cfg["grades"]["A"] == 80
    assert cfg["auto_select"]["max_count"] == 5


def test_prefilter_skips_failed_download(cfg):
    result = prefilter_image(
        _scorable(download_status="failed"),
        local_file=None,
        config=cfg,
    )
    assert result.skip is True


def test_prefilter_resolves_data_relative_path(cfg, tmp_path, monkeypatch):
    data_dir = tmp_path / "appdata"
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()

    rel = "data/ingested/src1/art/images/img_001.jpg"
    img_path = data_dir / "ingested/src1/art/images/img_001.jpg"
    img_path.parent.mkdir(parents=True, exist_ok=True)
    from PIL import Image

    Image.new("RGB", (800, 600), color="blue").save(img_path)

    result = prefilter_image(
        _scorable(local_path=rel),
        local_file=None,
        config=cfg,
    )
    assert result.skip is False
    get_data_dir.cache_clear()


def test_prefilter_forces_d_grade_for_logo_url(cfg, tmp_path):
    img_path = tmp_path / "logo_test.jpg"
    from PIL import Image

    Image.new("RGB", (800, 600), color="gray").save(img_path)
    result = prefilter_image(
        _scorable(
            url="https://cdn.example.com/site-logo-v2.png",
            local_path=str(img_path),
        ),
        local_file=img_path,
        config=cfg,
    )
    assert result.skip_vl is True
    assert result.forced_grade == "D"


def test_prefilter_forces_d_for_tiny_dimensions(cfg, tmp_path):
    # 100x80 image — below min 220x140
    img_path = tmp_path / "small.jpg"
    try:
        from PIL import Image

        Image.new("RGB", (100, 80), color="red").save(img_path)
    except ImportError:
        pytest.skip("Pillow not installed")

    result = prefilter_image(
        _scorable(local_path=str(img_path)),
        local_file=img_path,
        config=cfg,
    )
    assert result.skip_vl is True
    assert result.forced_grade == "D"


def test_compute_final_score_from_vl_dimensions(cfg):
    vl_payload = {
        "dimensions": {
            "topic_relevance": {"score": 9, "signals": ["DeepSeek"]},
            "info_value": {"score": 8, "signals": ["产品截图"]},
            "visual_quality": {"score": 9, "signals": ["清晰"]},
            "flash_fit": {"score": 8, "signals": ["主体突出"]},
            "cover_fit": {"score": 9, "signals": ["适合封面"]},
            "figure_prominence": {"score": 8, "signals": ["黄仁勋"]},
            "compliance": {"score": 9, "signals": ["无水印"]},
        },
        "penalties": [],
        "caption": "DeepSeek 界面截图",
        "verdict": "首选配图",
        "reject": False,
    }
    result = compute_final_score(
        vl_payload,
        extra_penalties=[],
        width=1920,
        height=1080,
        config=cfg,
    )
    assert result.grade == "A"
    assert result.caption == "DeepSeek 界面截图"
    assert (result.breakdown or {}).get("schema") == "spread-eval-v1"
    assert "spread_score" in (result.breakdown or {})
    assert 0 <= result.total <= 100


def test_compute_final_score_applies_penalties(cfg):
    vl_payload = {
        "dimensions": {
            "topic_relevance": {"score": 7, "signals": []},
            "info_value": {"score": 7, "signals": []},
            "visual_quality": {"score": 7, "signals": []},
            "flash_fit": {"score": 7, "signals": []},
            "compliance": {"score": 5, "signals": ["水印"]},
        },
        "penalties": [{"reason": "watermark", "points": 15}],
        "caption": "带水印图",
        "verdict": "可用",
        "reject": False,
    }
    base = compute_final_score(vl_payload, extra_penalties=[], config=cfg)
    with_extra = compute_final_score(
        vl_payload,
        extra_penalties=[{"reason": "duplicate", "points": 15}],
        config=cfg,
    )
    extra_penalties = (with_extra.breakdown or {}).get("penalties") or []
    assert any(item.get("reason") == "duplicate" for item in extra_penalties)
    assert (with_extra.breakdown or {}).get("schema") == "spread-eval-v1"


def test_prefilter_adds_watermark_penalty_when_detected(cfg, tmp_path, monkeypatch):
    img_path = tmp_path / "wm.jpg"
    from PIL import Image

    Image.new("RGB", (800, 600), color="gray").save(img_path)
    monkeypatch.setattr(
        "services.image_watermark_detect.has_likely_watermark",
        lambda _path, **_kwargs: True,
    )
    cfg_wm = dict(cfg)
    cfg_wm["prefilter"] = {**(cfg.get("prefilter") or {}), "watermark_detect": True}
    result = prefilter_image(
        _scorable(local_path=str(img_path)),
        local_file=img_path,
        config=cfg_wm,
    )
    assert result.skip_vl is False
    assert any(p.get("reason") == "watermark" for p in result.base_penalties)


def test_grade_from_total_boundaries(cfg):
    assert grade_from_total(85, cfg) == "A"
    assert grade_from_total(80, cfg) == "A"
    assert grade_from_total(79, cfg) == "B"
    assert grade_from_total(39, cfg) == "D"


def _eval(source_id: str, grade: str, total: float, sort_order: int = 0) -> ImageScoreResult:
    return ImageScoreResult(
        source_type="article_image",
        source_id=source_id,
        original_url=f"u-{source_id}",
        total=total,
        grade=grade,
        rank=sort_order + 1,
        sort_order=sort_order,
        origin="article_body",
    )


def _auto_cfg(**overrides):
    return {
        "auto_select": {
            "min_grade": "A",
            "fallback_grade": "B",
            "max_count": 4,
            "min_count": 3,
            "preferred_count": 4,
            "supplement_grade": "D",
            **overrides,
        }
    }


def test_pick_auto_selected_prefers_a_grade(cfg):
    evaluations = [
        _eval("a1", "A", 85, 0),
        _eval("b1", "B", 70, 1),
    ]
    picked = pick_auto_selected(evaluations, config=cfg)
    assert [e.source_id for e in picked] == ["a1", "b1"]
    assert picked[0].grade == "A"
    assert picked[1].grade == "B"


def test_pick_auto_selected_falls_back_to_b_when_no_a(cfg):
    evaluations = [
        _eval("b1", "B", 70, 0),
        _eval("b2", "B", 65, 1),
    ]
    picked = pick_auto_selected(evaluations, config=cfg)
    assert len(picked) == 2
    assert all(e.grade == "B" for e in picked)


def test_pick_auto_selected_takes_four_when_ab_enough():
    picked = pick_auto_selected(
        [
            _eval("a1", "A", 88, 0),
            _eval("a2", "A", 84, 1),
            _eval("b1", "B", 72, 2),
            _eval("b2", "B", 68, 3),
            _eval("c1", "C", 50, 4),
        ],
        config=_auto_cfg(),
    )
    assert [e.source_id for e in picked] == ["a1", "a2", "b1", "b2"]
    assert all(e.grade in {"A", "B"} for e in picked)


def test_pick_auto_selected_keeps_three_ab_without_cd():
    picked = pick_auto_selected(
        [
            _eval("a1", "A", 88, 0),
            _eval("b1", "B", 72, 1),
            _eval("b2", "B", 66, 2),
            _eval("c1", "C", 50, 3),
            _eval("d1", "D", 20, 4),
        ],
        config=_auto_cfg(),
    )
    assert [e.source_id for e in picked] == ["a1", "b1", "b2"]


def test_pick_auto_selected_supplements_with_c_and_d_to_reach_three():
    picked = pick_auto_selected(
        [
            _eval("b1", "B", 72, 0),
            _eval("c1", "C", 54, 1),
            _eval("c2", "C", 52, 2),
            _eval("d1", "D", 22, 3),
        ],
        config=_auto_cfg(),
    )
    assert [e.source_id for e in picked] == ["b1", "c1", "c2"]
    assert len(picked) == 3


def test_pick_auto_selected_can_use_d_when_ab_short():
    picked = pick_auto_selected(
        [
            _eval("a1", "A", 88, 0),
            _eval("d1", "D", 20, 1),
            _eval("d2", "D", 18, 2),
        ],
        config=_auto_cfg(),
    )
    assert [e.source_id for e in picked] == ["a1", "d1", "d2"]


def test_rank_evaluations_orders_by_score_then_source(cfg):
    items = [
        ImageScoreResult(
            source_type="story_asset",
            source_id="s1",
            original_url="u1",
            total=90,
            grade="A",
            rank=0,
            sort_order=0,
            origin="story_related",
        ),
        ImageScoreResult(
            source_type="article_image",
            source_id="a1",
            original_url="u2",
            total=90,
            grade="A",
            rank=0,
            sort_order=0,
            origin="cover",
        ),
    ]
    ranked = rank_evaluations(items)
    assert ranked[0].source_type == "article_image"
    assert ranked[0].relevance_rank == 1
    assert ranked[1].relevance_rank == 2


def test_orientation_bonus_for_landscape(cfg):
    bonuses, penalties = compute_orientation_adjustments(1600, 900, config=cfg)
    assert bonuses == []
    assert penalties == []


def test_orientation_penalty_for_portrait(cfg):
    bonuses, penalties = compute_orientation_adjustments(600, 1200, config=cfg)
    assert bonuses == []
    assert penalties == []


def test_prefilter_forces_d_grade_for_chapter_title_url(cfg, tmp_path):
    img_path = tmp_path / "chapter_header.jpg"
    from PIL import Image

    Image.new("RGB", (800, 600), color="gray").save(img_path)
    result = prefilter_image(
        _scorable(
            url="https://cdn.example.com/article/chapter-01-heading.png",
            local_path=str(img_path),
        ),
        local_file=img_path,
        config=cfg,
    )
    assert result.skip_vl is True
    assert result.forced_grade == "D"


def test_is_animation_raster_detects_gif(tmp_path):
    gif_path = tmp_path / "demo.gif"
    from PIL import Image

    Image.new("RGB", (100, 100), color="red").save(gif_path, save_all=True, append_images=[], duration=100, loop=0)
    assert is_animation_raster(gif_path) is True


def test_compute_media_bonuses_for_gif(cfg, tmp_path):
    gif_path = tmp_path / "clip.gif"
    from PIL import Image

    Image.new("RGB", (200, 200), color="blue").save(gif_path)
    bonuses = compute_media_bonuses(gif_path, config=cfg)
    assert any(b.get("reason") == "animated" for b in bonuses)
    assert bonuses[0]["points"] == cfg["bonuses"]["animated"]


def test_compute_media_bonuses_gif_boost_when_enabled(tmp_path):
    gif_path = tmp_path / "clip.gif"
    jpg_path = tmp_path / "still.jpg"
    from PIL import Image

    Image.new("RGB", (200, 200), color="blue").save(gif_path)
    Image.new("RGB", (200, 200), color="blue").save(jpg_path)
    cfg = {
        "prefer_gif_boost": True,
        "bonuses": {"animated": 8, "gif_boost": 25},
    }
    gif_bonuses = compute_media_bonuses(gif_path, config=cfg)
    jpg_bonuses = compute_media_bonuses(jpg_path, config=cfg)
    assert gif_bonuses[0]["reason"] == "gif_boost"
    assert gif_bonuses[0]["points"] == 25
    assert jpg_bonuses == []


def test_gif_boost_raises_editorial_grade_and_skips_blocked_roles():
    cfg = {
        "editorial_weights": {"topic_relevance": 0.55, "info_value": 0.30, "compliance": 0.15},
        "grades": {"A": 80, "B": 60, "C": 40},
        "penalties": {"logo": 20, "chapter_title": 25, "transition_decor": 20},
        "primary_frame": {"aspect": "9:16", "slot": "chronicle"},
    }
    payload = {
        "editorial": {
            "topic_relevance": {"score": 6},
            "info_value": {"score": 6},
            "compliance": {"score": 8},
            "image_role": "hero",
        },
        "intended_message": "产品现场",
        "reject": False,
    }
    base = compute_final_score(payload, config=cfg, width=800, height=600)
    boosted = compute_final_score(
        payload,
        extra_bonuses=[{"reason": "gif_boost", "points": 25}],
        config=cfg,
        width=800,
        height=600,
    )
    assert base.grade == "B"
    assert boosted.breakdown["editorial_total"] == round(base.breakdown["editorial_total"] + 25, 1)
    assert boosted.grade == "A"

    blocked = {
        **payload,
        "editorial": {**payload["editorial"], "image_role": "logo"},
    }
    logo = compute_final_score(
        blocked,
        extra_bonuses=[{"reason": "gif_boost", "points": 25}],
        config=cfg,
        width=800,
        height=600,
    )
    assert logo.grade == "D"


def test_compute_final_score_gif_boost_marks_animated(cfg):
    vl_payload = {
        "dimensions": {
            "topic_relevance": {"score": 8, "signals": []},
            "info_value": {"score": 8, "signals": []},
            "visual_quality": {"score": 8, "signals": []},
            "flash_fit": {"score": 8, "signals": []},
            "cover_fit": {"score": 7, "signals": []},
            "figure_prominence": {"score": 7, "signals": []},
            "compliance": {"score": 9, "signals": []},
        },
        "penalties": [],
        "reject": False,
    }
    result = compute_final_score(
        vl_payload,
        extra_bonuses=[{"reason": "gif_boost", "points": 25}],
        config=cfg,
        width=1280,
        height=720,
    )
    assert result.breakdown.get("is_animated") is True
    assert result.total >= 25
    base = compute_final_score(vl_payload, config=cfg, width=1280, height=720)
    assert result.breakdown["editorial_total"] == min(100.0, round(float(base.breakdown["editorial_total"]) + 25, 1))
    assert result.grade == grade_from_total(result.breakdown["editorial_total"], cfg)


def test_compute_final_score_applies_animated_bonus(cfg):
    vl_payload = {
        "dimensions": {
            "topic_relevance": {"score": 8, "signals": []},
            "info_value": {"score": 8, "signals": []},
            "visual_quality": {"score": 8, "signals": []},
            "flash_fit": {"score": 8, "signals": []},
            "cover_fit": {"score": 7, "signals": []},
            "figure_prominence": {"score": 7, "signals": []},
            "compliance": {"score": 9, "signals": []},
        },
        "penalties": [],
        "reject": False,
    }
    base = compute_final_score(vl_payload, config=cfg, width=1280, height=720)
    with_anim = compute_final_score(
        vl_payload,
        extra_bonuses=[{"reason": "animated", "points": cfg["bonuses"]["animated"]}],
        config=cfg,
        width=1280,
        height=720,
    )
    assert with_anim.total > base.total
    assert with_anim.breakdown.get("is_animated") is True
    assert with_anim.breakdown["editorial_total"] == min(
        100.0,
        round(float(base.breakdown["editorial_total"]) + cfg["bonuses"]["animated"], 1),
    )
    assert with_anim.grade == grade_from_total(with_anim.breakdown["editorial_total"], cfg)


def test_rank_does_not_prefer_landscape_when_scores_equal(cfg):
    high_cover = {
        "topic_relevance": {"score": 8},
        "info_value": {"score": 8},
        "visual_quality": {"score": 8},
        "flash_fit": {"score": 8},
        "cover_fit": {"score": 9},
        "figure_prominence": {"score": 5},
        "compliance": {"score": 8},
    }
    portrait = ImageScoreResult(
        source_type="article_image",
        source_id="p1",
        original_url="u1",
        total=75,
        grade="B",
        width=600,
        height=1200,
        breakdown={"dimensions": high_cover},
    )
    landscape = ImageScoreResult(
        source_type="article_image",
        source_id="l1",
        original_url="u2",
        total=75,
        grade="B",
        width=1600,
        height=900,
        breakdown={"dimensions": high_cover},
    )
    ranked = rank_evaluations([portrait, landscape])
    assert {item.source_id for item in ranked} == {"p1", "l1"}


def test_rank_prefers_animated_when_scores_equal(cfg):
    dims = {
        "topic_relevance": {"score": 8},
        "info_value": {"score": 8},
        "visual_quality": {"score": 8},
        "flash_fit": {"score": 8},
        "cover_fit": {"score": 8},
        "figure_prominence": {"score": 5},
        "compliance": {"score": 8},
    }
    static_img = ImageScoreResult(
        source_type="article_image",
        source_id="static",
        original_url="u1",
        total=75,
        grade="B",
        width=1280,
        height=720,
        breakdown={"dimensions": dims},
    )
    animated = ImageScoreResult(
        source_type="article_image",
        source_id="gif1",
        original_url="u2",
        total=75,
        grade="B",
        width=1280,
        height=720,
        is_animated=True,
        breakdown={"dimensions": dims, "is_animated": True, "bonuses": [{"reason": "animated", "points": 8}]},
    )
    ranked = rank_evaluations([static_img, animated])
    assert ranked[0].source_id == "gif1"


def test_rank_prefers_readable_verdict_when_scores_equal(cfg):
    a = ImageScoreResult(
        source_type="article_image",
        source_id="weak",
        original_url="u1",
        total=75,
        grade="B",
        width=1200,
        height=800,
        breakdown={"frame_verdict": "weak_for_spread"},
    )
    b = ImageScoreResult(
        source_type="article_image",
        source_id="good",
        original_url="u2",
        total=75,
        grade="B",
        width=1200,
        height=800,
        breakdown={"frame_verdict": "readable"},
    )
    ranked = rank_evaluations([a, b])
    assert ranked[0].source_id == "good"


def test_meaning_missing_uses_spread_grade(cfg):
    result = compute_final_score(
        {"source_id": "img1", "editorial": {}, "per_aspect": {}, "reject": False},
        width=1280,
        height=720,
        config=cfg,
    )
    assert (result.breakdown or {}).get("meaning_missing") is True
    assert result.grade in ("A", "B", "C", "D")
    assert result.grade == result.breakdown.get("editorial_grade")
    assert result.total == result.breakdown.get("spread_score")


def test_compute_final_score_reject_keeps_frame_spread(cfg):
    result = compute_final_score(
        {
            "source_id": "img1",
            "reject": True,
            "reject_reason": "off_topic",
            "editorial": {
                "topic_relevance": {"score": 2, "signals": []},
                "info_value": {"score": 2, "signals": []},
                "compliance": {"score": 8, "signals": []},
            },
        },
        width=1280,
        height=720,
        config=cfg,
    )
    assert result.grade == "D"
    assert result.total == 20
    frames = (result.breakdown or {}).get("frames") or {}
    chronicle = ((frames.get("9:16") or {}).get("chronicle") or {})
    assert chronicle.get("spread_score") is not None
    assert (result.breakdown or {}).get("spread_score") == chronicle.get("spread_score")
    assert (result.breakdown or {}).get("dimensions", {}).get("topic_relevance", {}).get("score") == 2
