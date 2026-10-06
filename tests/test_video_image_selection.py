"""Video flash image selection: A/B only, own → story → library."""
from __future__ import annotations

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


def test_library_not_used_without_content_match(selection_db):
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


def test_library_ignores_global_top_score_without_text_match(selection_db):
    """URL-only SQL hit must not count; no story/own A/B on main article."""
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


def test_library_requires_multiple_token_hits(selection_db):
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
