"""End-to-end: radar download API -> worker -> signed file -> cache hit."""
from __future__ import annotations

import io
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from loguru import logger
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from api.routes import channel_radar_routes, wechat_channels_download_routes
from services.channel_radar import service as radar_service
from services.channel_radar.contracts import ProviderPage
from services.wechat_channels_download import decrypt as download_decrypt
from services.wechat_channels_download import service as download_service
from services.wechat_channels_download.settings import KEYSTREAM_SIZE
from src.db.engine import Base
from src.db.models.channel_radar import (
    ChannelRadarBaseline,
    ChannelRadarLabel,
    ChannelRadarObservation,
    ChannelRadarProbeRun,
    ChannelRadarTarget,
)

DECODE_KEY = "2136343399"
MEDIA_TOKEN = "transient-media-token"
TITLE = "M3 端到端视频"


def _fixed_keystream() -> bytes:
    return bytes((index * 31 + 7) % 256 for index in range(KEYSTREAM_SIZE))


def _plaintext_mp4() -> bytes:
    return b"\x00\x00\x00\x18ftypmp42" + b"ainews-m3-e2e-payload" * 80


def _encrypt(plain: bytes, keystream: bytes) -> bytes:
    head = bytes(a ^ b for a, b in zip(plain[:KEYSTREAM_SIZE], keystream[:KEYSTREAM_SIZE]))
    return head + plain[len(head):]


class _FakeResponse:
    status_code = 200
    headers: dict[str, str] = {}

    def __init__(self, data: bytes) -> None:
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int = 65536):
        for start in range(0, len(self._data), chunk_size):
            yield self._data[start:start + chunk_size]


def _session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            ChannelRadarBaseline.__table__,
            ChannelRadarTarget.__table__,
            ChannelRadarProbeRun.__table__,
            ChannelRadarObservation.__table__,
            ChannelRadarLabel.__table__,
        ],
    )
    return sessionmaker(bind=engine)


@pytest.fixture
def env(monkeypatch, tmp_path):
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(download_service, "get_cache_dir", lambda: cache_dir)
    monkeypatch.setenv("WECHAT_CHANNELS_DOWNLOAD_SIGNING_SECRET", "m3-e2e-signing-key")
    monkeypatch.setenv("WECHAT_CHANNELS_KEYSTREAM_MODE", "local_wasm")
    monkeypatch.delenv("WECHAT_CHANNELS_KEYSTREAM_API_URL", raising=False)
    monkeypatch.delenv("WECHAT_CHANNELS_WASM_DIR", raising=False)

    Session = _session_factory()
    app = FastAPI()
    app.include_router(channel_radar_routes.router)
    app.include_router(wechat_channels_download_routes.router)

    def override_db():
        with Session() as db:
            yield db

    app.dependency_overrides[channel_radar_routes.get_db] = override_db
    with TestClient(app) as client:
        yield client, Session, cache_dir, tmp_path


def _patch_provider(monkeypatch, downloaded: list[str], seen_keys: list[str]):
    class FakeTikHub:
        def fetch_video_detail(self, *, export_id, feed_nonce_id):
            assert export_id == "export/m3-download"
            assert feed_nonce_id == "1234567890123456789"
            return ProviderPage(
                items=[
                    {
                        "id": "14941130915890399732",
                        "title": TITLE,
                        "description": "视频简介 #城市 #风景",
                        "read_count": 987,
                        "media": {
                            "full_url": f"https://finder.video.qq.com/123/media.mp4?token={MEDIA_TOKEN}",
                            "decode_key": DECODE_KEY,
                            "cover_url": "https://mmvideo.qpic.cn/cover/m3.jpg",
                        },
                    }
                ],
                http_status=200,
                response_shape={"item_keys": ["id", "title", "media"]},
            )

        def close(self):
            pass

    monkeypatch.setattr(radar_service, "load_config", lambda: {
        "enabled": True,
        "providers": {"tikhub": {
            "enabled": True,
            "max_daily_calls": 10,
            "max_daily_spend_usd": 1.0,
            "estimated_unit_cost_usd": 0.01,
        }},
    })
    monkeypatch.setattr(radar_service, "has_provider_api_key", lambda _provider_id: True)
    monkeypatch.setattr(radar_service, "_provider", lambda _provider_id, cfg=None: FakeTikHub())

    plain = _plaintext_mp4()
    encrypted = _encrypt(plain, _fixed_keystream())

    def fake_keystream(key: str) -> bytes:
        seen_keys.append(key)
        return _fixed_keystream()

    monkeypatch.setattr(download_decrypt, "get_keystream", fake_keystream)

    def fake_get(url, **kwargs):
        downloaded.append(url)
        return _FakeResponse(encrypted)

    monkeypatch.setattr(download_service.requests, "get", fake_get)
    return plain


