from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.knowledge_graph_routes import router
from services.knowledge_graph import config as kg_config
from services.knowledge_graph.config import set_knowledge_graph_enabled


def test_enable_writes_local_file_only(tmp_path, monkeypatch):
    base = tmp_path / "knowledge_graph.yaml"
    local = tmp_path / "knowledge_graph.local.yaml"
    base.write_text(
        "enabled: false\nseed_organizations: []\nembedding:\n  dimensions: 1536\n  candidate_cosine: 0.92\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(kg_config, "BASE_PATH", base)
    monkeypatch.setattr(kg_config, "LOCAL_PATH", local)
    set_knowledge_graph_enabled(True)
    assert "enabled: true" in local.read_text(encoding="utf-8")
    assert "enabled: false" in base.read_text(encoding="utf-8")


def test_daily_cap_writes_local_file_only(tmp_path, monkeypatch):
    from services.knowledge_graph.config import set_daily_extract_cap

    base = tmp_path / "knowledge_graph.yaml"
    local = tmp_path / "knowledge_graph.local.yaml"
    base.write_text("enabled: false\ndaily_extract_cap: 40\n", encoding="utf-8")
    local.write_text("enabled: true\n", encoding="utf-8")
    monkeypatch.setattr(kg_config, "BASE_PATH", base)
    monkeypatch.setattr(kg_config, "LOCAL_PATH", local)
    cfg = set_daily_extract_cap(80)
    text = local.read_text(encoding="utf-8")
    assert "daily_extract_cap: 80" in text
    assert "enabled: true" in text
    assert "daily_extract_cap: 40" in base.read_text(encoding="utf-8")
    assert cfg["daily_extract_cap"] == 80


def test_settings_route_updates_daily_cap(monkeypatch, tmp_path):
    from api.routes.knowledge_graph_routes import knowledge_graph_settings, SettingsBody

    base = tmp_path / "knowledge_graph.yaml"
    local = tmp_path / "knowledge_graph.local.yaml"
    base.write_text(
        "enabled: true\ndaily_extract_cap: 40\nmax_pending: 100\nmin_content_chars: 200\nmin_alias_chars: 3\nseed_organizations: []\nembedding:\n  dimensions: 1536\n  candidate_cosine: 0.92\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(kg_config, "BASE_PATH", base)
    monkeypatch.setattr(kg_config, "LOCAL_PATH", local)
    body = knowledge_graph_settings(SettingsBody(daily_extract_cap=120))
    assert body["daily_extract_cap"] == 120
    assert "daily_extract_cap: 120" in local.read_text(encoding="utf-8")


def test_status_endpoint_reports_disabled(monkeypatch, tmp_path):
    base = tmp_path / "knowledge_graph.yaml"
    base.write_text(
        "enabled: false\ndaily_extract_cap: 40\nmax_pending: 100\nmin_content_chars: 200\nmin_alias_chars: 3\nseed_organizations: []\nembedding:\n  dimensions: 1536\n  candidate_cosine: 0.92\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(kg_config, "BASE_PATH", base)
    monkeypatch.setattr(kg_config, "LOCAL_PATH", tmp_path / "missing.yaml")
    app = FastAPI()
    app.include_router(router)
    res = TestClient(app).get("/api/knowledge-graph/status")
    assert res.status_code == 200
    body = res.json()
    assert body["enabled"] is False
    assert body["done_today"] == 0
    assert body["pending"] == 0
    assert body["pgvector"] is False


def test_backfill_skips_short_text_and_stops_at_pending_cap(monkeypatch):
    from datetime import datetime

    from services.knowledge_graph.jobs import enqueue_backfill
    from src.db.models.ingestion import MediaGenerationJob
    from src.db.models.knowledge_graph import KgExtractionJob
    from tests.kg_support import kg_session, make_article

    session = kg_session()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {
            "enabled": True,
            "max_pending": 1,
            "min_content_chars": 200,
            "daily_extract_cap": 40,
        },
    )
    make_article(
        session,
        canonical_url="https://example.com/new",
        title="新",
        content_text="甲" * 200,
        published_at=datetime(2026, 10, 17),
    )
    make_article(
        session,
        canonical_url="https://example.com/old",
        title="旧",
        content_text="乙" * 200,
        published_at=datetime(2026, 10, 16),
    )
    make_article(
        session,
        canonical_url="https://example.com/short",
        title="短",
        content_text="太短",
        published_at=datetime(2026, 10, 18),
    )
    result = enqueue_backfill(session)
    session.commit()
    assert result["enqueued"] == 1
    assert result["skipped_pending_full"] == 1
    jobs = session.query(KgExtractionJob).all()
    assert len(jobs) == 2
    assert {job.status for job in jobs} == {"pending", "skipped"}
    assert session.query(MediaGenerationJob).count() == 0


def test_disabled_backfill_creates_nothing(monkeypatch):
    from services.knowledge_graph.jobs import enqueue_backfill
    from src.db.models.knowledge_graph import KgExtractionJob
    from tests.kg_support import kg_session, make_article

    session = kg_session()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {
            "enabled": False,
            "max_pending": 100,
            "min_content_chars": 200,
            "daily_extract_cap": 40,
        },
    )
    make_article(session, content_text="甲" * 200)
    assert enqueue_backfill(session)["enqueued"] == 0
    assert session.query(KgExtractionJob).count() == 0


def test_manual_reset_of_done_job(monkeypatch):
    from services.knowledge_graph.jobs import enqueue_manual
    from src.db.models.knowledge_graph import KgExtractionJob
    from tests.kg_support import kg_session, make_article

    session = kg_session()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {
            "enabled": True,
            "max_pending": 100,
            "min_content_chars": 200,
            "daily_extract_cap": 40,
        },
    )
    article = make_article(session, content_text="甲" * 200)
    first = enqueue_manual(session, article.id)
    job = session.get(KgExtractionJob, first["job_id"])
    job.status = "done"
    job.attempt = 2
    session.commit()
    again = enqueue_manual(session, article.id)
    session.refresh(job)
    assert again["job_id"] == job.id
    assert job.status == "pending"
    assert job.attempt == 0


