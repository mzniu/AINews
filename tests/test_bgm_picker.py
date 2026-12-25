"""Topic, fixed and legacy random BGM selection."""
from __future__ import annotations

from pathlib import Path

import pytest

from services.ingestion import bgm_picker
from services.ingestion.bgm_picker import pick_random_bgm


def test_pick_random_bgm_from_dir(tmp_path):
    music_dir = tmp_path / "music"
    music_dir.mkdir()
    (music_dir / "a.mp3").write_bytes(b"fake")
    (music_dir / "b.mp3").write_bytes(b"fake2")
    path = pick_random_bgm(music_dir, rng=lambda seq: seq[0])
    assert path.endswith("a.mp3") or path.endswith("b.mp3")


def test_pick_random_bgm_fallback_when_empty(tmp_path):
    path = pick_random_bgm(tmp_path / "empty")
    assert path in ("static/music/Memories.mp3", "static/music/background.mp3")


def test_random_bgm_weights_piano_tracks_more_heavily(tmp_path):
    music_dir = tmp_path / "music"
    music_dir.mkdir()
    piano = music_dir / "朋友弹奏 #钢琴.mp3"
    piano.write_bytes(b"piano")
    (music_dir / "news-bed.mp3").write_bytes(b"news")
    (music_dir / "ambient-bed.mp3").write_bytes(b"ambient")
    captured = {}

    def choose(files):
        captured["files"] = list(files)
        return files[0]

    pick_random_bgm(music_dir, rng=choose)

    assert captured["files"].count(piano.as_posix()) == 3
    assert captured["files"].count((music_dir / "news-bed.mp3").as_posix()) == 1


def test_topic_selection_prioritizes_enabled_piano_tracks(monkeypatch, tmp_path):
    music_dir = tmp_path / "static" / "music"
    music_dir.mkdir(parents=True)
    for filename in (
        "朋友演奏一 #钢琴.mp3",
        "朋友演奏二 #钢琴.mp3",
        "AINews-Ignition.mp3",
        "AINews-Accelerate.mp3",
    ):
        (music_dir / filename).write_bytes(b"audio")
    monkeypatch.setattr(bgm_picker, "get_resource_dir", lambda: tmp_path)

    selected = [
        bgm_picker.select_bgm(
            POSTER, article_id=f"piano-priority-{index}", title="新产品正式发布"
        )["path"]
        for index in range(128)
    ]

    assert sum("钢琴" in path for path in selected) / len(selected) >= 0.5


def test_bgm_library_enables_piano_tracks_by_default():
    from services.ingestion.bgm_library import _builtin_auto_enabled

    assert _builtin_auto_enabled("好友弹奏 #钢琴.mp3") is True
    assert _builtin_auto_enabled("ordinary-untagged-track.mp3") is False


def test_disabled_uploaded_piano_track_does_not_enter_automatic_selection(monkeypatch):
    piano = Path("data/music/friend-piano.mp3")
    monkeypatch.setattr(
        bgm_picker,
        "_custom_track_metadata",
        lambda _path: {
            "name": "朋友弹奏",
            "original_filename": "friend piano.mp3",
            "enabled": False,
        },
    )

    assert bgm_picker.is_piano_track(piano) is True
    assert bgm_picker._piano_tracks([piano]) == []


POSTER = {"layout_kind": "poster_news", "random_bgm": True}


@pytest.mark.parametrize(
    "title,topic",
    [
        ("MiniMax 正式发布 M4，开放下载", "release"),
        ("国产芯片实现重大突破", "release"),
        ("OpenAI released a model with no data leaks", "release"),
        ("开源模型实测：推理延迟降低 35%", "research"),
        ("团队发布论文，揭示大模型隐藏推理机制", "research"),
        ("AI 公司完成 B 轮融资，估值翻倍", "market"),
        ("英伟达发布季度财报，营收突破预期", "market"),
        ("OpenAI launches a model amid a data breach", "risk"),
        ("平台发布公告，因数据泄露遭监管处罚", "risk"),
        ("云服务突然宕机，多个地区受影响", "risk"),
        ("黄仁勋专访：AI 如何走进日常生活", "people"),
        ("官方发布 Agent 教程，三步接入工作流", "people"),
        ("AI 日报：多家公司发布新产品，融资活动增加", "general"),
        ("AI 行业一周观察", "general"),
    ],
)
def test_poster_topics_use_bundled_audio_from_any_workdir(monkeypatch, tmp_path, title, topic):
    monkeypatch.chdir(tmp_path)
    picked = bgm_picker.select_bgm(POSTER, title=title)
    assert picked["topic"] == topic
    assert picked["reason"] and picked["name"]
    assert picked["path"].startswith("static/music/")
    assert (Path(__file__).resolve().parents[1] / picked["path"]).is_file()


