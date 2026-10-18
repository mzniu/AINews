import pytest

from services.ingestion.image_search.search_text import (
    build_search_text,
    build_video_query_text,
)
from src.db.models.ingestion import IngestedArticle


def test_build_search_text_truncates():
    long = "标题" + ("长" * 3000)
    out = build_search_text(article_title=long, caption="c", content_description=None)
    assert len(out) <= 2000


def test_knn_image_evaluations_uses_typed_filters_not_null_or(monkeypatch):
    from services.ingestion.image_search import index as idx

    captured: dict = {}

    class _Result:
        def mappings(self):
            return self

        def all(self):
            return []

    class _Session:
        def execute(self, sql, params=None):
            captured["sql"] = str(sql)
            captured["params"] = dict(params or {})
            return _Result()

    monkeypatch.setattr(idx, "get_image_search_capability", lambda: "pgvector")
    idx.knn_image_evaluations(
        _Session(),
        [0.1] * 8,
        industry_id="tech/ai",
        grade="A",
        exclude_article_id="exclude-me",
        min_relevance_score=68.0,
    )
    assert "IS NULL OR" not in captured["sql"]
    assert captured["params"]["exclude_id"] == "exclude-me"
    assert captured["params"]["min_score"] == 68.0


def test_build_video_query_text_includes_video_draft_main_line():
    article = IngestedArticle(
        id="a2",
        source_id="s",
        canonical_url="https://example.com/y",
        title="原标题",
        video_draft_json='{"main_line1":"视频主标题一行"}',
    )
    text = build_video_query_text(article)
    assert "视频主标题" in text
    assert "原标题" in text


def test_build_video_query_text_includes_summary_and_keywords():
    article = IngestedArticle(
        id="a1",
        source_id="s",
        canonical_url="https://example.com/x",
        title="英伟达 GPU",
        summary="架构发布摘要",
        keywords_json='["AI芯片","CUDA"]',
    )
    text = build_video_query_text(article)
    assert "英伟达" in text
    assert "架构发布" in text
    assert "AI芯片" in text


def _capture_knn(monkeypatch, **kwargs):
    from services.ingestion.image_search import index as idx

    captured: dict = {}

    class _Result:
        def mappings(self):
            return self

        def all(self):
            return []

    class _Session:
        def execute(self, sql, params=None):
            captured["sql"] = str(sql)
            captured["params"] = dict(params or {})
            return _Result()

    monkeypatch.setattr(idx, "get_image_search_capability", lambda: "pgvector")
    idx.knn_image_evaluations(
        _Session(),
        [0.1] * 8,
        industry_id="tech/ai",
        grade="A",
        exclude_article_id=None,
        **kwargs,
    )
    return captured


def test_knn_default_keeps_score_floor_without_verdict(monkeypatch):
    captured = _capture_knn(monkeypatch, min_relevance_score=60)
    sql = captured["sql"]
    assert "frame_verdict" not in sql
    assert "e.relevance_score >= :min_score" in sql
    assert captured["params"]["min_score"] == 60


def test_knn_verdict_gate_replaces_score_floor_before_limit(monkeypatch):
    captured = _capture_knn(monkeypatch, min_relevance_score=60, admit_by_verdict=True)
    sql = captured["sql"]
    assert "breakdown_json::jsonb->>'frame_verdict'" in sql
    assert "IS DISTINCT FROM 'weak_for_spread'" in sql
    assert "IN ('readable', 'fixable')" in sql
    assert "e.relevance_score >= :min_score" in sql
    assert sql.index("frame_verdict") < sql.index("LIMIT")
    assert captured["params"]["min_score"] == 60


def test_knn_admit_by_verdict_requires_min_score(monkeypatch):
    from services.ingestion.image_search import index as idx

    monkeypatch.setattr(idx, "get_image_search_capability", lambda: "pgvector")
    with pytest.raises(ValueError, match="admit_by_verdict requires min_score"):
        idx.knn_image_evaluations(
            object(),
            [0.1] * 8,
            industry_id="tech/ai",
            grade="A",
            exclude_article_id=None,
            admit_by_verdict=True,
        )
