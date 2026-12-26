from __future__ import annotations

import logging

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from services.channel_radar.normalize import normalize_video
from services.channel_radar.providers.tikhub import TikHubProvider
from services.channel_radar.contracts import ProviderPage
from services.channel_radar import service as radar_service
from services.channel_radar.service import list_observations, run_detail
from services.wechat_channels_download.errors import KeystreamUnavailableError
from services.wechat_channels_download.service import WechatChannelsDownloadError
from src.db.channel_radar_schema import ensure_channel_radar_columns
from src.db.engine import Base
from src.db.models.channel_radar import (
    ChannelRadarLabel,
    ChannelRadarObservation,
    ChannelRadarProbeRun,
    ChannelRadarTarget,
)


def test_normalize_tikhub_wechat_search_result_fields() -> None:
    item = {
        "exportId": "opaque-export-reference",
        "docID": 987654321012345678,
        "title": '<em class="highlight">AI</em> 视频拆解',
        "thumb_url": "https://mmvideo.qpic.cn/cover/1.jpg?x=1",
        "createTime": 1_700_000_000,
        "likeCount": 125,
        "commentCount": 12,
        "shareCount": 9,
        "favCount": 30,
        "readCount": 4600,
        "jumpInfo": {
            "extInfo": {
                "feedNonceId": 1234567890123456789,
                "userName": "v2_test@finder",
                "nickname": "视频号账号",
            }
        },
    }

    result = normalize_video(item, provider_id="tikhub")

    assert result["platform_video_id"] == "987654321012345678"
    assert result["source_refs"] == {
        "tikhub_export_id": "opaque-export-reference",
        "tikhub_feed_nonce_id": "1234567890123456789",
        "tikhub_cover_url": "https://mmvideo.qpic.cn/cover/1.jpg?x=1",
    }
    assert result["platform_account_id"] == "v2_test@finder"
    assert result["account_name"] == "视频号账号"
    assert result["title"] == "AI 视频拆解"
    assert result["cover_url"] == "https://mmvideo.qpic.cn/cover/1.jpg?x=1"
    assert result["metrics"] == {
        "likes": 125,
        "comments": 12,
        "shares": 9,
        "favorites": 30,
        "views": 4600,
    }
    assert result["field_availability"]["platform_video_id"]["state"] == "available"
    assert result["field_availability"]["platform_account_id"]["state"] == "available"


def test_account_video_page_sort_uses_likes_before_persistence() -> None:
    items = [
        {"id": "recent", "like_count": 2},
        {"id": "popular", "statistics": {"likeCount": 900}},
        {"id": "middle", "metrics": {"likes": 35}},
    ]
    ranked = sorted(items, key=radar_service._raw_like_count, reverse=True)
    assert [item["id"] for item in ranked] == ["popular", "middle", "recent"]


def test_export_id_alone_is_not_misreported_as_platform_video_id() -> None:
    result = normalize_video(
        {"exportId": "opaque-export-reference", "title": "视频"},
        provider_id="tikhub",
    )

    assert result["platform_video_id"] is None
    assert result["field_availability"]["platform_video_id"] == {
        "state": "missing",
        "reason": "provider_export_id_only",
    }


def test_normalize_tikhub_accepts_json_encoded_ext_info_and_large_metric_strings() -> None:
    result = normalize_video(
        {
            "exportId": "opaque-export-reference",
            "title": "视频",
            "readCount": "9007199254740993",
            "jumpInfo": {
                "extInfo": '{"feedNonceId":"1234567890123456789","userName":"v2_user@finder"}'
            },
        },
        provider_id="tikhub",
    )

    assert result["platform_video_id"] is None
    assert result["source_refs"]["tikhub_feed_nonce_id"] == "1234567890123456789"
    assert result["platform_account_id"] == "v2_user@finder"
    assert result["metrics"]["views"] == 9007199254740993