def test_merge_requires_same_subtype_and_moves_aliases():
    from services.knowledge_graph.store import merge_nodes, resolve_entity
    from src.db.models.knowledge_graph import KgNode
    from tests.kg_support import kg_session

    session = kg_session()
    keep = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="字节跳动",
        aliases=[],
        summary="",
    )
    other = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="ByteDance",
        aliases=[],
        summary="",
    )
    lab = resolve_entity(
        session,
        node_type="organization",
        subtype="lab",
        canonical_name="某实验室",
        aliases=[],
        summary="",
    )
    try:
        merge_nodes(session, lab, keep)
        raised = False
    except ValueError:
        raised = True
    assert raised
    survivor = merge_nodes(session, other, keep)
    assert survivor == keep
    assert session.get(KgNode, other).status == "merged"
    assert session.get(KgNode, keep).status == "active"


def test_neighbors_hide_proposed_and_rejected():
    from services.knowledge_graph.query import neighbor_edges
    from services.knowledge_graph.store import apply_extraction, reject_edge
    from src.db.models.knowledge_graph import KgEdge, KgNode
    from tests.kg_support import kg_session, make_article

    session = kg_session()
    article = make_article(session, content_text="库克担任苹果公司首席执行官")
    apply_extraction(
        session,
        article,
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
                },
                {
                    "src": "n1",
                    "dst": "n2",
                    "relation": "founded",
                    "confidence": "low",
                    "span": "库克担任苹果公司首席执行官",
                    "props": {},
                },
            ],
        },
    )
    person = session.query(KgNode).filter_by(node_type="person").one()
    shown = neighbor_edges(session, person.id, include_proposed=False)
    assert [row["relation"] for row in shown] == ["employed_by"]
    edge = session.query(KgEdge).filter_by(relation="employed_by").one()
    reject_edge(session, edge.id)
    assert neighbor_edges(session, person.id, include_proposed=False) == []


def test_graph_snapshot_hides_rejected_and_proposed():
    from services.knowledge_graph.query import graph_snapshot
    from services.knowledge_graph.store import apply_extraction, reject_edge
    from src.db.models.knowledge_graph import KgEdge
    from tests.kg_support import kg_session, make_article

    session = kg_session()
    article = make_article(session, content_text="库克担任苹果公司首席执行官")
    apply_extraction(
        session,
        article,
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
                    "props": {},
                },
                {
                    "src": "n1",
                    "dst": "n2",
                    "relation": "founded",
                    "confidence": "low",
                    "span": "库克担任苹果公司首席执行官",
                    "props": {},
                },
            ],
        },
    )
    shown = graph_snapshot(session, include_proposed=False)
    assert {node["canonical_name"] for node in shown["nodes"]} == {"蒂姆·库克", "苹果"}
    assert [edge["relation"] for edge in shown["edges"]] == ["employed_by"]
    assert shown["truncated"] is False
    reject_edge(session, session.query(KgEdge).filter_by(relation="employed_by").one().id)
    assert graph_snapshot(session, include_proposed=False)["edges"] == []


