from services.ingestion.spread_eval.composition import nearest_guide
from services.ingestion.spread_eval.frames import letterbox_into_card, project_box, subject_in_risk_zone
from services.ingestion.spread_eval.types import Box


def test_subject_on_9_16_bottom_is_risk():
    box = Box(x=0.2, y=0.82, w=0.5, h=0.16)
    assert subject_in_risk_zone(box, "9:16", "social") is True


def test_letterbox_landscape_into_chronicle_card():
    src = Box(x=0.1, y=0.1, w=0.8, h=0.8)
    social = project_box(src, src_w=1920, src_h=1080, aspect="9:16", mode="center_crop")
    framed = letterbox_into_card(src, src_w=1920, src_h=1080)
    assert 0.08 <= framed.x
    assert framed.x + framed.w <= 0.92
    assert 0.32 <= framed.y
    assert framed.y + framed.h <= 0.68
    assert framed.h < social.h


def test_thirds_intersection_is_near():
    hit = nearest_guide((0.33, 0.33), "1:1")
    assert hit["guide"] == "thirds"
    assert hit["band"] == "near"
    assert hit["name"] == "top-left"