def test_normalize_tikhub_search_time_aliases_and_detail_fields() -> None:
    result = normalize_video(
        {
            "exportId": "export/temporary",
            "feedNonceId": "1234567890123456789",
            "dateTime": "1700000000000",
            "title": "search result",
        },
        provider_id="tikhub",
    )
    assert result["published_at"].year == 2023
    assert result["platform_video_id"] is None
    assert result["source_refs"]["tikhub_feed_nonce_id"] == "1234567890123456789"

    detail = normalize_video(
        {
            "id": "14941130915890399732",
            "username": "v2_detail@finder",
            "nickname": "detail author",
            "create_time": 1_700_000_100,
            "like_count": "12",
            "comment_count": 3,
            "forward_count": 4,
            "fav_count": 5,
            "read_count": 600,
        },
        provider_id="tikhub",
    )
    assert detail["platform_video_id"] == "14941130915890399732"
    assert detail["platform_account_id"] == "v2_detail@finder"
    assert detail["metrics"] == {
        "likes": 12,
        "comments": 3,
        "shares": 4,
        "favorites": 5,
        "views": 600,
    }


def test_tikhub_detail_endpoint_accepts_single_data_object_and_redacts_references(caplog) -> None:
    response = httpx.Response(
        200,
        json={
            "code": 200,
            "data": {
                "id": "123",
                "like_count": 4,
                "media": {
                    "full_url": "https://finder.video.qq.com/media?secret-media-token",
                    "decode_key": "secret-decode-key",
                },
            },
        },
        request=httpx.Request("POST", "https://api.tikhub.io/test"),
    )

    class FakeClient:
        def post(self, path, json):
            assert path.endswith("fetch_video_detail")
            assert json == {
                "export_id": "export/ref",
                "object_nonce_id": "9007199254740993",
                "raw": False,
            }
            return response

    provider = TikHubProvider.__new__(TikHubProvider)
    provider._client = FakeClient()
    caplog.set_level(logging.INFO, logger="services.channel_radar.providers.tikhub")
    caplog.set_level(logging.INFO, logger="services.channel_radar.providers.tikhub")
    page = provider.fetch_video_detail(
        export_id="export/ref", feed_nonce_id="9007199254740993"
    )
    assert page.items[0]["media"]["decode_key"] == "secret-decode-key"
    assert page.response_shape["item_count"] == 1
    assert "export/ref" not in caplog.text
    assert "9007199254740993" not in caplog.text
    assert "secret-media-token" not in caplog.text
    assert "secret-decode-key" not in caplog.text


def test_tikhub_response_shape_logging_omits_payload_values(caplog) -> None:
    item = {
        "exportId": "opaque-export-reference",
        "title": "private-video-title",
        "jumpInfo": {"extInfo": {"feedNonceId": 123}},
    }
    response = httpx.Response(
        200,
        json={"code": 200, "data": {"items": [item]}},
        request=httpx.Request("POST", "https://api.tikhub.io/test"),
    )

    class FakeClient:
        def post(self, path, json):
            assert path.endswith("fetch_search_videos")
            assert json == {"keyword": "private-search-term", "sort": "hot", "raw": False}
            return response

    provider = TikHubProvider.__new__(TikHubProvider)
    provider._client = FakeClient()
    caplog.set_level(logging.INFO, logger="services.channel_radar.providers.tikhub")

    page = provider.search_videos("private-search-term")

    assert page.response_shape["item_count"] == 1
    assert page.response_shape["item_keys"] == ["exportId", "jumpInfo", "title"]
    assert "private-search-term" not in caplog.text
    assert "private-video-title" not in caplog.text
    assert "opaque-export-reference" not in caplog.text


def test_run_detail_returns_unlabelled_observations_without_key_error() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        ChannelRadarTarget.__table__,
        ChannelRadarProbeRun.__table__,
        ChannelRadarObservation.__table__,
        ChannelRadarLabel.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        target = ChannelRadarTarget(kind="keyword", label="AI", normalized_value="AI")
        db.add(target)
        db.flush()
        run = ChannelRadarProbeRun(
            group_id="g1",
            target_id=target.id,
            kind="keyword_search",
            provider_id="tikhub",
            status="succeeded",
            result_count=1,
        )
        db.add(run)
        db.flush()
        observation = ChannelRadarObservation(
            probe_run_id=run.id,
            first_seen_run_id=run.id,
            target_id=target.id,
            provider_id="tikhub",
            title="AI 视频",
            metrics_json="{}",
            field_availability_json="{}",
            filter_flags_json="{}",
        )
        db.add(observation)
        db.commit()

        detail = run_detail(db, run.id)

    assert detail is not None
    assert len(detail["observations"]) == 1
    assert detail["observations"][0]["labels"] == {}