@pytest.mark.parametrize(
    "angle,topic",
    [
        ("product_availability", "release"),
        ("technical_result", "research"),
        ("person_opinion", "people"),
        ("practical_tutorial", "people"),
        ("unexpected_event", "risk"),
    ],
)
def test_poster_editorial_angle_supplies_missing_context(angle, topic):
    draft = {"poster_copy": {"editorial_angle": angle}}
    picked = bgm_picker.select_bgm(POSTER, title="今日进展", draft=draft)
    assert picked["topic"] == topic


def test_final_poster_title_can_override_angle_but_incidental_summary_does_not():
    draft = {"poster_copy": {"editorial_angle": "product_availability", "title_lines": ["平台遭到起诉"]}}
    assert bgm_picker.select_bgm(POSTER, title="发布新模型", draft=draft)["topic"] == "risk"
    picked = bgm_picker.select_bgm(POSTER, title="发布新模型", summary="去年还发生过宕机。")
    assert picked["topic"] == "release"
    assert bgm_picker.select_bgm(POSTER, summary="公司刚刚完成新一轮融资")["topic"] == "market"


@pytest.mark.parametrize("title", ["新服务上线，全程零中断", "新版发布，未发生数据泄露", "模型上线，风险投资机构参与测试"])
def test_risk_false_positives_do_not_force_suspense(title):
    assert bgm_picker.select_bgm(POSTER, title=title)["topic"] == "release"


def test_topic_retries_are_stable_but_can_use_both_arrangements():
    def pick(article_id):
        return bgm_picker.select_bgm(POSTER, title="新模型上线", article_id=article_id)["path"]

    assert pick("story") == pick("story")
    selected = {pick(str(i)) for i in range(192)}
    generated_tracks = {
        "static/music/AINews-Ignition.mp3", "static/music/AINews-Ignition-B.mp3",
        "static/music/AINews-Accelerate.mp3", "static/music/AINews-Accelerate-B.mp3",
    }
    assert generated_tracks <= selected
    assert all(
        path in generated_tracks or bgm_picker.is_piano_track(path)
        for path in selected
    )


@pytest.mark.parametrize(
    "title,topic,stems",
    [
        ("发布全新 AI 芯片", "release", ("Ignition", "Accelerate")),
        ("模型基准测试公布", "research", ("Prism", "Trace")),
        ("公司财报超出市场预期", "market", ("Ticker", "Momentum")),
        ("监管机构宣布新规", "risk", ("Undercurrent", "Alert")),
        ("创始人专访", "people", ("Closeup", "Spotlight")),
        ("AI 行业一周观察", "general", ("Daybreak", "Quickcut")),
    ],
)
def test_every_topic_can_select_both_original_bgm_series(title, topic, stems):
    selected = {
        bgm_picker.select_bgm(POSTER, article_id=str(index), title=title)["path"]
        for index in range(96)
    }
    expected = {
        f"static/music/AINews-{stem}{version}.mp3"
        for stem in stems
        for version in ("", "-B")
    }
    assert all(
        any(Path(path).name.startswith(f"AINews-{stem}") for path in selected)
        for stem in stems
    )
    assert all(
        path in expected or bgm_picker.is_piano_track(path)
        for path in selected
    )


@pytest.mark.parametrize(
    "title,topic",
    [
        ("AI chip launch", "release"),
        ("model benchmark study", "research"),
        ("quarterly company earnings", "market"),
        ("regulator announces new rules", "risk"),
        ("founder interview", "people"),
        ("AI industry weekly briefing", "general"),
    ],
)
def test_auto_selection_keeps_the_new_original_series_available(title, topic):
    new_stem = bgm_picker.ALTERNATE_SERIES[topic][1]
    count = 192
    new_tracks = sum(
        bgm_picker.select_bgm(
            POSTER, article_id=f"{topic}-{index}", title=title
        )["path"].rsplit("/", 1)[-1].startswith(f"AINews-{new_stem}")
        for index in range(count)
    )
    assert new_tracks > 0


def test_high_news_energy_prefers_historically_selected_beds():
    config = {**POSTER, "news_energy": "high"}
    paths = [
        bgm_picker.select_bgm(
            config,
            article_id=f"news-{index}",
            title="OpenAI 发布新模型",
        )["path"].rsplit("/", 1)[-1]
        for index in range(192)
    ]
    selected = set(paths)
    reference_tracks = {
        "REVENGE.mp3",
        "Overturn(funk).mp3",
        "Overturn.mp3",
        "DeathIsNoMore.mp3",
        "Levels-JordanBeats.mp3",
    }

    assert {"REVENGE.mp3", "Overturn(funk).mp3", "DeathIsNoMore.mp3"} <= selected
    reference_share = sum(name in reference_tracks for name in paths) / len(paths)
    assert 0.10 <= reference_share <= 0.70
    lower_volume_reference = paths.count("\u8d77\u52bf\u4e86.mp3")
    assert 0 < lower_volume_reference <= len(paths) * 0.05
    assert all("Explicit" not in name for name in selected)
    assert any(name.startswith("AINews-") for name in selected)


