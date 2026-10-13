"""Library pool MMR and usage deprioritization."""
from __future__ import annotations

from datetime import datetime, timedelta

from services.ingestion.library_diversity import apply_library_diversity, mmr_rerank_library_pool
from services.ingestion.library_image_usage import record_video_library_usage
from src.db.engine import init_db
from src.db.models.ingestion import ImageEvalVideoUsage


def _entry(eval_id: str, desc: str, *, score: float = 80, dist: float | None = None) -> dict:
    item = {
        "evaluation_id": eval_id,
        "relevance_score": score,
        "content_description": desc,
        "evaluation": {
            "breakdown": {"dimensions": {"topic_relevance": {"score": score}}},
        },
    }
    if dist is not None:
        item["library_cosine_distance"] = dist
    return item


def test_mmr_promotes_diverse_second_pick():
    dup_text = "英伟达 GPU 数据中心机柜实拍画面"
    near_dup = _entry("a", dup_text, score=90, dist=0.1)
    distinct = _entry("b", "台积电晶圆厂外景航拍", score=82, dist=0.14)
    another_dup = _entry("c", dup_text, score=88, dist=0.11)
    pool = [near_dup, another_dup, distinct]
    reranked = mmr_rerank_library_pool(pool, sel_cfg={"library_mmr_enabled": True})
    assert reranked[0] is near_dup
    assert reranked[1] is distinct


def test_usage_deprioritize_moves_recent_to_tail(tmp_path, monkeypatch):
    db_path = tmp_path / "usage.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    init_db()
    from src.db.engine import get_session_factory

    session = get_session_factory()()
    session.add(
        ImageEvalVideoUsage(
            eval_id="ev-old",
            last_used_at=datetime.utcnow() - timedelta(days=1),
            use_count=2,
        )
    )
    session.commit()
    fresh = _entry("ev-new", "全新主题图")
    stale = _entry("ev-old", "刚用过的图")
    ordered = apply_library_diversity(
        session,
        [stale, fresh],
        sel_cfg={"library_usage_cooldown_days": 7, "library_mmr_enabled": False},
    )
    assert ordered[0]["evaluation_id"] == "ev-new"
    session.close()
    get_data_dir.cache_clear()


def test_record_video_library_usage_only_library_tier(tmp_path, monkeypatch):
    db_path = tmp_path / "usage2.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    init_db()
    from src.db.engine import get_session_factory

    session = get_session_factory()()
    n = record_video_library_usage(
        session,
        [
            {"selection_tier": "library", "evaluation_id": "ev1"},
            {"selection_tier": "own", "evaluation_id": "ev2"},
        ],
    )
    session.commit()
    assert n == 1
    row = session.get(ImageEvalVideoUsage, "ev1")
    assert row is not None
    assert row.use_count == 1
    session.close()
    get_data_dir.cache_clear()