def test_detail_run_merges_metadata_and_metrics_into_existing_observation(monkeypatch) -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        ChannelRadarTarget.__table__,
        ChannelRadarProbeRun.__table__,
        ChannelRadarObservation.__table__,
        ChannelRadarLabel.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    Session = sessionmaker(bind=engine)

    class FakeProvider:
        def fetch_video_detail(self, *, export_id, feed_nonce_id):
            assert export_id == "export/private-ref"
            assert feed_nonce_id == "9007199254740993"
            return ProviderPage(
                items=[{
                    "id": "14941130915890399732",
                    "username": "v2_detail@finder",
                    "nickname": "detail author",
                    "short_title": "西湖夜景",
                    "description": "沿湖漫步 #杭州＃夜景 #AI",
                    "tags": [{"name": "杭州", "extra": "transient"}, "ai", {"media": "transient"}],
                    "objectDesc": {"summary": "湖畔夜游", "topicList": [{"topicName": "旅行"}]},
                    "create_time": 1_700_000_100,
                    "like_count": 12,
                    "comment_count": 3,
                    "forward_count": 4,
                    "fav_count": 5,
                    "read_count": 600,
                }],
                http_status=200,
                response_shape={"item_keys": ["id", "username", "like_count"]},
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
    monkeypatch.setattr(radar_service, "_provider", lambda _provider_id, cfg=None: FakeProvider())
    monkeypatch.setattr(radar_service, "provider_usage", lambda _db, _provider_id: {
        "calls_used": 0,
        "spend_reserved_usd": 0.0,
    })

    with Session() as db:
        source_run = ChannelRadarProbeRun(
            group_id="source-group",
            kind="keyword_search",
            provider_id="tikhub",
            status="succeeded",
        )
        db.add(source_run)
        db.flush()
        observation = ChannelRadarObservation(
            probe_run_id=source_run.id,
            first_seen_run_id=source_run.id,
            provider_id="tikhub",
            title="Search result",
            metrics_json='{"likes":null,"comments":null,"shares":null,"favorites":null,"views":null}',
            field_availability_json='{"likes":{"state":"missing","reason":"not_returned"}}',
            filter_flags_json="{}",
            source_refs_json='{"tikhub_export_id":"export/private-ref","tikhub_feed_nonce_id":"9007199254740993"}',
        )
        db.add(observation)
        db.flush()
        detail_run = ChannelRadarProbeRun(
            group_id="detail-group",
            kind="video_detail",
            provider_id="tikhub",
            status="pending",
            estimated_amount=0.01,
            charge_state="pending",
            input_json=(
                '{"observation_id":"' + observation.id + '",'
                '"export_id":"export/private-ref",'
                '"feed_nonce_id":"9007199254740993"}'
            ),
        )
        db.add(detail_run)
        db.commit()
        observation_id = observation.id
        run_id = detail_run.id

    assert radar_service.process_one_pending_run(Session) is True

    with Session() as db:
        observation = db.query(ChannelRadarObservation).filter_by(id=observation_id).one()
        assert observation.platform_video_id == "14941130915890399732"
        assert observation.platform_account_id == "v2_detail@finder"
        assert observation.account_name == "detail author"
        assert observation.published_at is not None
        assert __import__("json").loads(observation.metrics_json) == {
            "likes": 12,
            "comments": 3,
            "shares": 4,
            "favorites": 5,
            "views": 600,
        }
        assert "tikhub_detail_fetched_at" in __import__("json").loads(observation.source_refs_json)
        result = run_detail(db, run_id)
        assert result["status"] == "succeeded"
        assert "metrics.likes" in result["summary"]["updated_fields"]
        assert "description" in result["summary"]["updated_fields"]
        fields = radar_service._public_video_fields(observation)
        assert fields["short_title"] == "西湖夜景"
        assert fields["description"] == "沿湖漫步 #杭州＃夜景 #AI"
        assert fields["summary"] == "湖畔夜游"
        assert fields["tags"] == ["杭州", "ai", "旅行", "夜景"]
        assert "transient" not in observation.source_refs_json


def test_video_download_run_fetches_fresh_detail_and_returns_signed_file_link(
    monkeypatch, tmp_path
) -> None:
    from services.wechat_channels_download import service as download_service

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        ChannelRadarTarget.__table__,
        ChannelRadarProbeRun.__table__,
        ChannelRadarObservation.__table__,
        ChannelRadarLabel.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    Session = sessionmaker(bind=engine)
    video_path = tmp_path / ("a" * 24 + ".mp4")
    video_path.write_bytes(b"decrypted-video")
    monkeypatch.setenv("WECHAT_CHANNELS_DOWNLOAD_SIGNING_SECRET", "radar-test-signing-key")
    monkeypatch.setattr(
        download_service,
        "prepare_download_for_detail",
        lambda detail, source_key: (
            video_path,
            {"title": "download clip", "file_size": video_path.stat().st_size, "filename": "download_clip.mp4"},
        ),
    )
    monkeypatch.setattr(
        download_service,
        "get_cached_video_by_file_id",
        lambda file_id: (video_path, {"filename": "download_clip.mp4"}) if file_id == video_path.stem else None,
    )

    class FakeProvider:
        def fetch_video_detail(self, *, export_id, feed_nonce_id):
            assert export_id == "export/download-ref"
            assert feed_nonce_id == "1234567890123456789"
            return ProviderPage(
                items=[{"id": "14941130915890399732", "media": {"decode_key": "transient"}}],
                http_status=200,
                response_shape={"item_keys": ["id", "media"]},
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
    monkeypatch.setattr(radar_service, "_provider", lambda _provider_id, cfg=None: FakeProvider())
    monkeypatch.setattr(radar_service, "provider_usage", lambda _db, _provider_id: {
        "calls_used": 0,
        "spend_reserved_usd": 0.0,
    })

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
            title="Search result",
            metrics_json="{}",
            field_availability_json="{}",
            filter_flags_json="{}",
            source_refs_json=(
                '{"tikhub_export_id":"export/download-ref",'
                '"tikhub_feed_nonce_id":"1234567890123456789"}'
            ),
        )
        db.add(observation)
        db.flush()
        download_run = ChannelRadarProbeRun(
            group_id="download-group",
            kind="video_download",
            provider_id="tikhub",
            status="pending",
            estimated_amount=0.01,
            charge_state="pending",
            input_json=(
                '{"observation_id":"' + observation.id + '",'
                '"export_id":"export/download-ref",'
                '"feed_nonce_id":"1234567890123456789"}'
            ),
        )
        db.add(download_run)
        db.commit()
        run_id = download_run.id

    assert radar_service.process_one_pending_run(Session) is True
    with Session() as db:
        result = run_detail(db, run_id)
        assert result is not None
        assert result["status"] == "succeeded"
        assert result["summary"]["title"] == "download clip"
        assert result["summary"]["download_url"].startswith("/api/wechat-channels/files/")
        assert "transient" not in str(result)


def test_enqueue_video_detail_uses_saved_references_and_deduplicates(monkeypatch) -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        ChannelRadarTarget.__table__,
        ChannelRadarProbeRun.__table__,
        ChannelRadarObservation.__table__,
        ChannelRadarLabel.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    Session = sessionmaker(bind=engine)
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
            metrics_json="{}",
            field_availability_json="{}",
            filter_flags_json="{}",
            source_refs_json=(
                '{"tikhub_export_id":"export/saved-ref",'
                '"tikhub_feed_nonce_id":"1234567890123456789",'
                '"tikhub_cover_url":"https://mmvideo.qpic.cn/cover/saved.jpg"}'
            ),
        )
        db.add(observation)
        db.flush()
        first = radar_service.enqueue_video_detail(db, observation.id)
        second = radar_service.enqueue_video_detail(db, observation.id)
        db.commit()
        queued = db.query(ChannelRadarProbeRun).filter_by(id=first["run_id"]).one()
        assert second["run_id"] == first["run_id"]
        assert second["already_queued"] is True
        assert __import__("json").loads(queued.input_json) == {
            "observation_id": observation.id,
            "export_id": "export/saved-ref",
            "feed_nonce_id": "1234567890123456789",
        }
        listed = list_observations(db, provider_id="tikhub")
        assert listed[0]["can_fetch_detail"] is True
        assert listed[0]["cover_url"] == "https://mmvideo.qpic.cn/cover/saved.jpg"
        assert "source_refs" not in listed[0]
        assert "export/saved-ref" not in str(listed[0])


