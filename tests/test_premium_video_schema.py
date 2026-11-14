def test_premium_tables_create():
    from sqlalchemy import create_engine, inspect

    from src.db.engine import Base
    import src.db.models.premium_video  # noqa: F401

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    names = set(inspect(engine).get_table_names())
    assert {"presenter_profiles", "premium_video_jobs", "premium_video_messages"} <= names


def test_premium_job_has_mode_and_updated_at():
    from sqlalchemy import create_engine, inspect

    from src.db.engine import Base, create_app_engine
    from src.db.premium_job_schema import ensure_premium_job_columns
    import src.db.models.premium_video  # noqa: F401

    fresh = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(fresh)
    columns = {row["name"] for row in inspect(fresh).get_columns("premium_video_jobs")}
    assert "mode" in columns
    assert "updated_at" in columns

    legacy = create_app_engine("sqlite://")
    with legacy.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE premium_video_jobs (id VARCHAR(32) PRIMARY KEY, entry_article_id VARCHAR(32))"
        )
    ensure_premium_job_columns(legacy)
    names = {row["name"] for row in inspect(legacy).get_columns("premium_video_jobs")}
    assert {"mode", "updated_at"} <= names
