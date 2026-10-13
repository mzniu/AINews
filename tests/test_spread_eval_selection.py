from services.ingestion.image_scorer import ImageScoreResult, is_weak_for_spread, pick_auto_selected


def test_chapter_title_not_auto_selected():
    hero = ImageScoreResult(
        source_type="article_image",
        source_id="hero",
        original_url="u1",
        total=80,
        grade="A",
        breakdown={"editorial": {"image_role": "hero"}, "frame_verdict": "readable"},
    )
    title = ImageScoreResult(
        source_type="article_image",
        source_id="title",
        original_url="u2",
        total=90,
        grade="A",
        breakdown={"editorial": {"image_role": "chapter_title"}, "frame_verdict": "readable"},
    )
    picked = pick_auto_selected([hero, title], config={"auto_select": {"min_grade": "A", "fallback_grade": "B", "max_count": 4, "min_count": 1, "preferred_count": 4}})
    assert [item.source_id for item in picked] == ["hero"]


def test_weak_for_spread_not_preferred():
    weak = ImageScoreResult(
        source_type="article_image",
        source_id="weak",
        original_url="u1",
        total=88,
        grade="A",
        breakdown={"editorial": {"image_role": "hero"}, "frame_verdict": "weak_for_spread"},
    )
    ok = ImageScoreResult(
        source_type="article_image",
        source_id="ok",
        original_url="u2",
        total=70,
        grade="B",
        breakdown={"editorial": {"image_role": "hero"}, "frame_verdict": "readable"},
    )
    picked = pick_auto_selected(
        [weak, ok],
        config={"auto_select": {"min_grade": "A", "fallback_grade": "B", "max_count": 4, "min_count": 1, "preferred_count": 4, "supplement_grade": "D"}},
    )
    assert picked[0].source_id == "ok"
    assert is_weak_for_spread(weak) is True


def test_cover_score_reader_prefers_spread():
    from services.ingestion.cover_picker import _cover_fit_score

    class _Eval:
        breakdown_json = '{"schema":"spread-eval-v1","spread_score":91,"frame_verdict":"readable"}'
        relevance_score = 40

    assert _cover_fit_score(_Eval()) == 91.0
