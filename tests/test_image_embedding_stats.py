from __future__ import annotations

from datetime import datetime

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from services.ingestion.image_search.stats import image_embedding_stats
from src.db.engine import Base
from src.db.models.ingestion import ImageRelevanceEvaluation
from src.db.models import ingestion  # noqa: F401


def test_image_embedding_stats_match_previous_predicates_in_one_query():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all(
            [
                ImageRelevanceEvaluation(
                    id="eligible-unembedded",
                    article_id="article-1",
                    source_type="article_image",
                    source_id="image-1",
                    original_url="https://example.test/1.jpg",
                    local_path="data/1.jpg",
                    relevance_grade="A",
                ),
                ImageRelevanceEvaluation(
                    id="embedded-no-local-file",
                    article_id="article-1",
                    source_type="article_image",
                    source_id="image-2",
                    original_url="https://example.test/2.jpg",
                    relevance_grade="B",
                    embedded_at=datetime.utcnow(),
                    search_text="already searchable",
                ),
                ImageRelevanceEvaluation(
                    id="grade-c",
                    article_id="article-2",
                    source_type="article_image",
                    source_id="image-3",
                    original_url="https://example.test/3.jpg",
                    local_path="data/4.jpg",
                    relevance_grade="C",
                ),
            ]
        )
        session.commit()

        statements = []

        def capture(_conn, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", capture)
        try:
            stats = image_embedding_stats(session)
        finally:
            event.remove(engine, "before_cursor_execute", capture)

    assert stats == {"eligible": 1, "embedded": 1, "pending": 1}
    assert len(statements) == 1
    engine.dispose()
