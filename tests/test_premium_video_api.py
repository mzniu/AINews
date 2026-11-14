import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.routes.premium_video_routes import get_db, router
from src.db.engine import Base
from src.db.models.ingestion import IngestedArticle, IngestionSource, Story
from src.db.models.premium_video import PremiumVideoJob
import src.db.models.ingestion  # noqa: F401
import src.db.models.premium_video  # noqa: F401


def _client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)

    def override():
        db = factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = override
    return TestClient(app), factory


def _article(factory, *, story=True):
    db = factory()
    source = IngestionSource(id="src-api", slug="src-api", display_name="src", adapter_class="test")
    db.add(source)
    db.flush()
    story_id = None
    if story:
        row = Story(canonical_title="同题")
        db.add(row)
        db.flush()
        story_id = row.id
    article = IngestedArticle(
        source_id=source.id,
        canonical_url="https://premium.example/a",
        title="精品稿",
        content_text="开场白足够做一句",
        story_id=story_id,
    )
    db.add(article)
    db.commit()
    ids = (article.id, story_id)
    db.close()
    return ids


def test_second_open_returns_the_same_job_and_finished_list_keeps_it():
    client, factory = _client()
    article_id, story_id = _article(factory)
    first = client.post("/api/premium-videos", json={"article_id": article_id})
    assert first.status_code == 200
    assert first.json()["created"] is True
    second = client.post("/api/premium-videos", json={"article_id": article_id})
    assert second.json()["created"] is False
    assert second.json()["job_id"] == first.json()["job_id"]
    db = factory()
    job = db.get(PremiumVideoJob, first.json()["job_id"])
    job.status = "ready"
    db.commit()
    db.close()
    listed = client.get("/api/premium-videos", params={"story_id": story_id})
    assert [row["id"] for row in listed.json()["jobs"]] == [first.json()["job_id"]]


def test_shell_and_library_row_expose_premium_entry():
    shell = Path("api/routes/main_routes.py").read_text(encoding="utf-8")
    assert 'path === "/premium-video"' in shell
    assert 'path.indexOf("/premium-video/") === 0' in shell
    assert "function allowed" in shell
    library = Path("static/js/ingestion_library.js").read_text(encoding="utf-8")
    assert "用 Agent 做这条" in library
    assert "做精品视频" not in library
    assert "继续精品" not in library
    runner = Path("services/premium_video/dsh_runner.py").read_text(encoding="utf-8")
    for word in ("remotion", "edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in runner


def test_message_while_busy_returns_409(monkeypatch):
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    monkeypatch.setattr("api.routes.premium_video_routes.job_is_busy", lambda _job_id: True)
    response = client.post(f"/api/premium-videos/{created['job_id']}/messages", json={"text": "改短一点"})
    assert response.status_code == 409


def test_abandon_finishes_the_active_job():
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    abandoned = client.post(f"/api/premium-videos/{created['job_id']}/abandon")
    assert abandoned.json()["status"] == "abandoned"
    again = client.post("/api/premium-videos", json={"article_id": article_id})
    assert again.json()["created"] is True
    assert again.json()["job_id"] != created["job_id"]


def test_get_job_disables_agree_without_a_passed_profile():
    client, factory = _client()
    article_id, _story_id = _article(factory, story=False)
    created = client.post("/api/premium-videos", json={"article_id": article_id}).json()
    db = factory()
    job = db.get(PremiumVideoJob, created["job_id"])
    job.plan_json = json.dumps({
        "profile_id": "",
        "lines": [{
            "id": "l1",
            "text": "开场白足够做一句",
            "on_camera": True,
            "source_article_id": article_id,
            "visual": {"type": "avatar"},
        }],
    }, ensure_ascii=False)
    db.commit()
    db.close()
    payload = client.get(f"/api/premium-videos/{created['job_id']}").json()
    assert payload["agree_enabled"] is False
    assert payload["job"]["id"] == created["job_id"]
