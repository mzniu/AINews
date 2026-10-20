def test_premium_tables_create():
    from sqlalchemy import create_engine, inspect

    from src.db.engine import Base
    import src.db.models.premium_video  # noqa: F401

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    names = set(inspect(engine).get_table_names())
    assert {"presenter_profiles", "premium_video_jobs", "premium_video_messages"} <= names