def _seed_observation(Session) -> str:
    with Session() as db:
        source_run = ChannelRadarProbeRun(
            group_id="source-group", kind="keyword_search", provider_id="tikhub", status="succeeded"
        )
        db.add(source_run)
        db.flush()
        observation = ChannelRadarObservation(
            probe_run_id=source_run.id,
            first_seen_run_id=source_run.id,
            provider_id="tikhub",
            title=TITLE,
            metrics_json="{}",
            field_availability_json="{}",
            filter_flags_json="{}",
            source_refs_json=(
                '{"tikhub_export_id":"export/m3-download",'
                '"tikhub_feed_nonce_id":"1234567890123456789"}'
            ),
        )
        db.add(observation)
        db.commit()
        return observation.id


def test_reference_from_radar_reuses_download_and_survives_eviction(monkeypatch, env, tmp_path):
    from api.routes import viral_ref_routes
    from services.viral_ref import jobs
    from services.viral_ref.paths import job_video_path

    client, factory, cache, _ = env
    client.app.include_router(viral_ref_routes.router)
    client.app.dependency_overrides[viral_ref_routes.get_db] = client.app.dependency_overrides[channel_radar_routes.get_db]
    monkeypatch.setattr("services.viral_ref.paths.get_data_dir", lambda: tmp_path)
    called = []
    monkeypatch.setattr(jobs, "build_blueprint", lambda path, *, checkpoint: {
        "duration_sec": 2, "segment_count": 1,
        "segments": [{"index": 0, "start_sec": 0, "end_sec": 2, "role": "hook"}],
    })

    def enrich(path, bp, *, local_only, checkpoint):
        called.append(local_only)
        return bp

    monkeypatch.setattr(jobs, "enrich_blueprint", enrich)
    downloaded = []
    plain = _patch_provider(monkeypatch, downloaded, [])
    oid = _seed_observation(factory)
    url = f"/api/viral-ref/radar/{oid}"
    assert client.post(url).status_code == 410
    client.post(f"/api/channel-radar/pilot/observations/{oid}/download").raise_for_status()
    assert radar_service.process_one_pending_run(factory)
    job_id = client.post(url).raise_for_status().json()["id"]
    assert job_video_path(job_id).read_bytes() == plain
    assert jobs.get_job(job_id)["status"] == "analyzed"
    for mp4 in cache.glob("*.mp4"):
        mp4.unlink()
    assert client.post(url).json()["id"] == job_id
    item = client.get("/api/channel-radar/pilot/observations/review").json()["items"][0]
    assert item["reference_id"] == job_id
    assert item["download"] == {"cached": False}
    assert called == [True] and len(downloaded) == 1


