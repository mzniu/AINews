import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.premium_video.remotion_workspace import ensure_job_remotion, job_remotion_root
from services.premium_video.skills import run_production
from src.db.engine import Base
from src.db.models.premium_video import PremiumVideoJob
import src.db.models.premium_video  # noqa: F401


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    try:
        yield db
    finally:
        db.close()


def test_ensure_job_remotion_seeds_from_bundle(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle" / "remotion"
    bundle.mkdir(parents=True)
    (bundle / "package.json").write_text("{}", encoding="utf-8")
    (bundle / "src").mkdir()
    (bundle / "src" / "index.ts").write_text("// entry", encoding="utf-8")
    data = tmp_path / "data"
    modules = data / "runtime" / "remotion-project" / "node_modules"
    (modules / ".bin").mkdir(parents=True)
    (modules / ".bin" / ("remotion.cmd" if os.name == "nt" else "remotion")).write_text("", encoding="utf-8")
    (modules / "@remotion" / "cli").mkdir(parents=True)
    monkeypatch.setattr("services.premium_video.remotion_workspace.get_data_dir", lambda: data)
    monkeypatch.setattr("services.premium_video.remotion_workspace._bundle_project", lambda: bundle)

    project = ensure_job_remotion("job-1")
    assert project.is_dir()
    assert (project / "src" / "index.ts").is_file()
    again = ensure_job_remotion("job-1")
    assert again == project


def test_sync_digital_human_news_composition_preserves_existing_compositions(tmp_path):
    from services.premium_video.remotion_workspace import sync_digital_human_news_sources

    project = tmp_path / "project"
    root = project / "src" / "Root.tsx"
    root.parent.mkdir(parents=True)
    root.write_text(
        "import React from 'react';\n"
        "import {Composition} from 'remotion';\n"
        "const customDefault = {};\n"
        "export const RemotionRoot: React.FC = () => (\n"
        "  <>\n"
        "    <Composition id=\"CustomNews\" component={() => null} durationInFrames={24} fps={24} width={1080} height={1920} defaultProps={customDefault} />\n"
        "  </>\n"
        ");\n",
        encoding="utf-8",
    )

    sync_digital_human_news_sources(project)
    assert (project / "src" / "compositions" / "DigitalNewsMotion.tsx").is_file()

    synced = root.read_text(encoding="utf-8")
    assert 'id="CustomNews"' in synced
    assert 'id="DigitalHumanNews"' in synced
    assert "defaultDigitalHumanProps" in synced
    assert (project / "src" / "compositions" / "DigitalHumanNews.tsx").is_file()


def test_sync_digital_human_news_sources_accepts_the_source_project(tmp_path, monkeypatch):
    from services.premium_video.remotion_workspace import Config, sync_digital_human_news_sources

    project = tmp_path / "repo" / "remotion"
    source_root = project / "src"
    component = source_root / "compositions" / "DigitalHumanNews.tsx"
    component.parent.mkdir(parents=True)
    component.write_text("export const DigitalHumanNews = () => null;\n", encoding="utf-8")
    root = source_root / "Root.tsx"
    root.write_text(
        "import {DigitalHumanNews} from './compositions/DigitalHumanNews';\n"
        "export const RemotionRoot = () => <Composition id=\"DigitalHumanNews\" />;\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(Config, "ROOT_DIR", tmp_path / "repo")

    sync_digital_human_news_sources(project)

    assert component.read_text(encoding="utf-8") == "export const DigitalHumanNews = () => null;\n"
    assert 'id="DigitalHumanNews"' in root.read_text(encoding="utf-8")


def test_sync_digital_human_news_sources_reads_packaged_app_layout(tmp_path, monkeypatch):
    from services.premium_video.remotion_workspace import Config, sync_digital_human_news_sources

    resource_root = tmp_path / "bundle-resources"
    source_root = resource_root / "app" / "remotion" / "src"
    component = source_root / "compositions" / "DigitalHumanNews.tsx"
    component.parent.mkdir(parents=True)
    component.write_text("export const DigitalHumanNews = () => null;\n", encoding="utf-8")
    root_source = source_root / "Root.tsx"
    root_source.write_text(
        "import {Composition} from 'remotion';\n"
        "import {DigitalHumanNews} from './compositions/DigitalHumanNews';\n"
        "const defaultDigitalHumanProps: DigitalHumanNewsProps = {};\n"
        "export const RemotionRoot = () => (\n"
        "  <>\n"
        "      <Composition\n"
        "        id=\"DigitalHumanNews\"\n"
        "        component={DigitalHumanNews}\n"
        "        durationInFrames={192}\n"
        "        fps={24}\n"
        "        width={1080}\n"
        "        height={1920}\n"
        "        defaultProps={defaultDigitalHumanProps}\n"
        "      />\n"
        "  </>\n"
        ");\n",
        encoding="utf-8",
    )
    project = tmp_path / "runtime-project"
    root_destination = project / "src" / "Root.tsx"
    root_destination.parent.mkdir(parents=True)
    root_destination.write_text(
        "import {Composition} from 'remotion';\n"
        "export const RemotionRoot = () => (<>\n"
        "  <Composition id=\"NarratedCut\" component={() => null} durationInFrames={24} fps={24} width={1080} height={1920} />\n"
        "</>);\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(Config, "ROOT_DIR", resource_root)

    sync_digital_human_news_sources(project)

    synced = root_destination.read_text(encoding="utf-8")
    assert 'id="NarratedCut"' in synced
    assert 'id="DigitalHumanNews"' in synced
    assert (project / "src" / "compositions" / "DigitalHumanNews.tsx").is_file()


def test_job_project_links_the_installed_remotion_cli(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle" / "remotion"
    bundle.mkdir(parents=True)
    (bundle / "package.json").write_text("{}", encoding="utf-8")
    installed = tmp_path / "data" / "runtime" / "remotion-project" / "node_modules"
    (installed / ".bin").mkdir(parents=True)
    (installed / ".bin" / ("remotion.cmd" if os.name == "nt" else "remotion")).write_text("", encoding="utf-8")
    cli = installed / "@remotion" / "cli"
    cli.mkdir(parents=True)
    (cli / "remotion-cli.js").write_text("// cli", encoding="utf-8")
    monkeypatch.setattr("services.premium_video.remotion_workspace.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("services.premium_video.remotion_workspace._bundle_project", lambda: bundle)

    project = ensure_job_remotion("job-2")
    assert (project / "node_modules" / "@remotion" / "cli" / "remotion-cli.js").is_file()
    assert ensure_job_remotion("job-2") == project


def test_missing_media_fonts_are_installed_into_the_remotion_project(tmp_path, monkeypatch):
    modules = tmp_path / "runtime" / "node_modules"
    (modules / ".bin").mkdir(parents=True)
    (modules / "@remotion" / "cli").mkdir(parents=True)
    (modules.parent / "package.json").write_text('{"dependencies":{"remotion":"4.0.525"}}', encoding="utf-8")
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        for name, css in (
            ("noto-sans-sc", "chinese-simplified-400.css"),
            ("noto-sans-sc", "chinese-simplified-700.css"),
            ("noto-serif-sc", "chinese-simplified-500.css"),
        ):
            path = modules / "@fontsource" / name / css
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("/* font */", encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("services.premium_video.remotion_workspace.subprocess.run", fake_run)
    monkeypatch.setattr(
        "services.premium_video.render_props._npx_command",
        lambda: [str(tmp_path / "npm.cmd")],
    )
    (tmp_path / "npm.cmd").write_text("", encoding="utf-8")

    from services.premium_video.remotion_workspace import ensure_media_fonts

    ensure_media_fonts(modules)
    assert calls and "@fontsource/noto-sans-sc@5.3.0" in calls[0]
    ensure_media_fonts(modules)
    assert len(calls) == 1


def test_windows_junction_decodes_cmd_output(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    workspace = tmp_path / "ws"
    workspace.mkdir()
    calls = []

    def fake_run(args, **kwargs):
        calls.append(kwargs)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr("services.premium_video.remotion_workspace.os.name", "nt")
    monkeypatch.setattr("services.premium_video.remotion_workspace.ensure_job_remotion", lambda job_id: project)
    monkeypatch.setattr("services.premium_video.remotion_workspace.subprocess.run", fake_run)
    from services.premium_video.remotion_workspace import link_project_into_workspace

    link_project_into_workspace(workspace, "job-1")
    assert calls[0]["encoding"] == "mbcs"
    assert calls[0]["errors"] == "replace"


def test_studio_skill_returns_url(session, tmp_path, monkeypatch):
    job = PremiumVideoJob(entry_article_id="a1", stage="render", status="active", plan_json="{}")
    session.add(job)
    session.flush()
    project = tmp_path / "project"
    project.mkdir()
    (project / "package.json").write_text("{}", encoding="utf-8")
    with patch("services.premium_video.remotion_workspace.ensure_job_remotion", return_value=project):
        with patch("services.premium_video.remotion_studio.start_studio", return_value="http://127.0.0.1:3123") as start:
            notes = run_production(session, job, [{"skill": "studio"}])
    start.assert_called_once()
    assert "3123" in notes[0]
