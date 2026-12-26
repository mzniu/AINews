"""Database engine and session factory."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, URL, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from services.industry.constants import DEFAULT_INDUSTRY_ID
from src.utils.paths import get_data_dir

_INDUSTRY_TABLES = (
    "ingested_articles",
    "auto_publish_candidates",
    "hot_radar_snapshots",
    "hot_radar_article_matches",
)


class Base(DeclarativeBase):
    pass


def _database_url() -> str:
    env_url = os.getenv("INGESTION_DATABASE_URL")
    if env_url:
        return env_url
    db_path = get_data_dir() / "ainews.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path.as_posix()}"


def is_sqlite_url(url: str | URL) -> bool:
    parsed = make_url(url) if isinstance(url, str) else url
    return parsed.drivername.startswith("sqlite")


def build_connect_args(url: str | URL) -> dict[str, Any]:
    if is_sqlite_url(url):
        return {"check_same_thread": False, "timeout": 60}
    timeout = int(os.getenv("DATABASE_CONNECT_TIMEOUT", "30"))
    return {"connect_timeout": timeout}


def _engine_kwargs(url: str | URL) -> dict[str, Any]:
    parsed = make_url(url) if isinstance(url, str) else url
    kwargs: dict[str, Any] = {
        "connect_args": build_connect_args(parsed),
        "pool_pre_ping": True,
    }
    if not is_sqlite_url(parsed):
        kwargs["pool_size"] = int(os.getenv("DATABASE_POOL_SIZE", "20"))
        kwargs["max_overflow"] = int(os.getenv("DATABASE_MAX_OVERFLOW", "20"))
    return kwargs


def _attach_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=60000")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def create_app_engine(database_url: str | None = None):
    url = database_url or _database_url()
    engine = create_engine(url, **_engine_kwargs(url))
    if is_sqlite_url(url):
        _attach_sqlite_pragmas(engine)
    return engine


_engine = None
_SessionLocal = None


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        _engine = create_app_engine()
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
    return _engine


def get_session_factory():
    get_engine()
    return _SessionLocal


def _ensure_sqlite_columns(engine) -> None:
    if not is_sqlite_url(engine.url):
        return
    with engine.begin() as conn:
        rows = conn.execute(text("PRAGMA table_info(ingested_articles)")).fetchall()
        columns = {row[1] for row in rows}
        migrations = {
            "view_count": "INTEGER",
            "score_total": "REAL",
            "score_grade": "VARCHAR(8)",
            "editorial_score_total": "REAL",
            "score_breakdown_json": "TEXT",
            "score_comment": "TEXT",
            "scored_at": "DATETIME",
            "images_scored_at": "DATETIME",
            "images_score_summary_json": "TEXT",
            "video_draft_json": "TEXT",
            "video_draft_generated_at": "DATETIME",
            "video_prep_at": "DATETIME",
            "video_prep_status_json": "TEXT",
            "generated_video_path": "VARCHAR(512)",
            "generated_video_at": "DATETIME",
            "selected_bgm_path": "VARCHAR(512)",
            "selected_images_json": "TEXT",
            "media_pipeline_status": "VARCHAR(32)",
            "generated_cover_path": "VARCHAR(512)",
            "playbook_force_current": "BOOLEAN DEFAULT 0",
        }
        for name, col_type in migrations.items():
            if name not in columns:
                conn.execute(text(f"ALTER TABLE ingested_articles ADD COLUMN {name} {col_type}"))

        pub_rows = conn.execute(text("PRAGMA table_info(publish_jobs)")).fetchall()
        pub_columns = {row[1] for row in pub_rows}
        if pub_columns and "scheduled_at" not in pub_columns:
            conn.execute(text("ALTER TABLE publish_jobs ADD COLUMN scheduled_at DATETIME"))
        pub_migrations = {
            "platform_post_url": "VARCHAR(1024)",
            "metrics_match_status": "VARCHAR(32)",
            "metrics_last_synced_at": "DATETIME",
            "first_comment_text": "TEXT",
            "comment_status": "VARCHAR(16) DEFAULT 'none'",
            "comment_posted_at": "DATETIME",
            "comment_error_message": "TEXT",
            "comment_retry_count": "INTEGER DEFAULT 0",
            "playbook_version_id": "VARCHAR(32)",
            "copy_draft_id": "VARCHAR(32)",
            "playbook_attribution": "VARCHAR(32)",
        }
        for name, col_type in pub_migrations.items():
            if pub_columns and name not in pub_columns:
                conn.execute(text(f"ALTER TABLE publish_jobs ADD COLUMN {name} {col_type}"))

        story_rows = conn.execute(text("PRAGMA table_info(stories)")).fetchall()
        story_columns = {row[1] for row in story_rows}
        if story_columns and "primary_article_id" not in story_columns:
            conn.execute(text("ALTER TABLE stories ADD COLUMN primary_article_id VARCHAR(32)"))

        pub_acct_rows = conn.execute(text("PRAGMA table_info(publisher_accounts)")).fetchall()
        pub_acct_columns = {row[1] for row in pub_acct_rows}
        pub_acct_migrations = {
            "browser_profile_path": "VARCHAR(512)",
            "browser_profile_version": "INTEGER DEFAULT 1",
            "last_fingerprint_probe": "TEXT",
        }
        for name, col_type in pub_acct_migrations.items():
            if pub_acct_columns and name not in pub_acct_columns:
                conn.execute(
                    text(f"ALTER TABLE publisher_accounts ADD COLUMN {name} {col_type}")
                )

        eval_rows = conn.execute(text("PRAGMA table_info(image_relevance_evaluations)")).fetchall()
        eval_columns = {row[1] for row in eval_rows}
        if eval_columns and "content_description" not in eval_columns:
            conn.execute(
                text("ALTER TABLE image_relevance_evaluations ADD COLUMN content_description TEXT")
            )

        img_rows = conn.execute(text("PRAGMA table_info(article_images)")).fetchall()
        img_columns = {row[1] for row in img_rows}
        img_migrations = {
            "width": "INTEGER",
            "height": "INTEGER",
            "byte_size": "INTEGER",
            "screen_status": "VARCHAR(16)",
            "screen_reason": "VARCHAR(64)",
        }
        for name, col_type in img_migrations.items():
            if img_columns and name not in img_columns:
                conn.execute(text(f"ALTER TABLE article_images ADD COLUMN {name} {col_type}"))

        snap_rows = conn.execute(text("PRAGMA table_info(publish_post_metric_snapshots)")).fetchall()
        snap_columns = {row[1] for row in snap_rows}
        snap_migrations = {
            "platform_post_id": "VARCHAR(256)",
            "play_3s_rate": "REAL",
            "completion_rate": "REAL",
            "avg_watch_sec": "REAL",
            "profile_click_count": "INTEGER",
        }
        for name, col_type in snap_migrations.items():
            if snap_columns and name not in snap_columns:
                conn.execute(
                    text(f"ALTER TABLE publish_post_metric_snapshots ADD COLUMN {name} {col_type}")
                )

        inbox_rows = conn.execute(text("PRAGMA table_info(comment_inbox)")).fetchall()
        inbox_columns = {row[1] for row in inbox_rows}
        if inbox_columns and "post_context_json" not in inbox_columns:
            conn.execute(text("ALTER TABLE comment_inbox ADD COLUMN post_context_json TEXT"))

        card_rows = conn.execute(text("PRAGMA table_info(pattern_cards)")).fetchall()
        card_columns = {row[1] for row in card_rows}
        if card_columns and "card_json" not in card_columns:
            conn.execute(text("ALTER TABLE pattern_cards ADD COLUMN card_json TEXT DEFAULT ''"))

        draft_rows = conn.execute(text("PRAGMA table_info(copy_drafts)")).fetchall()
        draft_columns = {row[1] for row in draft_rows}
        if draft_columns and "selection_json" not in draft_columns:
            conn.execute(
                text("ALTER TABLE copy_drafts ADD COLUMN selection_json TEXT DEFAULT '{}'")
            )

        settings_rows = conn.execute(text("PRAGMA table_info(copy_agent_settings)")).fetchall()
        settings_columns = {row[1] for row in settings_rows}
        settings_migrations = {
            "material_adaptive_playbook": "BOOLEAN DEFAULT 1",
            "auto_material_adaptive_playbook": "BOOLEAN DEFAULT 0",
            "ranking_max_candidates": "INTEGER DEFAULT 40",
            "fact_gate_enabled": "BOOLEAN DEFAULT 0",
        }
        for name, col_type in settings_migrations.items():
            if settings_columns and name not in settings_columns:
                conn.execute(
                    text(f"ALTER TABLE copy_agent_settings ADD COLUMN {name} {col_type}")
                )

        _ensure_industry_id_columns(conn)


def _ensure_industry_id_columns(conn) -> None:
    default = DEFAULT_INDUSTRY_ID.replace("'", "''")
    index_names = {
        "ingested_articles": "idx_articles_industry_id",
        "auto_publish_candidates": "idx_candidates_industry_id",
        "hot_radar_snapshots": "idx_hot_radar_snapshots_industry",
        "hot_radar_article_matches": "idx_hot_radar_matches_industry",
    }
    for table in _INDUSTRY_TABLES:
        rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        if not rows:
            continue
        columns = {row[1] for row in rows}
        if "industry_id" not in columns:
            conn.execute(
                text(
                    f"ALTER TABLE {table} "
                    f"ADD COLUMN industry_id TEXT NOT NULL DEFAULT '{default}'"
                )
            )
        conn.execute(
            text(
                f"CREATE INDEX IF NOT EXISTS {index_names[table]} "
                f"ON {table}(industry_id)"
            )
        )

    if conn.execute(
        text(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='auto_publish_candidates'"
        )
    ).first():
        conn.execute(
            text(
                """
                UPDATE auto_publish_candidates
                SET industry_id = (
                    SELECT industry_id FROM ingested_articles
                    WHERE ingested_articles.id = auto_publish_candidates.article_id
                )
                WHERE article_id IS NOT NULL
                  AND EXISTS (
                    SELECT 1 FROM ingested_articles
                    WHERE ingested_articles.id = auto_publish_candidates.article_id
                  )
                """
            )
        )
    if conn.execute(
        text(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hot_radar_article_matches'"
        )
    ).first():
        conn.execute(
            text(
                """
                UPDATE hot_radar_article_matches
                SET industry_id = (
                    SELECT industry_id FROM ingested_articles
                    WHERE ingested_articles.id = hot_radar_article_matches.article_id
                )
                WHERE article_id IS NOT NULL
                  AND EXISTS (
                    SELECT 1 FROM ingested_articles
                    WHERE ingested_articles.id = hot_radar_article_matches.article_id
                  )
                """
            )
        )


def init_db(database_url: str | None = None) -> None:
    global _engine, _SessionLocal
    import src.db.models.ingestion  # noqa: F401 — register ORM tables
    import src.db.models.publishing  # noqa: F401 — register ORM tables
    import src.db.models.publishing_metrics  # noqa: F401 — register ORM tables
    import src.db.models.llm_usage  # noqa: F401 — register ORM tables
    import src.db.models.playbook  # noqa: F401 — register ORM tables
    import src.db.models.knowledge_graph  # noqa: F401 — register ORM tables
    import src.db.models.premium_video  # noqa: F401 — register ORM tables
    import src.db.models.media_agent  # noqa: F401 — register ORM tables
    import src.db.models.channel_radar  # noqa: F401 — register ORM tables

    _engine = create_app_engine(database_url)
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(_engine)
    _ensure_sqlite_columns(_engine)
    if not is_sqlite_url(_engine.url):
        with _engine.begin() as conn:
            conn.execute(text(
                "ALTER TABLE ingested_articles "
                "ADD COLUMN IF NOT EXISTS editorial_score_total DOUBLE PRECISION"
            ))
            conn.execute(text(
                "ALTER TABLE publish_post_metric_snapshots "
                "ADD COLUMN IF NOT EXISTS platform_post_id VARCHAR(256)"
            ))
    from src.db.article_image_schema import ensure_article_image_hash_columns
    from src.db.crawl_heartbeat_schema import ensure_crawl_heartbeat_columns
    from src.db.image_search_schema import ensure_image_search_columns

    ensure_article_image_hash_columns(_engine)
    ensure_crawl_heartbeat_columns(_engine)
    from src.db.kg_schema import ensure_kg_embedding_table

    ensure_image_search_columns(_engine)
    ensure_kg_embedding_table(_engine)
    from src.db.premium_job_schema import ensure_premium_job_columns

    ensure_premium_job_columns(_engine)
    from src.db.channels_schema import ensure_channels_columns

    ensure_channels_columns(_engine)
    from src.db.channel_radar_schema import ensure_channel_radar_columns

    ensure_channel_radar_columns(_engine)
    if is_sqlite_url(_engine.url):
        from src.db.performance_indexes import ensure_sqlite_performance_indexes
        from loguru import logger

        try:
            ensure_sqlite_performance_indexes(_engine)
        except Exception as exc:
            # Optional read-path indexes must not keep an otherwise usable
            # SQLite database from starting. A later startup can retry them.
            logger.exception("SQLite performance index migration failed: {}", exc)


@contextmanager
def session_scope() -> Iterator[Session]:
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
