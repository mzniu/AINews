"""In-memory SQLite helpers for knowledge graph tests."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src.db.engine import Base
from src.db.models.ingestion import IngestedArticle, IngestionSource


def kg_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    engine = create_engine("sqlite://")
    import src.db.models.ingestion  # noqa: F401
    import src.db.models.knowledge_graph  # noqa: F401

    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def make_article(session, **kwargs) -> IngestedArticle:
    source = session.get(IngestionSource, "src")
    if source is None:
        source = IngestionSource(
            id="src",
            slug="src",
            display_name="src",
            adapter_class="test",
        )
        session.add(source)
        session.flush()
    article = IngestedArticle(
        source_id="src",
        canonical_url=kwargs.pop("canonical_url", "https://example.com/a"),
        title=kwargs.pop("title", "标题"),
        summary=kwargs.pop("summary", ""),
        content_text=kwargs.pop("content_text", "正文"),
        industry_id=kwargs.pop("industry_id", "tech/ai"),
        published_at=kwargs.pop("published_at", datetime(2026, 10, 17)),
    )
    session.add(article)
    session.flush()
    return article