def test_enqueue_video_download_uses_saved_references_and_deduplicates(monkeypatch) -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        ChannelRadarTarget.__table__,
        ChannelRadarProbeRun.__table__,
        ChannelRadarObservation.__table__,
        ChannelRadarLabel.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    Session = sessionmaker(bind=engine)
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
    monkeypatch.setattr(
        "services.wechat_channels_download.service.cached_download_link_for_source",
        lambda _source_key: None,
    )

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
            metrics_json="{}",
            field_availability_json="{}",
            filter_flags_json="{}",
            source_refs_json=(
                '{"tikhub_export_id":"export/download-ref",'
                '"tikhub_feed_nonce_id":"9007199254740993"}'
            ),
        )
        db.add(observation)
        db.flush()
        first = radar_service.enqueue_video_download(db, observation.id)
        second = radar_service.enqueue_video_download(db, observation.id)
        db.commit()

        queued = db.query(ChannelRadarProbeRun).filter_by(id=first["run_id"]).one()
        assert second["run_id"] == first["run_id"]
        assert second["already_queued"] is True
        assert queued.kind == "video_download"
        assert __import__("json").loads(queued.input_json) == {
            "observation_id": observation.id,
            "export_id": "export/download-ref",
            "feed_nonce_id": "9007199254740993",
        }


