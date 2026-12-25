import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from web_server import app


ROOT = Path(__file__).resolve().parents[1]
client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_data_dir_cache():
    from src.utils import paths

    paths.get_data_dir.cache_clear()
    yield
    paths.get_data_dir.cache_clear()


def test_bgm_library_page_and_navigation_are_registered():
    page = client.get("/bgm-library")
    assert page.status_code == 200
    assert "bgm_library.js" in page.text
    assert "BGM 曲库" in page.text

    nav = (ROOT / "static/js/shared/app_nav.js").read_text(encoding="utf-8")
    tabs = (ROOT / "static/js/shared/tab_session.js").read_text(encoding="utf-8")
    assert "/bgm-library" in nav
    assert "/bgm-library" in tabs


def test_bgm_player_stops_when_its_app_tab_is_hidden():
    player = (ROOT / "static/js/bgm_library.js").read_text(encoding="utf-8")
    assert "event.data?.type !== 'ainews-tab-visibility'" in player


def test_bgm_library_lists_builtin_and_user_tracks(monkeypatch, tmp_path):
    from src.utils import paths

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    paths.get_data_dir.cache_clear()
    music_dir = tmp_path / "music"
    music_dir.mkdir(parents=True)
    (music_dir / "custom-news.mp3").write_bytes(b"ID3\x04\x00\x00custom")
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "bgm_library.json").write_text(
        json.dumps(
            {
                "custom-news.mp3": {
                    "name": "夜间快讯",
                    "topic": "general",
                    "enabled": True,
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    response = client.get("/api/bgm/library")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] >= 43
    builtin_items = [item for item in payload["items"] if item["source"] == "builtin"]
    assert len(builtin_items) >= 42
    assert sum(1 for item in builtin_items if item["enabled"]) >= 31
    piano_items = [item for item in builtin_items if "钢琴" in item["filename"]]
    assert all(item["enabled"] for item in piano_items)
    for filename in (
        "REVENGE.mp3",
        "Overturn(funk).mp3",
        "Overturn.mp3",
        "Levels-JordanBeats.mp3",
        "DeathIsNoMore.mp3",
        "Night Cruising.mp3",
        "起势了.mp3",
    ):
        assert next(item for item in payload["items"] if item["filename"] == filename)["enabled"] is True
    custom = next(item for item in payload["items"] if item["path"] == "data/music/custom-news.mp3")
    assert custom["name"] == "夜间快讯"
    assert custom["topic"] == "general"
    assert custom["source"] == "user"
    assert custom["url"] == "/data/music/custom-news.mp3"


def test_bgm_library_upload_persists_metadata(monkeypatch, tmp_path):
    from src.utils import paths

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    paths.get_data_dir.cache_clear()
    response = client.post(
        "/api/bgm/library",
        data={"name": "自定义研究", "topic": "research", "enabled": "true"},
        files={"audio": ("research.mp3", b"ID3\x04\x00\x00audio-data", "audio/mpeg")},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["item"]["name"] == "自定义研究"
    assert payload["item"]["topic"] == "research"
    assert payload["item"]["path"].startswith("data/music/")
    saved = tmp_path / "music" / Path(payload["item"]["path"]).name
    assert saved.is_file()

    metadata = json.loads((tmp_path / "config" / "bgm_library.json").read_text(encoding="utf-8"))
    assert metadata[saved.name]["name"] == "自定义研究"


def test_bgm_library_upload_rejects_empty_or_non_mp3(monkeypatch, tmp_path):
    from src.utils import paths

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    paths.get_data_dir.cache_clear()
    empty = client.post(
        "/api/bgm/library",
        files={"audio": ("empty.mp3", b"", "audio/mpeg")},
    )
    assert empty.status_code == 400

    wrong_type = client.post(
        "/api/bgm/library",
        files={"audio": ("clip.wav", b"RIFF....", "audio/wav")},
    )
    assert wrong_type.status_code == 400


@pytest.mark.parametrize("energy", ["balanced", "high"])
def test_uploaded_bgm_can_enter_topic_selection(monkeypatch, tmp_path, energy):
    from src.utils import paths
    from services.ingestion import bgm_picker
    from services.ingestion.bgm_picker import select_bgm

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    paths.get_data_dir.cache_clear()
    response = client.post(
        "/api/bgm/library",
        data={"name": "研究脉冲", "topic": "research", "enabled": "true"},
        files={"audio": ("pulse.mp3", b"ID3\x04\x00\x00audio-data", "audio/mpeg")},
    )
    assert response.status_code == 200
    monkeypatch.setattr(bgm_picker, "get_resource_dir", lambda: tmp_path / "bundle")
    selection = select_bgm(
        {"random_bgm": True, "topic_bgm": True, "layout_kind": "poster_news", "news_energy": energy},
        article_id="article-research",
        title="研究团队公布模型基准测试结果",
    )
    assert selection["topic"] == "research"
    assert selection["path"].startswith("data/music/")
    assert selection["name"] == "研究脉冲"


def test_news_music_rotation_respects_upload_topic_and_opt_in(monkeypatch, tmp_path):
    from services.ingestion import bgm_picker

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    for name, topic, enabled in (
        ("启用", "release", True),
        ("停用", "release", False),
        ("其他", "risk", True),
    ):
        response = client.post(
            "/api/bgm/library",
            data={"name": name, "topic": topic, "enabled": str(enabled).lower()},
            files={"audio": ("pulse.mp3", b"ID3\x04\x00\x00audio-data", "audio/mpeg")},
        )
        assert response.status_code == 200
    picks = [
        bgm_picker.select_bgm(
            {"layout_kind": "poster_news", "news_energy": "high"},
            article_id=f"upload-{i}", title="新产品发布",
        )
        for i in range(128)
    ]
    assert {pick["name"] for pick in picks if pick["path"].startswith("data/music/")} == {"启用"}
    assert any(pick["path"].startswith("static/music/") for pick in picks)


def test_uploaded_bgm_can_be_staged_for_remotion(monkeypatch, tmp_path):
    from src.utils import paths
    from services.ingestion.remotion_render_service import _resolve_source_file

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    paths.get_data_dir.cache_clear()
    music_dir = tmp_path / "music"
    music_dir.mkdir(parents=True)
    (music_dir / "user-pulse.mp3").write_bytes(b"ID3\x04\x00\x00audio-data")
    assert _resolve_source_file("data/music/user-pulse.mp3") == music_dir / "user-pulse.mp3"


def test_uploaded_bgm_is_resolved_by_video_audio_path(monkeypatch, tmp_path):
    from src.utils import paths
    from api.routes import video_routes

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    paths.get_data_dir.cache_clear()
    music_dir = tmp_path / "music"
    music_dir.mkdir(parents=True)
    audio = music_dir / "user-pulse.mp3"
    audio.write_bytes(b"ID3\x04\x00\x00audio-data")
    resolved = paths.resolve_local_asset_path("data/music/user-pulse.mp3")
    assert resolved == audio
    assert video_routes is not None
