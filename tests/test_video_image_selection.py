"""Video flash image selection: A/B only, own → story → library."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from services.ingestion.video_image_selection import select_video_flash_images
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import (
    ArticleImage,
    ImageRelevanceEvaluation,
    IngestedArticle,
    IngestionSource,
    Story,
    StoryArticle,
    StoryAsset,
    StoryClusterCorrection,
    StoryClusterFeedback,
)


@pytest.fixture
def selection_db(tmp_path, monkeypatch):
    db_path = tmp_path / "sel.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    init_db()
    session = get_session_factory()()
    session.add(
        IngestionSource(
            id="src1",
            slug="src1",
            display_name="Test",
            adapter_class="noop",
        )
    )
    session.flush()
    story = Story(id="story1", canonical_title="GPU 快讯", cluster_method="test", cluster_score=1.0)
    session.add(story)
    session.add(
        IngestedArticle(
            id="art_main",
            source_id="src1",
            canonical_url="https://example.com/main",
            title="英伟达发布新 GPU 架构",
            industry_id="tech/ai",
            story_id="story1",
        )
    )
    session.add(
        IngestedArticle(
            id="art_sib",
            source_id="src1",
            canonical_url="https://example.com/sib",
            title="英伟达 GPU 架构解读",
            industry_id="tech/ai",
            story_id="story1",
        )
    )
    session.add(StoryArticle(story_id="story1", article_id="art_main", role="primary"))
    session.add(StoryArticle(story_id="story1", article_id="art_sib", role="related"))
    session.flush()

    def _img(article_id: str, img_id: str, rel: str) -> Path:
        path = data_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (640, 480), color="blue").save(path)
        stored = f"data/{rel}"
        session.add(
            ArticleImage(
                id=img_id,
                article_id=article_id,
                original_url=f"https://cdn.example/{img_id}.jpg",
                local_path=stored,
                download_status="ok",
                sort_order=1,
            )
        )
        return path

    _img("art_main", "m1", "ingested/src1/art_main/m1.jpg")
    _img("art_sib", "s1", "ingested/src1/art_sib/s1.jpg")
    _img("art_lib", "l1", "ingested/src1/art_lib/l1.jpg")

    session.add(
        IngestedArticle(
            id="art_lib",
            source_id="src1",
            canonical_url="https://example.com/lib",
            title="宏观周报",
            industry_id="tech/ai",
        )
    )
    session.flush()

    session.add_all(
        [
            ImageRelevanceEvaluation(
                id="ev_m_c",
                article_id="art_main",
                source_type="article_image",
                source_id="m1",
                original_url="https://cdn.example/m1.jpg",
                local_path="data/ingested/src1/art_main/m1.jpg",
                relevance_score=55.0,
                relevance_grade="C",
                relevance_rank=1,
                scorer_version="1.0",
                scored_at=datetime.utcnow(),
            ),
            ImageRelevanceEvaluation(
                id="ev_s_a",
                article_id="art_sib",
                source_type="article_image",
                source_id="s1",
                original_url="https://cdn.example/s1.jpg",
                local_path="data/ingested/src1/art_sib/s1.jpg",
                relevance_score=90.0,
                relevance_grade="A",
                relevance_rank=1,
                scorer_version="1.0",
                scored_at=datetime.utcnow(),
            ),
            ImageRelevanceEvaluation(
                id="ev_l_a",
                article_id="art_lib",
                source_type="article_image",
                source_id="l1",
                original_url="https://cdn.example/l1.jpg",
                local_path="data/ingested/src1/art_lib/l1.jpg",
                relevance_score=85.0,
                relevance_grade="A",
                relevance_rank=1,
                scorer_version="1.0",
                scored_at=datetime.utcnow(),
            ),
        ]
    )
    session.commit()
    yield session
    session.close()
    get_data_dir.cache_clear()


def test_manual_split_feedback_excludes_articles_from_video_image_pool(selection_db):
    from services.ingestion.video_image_selection import _title_related_article_ids

    separated_story = Story(
        id="story-separated",
        canonical_title="英伟达发布新 GPU 架构",
        cluster_method="manual",
        cluster_score=1.0,
        article_count=1,
    )
    separated_article = IngestedArticle(
        id="art_separated",
        source_id="src1",
        canonical_url="https://example.com/separated",
        title="英伟达发布新 GPU 架构",
        industry_id="tech/ai",
        story_id=separated_story.id,
    )
    correction = StoryClusterCorrection(id="separate-for-video", action="split")
    selection_db.add_all([separated_story, separated_article, correction])
    selection_db.flush()
    selection_db.add_all(
        [
            StoryArticle(
                story_id=separated_story.id,
                article_id=separated_article.id,
                role="primary",
                similarity_score=1.0,
            ),
            StoryClusterFeedback(
                correction_id=correction.id,
                separated_article_id=separated_article.id,
                story_id="story1",
                active=True,
            ),
        ]
    )
    selection_db.flush()

    source_ids = _title_related_article_ids(selection_db, selection_db.get(IngestedArticle, "art_main"))
    separated_ids = _title_related_article_ids(selection_db, separated_article)

    assert separated_article.id not in source_ids
    assert "art_main" not in separated_ids


def test_stale_story_membership_and_assets_are_excluded_from_story_image_pool(selection_db):
    from services.ingestion.bridge import _story_merged_images
    from services.ingestion.video_image_selection import _related_story_article_ids

    stale_article = IngestedArticle(
        id="art_stale_story_link",
        source_id="src1",
        canonical_url="https://example.com/stale-story-link",
        title="Unrelated stale article",
        industry_id="tech/ai",
        story_id="story-other",
    )
    selection_db.add(stale_article)
    selection_db.flush()
    selection_db.add(
        StoryArticle(
            story_id="story1",
            article_id=stale_article.id,
            role="related",
            similarity_score=0.9,
        )
    )
    stale_asset = StoryAsset(
        id="asset-from-stale-article",
        story_id="story1",
        asset_type="image",
        source_article_id=stale_article.id,
        payload_json='{"original_url":"https://cdn.example/stale.jpg","local_path":"data/stale.jpg"}',
        is_selected=True,
    )
    selection_db.add(stale_asset)
    selection_db.flush()

    main_article = selection_db.get(IngestedArticle, "art_main")
    related_ids = _related_story_article_ids(selection_db, main_article)
    merged = _story_merged_images(
        selection_db,
        "story1",
        exclude_article_id=main_article.id,
        evaluations={},
    )

    assert stale_article.id not in related_ids
    assert all(image.get("source_id") != stale_asset.id for image in merged)


def test_selection_skips_cd_and_uses_story_before_library(selection_db):
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=4,
        min_count=1,
        include_story_images=True,
    )
    assert result.ok is True
    grades = {img.get("relevance_grade") for img in result.images}
    assert grades <= {"A", "B"}
    assert any(img.get("selection_tier") == "story" for img in result.images)
    assert all(img.get("relevance_grade") != "C" for img in result.images)


def _phrase_filter_on():
    return {
        "include_asset_library": True,
        "library_phrase_required": True,
        "library_min_token_hits": 2,
        "library_sort_mode": "relevance_first",
    }


def test_library_not_used_without_content_match(selection_db, monkeypatch):
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        _phrase_filter_on,
    )
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=4,
        min_count=1,
        include_story_images=True,
    )
    assert result.ok is True
    assert all(img.get("selection_tier") != "library" for img in result.images)


def test_library_disabled_skips_asset_library_tier(selection_db, monkeypatch):
    lib_ev = selection_db.get(ImageRelevanceEvaluation, "ev_l_a")
    lib_ev.content_description = "英伟达发布新 GPU 架构供应链配图"
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    kwargs = {"max_count": 4, "min_count": 1, "include_story_images": False}
    enabled = select_video_flash_images(selection_db, article, **kwargs)
    assert enabled.ok is True
    assert any(img.get("selection_tier") == "library" for img in enabled.images)

    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {"include_asset_library": False},
    )
    disabled = select_video_flash_images(selection_db, article, **kwargs)
    assert disabled.stats.get("include_asset_library") is False
    assert all(img.get("selection_tier") != "library" for img in disabled.images)


def test_library_trace_in_stats_when_library_enabled(selection_db):
    lib_ev = selection_db.get(ImageRelevanceEvaluation, "ev_l_a")
    lib_ev.content_description = "英伟达发布新 GPU 架构供应链配图"
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=4,
        min_count=1,
        include_story_images=False,
    )
    trace = result.stats.get("library_trace")
    assert isinstance(trace, dict)
    assert trace.get("library_sort_mode") == "relevance_first"


def test_library_used_when_search_matches_topic(selection_db):
    lib_ev = selection_db.get(ImageRelevanceEvaluation, "ev_l_a")
    lib_ev.content_description = "英伟达发布新 GPU 架构供应链配图"
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=4,
        min_count=1,
        include_story_images=False,
    )
    assert result.ok is True
    assert any(img.get("selection_tier") == "library" for img in result.images)


def test_library_ignores_global_top_score_without_text_match(selection_db, monkeypatch):
    """URL-only SQL hit must not count; no story/own A/B on main article."""
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        _phrase_filter_on,
    )
    lib_ev = selection_db.get(ImageRelevanceEvaluation, "ev_l_a")
    lib_ev.original_url = "https://cdn.example/英伟达发布新GPU架构.jpg"
    lib_ev.content_description = "无关宏观数据图表"
    lib_ev.caption = "周报配图"
    selection_db.delete(selection_db.get(ImageRelevanceEvaluation, "ev_s_a"))
    for row in selection_db.query(ImageRelevanceEvaluation).filter_by(article_id="art_main"):
        selection_db.delete(row)
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=4,
        min_count=1,
        include_story_images=False,
    )
    assert all(img.get("selection_tier") != "library" for img in result.images)


def test_library_requires_multiple_token_hits(selection_db, monkeypatch):
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        _phrase_filter_on,
    )
    lib_ev = selection_db.get(ImageRelevanceEvaluation, "ev_l_a")
    lib_ev.content_description = "仅命中英伟达一词"
    lib_ev.caption = "宏观"
    selection_db.delete(selection_db.get(ImageRelevanceEvaluation, "ev_s_a"))
    for row in selection_db.query(ImageRelevanceEvaluation).filter_by(article_id="art_main"):
        selection_db.delete(row)
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=4,
        min_count=1,
        include_story_images=False,
    )
    assert all(img.get("selection_tier") != "library" for img in result.images)


def test_own_story_reserved_before_library_fills(selection_db):
    session = selection_db
    lib_ev = session.get(ImageRelevanceEvaluation, "ev_l_a")
    lib_ev.content_description = "英伟达发布新 GPU 架构配图"
    lib_ev.caption = "英伟达 GPU 架构"
    session.add(
        ImageRelevanceEvaluation(
            id="ev_l_b2",
            article_id="art_lib",
            source_type="article_image",
            source_id="l2",
            original_url="https://cdn.example/l2.jpg",
            local_path="data/ingested/src1/art_lib/l2.jpg",
            relevance_score=88.0,
            relevance_grade="A",
            relevance_rank=2,
            scorer_version="1.0",
            scored_at=datetime.utcnow(),
        )
    )
    from pathlib import Path

    p2 = Path(session.bind.url.database).parent / "data" / "ingested/src1/art_lib/l2.jpg"
    p2.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 480), color="green").save(p2)
    session.commit()
    article = session.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        session,
        article,
        max_count=4,
        min_count=2,
        min_own_story_images=2,
        include_story_images=True,
    )
    assert result.ok is True
    own_story = [img for img in result.images if img.get("selection_tier") in ("own", "story")]
    assert len(own_story) >= 1
    assert result.stats.get("picked_own_story", 0) >= 1
    library = [img for img in result.images if img.get("selection_tier") == "library"]
    if len(result.images) > len(own_story):
        assert library


def test_selection_fails_when_no_ab(selection_db):
    article = selection_db.get(IngestedArticle, "art_main")
    for row in selection_db.query(ImageRelevanceEvaluation).filter(
        ImageRelevanceEvaluation.relevance_grade.in_(("A", "B"))
    ):
        selection_db.delete(row)
    selection_db.commit()
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=4,
        min_count=1,
        include_story_images=False,
    )
    assert result.ok is False
    assert result.reason
    assert "B 级及以上" in result.reason or "A/B" in result.reason


def test_slot_queries_prefer_matching_library_caption(selection_db):
    lib_ev = selection_db.get(ImageRelevanceEvaluation, "ev_l_a")
    lib_ev.content_description = "实验室特写显微镜镜头"
    lib_ev.caption = "实验室特写"
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=2,
        min_count=1,
        include_story_images=False,
        slot_queries=["实验室特写"],
    )
    assert result.ok is True
    assert int(result.stats.get("picked_slot_query") or 0) >= 1
    assert any(img.get("library_search_mode") == "slot_query" for img in result.images)


def _patch_vector_search(monkeypatch, *, hits):
    from services.ingestion.image_search.index import ImageSearchHit

    monkeypatch.setattr(
        "services.ingestion.image_search.capability.get_image_search_capability",
        lambda: "pgvector",
    )
    monkeypatch.setattr(
        "services.ingestion.embedding_service.embed_query",
        lambda _text: [0.1] * 8,
    )

    def _knn(*_args, **kwargs):
        grade = str(kwargs.get("grade") or "A").upper()
        return [
            ImageSearchHit(
                eval_id=hit["eval_id"],
                cosine_distance=float(hit.get("cosine_distance", 0.1)),
                relevance_score=hit.get("relevance_score"),
                source_article_title=hit.get("source_article_title", "宏观周报"),
            )
            for hit in hits
            if str(hit.get("grade") or "A").upper() == grade
        ]

    monkeypatch.setattr(
        "services.ingestion.image_search.index.knn_image_evaluations",
        _knn,
    )


def test_slot_query_uses_vector_when_available(selection_db, monkeypatch):
    lib_ev = selection_db.get(ImageRelevanceEvaluation, "ev_l_a")
    lib_ev.content_description = "实验室特写显微镜镜头"
    lib_ev.caption = "实验室特写"
    selection_db.commit()
    _patch_vector_search(
        monkeypatch,
        hits=[
            {
                "eval_id": "ev_l_a",
                "grade": "A",
                "cosine_distance": 0.08,
                "relevance_score": 85.0,
            }
        ],
    )
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=2,
        min_count=1,
        include_story_images=False,
        slot_queries=["实验室特写"],
    )
    assert result.ok is True
    assert int(result.stats.get("picked_slot_query") or 0) >= 1
    assert any(img.get("library_search_mode") == "vector" for img in result.images)


def test_selection_resolves_local_path_from_article_image(selection_db, monkeypatch):
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {"include_asset_library": False},
    )
    ev = selection_db.get(ImageRelevanceEvaluation, "ev_m_c")
    ev.relevance_grade = "B"
    ev.relevance_score = 72.0
    ev.local_path = None
    ev.breakdown_json = '{"frame_verdict":"readable"}'
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=3,
        min_count=1,
        include_story_images=False,
    )
    assert result.ok is True
    assert any(img.get("source_id") == "m1" for img in result.images)


def test_selection_includes_weak_for_spread_when_ab_graded(selection_db, monkeypatch):
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {"include_asset_library": False},
    )
    breakdown = {
        "schema": "spread-eval-v1",
        "frames": {
            "9:16": {
                "chronicle": {
                    "aspect": "9:16",
                    "slot": "chronicle",
                    "verdict": "weak_for_spread",
                    "spread_score": 40,
                    "levels": {},
                }
            }
        },
        "frame_verdict": "weak_for_spread",
    }
    ev = selection_db.get(ImageRelevanceEvaluation, "ev_m_c")
    ev.relevance_grade = "A"
    ev.relevance_score = 70.0
    ev.local_path = "data/ingested/src1/art_main/m1.jpg"
    ev.breakdown_json = json.dumps(breakdown, ensure_ascii=False)
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=3,
        min_count=1,
        include_story_images=False,
    )
    assert result.ok is True
    assert any(img.get("source_id") == "m1" for img in result.images)


def test_selection_uses_chronicle_verdict_not_stale_top_level_weak(selection_db, monkeypatch):
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {"include_asset_library": False},
    )
    chronicle_frame = {
        "aspect": "9:16",
        "slot": "chronicle",
        "verdict": "readable",
        "spread_score": 78,
        "levels": {},
        "why": "ok",
        "fix_hint": "none",
    }
    breakdown = {
        "schema": "spread-eval-v1",
        "frames": {"9:16": {"chronicle": chronicle_frame}},
        "frame_verdict": "weak_for_spread",
    }
    ev = selection_db.get(ImageRelevanceEvaluation, "ev_m_c")
    ev.relevance_grade = "B"
    ev.relevance_score = 80.0
    ev.local_path = "data/ingested/src1/art_main/m1.jpg"
    ev.scorer_version = "2.0"
    ev.breakdown_json = json.dumps(breakdown, ensure_ascii=False)
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=3,
        min_count=1,
        include_story_images=False,
    )
    assert result.ok is True
    assert result.images[0].get("source_id") == "m1"


def test_library_vector_empty_falls_back_to_keyword(selection_db, monkeypatch):
    """pgvector KNN with cosine filter yielding zero must not block keyword library."""
    lib_ev = selection_db.get(ImageRelevanceEvaluation, "ev_l_a")
    lib_ev.content_description = "英伟达发布新 GPU 架构供应链配图"
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")

    def empty_vector(*args, **kwargs):
        trace = kwargs.get("library_trace")
        if trace is not None:
            trace["a_vector_knn"] = 10
            trace["a_vector_pooled"] = 0
        return []

    monkeypatch.setattr(
        "services.ingestion.video_image_selection._library_grade_pool_vector",
        empty_vector,
    )
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=4,
        min_count=1,
        include_story_images=False,
    )
    assert result.ok is True
    assert any(img.get("selection_tier") == "library" for img in result.images)
    trace = result.stats.get("library_trace") or {}
    assert trace.get("a_vector_empty_fallback") is True
    assert int(trace.get("a_keyword_matched") or 0) >= 1


def test_keyword_fallback_skips_generic_phrases(selection_db, monkeypatch):
    from services.ingestion.image_asset_query import image_assets_query as real_query
    from services.ingestion.video_image_selection import _library_grade_pool

    article = selection_db.get(IngestedArticle, "art_main")
    queried: list[str] = []

    def capture_query(session, **kwargs):
        q = kwargs.get("q")
        if q:
            queried.append(str(q))
        return real_query(session, **kwargs)

    monkeypatch.setattr(
        "services.ingestion.video_image_selection._library_search_phrases",
        lambda _art: ["人工智能", "英伟达", "AI"],
    )
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._library_grade_pool_vector",
        lambda *args, **kwargs: [],
    )
    monkeypatch.setattr(
        "services.ingestion.video_image_selection.image_assets_query",
        capture_query,
    )
    _library_grade_pool(selection_db, article, "A", industry_id="tech/ai")
    assert "人工智能" not in queried
    assert "AI" not in queried
    assert "英伟达" in queried


def test_library_phrases_use_title_topics_not_boilerplate():
    from services.ingestion.video_image_selection import _library_search_phrases

    article = IngestedArticle(
        id="art_phrase",
        source_id="src1",
        canonical_url="https://example.com/phrase",
        title="一脚踹翻CEO的众擎机器人，野心藏不住了",
        summary="百亿具身智能“独角兽”能走多远？",
        keywords_json='["AI", "人工智能"]',
    )
    phrases = _library_search_phrases(article)
    assert "人工智能" not in phrases
    assert article.title not in phrases
    assert article.summary not in phrases
    blob = " ".join(phrases)
    assert "机器人" in blob
    assert "具身智能" in blob
    assert "独角兽" in blob


def test_vector_keeps_nearest_when_cosine_gate_rejects_all(selection_db, monkeypatch):
    _patch_vector_search(
        monkeypatch,
        hits=[
            {
                "eval_id": "ev_l_a",
                "grade": "A",
                "cosine_distance": 0.45,
                "relevance_score": 85.0,
            }
        ],
    )
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=3,
        min_count=1,
        include_story_images=False,
    )
    library = [img for img in result.images if img.get("selection_tier") == "library"]
    assert library
    assert library[0].get("library_search_mode") == "vector"
    trace = result.stats.get("library_trace") or {}
    assert trace.get("a_vector_nearest_fallback")
    assert not trace.get("a_vector_empty_fallback")


def test_keyword_prefetch_skips_recently_used_images(selection_db):
    from datetime import timedelta

    from src.db.models.ingestion import ImageEvalVideoUsage

    session = selection_db
    session.delete(session.get(ImageRelevanceEvaluation, "ev_s_a"))
    fresh = session.get(ImageRelevanceEvaluation, "ev_l_a")
    fresh.relevance_score = 61.0
    fresh.content_description = "英伟达发布新 GPU 架构配图"
    fresh.caption = "英伟达 GPU"
    lib_path = fresh.local_path
    now = datetime.utcnow()
    for i in range(24):
        eval_id = f"ev_used_{i}"
        session.add(
            ImageRelevanceEvaluation(
                id=eval_id,
                article_id="art_lib",
                source_type="article_image",
                source_id=f"used{i}",
                original_url=f"https://cdn.example/used{i}.jpg",
                local_path=lib_path,
                relevance_score=100.0 - i,
                relevance_grade="A",
                relevance_rank=i + 1,
                content_description="英伟达发布新 GPU 架构高分旧图",
                caption="英伟达 GPU",
                scorer_version="1.0",
                scored_at=now,
            )
        )
        session.add(
            ImageEvalVideoUsage(
                eval_id=eval_id,
                last_used_at=now - timedelta(hours=2),
                use_count=3,
            )
        )
    session.commit()
    article = session.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        session,
        article,
        max_count=2,
        min_count=1,
        include_story_images=False,
    )
    library = [img for img in result.images if img.get("selection_tier") == "library"]
    assert library
    assert library[0].get("evaluation_id") == "ev_l_a"


def test_keyword_window_keeps_low_score_fixable_behind_weak_rows(selection_db, monkeypatch):
    from PIL import Image

    from services.ingestion.video_image_selection import _library_grade_pool
    from src.utils.paths import get_data_dir

    monkeypatch.setattr(
        "services.ingestion.video_image_selection._library_grade_pool_vector",
        lambda *args, **kwargs: [],
    )
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._library_search_phrases",
        lambda _art: ["英伟达"],
    )
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {
            "library_admit_by_verdict": True,
            "library_min_relevance_score": 60,
            "library_phrase_required": False,
            "library_sort_mode": "relevance_first",
        },
    )
    data_dir = get_data_dir()
    for index in range(24):
        eval_id = f"weak_{index}"
        rel = f"ingested/src1/art_lib/{eval_id}.jpg"
        path = data_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (640, 480), color="red").save(path)
        selection_db.add(
            IngestedArticle(
                id=f"art_{eval_id}",
                source_id="src1",
                canonical_url=f"https://example.com/{eval_id}",
                title=f"英伟达配图 {eval_id}",
                industry_id="tech/ai",
            )
        )
        selection_db.flush()
        selection_db.add(
            ImageRelevanceEvaluation(
                id=eval_id,
                article_id=f"art_{eval_id}",
                source_type="article_image",
                source_id=eval_id,
                original_url=f"https://cdn.example/{eval_id}.jpg",
                local_path=f"data/{rel}",
                relevance_score=90,
                relevance_grade="A",
                breakdown_json=json.dumps({"frame_verdict": "weak_for_spread"}),
                scorer_version="2.0",
                scored_at=datetime.utcnow(),
            )
        )
    rel = "ingested/src1/art_lib/fixable_low.jpg"
    path = data_dir / rel
    Image.new("RGB", (640, 480), color="green").save(path)
    selection_db.add(
        IngestedArticle(
            id="art_fixable_low",
            source_id="src1",
            canonical_url="https://example.com/fixable-low",
            title="英伟达配图 fixable",
            industry_id="tech/ai",
        )
    )
    selection_db.flush()
    selection_db.add(
        ImageRelevanceEvaluation(
            id="fixable_low",
            article_id="art_fixable_low",
            source_type="article_image",
            source_id="fixable_low",
            original_url="https://cdn.example/fixable_low.jpg",
            local_path=f"data/{rel}",
            relevance_score=40,
            relevance_grade="A",
            breakdown_json=json.dumps({"frame_verdict": "fixable"}),
            scorer_version="2.0",
            scored_at=datetime.utcnow(),
        )
    )
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    pooled = _library_grade_pool(selection_db, article, "A", industry_id="tech/ai", limit=24)
    assert any(item.get("evaluation_id") == "fixable_low" for item in pooled)
    assert all(item.get("evaluation_id") != "weak_0" for item in pooled)


def test_slot_keyword_passes_verdict_gate(selection_db, monkeypatch):
    from services.ingestion.image_asset_query import image_assets_query as real_query
    from services.ingestion.video_image_selection import _first_library_for_query

    seen: dict = {}

    def capture(session, **kwargs):
        seen.update(kwargs)
        return real_query(session, **kwargs)

    monkeypatch.setattr(
        "services.ingestion.video_image_selection._library_grade_pool_vector",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr("services.ingestion.video_image_selection.image_assets_query", capture)
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {"library_admit_by_verdict": True, "library_min_relevance_score": 60},
    )
    article = selection_db.get(IngestedArticle, "art_main")
    _first_library_for_query(
        selection_db,
        article,
        "英伟达",
        "A",
        seen_urls=set(),
        industry_id="tech/ai",
    )
    assert seen["admit_by_verdict"] is True
    assert seen["min_score"] == 60


def test_library_trace_records_admit_by_verdict_without_pgvector(selection_db, monkeypatch):
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {"include_asset_library": True, "library_phrase_required": False},
    )
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=2,
        min_count=1,
        include_story_images=False,
    )
    trace = result.stats.get("library_trace") or {}
    assert trace.get("admit_by_verdict") is True

    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {
            "include_asset_library": True,
            "library_admit_by_verdict": False,
            "library_phrase_required": False,
        },
    )
    closed = select_video_flash_images(
        selection_db,
        article,
        max_count=2,
        min_count=1,
        include_story_images=False,
    )
    assert (closed.stats.get("library_trace") or {}).get("admit_by_verdict") is False


def test_nearest_fallback_keeps_fixable_below_score_floor(selection_db, monkeypatch):
    from PIL import Image

    from services.ingestion.image_search.index import ImageSearchHit
    from services.ingestion.video_image_selection import _library_grade_pool_vector
    from src.utils.paths import get_data_dir

    rel = "ingested/src1/art_lib/near_fixable.jpg"
    path = get_data_dir() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (640, 480), color="blue").save(path)
    selection_db.add(
        ImageRelevanceEvaluation(
            id="near_fixable",
            article_id="art_lib",
            source_type="article_image",
            source_id="near_fixable",
            original_url="https://cdn.example/near-fixable.jpg",
            local_path=f"data/{rel}",
            relevance_score=40,
            relevance_grade="A",
            breakdown_json=json.dumps({"frame_verdict": "fixable"}),
            scorer_version="2.0",
            scored_at=datetime.utcnow(),
        )
    )
    selection_db.commit()
    captured: dict = {}

    def fake_knn(*args, **kwargs):
        captured.update(kwargs)
        return [
            ImageSearchHit(
                eval_id="near_fixable",
                cosine_distance=0.9,
                relevance_score=40,
                source_article_title="英伟达配图",
            )
        ]

    monkeypatch.setattr(
        "services.ingestion.image_search.index.knn_image_evaluations",
        fake_knn,
    )
    monkeypatch.setattr(
        "services.ingestion.embedding_service.embed_query",
        lambda _text: [0.1, 0.2],
    )
    monkeypatch.setattr(
        "services.ingestion.image_search.capability.get_image_search_capability",
        lambda: "pgvector",
    )
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {
            "library_admit_by_verdict": True,
            "library_min_relevance_score": 60,
            "library_min_cosine": 0.58,
            "library_phrase_required": False,
        },
    )
    article = selection_db.get(IngestedArticle, "art_main")
    pooled = _library_grade_pool_vector(
        selection_db,
        article,
        "A",
        industry_id="tech/ai",
        limit=12,
    )
    assert captured["admit_by_verdict"] is True
    assert captured["min_relevance_score"] == 60
    assert pooled is not None
    assert any(item.get("evaluation_id") == "near_fixable" for item in pooled)
