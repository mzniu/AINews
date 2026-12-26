"""Review queries use an isolated database and never invoke a provider."""
from datetime import datetime, timedelta
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from api.routes import channel_radar_routes
from src.db.engine import Base
from src.db.models.channel_radar import (
    ChannelRadarBaseline, ChannelRadarLabel, ChannelRadarObservation,
    ChannelRadarProbeRun, ChannelRadarTarget,
)

URL = "/api/channel-radar/pilot/observations/review"


@pytest.fixture
def review_client():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[model.__table__ for model in (
        ChannelRadarTarget, ChannelRadarProbeRun, ChannelRadarObservation, ChannelRadarLabel, ChannelRadarBaseline,
    )])
    app = FastAPI()
    app.include_router(channel_radar_routes.router)
    with Session(engine) as db:
        app.dependency_overrides[channel_radar_routes.get_db] = lambda: db
        db.add(ChannelRadarTarget(id="weather", label="城市风光", kind="keyword"))
        start = datetime(2026, 12, 24, 16)

        def sample(key, video, day, likes, *, provider="tikhub", refs=None):
            db.add(ChannelRadarProbeRun(id=key, group_id=key, provider_id=provider))
            db.add(ChannelRadarObservation(
                id=key, provider_id=provider, target_id="weather", probe_run_id=key, first_seen_run_id=key,
                platform_video_id=video, title="城市 " + key, account_name="View_" + key,
                observed_at=start + timedelta(days=day), published_at=start - timedelta(days=1),
                metrics_json=json.dumps({"likes": likes}), source_refs_json=json.dumps(refs or {}),
            ))

        sample("old", "v1", 0, 0, refs={"tikhub_detail_fetched_at": "2026-12-25T00:00:00Z"})
        sample("new", "v1", 1, 21, refs={"tikhub_export_id": "ref"})
        sample("other", "v1", 1, 30, provider="anydata")
        sample("missing", None, 2, None)
        sample("labelled", None, 3, 8)
        db.add(ChannelRadarLabel(observation_id="labelled", label_type="relevance", label_value="relevant"))
        db.commit()
        with TestClient(app) as client:
            yield client
    engine.dispose()


def test_review_pages_keep_sources_together_and_missing_ids_separate(review_client):
    data = review_client.get(URL, params={"limit": 1, "sort": "likes"}).json()
    assert data["total"] == 3
    assert [item["id"] for item in data["items"]] == ["other", "new"]
    data = review_client.get(URL, params={"limit": 1, "sort": "likes", "page": 40}).json()
    assert data["page"] == 3
    assert [item["id"] for item in data["items"]] == ["missing"]


def test_review_filters_before_grouping_and_pagination(review_client):
    def ids(**params):
        response = review_client.get(URL, params=params)
        assert response.status_code == 200, response.text
        return [item["id"] for item in response.json()["items"]]

    assert ids(detail_status="fetched", review_status="unreviewed", sort="fetched", minimum=0) == ["old"]
    assert ids(detail_status="fetched", review_status="reviewed") == []
    assert ids(detail_status="available") == ["new"]
    assert ids(detail_status="unavailable") == ["labelled", "missing", "other"]
    assert ids(start="2026-12-25", end="2026-12-25") == ["old"]
    assert ids(start="2026-12-25", date_field="published") == []
    assert ids(kind="keyword", target_id="weather", provider_id="anydata", minimum=30) == ["other"]
    assert ids(label="relevance:relevant", review_status="reviewed") == ["labelled"]
    assert ids(q="VIEW_old", limit=1) == ["old"]
    assert ids(q="View%") == []
    assert ids(q="v1", detail_status="unfetched", minimum=22) == ["other"]
    assert ids(metric="shares", minimum=0) == []
    assert review_client.get(URL, params={"start": "2026-12-26", "end": "2026-12-25"}).status_code == 400
    assert review_client.get(URL, params={"minimum": -1}).status_code == 422


def test_review_searches_public_copy_and_topics_only(review_client):
    db = review_client.app.dependency_overrides[channel_radar_routes.get_db]()
    db.get(ChannelRadarObservation, "new").source_refs_json = json.dumps({
        "short_title": "短标题", "description": "湖边散步", "summary": "夜游攻略",
        "tags": ["旅行", "摄影"], "tikhub_export_id": "private-reference",
    })
    db.commit()
    for keyword in ("短标题", "散步", "攻略", "摄影"):
        result = review_client.get(URL, params={"q": keyword}).json()
        assert [row["id"] for row in result["items"]] == ["new"]
        assert "private-reference" not in str(result)
    assert review_client.get(URL, params={"q": "private-reference"}).json()["total"] == 0


def test_review_recovers_old_download_without_merging_missing_ids(review_client, monkeypatch):
    from services.wechat_channels_download import service as files

    db = review_client.app.dependency_overrides[channel_radar_routes.get_db]()
    db.get(ChannelRadarObservation, "new").title = "历史标题 #杭州#西湖 #杭州"
    for oid in ("old", "missing"):
        db.add(ChannelRadarProbeRun(
            id="run-" + oid, group_id=oid, provider_id="tikhub", kind="video_download",
            status="succeeded", result_summary_json=json.dumps({"observation_id": oid}),
        ))
    db.commit()
    link = {"cached": True, "download_url": "/api/wechat-channels/files/example"}
    monkeypatch.setattr(files, "cached_download_link_for_source", lambda key: link if key == "old" else None)
    items = {item["id"]: item for item in review_client.get(URL).json()["items"]}
    assert items["new"]["download"] == link
    assert items["new"]["tags"] == ["杭州", "西湖"]
    assert items["other"]["download"] is None
    assert items["missing"]["download"] == {"cached": False}
    assert items["labelled"]["download"] is None
