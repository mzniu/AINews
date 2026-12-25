from pathlib import Path

from fastapi.testclient import TestClient

from web_server import app

client = TestClient(app)
ROOT = Path(__file__).resolve().parents[1]


def test_knowledge_graph_page_and_nav():
    res = client.get("/knowledge-graph")
    assert res.status_code == 200
    text = res.text
    assert 'id="kg-status"' in text
    assert 'id="kg-enable"' in text
    assert 'id="kg-backfill"' in text
    assert 'id="kg-search"' in text
    assert 'id="kg-graph"' in text
    assert 'id="kg-open-graph"' in text
    assert 'id="kg-modal"' in text
    assert 'id="kg-candidates"' in text
    assert "/static/js/knowledge_graph.js" in text
    nav = (ROOT / "static/js/shared/app_nav.js").read_text(encoding="utf-8")
    library = nav.index("资讯库")
    graph = nav.index("知识图谱")
    assert library < graph
    labels = (ROOT / "static/js/shared/tab_session.js").read_text(encoding="utf-8")
    assert '"/knowledge-graph": "知识图谱"' in labels
    settings = (ROOT / "static/settings.html").read_text(encoding="utf-8")
    assert 'id="kgDailyCap"' in settings
    assert 'data-tab="knowledge-graph"' in settings
    boot = (ROOT / "api/routes/main_routes.py").read_text(encoding="utf-8")
    assert "/knowledge-graph" in boot.split("ALLOW", 1)[1].split(";", 1)[0]
