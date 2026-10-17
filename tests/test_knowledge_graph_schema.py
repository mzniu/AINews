from pathlib import Path

from services.knowledge_graph.config import load_knowledge_graph_config
from src.db.schema_parity import expected_orm_columns
from tests.kg_support import kg_session, make_article


def test_default_config_is_off_and_does_not_seed():
    cfg = load_knowledge_graph_config()
    assert cfg["enabled"] is False
    assert cfg["daily_extract_cap"] == 40
    assert cfg["max_pending"] == 100
    assert cfg["min_content_chars"] == 200
    assert cfg["min_alias_chars"] == 3
    assert cfg["seed_organizations"] == []
    assert cfg["embedding"]["dimensions"] == 1536
    assert cfg["embedding"]["candidate_cosine"] == 0.92


def test_tables_exist_and_article_is_unchanged():
    from sqlalchemy import inspect

    session = kg_session()
    article = make_article(session, title="苹果发布新模型", content_text="正文足够长。" * 30)
    session.commit()
    names = set(inspect(session.get_bind()).get_table_names())
    for table in (
        "kg_nodes",
        "kg_aliases",
        "kg_edges",
        "kg_edge_evidence",
        "kg_mentions",
        "kg_resolution_candidates",
        "kg_extraction_jobs",
    ):
        assert table in names
    assert "kg_story_links" not in names
    assert "kg_node_salience" not in names
    assert article.score_total is None
    assert article.story_id is None


def test_schema_parity_knows_kg_columns():
    expected = expected_orm_columns()
    assert "name_norm" in expected["kg_nodes"]
    assert "source_article_id" in expected["kg_nodes"]
    assert "proposed_name" in expected["kg_resolution_candidates"]


def test_existing_pipeline_modules_do_not_import_knowledge_graph():
    root = Path(__file__).resolve().parents[1]
    for rel in (
        "services/ingestion/score_service.py",
        "services/ingestion/media_pipeline.py",
        "services/ingestion/story_cluster.py",
        "services/copy_agent/drafts.py",
    ):
        assert "services.knowledge_graph" not in (root / rel).read_text(encoding="utf-8")
    kg = "".join(path.read_text(encoding="utf-8") for path in (root / "services/knowledge_graph").glob("*.py"))
    assert "article_scoring.yaml" not in kg
