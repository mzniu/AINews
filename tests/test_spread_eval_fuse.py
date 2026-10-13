from services.ingestion.spread_eval.fuse import editorial_total, fuse_artifact, score_spread_frame
from services.ingestion.spread_eval.types import Box, GeometryDigest


def _geom(*, dual_peak: bool = False, contrast: float = 80, visibility: float = 70, box: Box | None = None) -> GeometryDigest:
    return GeometryDigest(
        width=1080,
        height=1920,
        primary_box=box or Box(0.2, 0.35, 0.6, 0.3, score=0.8),
        competing_boxes=[Box(0.05, 0.05, 0.35, 0.3, score=0.7)] if dual_peak else [],
        visual_center=(0.5, 0.5),
        thumb_visibility=visibility,
        contrast_score=contrast,
        dual_peak=dual_peak,
    )


def test_dual_peak_caps_focus_at_ok():
    vl = {
        "focus": {"level": "clear", "why": "只有一张脸"},
        "scale": {"level": "clear", "why": ""},
        "safe_zone": {"level": "clear", "why": ""},
        "contrast": {"level": "clear", "why": ""},
        "narrative": {"level": "clear", "why": ""},
        "density": {"level": "clear", "why": ""},
    }
    frame = score_spread_frame(_geom(dual_peak=True), "1:1", "social", vl, {})
    assert frame.levels["focus"]["level"] == "ok"
    assert "第二处高能量" in frame.levels["focus"]["why"]


def test_geometry_locks_safe_zone_from_clear():
    box = Box(0.1, 0.85, 0.6, 0.12, score=0.9)
    vl = {
        "safe_zone": {"level": "clear", "why": "模型觉得没事"},
        "focus": {"level": "ok", "why": ""},
        "scale": {"level": "ok", "why": ""},
        "contrast": {"level": "ok", "why": ""},
        "narrative": {"level": "ok", "why": ""},
        "density": {"level": "ok", "why": ""},
    }
    frame = score_spread_frame(_geom(box=box), "9:16", "social", vl, {})
    assert frame.levels["safe_zone"]["level"] != "clear"
    assert frame.verdict in {"fixable", "weak_for_spread"}


def test_missing_vl_still_scores_geometry_dims():
    artifact = fuse_artifact(_geom(), {"source_id": "x"}, {})
    assert artifact["schema"] == "spread-eval-v1"
    assert artifact["meaning_missing"] is True
    social = artifact["frames"]["1:1"]["social"]
    assert social["levels"]["scale"]["score"] > 0
    assert social["levels"]["narrative"]["why"] == "意义层暂缺"
    assert 0 <= artifact["spread_score"] <= 100


def test_spread_score_is_weighted_sum():
    cfg = {
        "spread_weights": {
            "focus": 0.25,
            "scale": 0.20,
            "safe_zone": 0.20,
            "contrast": 0.15,
            "narrative": 0.12,
            "density": 0.08,
        }
    }
    vl = {
        "focus": {"level": "clear", "why": "a"},
        "scale": {"level": "clear", "why": "b"},
        "safe_zone": {"level": "clear", "why": "c"},
        "contrast": {"level": "clear", "why": "d"},
        "narrative": {"level": "clear", "why": "e"},
        "density": {"level": "clear", "why": "f"},
    }
    frame = score_spread_frame(_geom(contrast=80, visibility=80), "1:1", "social", vl, cfg)
    assert frame.spread_score >= 70


def test_editorial_grade_ignores_spread():
    payload = {
        "editorial": {
            "topic_relevance": {"score": 9},
            "info_value": {"score": 8},
            "compliance": {"score": 9},
            "image_role": "hero",
        }
    }
    total, grade = editorial_total(payload, {"grades": {"A": 80, "B": 60, "C": 40}})
    assert grade == "A"
    assert total >= 80


def test_editorial_accepts_numeric_scores():
    payload = {
        "editorial": {
            "topic_relevance": 9,
            "info_value": 8,
            "compliance": 9,
            "image_role": "hero",
        }
    }
    total, grade = editorial_total(payload, {"grades": {"A": 80, "B": 60, "C": 40}})
    assert grade == "A"
    assert total >= 80


def test_chapter_title_forces_editorial_d():
    payload = {
        "editorial": {
            "topic_relevance": {"score": 9},
            "info_value": {"score": 8},
            "compliance": {"score": 9},
            "image_role": "chapter_title",
        }
    }
    total, grade = editorial_total(payload, {})
    assert grade == "D"
    assert total <= 20