def test_channel_radar_schema_migration_adds_reference_storage() -> None:
    from sqlalchemy import inspect, text

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE channel_radar_observations (id VARCHAR(32) PRIMARY KEY)"
        ))
    ensure_channel_radar_columns(engine)
    names = {column["name"] for column in inspect(engine).get_columns("channel_radar_observations")}
    assert "source_refs_json" in names


def _radar_test_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        ChannelRadarTarget.__table__,
        ChannelRadarProbeRun.__table__,
        ChannelRadarObservation.__table__,
        ChannelRadarLabel.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    return sessionmaker(bind=engine)


def _patch_radar_tikhub(monkeypatch, provider_factory) -> None:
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
    monkeypatch.setattr(radar_service, "_provider", lambda _provider_id, cfg=None: provider_factory())
    monkeypatch.setattr(radar_service, "provider_usage", lambda _db, _provider_id: {
        "calls_used": 0,
        "spend_reserved_usd": 0.0,
    })


def _seed_download_run(Session, observation_id: str = "observation-1") -> tuple[str, str]:
    with Session() as db:
        observation = ChannelRadarObservation(
            id=observation_id,
            probe_run_id="source-run",
            first_seen_run_id="source-run",
            provider_id="tikhub",
            title="Search result",
            metrics_json="{}",
            field_availability_json="{}",
            filter_flags_json="{}",
            source_refs_json=(
                '{"tikhub_export_id":"export/download-ref",'
                '"tikhub_feed_nonce_id":"1234567890123456789"}'
            ),
        )
        db.add(observation)
        run = ChannelRadarProbeRun(
            group_id="download-group",
            kind="video_download",
            provider_id="tikhub",
            status="pending",
            estimated_amount=0.01,
            charge_state="pending",
            input_json=(
                '{"observation_id":"' + observation_id + '",'
                '"export_id":"export/download-ref",'
                '"feed_nonce_id":"1234567890123456789"}'
            ),
        )
        db.add(run)
        db.commit()
        return observation_id, run.id


@pytest.mark.parametrize(
    ("error_factory", "expected_code"),
    [
        (lambda: KeystreamUnavailableError("本地解密组件不可用"), "keystream_unavailable"),
        (lambda: WechatChannelsDownloadError("视频解密失败", code="decrypt_failed"), "decrypt_failed"),
        (lambda: WechatChannelsDownloadError("媒体域名不受信任", code="media_url_rejected"), "media_url_rejected"),
        (lambda: WechatChannelsDownloadError("缺少 media 信息", code="invalid_detail"), "invalid_detail"),
        (lambda: WechatChannelsDownloadError("下载视频失败（HTTP 502）"), "download_failed"),
        (lambda: WechatChannelsDownloadError("写入本地视频缓存失败", code="cache_write_failed"), "cache_write_failed"),
    ],
)
def test_video_download_run_maps_error_codes(monkeypatch, tmp_path, error_factory, expected_code):
    from services.wechat_channels_download import service as download_service

    monkeypatch.setattr(download_service, "get_cache_dir", lambda: tmp_path / "cache")
    Session = _radar_test_session()
    _, run_id = _seed_download_run(Session)

    class FakeProvider:
        def fetch_video_detail(self, *, export_id, feed_nonce_id):
            return ProviderPage(items=[{"id": "1", "media": {"decode_key": "transient"}}], http_status=200)

        def close(self):
            pass

    _patch_radar_tikhub(monkeypatch, FakeProvider)
    error = error_factory()

    def raise_error(detail, source_key):
        raise error

    monkeypatch.setattr(download_service, "prepare_download_for_detail", raise_error)

    assert radar_service.process_one_pending_run(Session) is True
    with Session() as db:
        run = db.query(ChannelRadarProbeRun).filter_by(id=run_id).one()
        assert run.status == "failed"
        assert run.error_code == expected_code
        assert run.charge_state == "unconfirmed"
        assert run.billed_amount == pytest.approx(0.01)
        assert "transient" not in (run.error_message or "")


