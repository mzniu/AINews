from services.knowledge_graph.normalize import normalize_alias
from services.knowledge_graph.store import resolve_entity
from src.db.models.knowledge_graph import KgAlias, KgNode, KgResolutionCandidate
from tests.kg_support import kg_session


def test_normalize_strips_company_suffix_and_case():
    assert normalize_alias("OpenAI Inc.") == "openai"
    assert normalize_alias("苹果公司") == "苹果"
    assert normalize_alias(" 阿里巴巴 ") == "阿里巴巴"


def test_short_alias_is_dropped_and_exact_name_reuses_node():
    session = kg_session()
    first = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="苹果公司",
        aliases=["苹果", "Apple Inc"],
        summary="",
    )
    session.commit()
    assert first is not None
    aliases = {row.alias_norm for row in session.query(KgAlias).all()}
    assert "苹果" not in aliases
    assert "apple" in aliases
    second = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="苹果",
        aliases=["Apple"],
        summary="",
    )
    assert second == first
    assert session.query(KgNode).filter_by(status="active").count() == 1


def test_different_subtype_does_not_reuse_and_records_conflict():
    session = kg_session()
    resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="OpenAI",
        aliases=[],
        summary="",
    )
    created = resolve_entity(
        session,
        node_type="organization",
        subtype="lab",
        canonical_name="OpenAI",
        aliases=[],
        summary="",
    )
    assert created is None
    assert session.query(KgNode).count() == 1
    candidate = session.query(KgResolutionCandidate).one()
    assert candidate.reason == "alias_conflict"
    assert candidate.right_node_id is None
    assert candidate.proposed_subtype == "lab"


def test_occupied_secondary_alias_is_not_attached():
    session = kg_session()
    org = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="苹果",
        aliases=[],
        summary="",
    )
    product = resolve_entity(
        session,
        node_type="product",
        subtype="",
        canonical_name="Apple Vision",
        aliases=["苹果"],
        summary="",
    )
    assert product is not None
    assert product != org
    norms = {row.alias_norm for row in session.query(KgAlias).filter_by(node_id=product)}
    assert "苹果" not in norms
    assert session.query(KgResolutionCandidate).filter_by(reason="alias_conflict").count() == 1