def test_high_news_energy_uses_the_revised_market_track_and_skips_slow_alert():
    config = {**POSTER, "news_energy": "high"}
    market_tracks = {
        bgm_picker.select_bgm(config, article_id=f"market-{index}", title="quarterly earnings")["path"]
        for index in range(192)
    }
    risk_tracks = {
        bgm_picker.select_bgm(config, article_id=f"risk-{index}", title="regulator announces new rules")["path"]
        for index in range(192)
    }

    assert any("AINews-Momentum" in path for path in market_tracks)
    assert all("AINews-Alert" not in path for path in risk_tracks)


def test_topic_pool_honors_custom_directory_and_ignores_untagged_music(tmp_path):
    for name in ("risk-低音.MP3", "REVENGE.mp3", "Explicit.mp3", "market-律动.mp3"):
        (tmp_path / name).write_bytes(b"mp3")
    config = {**POSTER, "bgm_dir": str(tmp_path)}
    assert bgm_picker.select_bgm(config, title="监管新规")["path"] == (tmp_path / "risk-低音.MP3").as_posix()


def test_missing_topic_tracks_have_safe_fallback_and_empty_bundle_is_silent(tmp_path, monkeypatch):
    monkeypatch.setattr(bgm_picker, "get_resource_dir", lambda: tmp_path)
    music = tmp_path / "static" / "music"
    music.mkdir(parents=True)
    (music / "爱的主打歌.mp3").write_bytes(b"old")
    (music / "AINews-Undercurrent.mp3").touch()
    assert bgm_picker.select_bgm(POSTER, title="大规模裁员")["path"] == ""
    (music / "AINews-Daybreak.mp3").write_bytes(b"neutral")
    picked = bgm_picker.select_bgm(POSTER, title="大规模裁员")
    assert picked["topic"] == "risk"
    assert picked["path"] == "static/music/AINews-Daybreak.mp3"
    assert picked["fallback"]


def test_explicit_track_disable_and_legacy_random(monkeypatch):
    monkeypatch.setattr(bgm_picker, "pick_random_bgm", lambda directory: "old.mp3")
    assert bgm_picker.select_bgm({**POSTER, "random_bgm": False})["path"] == ""
    fixed = {**POSTER, "bgm_path": "static/music/Memories.mp3"}
    assert bgm_picker.select_bgm(fixed)["path"] == fixed["bgm_path"]
    assert bgm_picker.select_bgm({**POSTER, "topic_bgm": False})["path"] == "old.mp3"
    assert bgm_picker.select_bgm({"layout_kind": "classic_overlay"})["path"] == "old.mp3"


def test_disabling_legacy_random_keeps_the_existing_default_background(tmp_path, monkeypatch):
    music = tmp_path / "static" / "music"
    music.mkdir(parents=True)
    (music / "background.mp3").write_bytes(b"default")
    monkeypatch.setattr(bgm_picker, "get_resource_dir", lambda: tmp_path)
    monkeypatch.setattr(
        bgm_picker,
        "resolve_local_asset_path",
        lambda path: tmp_path / path if (tmp_path / path).is_file() else None,
    )
    selected = bgm_picker.select_bgm({"layout_kind": "classic_overlay", "random_bgm": False})
    assert selected["path"] == "static/music/background.mp3"
    assert selected["mode"] == "fallback"
    assert bgm_picker.select_bgm({**POSTER, "random_bgm": False})["path"] == ""


def test_music_list_api_uses_the_resource_directory_outside_the_project(tmp_path, monkeypatch):
    import asyncio

    from api.routes import main_routes

    resource = tmp_path / "bundle"
    music = resource / "static" / "music"
    music.mkdir(parents=True)
    (music / "AINews-Prism.mp3").write_bytes(b"music")
    monkeypatch.setattr(main_routes.Config, "ROOT_DIR", resource)
    monkeypatch.chdir(tmp_path)
    result = asyncio.run(main_routes.list_music_files())
    assert result["success"] is True
    prism = next(row for row in result["files"] if row["path"].endswith("AINews-Prism.mp3"))
    assert prism["path"] == "static/music/AINews-Prism.mp3"
    assert prism["name"] == "棱镜 A · 技术与实测"
