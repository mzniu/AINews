from services.ingestion.image_search.search_text import (
    build_search_text,
    build_video_query_text,
)
from src.db.models.ingestion import IngestedArticle


def test_build_search_text_truncates():
    long = "标题" + ("长" * 3000)
    out = build_search_text(article_title=long, caption="c", content_description=None)
    assert len(out) <= 2000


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
