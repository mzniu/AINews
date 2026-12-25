from services.knowledge_graph.store import apply_extraction, input_text
from src.db.models.knowledge_graph import KgEdge, KgMention, KgNode
from tests.kg_support import kg_session, make_article


def _payload():
    return {
        "nodes": [
            {
                "temp_id": "n1",
                "node_type": "person",
                "subtype": "",
                "canonical_name": "蒂姆·库克",
                "aliases": ["Tim Cook"],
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
            {
                "temp_id": "e1",
                "node_type": "event",
                "subtype": "personnel",
                "canonical_name": "库克任职",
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
                "src": "e1",
                "dst": "n1",
                "relation": "involves",
                "confidence": "medium",
                "span": "库克担任苹果公司首席执行官",
                "props": {},
            },
            {
                "src": "n1",
                "dst": "n2",
                "relation": "acquired",
                "confidence": "high",
                "span": "模型编造的句子",
                "props": {},
            },
        ],
    }


def test_loose_model_shape_is_stored():
    session = kg_session()
    article = make_article(
        session,
        title="任职",
        summary="",
        content_text="库克担任苹果公司首席执行官，并于今日确认。",
    )
    result = apply_extraction(
        session,
        article,
        {
            "nodes": [
                {"id": "n1", "type": "person", "name": "蒂姆·库克", "aliases": ["库克"]},
                {"id": "n2", "type": "organization", "name": "苹果", "aliases": ["苹果公司"]},
            ],
            "relations": [
                {
                    "source": "n1",
                    "target": "n2",
                    "type": "任职于",
                    "span": "库克担任苹果公司首席执行官",
                    "confidence": "high",
                }
            ],
        },
    )
    assert result["nodes"] == 2
    assert result["accepted_edges"] == 1
    assert session.query(KgNode).filter_by(node_type="organization").one().subtype == "other"


def test_span_must_be_in_input_and_medium_stays_proposed():
    session = kg_session()
    article = make_article(
        session,
        title="任职",
        summary="",
        content_text="库克担任苹果公司首席执行官，并于今日确认。",
    )
    result = apply_extraction(session, article, _payload())
    assert result["dropped_edges"] == 1
    assert result["accepted_edges"] == 1
    assert result["proposed_edges"] == 1
    employed = session.query(KgEdge).filter_by(relation="employed_by").one()
    assert employed.status == "accepted"
    assert employed.props_json.find("首席执行官") >= 0
    assert session.query(KgMention).count() == 3


def test_second_article_gets_its_own_event_and_does_not_overwrite_props():
    session = kg_session()
    first = make_article(
        session,
        canonical_url="https://example.com/1",
        content_text="库克担任苹果公司首席执行官",
    )
    apply_extraction(session, first, _payload())
    second = make_article(
        session,
        canonical_url="https://example.com/2",
        content_text="库克担任苹果公司首席执行官",
    )
    apply_extraction(session, second, _payload())
    events = session.query(KgNode).filter_by(node_type="event").all()
    assert len(events) == 2
    assert {event.source_article_id for event in events} == {first.id, second.id}
    edge = session.query(KgEdge).filter_by(relation="employed_by").one()
    assert edge.props_json.find("首席执行官") >= 0
    assert input_text("标题", "摘要", "甲" * 5000).count("甲") == 4000


def test_unknown_relation_is_dropped():
    session = kg_session()
    article = make_article(session, content_text="库克担任苹果公司首席执行官")
    payload = _payload()
    payload["edges"][0]["relation"] = "friends_with"
    result = apply_extraction(session, article, payload)
    assert session.query(KgEdge).filter_by(relation="friends_with").count() == 0
    assert result["dropped_edges"] >= 1
