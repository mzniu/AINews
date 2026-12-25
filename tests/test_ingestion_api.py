"""Ingestion API smoke tests (load router module directly to avoid api.routes __init__)."""
import importlib.util
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from services.ingestion.registry import sync_sources_to_db
from src.db.engine import init_db, get_session_factory


def _load_ingestion_module():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "ingestion_routes.py"
    spec = importlib.util.spec_from_file_location("ingestion_routes_isolated", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test_api.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    with get_session_factory()() as session:
        sync_sources_to_db(session)
        session.commit()
    app = FastAPI()
    route_module = _load_ingestion_module()
    app.include_router(route_module.router)
    app.state.ingestion_route_module = route_module
    return TestClient(app)


def test_list_sources(client):
    resp = client.get("/api/ingestion/sources")
    assert resp.status_code == 200
    data = resp.json()
    assert any(s["id"] == "aitnt_travel" for s in data)


def test_enqueue_run(client):
    resp = client.post("/api/ingestion/sources/aitnt_travel/run")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["job_id"]


def test_enqueue_article_recrawl(client):
    from src.db.models.ingestion import IngestedArticle

    session = get_session_factory()()
    session.add(
        IngestedArticle(
            id="art_recrawl",
            source_id="aitnt_travel",
            canonical_url="http://travel.aitntnews.com/newshow.asp?newsid=1",
            title="recrawl me",
        )
    )
    session.commit()
    session.close()

    resp = client.post("/api/ingestion/articles/art_recrawl/recrawl")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["job_id"]
    assert body["created"] is True


def test_article_shadow_paths_keep_legacy_response_on_incomplete_or_failed_candidate(
    client, monkeypatch
):
    from services.industry.constants import DEFAULT_INDUSTRY_ID
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import ArticleImage, IngestedArticle, Story, StoryArticle

    session = get_session_factory()()
    primary = IngestedArticle(
        id="shadow-primary",
        source_id="aitnt_travel",
        canonical_url="https://example.test/shadow-primary",
        title="Shadow primary",
        industry_id=DEFAULT_INDUSTRY_ID,
    )
    related = IngestedArticle(
        id="shadow-related",
        source_id="aitnt_travel",
        canonical_url="https://example.test/shadow-related",
        title="Shadow related",
        industry_id=DEFAULT_INDUSTRY_ID,
    )
    story = Story(
        canonical_title="Shadow response story",
        primary_article_id=primary.id,
        topic_keywords_json="[]",
    )
    session.add_all([primary, related, story])
    session.flush()
    primary.story_id = story.id
    related.story_id = story.id
    session.add_all(
        [
            StoryArticle(story_id=story.id, article_id=primary.id, role="primary", similarity_score=1.0),
            StoryArticle(story_id=story.id, article_id=related.id, role="related", similarity_score=0.9),
            ArticleImage(
                article_id=related.id,
                original_url="https://example.test/shadow.jpg",
                local_path="data/shadow.jpg",
                download_status="ok",
                sort_order=0,
            ),
        ]
    )
    session.commit()
    story_id = story.id
    primary_id = primary.id
    related_id = related.id
    session.close()

    routes = client.app.state.ingestion_route_module
    monkeypatch.setenv("AINEWS_ARTICLE_BATCH_READS", "shadow")
    monkeypatch.setattr(routes, "load_articles_for_brief", lambda *_args, **_kwargs: {})

    story_response = client.get(f"/api/ingestion/stories/{story_id}/articles")
    related_response = client.get(f"/api/ingestion/articles/{primary_id}/related")
    assert story_response.status_code == 200
    assert related_response.status_code == 200
    assert [row["id"] for row in story_response.json()["articles"]] == [primary_id, related_id]
    assert [row["id"] for row in related_response.json()["articles"]] == [related_id]
    assert related_response.json()["articles"][0]["image_count"] == 1

    def fail_candidate(*_args, **_kwargs):
        raise RuntimeError("simulated candidate read failure")

    monkeypatch.setattr(routes, "load_article_image_info", fail_candidate)
    list_response = client.get(
        "/api/ingestion/articles",
        params={"industry_id": DEFAULT_INDUSTRY_ID, "limit": 10},
    )
    assert list_response.status_code == 200
    listed = {row["id"]: row for row in list_response.json()["articles"]}
    assert listed[related_id]["image_count"] == 1


def _create_story_for_correction(session, story_id, article_ids):
    from src.db.models.ingestion import IngestedArticle, Story, StoryArticle

    articles = []
    for index, article_id in enumerate(article_ids):
        article = IngestedArticle(
            id=article_id,
            source_id="aitnt_travel",
            canonical_url=f"https://example.test/{article_id}",
            title=f"纠错测试文章 {article_id}",
        )
        session.add(article)
        articles.append(article)
    story = Story(
        id=story_id,
        canonical_title=f"Story {story_id}",
        primary_article_id=article_ids[0],
        article_count=len(article_ids),
    )
    session.add(story)
    session.flush()
    session.add_all(
        [
            StoryArticle(
                story_id=story_id,
                article_id=article.id,
                role="primary" if index == 0 else "related",
                similarity_score=1.0 - index * 0.1,
            )
            for index, article in enumerate(articles)
        ]
    )
    for article in articles:
        article.story_id = story_id
    return story


def test_split_story_article_refreshes_members_and_can_be_undone(client):
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import ArticleImage, Story, StoryArticle, StoryAsset

    session = get_session_factory()()
    story = _create_story_for_correction(
        session, "correction-split-story", ["correction-split-primary", "correction-split-moved"]
    )
    session.add(
        ArticleImage(
            article_id="correction-split-moved",
            original_url="https://example.test/moved.jpg",
            local_path="data/moved.jpg",
            download_status="ok",
            sort_order=0,
        )
    )
    session.add(
        StoryAsset(
            story_id=story.id,
            asset_type="image",
            source_article_id="correction-split-moved",
            payload_json='{"original_url":"https://example.test/moved.jpg"}',
            is_selected=True,
            sort_order=1,
        )
    )
    session.commit()
    session.close()

    split = client.post(
        "/api/ingestion/stories/correction-split-story/split",
        json={
            "article_id": "correction-split-moved",
            "expected_article_ids": ["correction-split-primary", "correction-split-moved"],
        },
    )
    assert split.status_code == 200, split.text
    result = split.json()
    assert result["new_story_id"] != "correction-split-story"
    latest = client.get("/api/ingestion/stories/corrections/latest")
    assert latest.status_code == 200
    assert latest.json()["correction"]["id"] == result["correction_id"]

    check = get_session_factory()()
    old_story = check.get(Story, "correction-split-story")
    new_story = check.get(Story, result["new_story_id"])
    assert old_story.article_count == 1
    assert old_story.primary_article_id == "correction-split-primary"
    assert new_story.article_count == 1
    assert new_story.primary_article_id == "correction-split-moved"
    assert {
        row.article_id for row in check.query(StoryArticle).filter_by(story_id=old_story.id)
    } == {"correction-split-primary"}
    assert {
        row.source_article_id for row in check.query(StoryAsset).filter_by(story_id=new_story.id)
    } == {"correction-split-moved"}
    check.close()

    undone = client.post(
        f"/api/ingestion/stories/corrections/{result['correction_id']}/undo"
    )
    assert undone.status_code == 200, undone.text
    latest = client.get("/api/ingestion/stories/corrections/latest")
    assert latest.status_code == 200
    assert latest.json()["correction"] is None
    check = get_session_factory()()
    assert check.get(Story, "correction-split-story").article_count == 2
    assert check.get(Story, result["new_story_id"]) is None
    assert {
        row.article_id for row in check.query(StoryArticle).filter_by(story_id="correction-split-story")
    } == {"correction-split-primary", "correction-split-moved"}
    assert {
        row.source_article_id for row in check.query(StoryAsset).filter_by(story_id="correction-split-story")
    } == {"correction-split-moved"}
    check.close()


def test_story_correction_rejects_stale_membership_snapshot(client):
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import Story

    session = get_session_factory()()
    story = _create_story_for_correction(
        session, "correction-stale-story", ["correction-stale-a", "correction-stale-b"]
    )
    session.commit()
    session.close()

    response = client.post(
        "/api/ingestion/stories/correction-stale-story/split",
        json={
            "article_id": "correction-stale-b",
            "expected_article_ids": ["correction-stale-a"],
        },
    )
    assert response.status_code == 409
    check = get_session_factory()()
    assert check.get(Story, "correction-stale-story").article_count == 2
    check.close()


def test_manual_story_merge_can_be_undone_to_both_original_groups(client):
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import IngestedArticle, Story, StoryArticle

    session = get_session_factory()()
    _create_story_for_correction(session, "correction-merge-a", ["correction-merge-article-a"])
    _create_story_for_correction(session, "correction-merge-b", ["correction-merge-article-b"])
    session.commit()
    session.close()

    merged = client.post(
        "/api/ingestion/stories/merge",
        json={"article_ids": ["correction-merge-article-a", "correction-merge-article-b"]},
    )
    assert merged.status_code == 200, merged.text
    result = merged.json()
    assert result["correction_id"]

    check = get_session_factory()()
    assert check.get(Story, "correction-merge-a").article_count == 2
    assert check.get(Story, "correction-merge-b") is None
    assert check.get(IngestedArticle, "correction-merge-article-b").story_id == "correction-merge-a"
    check.close()

    undone = client.post(
        f"/api/ingestion/stories/corrections/{result['correction_id']}/undo"
    )
    assert undone.status_code == 200, undone.text
    check = get_session_factory()()
    assert check.get(Story, "correction-merge-a").article_count == 1
    assert check.get(Story, "correction-merge-b").article_count == 1
    assert check.get(IngestedArticle, "correction-merge-article-a").story_id == "correction-merge-a"
    assert check.get(IngestedArticle, "correction-merge-article-b").story_id == "correction-merge-b"
    assert {
        row.article_id for row in check.query(StoryArticle).filter_by(story_id="correction-merge-b")
    } == {"correction-merge-article-b"}
    check.close()


def test_manual_merge_rejects_unknown_article_without_mutating_story(client):
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import Story

    session = get_session_factory()()
    _create_story_for_correction(session, "correction-invalid-story", ["correction-valid-article"])
    session.commit()
    session.close()

    response = client.post(
        "/api/ingestion/stories/merge",
        json={"article_ids": ["correction-valid-article", "missing-article"]},
    )
    assert response.status_code == 400
    check = get_session_factory()()
    assert check.get(Story, "correction-invalid-story").article_count == 1
    check.close()


def test_undo_rejects_stale_story_state_without_partial_restore(client):
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import IngestedArticle, Story, StoryArticle

    session = get_session_factory()()
    _create_story_for_correction(
        session, "correction-undo-stale", ["correction-undo-primary", "correction-undo-moved"]
    )
    session.commit()
    session.close()
    split = client.post(
        "/api/ingestion/stories/correction-undo-stale/split",
        json={
            "article_id": "correction-undo-moved",
            "expected_article_ids": ["correction-undo-primary", "correction-undo-moved"],
        },
    )
    assert split.status_code == 200, split.text

    session = get_session_factory()()
    added = IngestedArticle(
        id="correction-undo-new-member",
        source_id="aitnt_travel",
        canonical_url="https://example.test/correction-undo-new-member",
        title="Concurrent manual update",
        story_id="correction-undo-stale",
    )
    session.add(added)
    session.flush()
    session.add(
        StoryArticle(
            story_id="correction-undo-stale",
            article_id=added.id,
            role="related",
            similarity_score=0.8,
        )
    )
    session.commit()
    session.close()

    undone = client.post(
        f"/api/ingestion/stories/corrections/{split.json()['correction_id']}/undo"
    )
    assert undone.status_code == 409
    check = get_session_factory()()
    assert check.get(Story, "correction-undo-stale").article_count == 1
    assert check.get(IngestedArticle, "correction-undo-moved").story_id == split.json()["new_story_id"]
    check.close()


def test_undo_rejects_feedback_added_after_correction(client):
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import (
        IngestedArticle,
        Story,
        StoryClusterCorrection,
        StoryClusterFeedback,
    )

    session = get_session_factory()()
    _create_story_for_correction(
        session,
        "correction-feedback-stale",
        ["correction-feedback-primary", "correction-feedback-moved"],
    )
    session.commit()
    session.close()
    split = client.post(
        "/api/ingestion/stories/correction-feedback-stale/split",
        json={
            "article_id": "correction-feedback-moved",
            "expected_article_ids": [
                "correction-feedback-primary",
                "correction-feedback-moved",
            ],
        },
    )
    assert split.status_code == 200, split.text

    session = get_session_factory()()
    later_correction = StoryClusterCorrection(
        id="correction-feedback-later",
        action="manual_feedback",
    )
    session.add(later_correction)
    session.flush()
    later_feedback = StoryClusterFeedback(
        correction_id=later_correction.id,
        separated_article_id="correction-feedback-moved",
        story_id=split.json()["new_story_id"],
        active=True,
    )
    session.add(later_feedback)
    session.flush()
    later_feedback_id = later_feedback.id
    session.commit()
    session.close()

    undone = client.post(
        f"/api/ingestion/stories/corrections/{split.json()['correction_id']}/undo"
    )

    assert undone.status_code == 409
    check = get_session_factory()()
    assert check.get(StoryClusterFeedback, later_feedback_id).active is True
    assert check.get(Story, split.json()["new_story_id"]) is not None
    assert check.get(IngestedArticle, "correction-feedback-moved").story_id == split.json()["new_story_id"]
    check.close()


def test_undo_rejects_story_asset_changes_after_correction(client):
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import StoryAsset

    session = get_session_factory()()
    _create_story_for_correction(
        session,
        "correction-asset-stale",
        ["correction-asset-primary", "correction-asset-moved"],
    )
    session.add(
        StoryAsset(
            id="correction-asset-existing",
            story_id="correction-asset-stale",
            asset_type="image",
            source_article_id="correction-asset-moved",
            payload_json='{"original_url":"https://example.test/before.png"}',
            is_selected=True,
            sort_order=1,
        )
    )
    session.commit()
    session.close()
    split = client.post(
        "/api/ingestion/stories/correction-asset-stale/split",
        json={
            "article_id": "correction-asset-moved",
            "expected_article_ids": [
                "correction-asset-primary",
                "correction-asset-moved",
            ],
        },
    )
    assert split.status_code == 200, split.text

    session = get_session_factory()()
    session.add(
        StoryAsset(
            id="correction-asset-later",
            story_id=split.json()["new_story_id"],
            asset_type="image",
            source_article_id="correction-asset-moved",
            payload_json='{"original_url":"https://example.test/after.png"}',
            is_selected=True,
            sort_order=2,
        )
    )
    session.commit()
    session.close()

    undone = client.post(
        f"/api/ingestion/stories/corrections/{split.json()['correction_id']}/undo"
    )

    assert undone.status_code == 409
    check = get_session_factory()()
    assert check.get(StoryAsset, "correction-asset-later") is not None
    assert check.query(StoryAsset).filter_by(
        story_id="correction-asset-stale"
    ).count() == 0
    check.close()


def test_story_merge_failure_rolls_back_all_membership_changes(client, monkeypatch):
    from services.ingestion import story_cluster
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import IngestedArticle, Story

    session = get_session_factory()()
    _create_story_for_correction(session, "correction-rollback-a", ["correction-rollback-article-a"])
    _create_story_for_correction(session, "correction-rollback-b", ["correction-rollback-article-b"])
    session.commit()
    session.close()

    def fail_asset_rebuild(*_args, **_kwargs):
        raise RuntimeError("simulated asset refresh failure")

    monkeypatch.setattr(story_cluster, "expand_story_assets", fail_asset_rebuild)
    with pytest.raises(RuntimeError, match="simulated asset refresh failure"):
        client.post(
            "/api/ingestion/stories/merge",
            json={
                "article_ids": [
                    "correction-rollback-article-a",
                    "correction-rollback-article-b",
                ]
            },
        )

    check = get_session_factory()()
    assert check.get(Story, "correction-rollback-a").article_count == 1
    assert check.get(Story, "correction-rollback-b").article_count == 1
    assert check.get(IngestedArticle, "correction-rollback-article-b").story_id == "correction-rollback-b"
    check.close()


def test_undoing_merge_restores_split_feedback_and_allows_split_undo(client):
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import Story, StoryClusterFeedback

    session = get_session_factory()()
    _create_story_for_correction(
        session, "correction-chain-source", ["correction-chain-a", "correction-chain-b"]
    )
    session.commit()
    session.close()

    split = client.post(
        "/api/ingestion/stories/correction-chain-source/split",
        json={
            "article_id": "correction-chain-b",
            "expected_article_ids": ["correction-chain-a", "correction-chain-b"],
        },
    )
    assert split.status_code == 200, split.text
    split_result = split.json()
    merged = client.post(
        "/api/ingestion/stories/merge",
        json={"article_ids": ["correction-chain-a", "correction-chain-b"]},
    )
    assert merged.status_code == 200, merged.text
    merge_id = merged.json()["correction_id"]

    check = get_session_factory()()
    assert check.query(StoryClusterFeedback).filter_by(active=True).count() == 0
    check.close()

    undo_merge = client.post(f"/api/ingestion/stories/corrections/{merge_id}/undo")
    assert undo_merge.status_code == 200, undo_merge.text
    check = get_session_factory()()
    assert check.query(StoryClusterFeedback).filter_by(active=True).count() == 1
    check.close()

    undo_split = client.post(
        f"/api/ingestion/stories/corrections/{split_result['correction_id']}/undo"
    )
    assert undo_split.status_code == 200, undo_split.text
    check = get_session_factory()()
    assert check.get(Story, "correction-chain-source").article_count == 2
    check.close()


def test_split_large_story_creates_one_feedback_constraint(client):
    from src.db.engine import get_session_factory
    from src.db.models.ingestion import Story, StoryClusterFeedback

    session = get_session_factory()()
    _create_story_for_correction(
        session,
        "correction-large-story",
        ["correction-large-a", "correction-large-b", "correction-large-c", "correction-large-d"],
    )
    session.commit()
    session.close()

    response = client.post(
        "/api/ingestion/stories/correction-large-story/split",
        json={
            "article_id": "correction-large-d",
            "expected_article_ids": [
                "correction-large-a",
                "correction-large-b",
                "correction-large-c",
                "correction-large-d",
            ],
        },
    )
    assert response.status_code == 200, response.text
    check = get_session_factory()()
    assert check.get(Story, "correction-large-story").article_count == 3
    assert check.query(StoryClusterFeedback).filter_by(active=True).count() == 1
    check.close()
