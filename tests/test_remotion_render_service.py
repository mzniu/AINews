import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from services.ingestion.remotion_render_service import (
    _composition_for_layout,
    _rel_asset_path,
    _stage_asset,
    probe_remotion_runtime,
    remotion_available,
    remotion_project_dir,
    render_with_remotion,
    resolve_npx_argv,
)


def test_resolve_npx_argv_uses_ainews_node_home(tmp_path, monkeypatch):
    node_home = tmp_path / "node"
    node_home.mkdir()
    npx = node_home / "npx.cmd"
    npx.write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setenv("AINEWS_NODE_HOME", str(node_home))
    assert resolve_npx_argv()[0] == str(npx)


def test_remotion_spawn_ready_requires_npx(monkeypatch, tmp_path):
    project = tmp_path / "remotion"
    (project / "node_modules").mkdir(parents=True)
    (project / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        "services.ingestion.remotion_render_service.remotion_project_dir",
        lambda: project,
    )
    monkeypatch.delenv("AINEWS_NODE_HOME", raising=False)
    monkeypatch.setattr("services.ingestion.remotion_render_service.shutil.which", lambda _: None)
    assert remotion_available() is False

    node_home = tmp_path / "node"
    node_home.mkdir()
    (node_home / "npx.cmd").write_text("@echo off\n", encoding="utf-8")
    monkeypatch.setenv("AINEWS_NODE_HOME", str(node_home))
    assert remotion_available() is True


def test_resolve_npx_argv_defaults_to_npx(monkeypatch):
    monkeypatch.delenv("AINEWS_NODE_HOME", raising=False)
    assert resolve_npx_argv() == ["npx"]


@patch("services.ingestion.remotion_render_service.subprocess.run")
def test_probe_remotion_runtime_updates_marker(mock_run, tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    runtime = data_dir / "runtime"
    runtime.mkdir(parents=True)
    project = runtime / "remotion-project"
    (project / "node_modules").mkdir(parents=True)
    (project / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("AINEWS_NODE_HOME", str(tmp_path / "node"))
    monkeypatch.setattr(
        "services.ingestion.remotion_render_service.remotion_project_dir",
        lambda: project,
    )
    monkeypatch.setattr(
        "services.ingestion.video_renderer_config.get_data_dir",
        lambda: data_dir,
    )
    mock_run.return_value = MagicMock(returncode=0, stdout="v4.0.0\n", stderr="")

    result = probe_remotion_runtime()
    assert result["success"] is True
    marker_path = runtime / "remotion_v1.json"
    assert marker_path.is_file()
    payload = json.loads(marker_path.read_text(encoding="utf-8"))
    assert "last_probe_at" in payload


def test_remotion_project_dir_env_override(tmp_path, monkeypatch):
    custom = tmp_path / "custom_remotion"
    custom.mkdir()
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(custom))
    assert remotion_project_dir() == custom


def test_composition_for_layout():
    assert _composition_for_layout("chronicle_frame") == "ChronicleVideo"
    assert _composition_for_layout("classic_overlay") == "ClassicOverlayVideo"
    assert _composition_for_layout("poster_news") == "PosterNewsVideo"


def test_stage_static_asset_uses_repo_relative_path(tmp_path, monkeypatch):
    static_img = tmp_path / "static" / "imgs" / "bg.png"
    static_img.parent.mkdir(parents=True)
    static_img.write_bytes(b"png")
    monkeypatch.setattr(
        "services.ingestion.remotion_render_service.Config.ROOT_DIR", tmp_path
    )
    monkeypatch.setattr(
        "services.ingestion.remotion_render_service.REMOTION_DIR", tmp_path / "remotion"
    )
    monkeypatch.setattr(
        "services.ingestion.remotion_render_service.RUNTIME_PUBLIC_DIR",
        tmp_path / "remotion" / "public" / "runtime",
    )
    rel = _rel_asset_path("static/imgs/bg.png", article_id="a1", index=0)
    assert rel == "static/imgs/bg.png"


def test_stage_music_when_windows_checks_out_public_link_as_text(tmp_path, monkeypatch):
    public = tmp_path / "remotion" / "public"
    public.mkdir(parents=True)
    (public / "static").write_text("../../static")
    music = tmp_path / "static" / "music"
    music.mkdir(parents=True)
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(public.parent))
    monkeypatch.setattr("services.ingestion.remotion_render_service.Config.ROOT_DIR", tmp_path)
    for name in ("Prism", "Daybreak"):
        filename = f"AINews-{name}.mp3"
        path = music / filename
        path.write_bytes(name.encode())
        # A retry may switch to a track with an older timestamp than the staged file.
        import os

        os.utime(path, (1000, 1000))
        rel = _stage_asset(f"static/music/{filename}", article_id="a1", index=2)
        assert (public / rel).read_bytes() == name.encode()


def test_stage_existing_static_directory_without_public_link_to_runtime(tmp_path, monkeypatch):
    public = tmp_path / "remotion" / "public"
    public.mkdir(parents=True)
    music = tmp_path / "static" / "music"
    music.mkdir(parents=True)
    (music / "AINews-Prism.mp3").write_bytes(b"prism")
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(public.parent))
    monkeypatch.setattr("services.ingestion.remotion_render_service.Config.ROOT_DIR", tmp_path)
    rel = _stage_asset("static/music/AINews-Prism.mp3", article_id="article", index=99)
    assert rel.startswith("runtime/")
    assert (public / rel).read_bytes() == b"prism"


