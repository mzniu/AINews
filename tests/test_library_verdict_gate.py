import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy.dialects import postgresql, sqlite

from services.ingestion.image_asset_query import frame_verdict_expr, image_assets_query
from services.ingestion.library_image_ranking import library_admit_by_verdict
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle, IngestionSource
from src.utils.paths import get_data_dir


def test_library_admit_by_verdict_defaults_true_when_key_missing():
    assert library_admit_by_verdict({}) is True
    assert library_admit_by_verdict({"library_min_relevance_score": 60}) is True


def test_library_admit_by_verdict_respects_explicit_false():
    assert library_admit_by_verdict({"library_admit_by_verdict": False}) is False
    assert library_admit_by_verdict({"library_admit_by_verdict": True}) is True


def test_repo_yaml_turns_library_verdict_gate_on():
    text = Path("config/image_scoring.yaml").read_text(encoding="utf-8")
    assert "library_admit_by_verdict: true" in text
    assert "仅作展示参考，不参与自动选图" not in text
    assert "文章内自动勾选仍可在优先档不够时用它补张数" in text


@pytest.fixture
def gate_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gate.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    get_data_dir.cache_clear()
    init_db()
    session = get_session_factory()()
    session.add(IngestionSource(id="src1", slug="src1", display_name="Test", adapter_class="noop"))
    session.flush()
    session.add(
        IngestedArticle(
            id="art_lib",
            source_id="src1",
            canonical_url="https://example.com/lib",
            title="英伟达配图",
            industry_id="tech/ai",
        )
    )
    session.commit()
    yield session
    session.close()
    get_data_dir.cache_clear()


def _add_eval(session, eval_id, score, breakdown):
    session.add(
        ImageRelevanceEvaluation(
            id=eval_id,
            article_id="art_lib",
            source_type="article_image",
            source_id=eval_id,
            original_url=f"https://cdn.example/{eval_id}.jpg",
            local_path=f"data/ingested/{eval_id}.jpg",
            relevance_score=score,
            relevance_grade="A",
            relevance_rank=1,
            breakdown_json=None if breakdown is None else json.dumps(breakdown),
            scorer_version="2.0",
            scored_at=datetime.utcnow(),
        )
    )
    session.commit()


def _ids(session, **kwargs):
    rows = image_assets_query(session, industry_id="tech/ai", grade="A", **kwargs).all()
    return {row[0].id for row in rows}


def test_frame_verdict_expr_uses_jsonb_only_for_postgresql():
    pg_sql = str(
        frame_verdict_expr("postgresql").compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
    )
    sqlite_sql = str(frame_verdict_expr("sqlite").compile(dialect=sqlite.dialect()))
    assert "frame_verdict" in pg_sql
    assert "json_extract" not in pg_sql
    assert "json_extract" in sqlite_sql


def test_verdict_gate_admits_fixable_and_keeps_score_floor_for_missing(gate_db):
    _add_eval(gate_db, "fixable_low", 40, {"frame_verdict": "fixable"})
    _add_eval(gate_db, "readable_low", 40, {"frame_verdict": "readable"})
    _add_eval(gate_db, "weak_high", 80, {"frame_verdict": "weak_for_spread"})
    _add_eval(gate_db, "null_low", 40, None)
    _add_eval(gate_db, "null_high", 80, None)
    _add_eval(gate_db, "empty_obj_high", 80, {})
    _add_eval(gate_db, "blank_verdict_high", 80, {"frame_verdict": ""})
    _add_eval(gate_db, "blank_verdict_low", 40, {"frame_verdict": ""})
    _add_eval(gate_db, "json_null_high", 80, {"frame_verdict": None})
    _add_eval(gate_db, "json_null_low", 40, {"frame_verdict": None})
    _add_eval(gate_db, "other_high", 80, {"frame_verdict": "other"})
    _add_eval(gate_db, "other_low", 40, {"frame_verdict": "other"})
    found = _ids(gate_db, min_score=60, admit_by_verdict=True)
    assert found == {
        "fixable_low",
        "readable_low",
        "null_high",
        "empty_obj_high",
        "blank_verdict_high",
        "json_null_high",
        "other_high",
    }


def test_score_floor_returns_when_verdict_gate_is_off(gate_db):
    _add_eval(gate_db, "weak_high", 80, {"frame_verdict": "weak_for_spread"})
    _add_eval(gate_db, "fixable_low", 40, {"frame_verdict": "fixable"})
    found = _ids(gate_db, min_score=60, admit_by_verdict=False)
    assert found == {"weak_high"}


def test_admit_by_verdict_requires_min_score():
    with pytest.raises(ValueError, match="admit_by_verdict requires min_score"):
        image_assets_query(None, industry_id="tech/ai", admit_by_verdict=True)


def test_settings_hint_explains_verdict_gate_and_save_payload_omits_flag():
    html = Path("static/settings.html").read_text(encoding="utf-8")
    assert 'for="videoLibraryMinScore"' in html
    assert "库内最低综合分" in html
    assert "有传播判断时，可修和可读不受这个分数限制，不适合硬发不入选" in html
    js = Path("static/js/settings_image_scoring.js").read_text(encoding="utf-8")
    start = js.index("function collectVideoSelection")
    end = js.index("function renderGifBoost")
    assert "library_admit_by_verdict" not in js[start:end]
