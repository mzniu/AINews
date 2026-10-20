from datetime import datetime

import pytest

from services.knowledge_graph.related import related_stories
from services.premium_video.materials import attach_related, build_story_pack
from src.db.models.ingestion import Story, StoryArticle
from src.db.models.knowledge_graph import KgEdge, KgEdgeEvidence, KgMention, KgNode
from tests.kg_support import kg_session, make_article


@pytest.fixture
def session():
    db = kg_session()
    try:
        yield db
    finally:
        db.close()


def _node(session, name):
    node = KgNode(node_type="organization", subtype="company", canonical_name=name, status="active")
    session.add(node)
    session.flush()
    return node


def _story(session, title, article, when):
    story = Story(canonical_title=title, primary_article_id=article.id, updated_at=when)
    session.add(story)
    session.flush()
    article.story_id = story.id
    session.add(StoryArticle(story_id=story.id, article_id=article.id, similarity_score=1))
    session.flush()
    return story


def test_direct_mention_has_no_relation_label(session):
    seed = _node(session, "甲公司")
    neighbor = _node(session, "乙公司")
    source = make_article(session, canonical_url="https://source", title="源")
    direct_article = make_article(session, canonical_url="https://direct", title="直接")
    edge_article = make_article(session, canonical_url="https://edge", title="有边")
    proposed_article = make_article(session, canonical_url="https://proposed", title="提议")
    source_story = _story(session, "本同题", source, datetime(2026, 10, 1))
    direct_story = _story(session, "直接同题", direct_article, datetime(2026, 10, 2))
    _story(session, "边同题", edge_article, datetime(2026, 10, 3))
    proposed_story = _story(session, "提议同题", proposed_article, datetime(2026, 10, 4))
    session.add(KgMention(article_id=source.id, node_id=seed.id))
    session.add(KgMention(article_id=direct_article.id, node_id=seed.id))
    session.add(KgMention(article_id=edge_article.id, node_id=neighbor.id))
    rejected = _node(session, "丙公司")
    session.add(KgMention(article_id=proposed_article.id, node_id=rejected.id))
    accepted = KgEdge(src_id=seed.id, dst_id=neighbor.id, relation="acquired", status="accepted")
    proposed = KgEdge(src_id=seed.id, dst_id=rejected.id, relation="invested_in", status="proposed")
    session.add_all([accepted, proposed])
    session.flush()
    session.add(KgEdgeEvidence(edge_id=accepted.id, article_id=source.id, span="甲公司收购乙公司"))
    session.flush()

    rows = related_stories(session, article_ids=[source.id])
    ids = {row["story_id"] for row in rows}
    assert source_story.id not in ids
    assert proposed_story.id not in ids
    direct = next(row for row in rows if row["direct"])
    assert "关系" not in direct["reason"]
    assert direct["story_id"] == direct_story.id
    assert "收购" in next(row["reason"] for row in rows if not row["direct"])


def test_related_topics_switch_off_skips_query(session, monkeypatch):
    article = make_article(session, canonical_url="https://one", content_text="正文")
    story = Story(canonical_title="题", primary_article_id=article.id)
    session.add(story)
    session.flush()
    article.story_id = story.id
    session.add(StoryArticle(story_id=story.id, article_id=article.id, similarity_score=1))
    session.flush()
    pack = build_story_pack(session, article.id)

    def boom(*_args, **_kwargs):
        raise AssertionError("should not query")

    monkeypatch.setattr("services.premium_video.materials.related_stories", boom)
    skipped = attach_related(session, pack, enabled=True, related_topics=False)
    assert skipped["related"] == []
    also = attach_related(session, pack, enabled=False, related_topics=True)
    assert also["related"] == []