def test_radar_download_end_to_end_serves_decrypted_file_and_hits_cache(monkeypatch, env):
    client, Session, cache_dir, _ = env
    downloaded: list[str] = []
    seen_keys: list[str] = []
    plain = _patch_provider(monkeypatch, downloaded, seen_keys)
    observation_id = _seed_observation(Session)

    log_sink = io.StringIO()
    handler_id = logger.add(log_sink, level="DEBUG", format="{message}")
    try:
        queued = client.post(f"/api/channel-radar/pilot/observations/{observation_id}/download")
        assert queued.status_code == 200, queued.text
        queued_body = queued.json()
        assert queued_body["already_queued"] is False
        run_id = queued_body["run_id"]

        assert radar_service.process_one_pending_run(Session) is True
        assert radar_service.process_one_pending_run(Session) is False

        detail = client.get(f"/api/channel-radar/pilot/runs/{run_id}")
        assert detail.status_code == 200
        result = detail.json()
        assert result["status"] == "succeeded"
        file_id = result["summary"]["file_id"]
        assert len(file_id) == 24
        assert result["summary"]["title"] == TITLE
        assert result["summary"]["file_size"] == len(plain)
        download_url = result["summary"]["download_url"]
        assert download_url.startswith("/api/wechat-channels/files/")

        served = client.get(download_url)
        assert served.status_code == 200
        assert served.headers["content-type"] == "video/mp4"
        assert served.content == plain
        assert "attachment" in served.headers["content-disposition"]

        review_url = "/api/channel-radar/pilot/observations/review"
        review = client.get(review_url, params={"detail_status": "fetched", "q": "风景"}).json()
        assert review["total"] == 1
        work = review["items"][0]
        assert work["description"] == "视频简介 #城市 #风景"
        assert work["tags"] == ["城市", "风景"]
        assert work["metrics"]["views"] == 987
        assert work["download"]["cached"] and work["download"]["file_size"] == len(plain)
        preview = client.get(work["download"]["download_url"] + "?preview=1", headers={"Range": "bytes=1-7"})
        assert preview.status_code == 206
        assert preview.content == plain[1:8]
        assert preview.headers["content-disposition"].startswith("inline")
        assert MEDIA_TOKEN not in str(work) and DECODE_KEY not in str(work)

        # Second click reuses the cache: no TikHub call, no new run, same bytes.
        again = client.post(f"/api/channel-radar/pilot/observations/{observation_id}/download")
        assert again.status_code == 200, again.text
        again_body = again.json()
        assert again_body["cached"] is True
        assert again_body["download"]["download_url"].startswith("/api/wechat-channels/files/")
        with Session() as db:
            runs = db.query(ChannelRadarProbeRun).filter_by(kind="video_download").all()
            assert len(runs) == 1
            assert runs[0].id == run_id
            assert runs[0].status == "succeeded"
            assert runs[0].charge_state in {"unconfirmed", "actual", "estimated"}
        assert client.get(again_body["download"]["download_url"]).content == plain
        assert len(downloaded) == 1
        assert downloaded[0] == f"https://finder.video.qq.com/123/media.mp4?token={MEDIA_TOKEN}"
        assert seen_keys == [DECODE_KEY]

        providers = client.get("/api/channel-radar/pilot/providers")
        assert providers.status_code == 200
        keystream = providers.json()["keystream"]
        assert keystream["mode"] == "local_wasm"
        assert keystream["effective_mode"] == "local_wasm"
        assert keystream["sidecar_configured"] is False
        assert keystream["worker_html_ready"] is True
    finally:
        logger.remove(handler_id)

    # Secrets must never reach logs, DB rows, run summaries or cache metadata.
    captured = log_sink.getvalue()
    with Session() as db:
        persisted = json.dumps(
            {
                "runs": [
                    (row.input_json, row.result_summary_json, row.error_message)
                    for row in db.query(ChannelRadarProbeRun).all()
                ],
                "observations": [
                    (row.source_refs_json, row.title)
                    for row in db.query(ChannelRadarObservation).all()
                ],
            },
            ensure_ascii=False,
        )
    cache_meta = "\n".join(path.read_text(encoding="utf-8") for path in cache_dir.glob("*.json"))
    for sensitive in (DECODE_KEY, MEDIA_TOKEN):
        assert sensitive not in captured
        assert sensitive not in persisted
        assert sensitive not in cache_meta
    assert "decode_key" not in cache_meta
    assert "media_url" not in cache_meta
