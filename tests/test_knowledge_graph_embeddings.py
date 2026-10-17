import math

from services.knowledge_graph.embeddings import cosine, record_vector_candidates
from services.knowledge_graph.store import resolve_entity
from src.db.models.knowledge_graph import KgNode, KgResolutionCandidate
from tests.kg_support import kg_session


def _with_dot(value: float) -> list[float]:
    return [value, math.sqrt(max(0.0, 1.0 - value * value))]


def test_cosine_threshold_records_candidate_without_merge():
    session = kg_session()
    left = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="字节跳动",
        aliases=[],
        summary="",
    )
    right = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="ByteDance",
        aliases=[],
        summary="",
    )
    assert cosine([1.0, 0.0], _with_dot(0.96)) >= 0.92
    count = record_vector_candidates(
        session,
        session.get(KgNode, right),
        [1.0, 0.0],
        [(left, _with_dot(0.96))],
    )
    near = record_vector_candidates(
        session,
        session.get(KgNode, right),
        [1.0, 0.0],
        [(left, _with_dot(0.97))],
    )
    session.commit()
    assert count == 1
    assert near == 0
    row = session.query(KgResolutionCandidate).one()
    assert row.reason == "near_duplicate"
    assert row.left_node_id == left
    assert row.right_node_id == right
    assert session.query(KgNode).filter_by(status="active").count() == 2


def test_low_cosine_and_events_do_not_record():
    session = kg_session()
    left = resolve_entity(
        session,
        node_type="product",
        subtype="",
        canonical_name="ChatGPT",
        aliases=[],
        summary="",
    )
    right = resolve_entity(
        session,
        node_type="product",
        subtype="",
        canonical_name="Sora",
        aliases=[],
        summary="",
    )
    assert (
        record_vector_candidates(
            session,
            session.get(KgNode, right),
            [1.0, 0.0],
            [(left, [0.0, 1.0])],
        )
        == 0
    )
    event = KgNode(
        node_type="event",
        subtype="release",
        canonical_name="发布",
        name_norm="发布",
        source_article_id="a",
        status="active",
    )
    session.add(event)
    session.flush()
    assert record_vector_candidates(session, event, [1.0, 0.0], [(left, [1.0, 0.0])]) == 0