def test_routes_return_404_and_400(monkeypatch):
    import pytest
    import api.routes.knowledge_graph_routes as kg_routes
    from fastapi import HTTPException

    from tests.kg_support import kg_session

    session = kg_session()
    monkeypatch.setattr(kg_routes, "get_session", lambda: session)
    with pytest.raises(HTTPException) as missing:
        kg_routes.knowledge_graph_node("missing")
    assert missing.value.status_code == 404
    with pytest.raises(HTTPException) as bad:
        kg_routes.knowledge_graph_merge("missing", kg_routes.MergeBody(into_id="also-missing"))
    assert bad.value.status_code in (404, 400)


def _seed_kg_read_paths(session, *, node_count=120, edge_count=30):
    from src.db.models.knowledge_graph import KgAlias, KgEdge, KgEdgeEvidence, KgNode
    from tests.kg_support import make_article

    nodes = [
        KgNode(
            id=f"read-node-{index:03}",
            node_type="organization",
            subtype="company",
            canonical_name=(f"Needle company {index}" if index in (110, 118) else f"Company {index}"),
            status="active",
        )
        for index in range(node_count)
    ]
    session.add_all(nodes)
    session.flush()
    session.add_all(
        [
            KgAlias(
                id=f"read-alias-{index:03}",
                node_id=nodes[index].id,
                alias="needle alias" if index in (105, 115) else f"alias {index}",
                source="extract",
            )
            for index in range(node_count)
        ]
    )
    article = make_article(
        session,
        canonical_url="https://example.com/kg-read-path",
        title="Evidence article",
    )
    for index in range(edge_count):
        edge = KgEdge(
            id=f"read-edge-{index:03}",
            src_id=nodes[0].id,
            dst_id=nodes[(index % (node_count - 1)) + 1].id,
            relation=f"relation-{index}",
            props_json="{}",
            status=("rejected" if index % 7 == 0 else "proposed" if index % 3 == 0 else "accepted"),
        )
        session.add(edge)
        if index % 2 == 0:
            session.add(
                KgEdgeEvidence(
                    id=f"read-evidence-{index:03}",
                    edge_id=edge.id,
                    article_id=article.id,
                    span=f"span {index}",
                )
            )
    session.commit()
    return nodes[0].id


def _measure_kg_query_count(session, call):
    from sqlalchemy import event

    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(session.bind, "before_cursor_execute", capture)
    try:
        session.expunge_all()
        response = call()
    finally:
        event.remove(session.bind, "before_cursor_execute", capture)
    return response, sum(statement.lstrip().upper().startswith("SELECT") for statement in statements)


def test_knowledge_graph_batch_search_matches_legacy_and_reduces_queries(monkeypatch):
    from services.knowledge_graph.query import search_nodes
    from tests.kg_support import kg_session

    session = kg_session()
    _seed_kg_read_paths(session)
    monkeypatch.setenv("AINEWS_KG_BATCH_READS", "off")
    legacy, legacy_count = _measure_kg_query_count(
        session,
        lambda: search_nodes(session, q="needle", node_type="organization", limit=20),
    )
    monkeypatch.setenv("AINEWS_KG_BATCH_READS", "on")
    batched, batch_count = _measure_kg_query_count(
        session,
        lambda: search_nodes(session, q="needle", node_type="organization", limit=20),
    )
    monkeypatch.setenv("AINEWS_KG_BATCH_READS", "shadow")
    shadow, _ = _measure_kg_query_count(
        session,
        lambda: search_nodes(session, q="needle", node_type="organization", limit=20),
    )

    assert batched == legacy == shadow
    assert legacy_count >= 120
    assert batch_count <= 8
    session.close()


def test_knowledge_graph_batch_neighbors_match_legacy(monkeypatch):
    from services.knowledge_graph.query import neighbor_edges
    from tests.kg_support import kg_session

    session = kg_session()
    node_id = _seed_kg_read_paths(session, node_count=40, edge_count=30)
    responses = {}
    counts = {}
    for mode in ("off", "on", "shadow"):
        monkeypatch.setenv("AINEWS_KG_BATCH_READS", mode)
        neighbor, neighbor_count = _measure_kg_query_count(
            session,
            lambda: neighbor_edges(session, node_id, include_proposed=True),
        )
        responses[mode] = neighbor
        counts[mode] = neighbor_count

    assert responses["on"] == responses["off"] == responses["shadow"]
    assert counts["on"] < counts["off"]
    session.close()
