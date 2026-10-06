from src.db.engine import create_app_engine, init_db
from services.ingestion.image_search.index_job import ensure_hnsw_index, hnsw_index_status


def test_hnsw_skipped_on_sqlite(tmp_path, monkeypatch):
    db_path = tmp_path / "idx.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    engine = create_app_engine()
    assert ensure_hnsw_index(engine) == "skipped_sqlite"
    status = hnsw_index_status(engine)
    assert status["present"] is False