def test_video_download_run_lists_observation_id_for_redownload(monkeypatch, tmp_path):
    from services.wechat_channels_download import service as download_service

    Session = _radar_test_session()
    observation_id, run_id = _seed_download_run(Session, observation_id="observation-redownload")
    video_path = tmp_path / ("a" * 24 + ".mp4")
    video_path.write_bytes(b"decrypted-video")
    monkeypatch.setenv("WECHAT_CHANNELS_DOWNLOAD_SIGNING_SECRET", "radar-test-signing-key")
    monkeypatch.setattr(
        download_service,
        "prepare_download_for_detail",
        lambda detail, source_key: (
            video_path,
            {"title": "clip", "file_size": video_path.stat().st_size, "filename": "clip.mp4"},
        ),
    )
    monkeypatch.setattr(
        download_service,
        "get_cached_video_by_file_id",
        lambda file_id: (video_path, {"filename": "clip.mp4"}) if file_id == video_path.stem else None,
    )

    class FakeProvider:
        def fetch_video_detail(self, *, export_id, feed_nonce_id):
            return ProviderPage(items=[{"id": "1"}], http_status=200)

        def close(self):
            pass

    _patch_radar_tikhub(monkeypatch, FakeProvider)
    assert radar_service.process_one_pending_run(Session) is True
    with Session() as db:
        listed = next(item for item in radar_service.list_runs(db) if item["id"] == run_id)
        assert listed["observation_id"] == observation_id
        assert listed["download_url"].startswith("/api/wechat-channels/files/")


def test_succeeded_download_run_without_cache_file_has_no_download_url(monkeypatch, tmp_path):
    Session = _radar_test_session()
    _, run_id = _seed_download_run(Session, observation_id="observation-missing-cache")
    with Session() as db:
        run = db.query(ChannelRadarProbeRun).filter_by(id=run_id).one()
        run.status = "succeeded"
        run.result_summary_json = '{"file_id":"aaaaaaaaaaaaaaaaaaaaaaaa","title":"clip","file_size":4}'
        db.commit()
        listed = next(item for item in radar_service.list_runs(db) if item["id"] == run_id)
        assert listed["observation_id"] == "observation-missing-cache"
        assert "download_url" not in listed


def test_expired_cached_video_is_requeued(monkeypatch, tmp_path):
    import json

    from services.wechat_channels_download import service as download_service
    from services.wechat_channels_download.tokens import cache_key_for_share_url

    Session = _radar_test_session()
    observation_id = "observation-expired"
    with Session() as db:
        db.add(ChannelRadarObservation(
            id=observation_id,
            probe_run_id="source-run",
            first_seen_run_id="source-run",
            provider_id="tikhub",
            title="Search result",
            metrics_json="{}",
            field_availability_json="{}",
            filter_flags_json="{}",
            source_refs_json=(
                '{"tikhub_export_id":"export/download-ref",'
                '"tikhub_feed_nonce_id":"1234567890123456789"}'
            ),
        ))
        db.commit()
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setattr(download_service, "get_cache_dir", lambda: cache_dir)
    key = cache_key_for_share_url(f"ainews-source:{observation_id}")
    (cache_dir / f"{key}.mp4").write_bytes(b"decrypted")
    (cache_dir / f"{key}.json").write_text(
        json.dumps({"cached_at": 1000, "file_size": 9, "title": "expired"}),
        encoding="utf-8",
    )
    _patch_radar_tikhub(monkeypatch, lambda: None)

    with Session() as db:
        observation = db.query(ChannelRadarObservation).filter_by(id=observation_id).one()
        result = radar_service.enqueue_video_download(db, observation.id)
        db.commit()
        assert "cached" not in result
        assert result["already_queued"] is False
        assert result["run_id"]

