"""In-memory database helpers for media agent tests."""
from __future__ import annotations


def memory_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from src.db.engine import Base
    import src.db.models.ingestion  # noqa: F401
    import src.db.models.knowledge_graph  # noqa: F401
    import src.db.models.media_agent  # noqa: F401
    import src.db.models.premium_video  # noqa: F401

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def make_article(session, **kwargs):
    from src.db.models.ingestion import IngestedArticle, IngestionSource

    source = session.get(IngestionSource, "src")
    if source is None:
        source = IngestionSource(
            id="src",
            slug="src",
            display_name="src",
            adapter_class="manual",
            enabled=False,
        )
        session.add(source)
        session.flush()
    article = IngestedArticle(
        source_id="src",
        canonical_url=kwargs.pop("canonical_url", "https://example.com/a"),
        title=kwargs.pop("title", "示例稿"),
        content_text=kwargs.pop("content_text", "正文没有数字"),
        **kwargs,
    )
    session.add(article)
    session.flush()
    return article
