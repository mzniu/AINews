import importlib.util
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.db.engine import init_db


def _load_publishing_router():
    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "publishing_routes.py"
    spec = importlib.util.spec_from_file_location("publishing_routes_isolated", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.router


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test_publishing.db"
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    init_db()
    app = FastAPI()
    app.include_router(_load_publishing_router())
    return TestClient(app)


def test_list_platforms(client):
    resp = client.get("/api/publishing/platforms")
    assert resp.status_code == 200
    data = resp.json()
    wechat = next(p for p in data["platforms"] if p["id"] == "wechat_channels")
    assert wechat["capabilities"]["video_publish"] is True


def test_comment_inbox_can_filter_by_publisher_account(client):
    from src.db.engine import get_session_factory
    from src.db.models.publishing import CommentInbox, PublisherAccount

    with get_session_factory()() as session:
        session.add_all(
            [
                PublisherAccount(
                    id="comment-acc1",
                    platform="douyin",
                    nickname="抖音账号",
                    platform_uid="comment-uid1",
                    session_path="data/publish/sessions/comment-acc1.enc",
                ),
                PublisherAccount(
                    id="comment-acc2",
                    platform="kuaishou",
                    nickname="快手账号",
                    platform_uid="comment-uid2",
                    session_path="data/publish/sessions/comment-acc2.enc",
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                CommentInbox(
                    id="comment-row-1",
                    account_id="comment-acc1",
                    platform="douyin",
                    platform_post_id="post-1",
                    platform_comment_id="platform-comment-1",
                    content="账号一待审核评论",
                    status="pending_approval",
                ),
                CommentInbox(
                    id="comment-row-2",
                    account_id="comment-acc1",
                    platform="douyin",
                    platform_post_id="post-2",
                    platform_comment_id="platform-comment-2",
                    content="账号一已回复评论",
                    status="replied",
                ),
                CommentInbox(
                    id="comment-row-3",
                    account_id="comment-acc2",
                    platform="kuaishou",
                    platform_post_id="post-3",
                    platform_comment_id="platform-comment-3",
                    content="账号二待审核评论",
                    status="pending_approval",
                ),
            ]
        )
        session.commit()

    response = client.get(
        "/api/publishing/comment-inbox?account_id=comment-acc1&limit=10"
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert {item["account_id"] for item in data["items"]} == {"comment-acc1"}


def test_qr_start_rejects_unknown_platform(client):
    resp = client.post(
        "/api/publishing/accounts/qr-start",
        json={"platform": "unknown_platform"},
    )
    assert resp.status_code in {400, 404}


def test_qr_start_accepts_enabled_douyin(client):
    resp = client.post(
        "/api/publishing/accounts/qr-start",
        json={"platform": "douyin", "purpose": "create"},
    )
    assert resp.status_code == 200
    assert resp.json().get("session_id")


def test_qr_start_reuses_one_publishing_config_snapshot(client, monkeypatch):
    from services.publishing import qr_login, registry

    calls = []
    original = registry.load_publishing_yaml

    def counted_loader():
        calls.append(1)
        return original()

    monkeypatch.setattr(registry, "load_publishing_yaml", counted_loader)
    monkeypatch.setattr(qr_login, "load_publishing_yaml", counted_loader)
    response = client.post(
        "/api/publishing/accounts/qr-start",
        json={"platform": "douyin", "purpose": "create"},
    )

    assert response.status_code == 200
    assert response.json().get("session_id")
    assert len(calls) == 1


def test_list_jobs_total_and_multi_status_filter(client):
    from src.db.session import get_session_factory
    from src.db.models.publishing import PublishJob, PublisherAccount

    session = get_session_factory()()
    session.add(
        PublisherAccount(
            id="acc1",
            platform="douyin",
            platform_uid="dy1",
            session_path="data/publish/sessions/acc1.enc",
        )
    )
    session.flush()
    for idx, status in enumerate(
        ["pending", "pending", "uploading", "published", "failed"], start=1
    ):
        session.add(
            PublishJob(
                id=f"job{idx}",
                account_id="acc1",
                video_path="data/videos/x.mp4",
                title=f"t{idx}",
                status=status,
            )
        )
    session.commit()
    session.close()

    resp = client.get("/api/publishing/jobs?status=pending,uploading&limit=10")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 3
    assert len(data["jobs"]) == 3

    resp_pending = client.get("/api/publishing/jobs?status=pending&limit=10")
    assert resp_pending.json()["total"] == 2


def test_list_jobs_reuses_one_publishing_config_snapshot(client, monkeypatch):
    from services.publishing import registry
    from src.db.engine import get_session_factory
    from src.db.models.publishing import PublishJob, PublisherAccount

    session = get_session_factory()()
    session.add(
        PublisherAccount(
            id="config-acc",
            platform="douyin",
            platform_uid="config-dy",
            session_path="data/publish/sessions/config-acc.enc",
        )
    )
    session.flush()
    session.add(
        PublishJob(
            id="config-job",
            account_id="config-acc",
            video_path="data/videos/config.mp4",
            title="Config snapshot",
            status="pending",
        )
    )
    session.commit()
    session.close()

    calls = []
    original = registry.load_publishing_yaml

    def counted_loader():
        calls.append(1)
        return original()

    monkeypatch.setattr(registry, "load_publishing_yaml", counted_loader)
    response = client.get("/api/publishing/jobs")

    assert response.status_code == 200
    assert next(job for job in response.json()["jobs"] if job["id"] == "config-job")[
        "platform_display_name"
    ] == "抖音"
    assert len(calls) == 1


def test_accounts_reuse_one_publishing_config_snapshot(client, monkeypatch):
    from services.publishing import registry
    from src.db.engine import get_session_factory
    from src.db.models.publishing import PublisherAccount

    session = get_session_factory()()
    for index, platform in enumerate(("douyin", "douyin", "wechat_channels")):
        session.add(
            PublisherAccount(
                id=f"snapshot-account-{index}",
                platform=platform,
                platform_uid=f"snapshot-uid-{index}",
                session_path=f"data/publish/sessions/snapshot-{index}.enc",
            )
        )
    session.commit()
    session.close()

    calls = []
    original = registry.load_publishing_yaml

    def counted_loader():
        calls.append(1)
        return original()

    monkeypatch.setattr(registry, "load_publishing_yaml", counted_loader)
    response = client.get("/api/publishing/accounts")

    assert response.status_code == 200
    accounts = response.json()["accounts"]
    assert len(accounts) == 3
    assert all(account["can_publish"] is True for account in accounts)
    assert sum(account["platform_display_name"] == "抖音" for account in accounts) == 2
    assert len(calls) == 1


def test_create_job_rejects_missing_video(client, tmp_path, monkeypatch):
    from src.utils.config import Config

    monkeypatch.setattr(Config, "ROOT_DIR", tmp_path)
    (tmp_path / "data" / "videos").mkdir(parents=True)
    init_db()
    resp = client.post(
        "/api/publishing/jobs",
        json={
            "account_id": "missing",
            "video_path": "/data/videos/nope.mp4",
            "title": "标题",
        },
    )
    assert resp.status_code in {400, 404}
