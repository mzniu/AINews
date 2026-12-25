from services.premium_video.plan_provenance import (
    apply_provenance_to_plan,
    merge_hits_into_plan,
    normalize_image_row,
    provenance_from_search_hits,
    sanitize_provenance,
)


def test_normalize_image_drops_missing_id():
    assert normalize_image_row({"source": "library"}) is None
    assert normalize_image_row({"image_id": "img-1"})["image_id"] == "img-1"
    assert normalize_image_row({"id": "img-2"})["image_id"] == "img-2"


def test_sanitize_provenance_strips_bad_rows():
    raw = {
        "images": [
            {"image_id": "a", "source": "library", "license": "library_evaluated"},
            {"source": "library"},
        ],
        "narration": {"engine": "job_narrate", "voice": "zh-CN-YunyangNeural"},
    }
    clean = sanitize_provenance(raw)
    assert len(clean["images"]) == 1
    assert clean["narration"]["engine"] == "job_narrate"


def test_merge_hits_into_plan_dedupes():
    hits = [
        {"image_id": "x", "watermark": True},
        {"image_id": "x", "watermark": False},
        {"image_id": "y"},
    ]
    plan = merge_hits_into_plan({}, provenance_from_search_hits(hits))
    ids = [row["image_id"] for row in plan["provenance"]["images"]]
    assert sorted(ids) == ["x", "y"]
    x = next(row for row in plan["provenance"]["images"] if row["image_id"] == "x")
    assert x["watermark"] is False


def test_apply_provenance_drops_empty_block():
    plan = apply_provenance_to_plan({"lines": [], "provenance": {"images": [{"no_id": True}]}})
    assert "provenance" not in plan