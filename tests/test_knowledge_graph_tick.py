import json
from pathlib import Path

from services.knowledge_graph.jobs import process_one_extraction
from src.db.models.knowledge_graph import KgExtractionJob, KgNode
from tests.kg_support import kg_session, make_article

_CFG = {
    "enabled": True,
    "daily_extract_cap": 40,
    "max_pending": 100,
    "min_content_chars": 200,
    "min_alias_chars": 3,
}


def test_tick_uses_injected_complete_and_marks_done(monkeypatch):
    session = kg_session()
    article = make_article(session, content_text="库克担任苹果公司首席执行官")
    session.add(KgExtractionJob(article_id=article.id, reason="manual", status="pending"))
    session.commit()
    monkeypatch.setattr("services.knowledge_graph.jobs.load_knowledge_graph_config", lambda: _CFG)
    monkeypatch.setattr("services.knowledge_graph.embeddings.embed_pending_nodes", lambda *args, **kwargs: 0)

    def complete(prompt: str) -> str:
        assert "库克担任苹果公司首席执行官" in prompt
        return json.dumps(
            {
                "nodes": [
                    {
                        "temp_id": "n1",
                        "node_type": "person",
                        "subtype": "",
                        "canonical_name": "蒂姆·库克",
                        "aliases": [],
                        "summary": "",
                    },
                    {
                        "temp_id": "n2",
                        "node_type": "organization",
                        "subtype": "company",
                        "canonical_name": "苹果",
                        "aliases": [],
                        "summary": "",
                    },
                ],
                "edges": [
                    {
                        "src": "n1",
                        "dst": "n2",
                        "relation": "employed_by",
                        "confidence": "high",
                        "span": "库克担任苹果公司首席执行官",
                        "props": {"role": "首席执行官"},
                    }
                ],
            },
            ensure_ascii=False,
        )

    result = process_one_extraction(session, complete=complete)
    session.commit()
    assert result["status"] == "done"
    assert session.query(KgNode).count() == 2
    job = session.query(KgExtractionJob).one()
    assert job.attempt == 1


def test_unresolved_payload_is_not_marked_done(monkeypatch):
    session = kg_session()
    article = make_article(session, content_text="库克担任苹果公司首席执行官")
    session.add(KgExtractionJob(article_id=article.id, reason="manual", status="pending"))
    session.commit()
    monkeypatch.setattr("services.knowledge_graph.jobs.load_knowledge_graph_config", lambda: _CFG)
    monkeypatch.setattr("services.knowledge_graph.embeddings.embed_pending_nodes", lambda *args, **kwargs: 0)
    result = process_one_extraction(
        session,
        complete=lambda prompt: json.dumps({"nodes": [{"type": "not-a-type", "name": "库克"}]}),
    )
    session.commit()
    assert result["status"] == "pending"
    assert session.query(KgNode).count() == 0


def test_invalid_json_retries_then_fails(monkeypatch):
    session = kg_session()
    article = make_article(session, content_text="甲" * 200)
    job = KgExtractionJob(article_id=article.id, reason="manual", status="pending", attempt=2)
    session.add(job)
    session.commit()
    monkeypatch.setattr("services.knowledge_graph.jobs.load_knowledge_graph_config", lambda: _CFG)
    monkeypatch.setattr("services.knowledge_graph.embeddings.embed_pending_nodes", lambda *args, **kwargs: 0)
    result = process_one_extraction(session, complete=lambda prompt: "not-json")
    session.commit()
    assert result["status"] == "failed"
    assert job.attempt == 3


def test_poll_jobs_does_not_call_extraction():
    text = Path("services/ingestion/worker.py").read_text(encoding="utf-8")
    poll = text.split("def poll_jobs", 1)[1].split("\n    def ", 1)[0]
    assert "knowledge_graph" not in poll
    assert "process_one_extraction" not in poll
    assert "_register_knowledge_graph_schedule" in text