def test_stage_data_asset_copies_to_runtime(tmp_path, monkeypatch):
    data_img = tmp_path / "data" / "article.jpg"
    data_img.parent.mkdir(parents=True)
    data_img.write_bytes(b"jpg")
    remotion_dir = tmp_path / "remotion"
    public_dir = remotion_dir / "public"
    public_dir.mkdir(parents=True)
    monkeypatch.setattr(
        "services.ingestion.remotion_render_service.Config.ROOT_DIR", tmp_path
    )
    monkeypatch.setattr(
        "services.ingestion.remotion_render_service.REMOTION_DIR", remotion_dir
    )
    monkeypatch.setattr(
        "services.ingestion.remotion_render_service.RUNTIME_PUBLIC_DIR",
        public_dir / "runtime",
    )
    rel = _stage_asset("/data/article.jpg", article_id="art9", index=1)
    staged = public_dir / rel
    assert staged.is_file()
    assert staged.read_bytes() == b"jpg"


@patch("services.ingestion.remotion_render_service.remotion_available", return_value=False)
def test_render_with_remotion_not_installed(mock_avail):
    result = render_with_remotion(
        article_id="x",
        draft={},
        image_paths=["static/imgs/bg.png"],
        bgm_path="",
        template={"layout_kind": "chronicle_frame"},
    )
    assert result["success"] is False
    assert result["error"] == "remotion_not_installed"


@pytest.fixture()
def render_root(tmp_path, monkeypatch):
    # Only relocate the renderer's assets. Lazy font/template imports need the real config.
    from services.ingestion import media_fonts, remotion_render_service, render_templates

    monkeypatch.setattr("src.utils.paths.get_data_dir", lambda: tmp_path / "writable-media")
    monkeypatch.setattr(remotion_render_service, "Config", SimpleNamespace(ROOT_DIR=tmp_path))
    monkeypatch.setattr(render_templates, "RENDER_TEMPLATES_LOCAL_PATH", tmp_path / "local.yaml")
    media_fonts.load_media_font_catalog.cache_clear()
    yield
    media_fonts.load_media_font_catalog.cache_clear()


@pytest.mark.usefixtures("render_root")
@patch("services.ingestion.remotion_render_service.remotion_available", return_value=True)
@patch("services.ingestion.remotion_render_service.subprocess.run")
def test_render_with_remotion_success(mock_run, mock_avail, tmp_path, monkeypatch):
    remotion_dir = tmp_path / "remotion"
    (remotion_dir / "node_modules").mkdir(parents=True)
    (remotion_dir / "package.json").write_text("{}", encoding="utf-8")
    out_dir = tmp_path / "data" / "videos"
    out_dir.mkdir(parents=True)
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(remotion_dir))

    def _fake_run(cmd, **kwargs):
        out = Path(cmd[4])
        out.write_bytes(b"mp4")
        return MagicMock(returncode=0, stdout="", stderr="")

    mock_run.side_effect = _fake_run
    static_img = tmp_path / "static" / "imgs" / "bg.png"
    static_img.parent.mkdir(parents=True)
    static_img.write_bytes(b"png")

    result = render_with_remotion(
        article_id="art1",
        draft={"main_line1": "标题"},
        image_paths=["static/imgs/bg.png", "static/imgs/bg.png"],
        bgm_path="",
        template={"layout_kind": "chronicle_frame", "video": {}},
        durations=[2.0, 2.0],
    )
    assert result["success"] is True
    assert result["renderer"] == "remotion"
    assert result["composition"] == "ChronicleVideo"


@pytest.mark.usefixtures("render_root")
@patch("services.ingestion.remotion_render_service.remotion_available", return_value=True)
@patch("services.ingestion.remotion_render_service.subprocess.run")
def test_render_with_remotion_poster_writes_poster_props(mock_run, mock_avail, tmp_path, monkeypatch):
    from services.ingestion.render_templates import get_render_template

    remotion_dir = tmp_path / "remotion"
    (remotion_dir / "node_modules").mkdir(parents=True)
    (remotion_dir / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(remotion_dir))

    def _fake_run(cmd, **kwargs):
        Path(cmd[4]).write_bytes(b"mp4")
        return MagicMock(returncode=0, stdout="", stderr="")

    mock_run.side_effect = _fake_run
    image = tmp_path / "data" / "hero.png"
    image.parent.mkdir(parents=True)
    from PIL import Image

    Image.new("RGB", (800, 450), (10, 10, 10)).save(image)
    template = get_render_template("tech_news_poster")
    result = render_with_remotion(
        article_id="p1",
        draft={"main_line1": "MiniMax 发布 M4", "summary": "小牛说：总参数 2.74 万亿。"},
        image_paths=[str(image)],
        bgm_path="",
        template=template,
        durations=[8.0],
    )
    assert result["success"] is True
    assert result["composition"] == "PosterNewsVideo"
    assert result["cover_image_path"] is None
    props = json.loads((tmp_path / "writable-media" / "videos" / "p1_poster_props.json").read_text(encoding="utf-8"))
    assert props["titleLines"][0]["text"] == "MiniMax 发布 M4"
    assert props["images"][0]["aspect"] == 0.5625
    assert "mediaFontFaces" in props
