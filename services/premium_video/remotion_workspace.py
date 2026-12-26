"""Per-job writable copy of the bundled Remotion project for director edits."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from src.utils.config import Config
from src.utils.paths import get_data_dir


def job_remotion_root(job_id: str) -> Path:
    root = get_data_dir() / "premium-remotion" / str(job_id)
    root.mkdir(parents=True, exist_ok=True)
    return root


def _bundle_project() -> Path:
    from services.ingestion.remotion_render_service import remotion_project_dir
    from src.utils.paths import get_data_dir

    project = remotion_project_dir()
    if (project / "package.json").is_file():
        return project
    prepared = get_data_dir() / "runtime" / "remotion-project"
    if (prepared / "package.json").is_file():
        return prepared
    bundled = Config.ROOT_DIR / "remotion"
    if (bundled / "package.json").is_file():
        return bundled
    raise RuntimeError("没有找到出片项目。请先在程序里完成出片环境准备。")


def _cli_filename() -> str:
    return "remotion.cmd" if os.name == "nt" else "remotion"


def _modules_have_cli(modules: Path) -> bool:
    return (modules / ".bin" / _cli_filename()).is_file()


def installed_remotion_modules() -> Path | None:
    """node_modules that actually contains the Remotion CLI, not only package.json."""
    candidates: list[Path] = []
    try:
        candidates.append(_bundle_project() / "node_modules")
    except RuntimeError:
        pass
    candidates.append(get_data_dir() / "runtime" / "remotion-project" / "node_modules")
    for modules in candidates:
        if _modules_have_cli(modules):
            return modules
    return None


def _remotion_source_root() -> Path:
    resource_root = Path(Config.ROOT_DIR)
    candidates = (
        resource_root / "remotion" / "src",
        resource_root / "app" / "remotion" / "src",
    )
    return next((root for root in candidates if (root / "Root.tsx").is_file()), candidates[0])


def _link_directory(link: Path, target: Path) -> None:
    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            encoding="mbcs",
            errors="replace",
            check=False,
        )
        if result.returncode != 0 or not link.exists():
            detail = (result.stderr or result.stdout or "").strip()
            raise RuntimeError(detail or "无法连接出片依赖。")
        return
    link.symlink_to(target, target_is_directory=True)


_FONT_PACKAGES = (
    "@fontsource/noto-sans-sc@5.3.0",
    "@fontsource/noto-serif-sc@5.3.0",
)
_FONT_CSS = (
    ("noto-sans-sc", "chinese-simplified-400.css"),
    ("noto-sans-sc", "chinese-simplified-700.css"),
    ("noto-serif-sc", "chinese-simplified-500.css"),
)


def _media_fonts_ready(modules: Path) -> bool:
    root = modules / "@fontsource"
    return all((root / name / css).is_file() for name, css in _FONT_CSS)


def ensure_media_fonts(modules: Path) -> None:
    """Install the CJK faces mediaFonts.ts imports.

    The desktop Remotion install is created once. A later template can import
    @fontsource before that install is refreshed, and the render then fails
    with "Can't resolve".
    """
    if _media_fonts_ready(modules):
        return
    owner = modules.resolve().parent
    package = owner / "package.json"
    if not package.is_file() or "remotion" not in package.read_text(encoding="utf-8"):
        return
    from services.premium_video.render_props import _npx_command

    node = Path(_npx_command()[0]).parent
    npm_name = "npm.cmd" if os.name == "nt" else "npm"
    npm = node / npm_name
    if not npm.is_file():
        found = shutil.which(npm_name)
        if not found:
            raise RuntimeError("出片字体还没装上，也没有找到 npm。")
        npm = Path(found)
    result = subprocess.run(
        [str(npm), "install", "--no-save", "--omit=dev", *_FONT_PACKAGES],
        cwd=owner,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0 or not _media_fonts_ready(modules):
        lines = [line.strip() for line in (result.stderr or result.stdout or "").splitlines() if line.strip()]
        tail = lines[-1] if lines else "npm install 失败"
        raise RuntimeError(f"出片字体没有装上：{tail}")


def ensure_project_dependencies(project: Path) -> None:
    """Point a job project at the installed Remotion CLI.

    Copying the template skips node_modules. `npx remotion` then downloads the
    latest registry package, which has no executable.
    """
    dest = project / "node_modules"
    if _modules_have_cli(dest):
        ensure_media_fonts(dest)
        return
    source = installed_remotion_modules()
    if source is None:
        raise RuntimeError("没有找到已安装的 Remotion。请先在程序里完成出片环境准备。")
    if dest.exists() or dest.is_symlink():
        raise RuntimeError("出片工程的依赖不完整。")
    _link_directory(dest, source)
    ensure_media_fonts(dest)


def remotion_cli_argv(project: Path) -> list[str]:
    """Run the CLI from the linked install. Do not ask npx to fetch remotion."""
    ensure_project_dependencies(project)
    cli = project / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
    if not cli.is_file():
        raise RuntimeError("没有找到已安装的 Remotion。请先在程序里完成出片环境准备。")
    from services.premium_video.render_props import _npx_command

    node = Path(_npx_command()[0]).parent / ("node.exe" if os.name == "nt" else "node")
    if not node.is_file():
        found = shutil.which("node.exe" if os.name == "nt" else "node")
        if not found:
            raise RuntimeError("没有找到出片所需的 Node。请先在程序里完成出片环境准备。")
        node = Path(found)
    return [str(node), str(cli)]


def _sync_shared_layers(project: Path) -> None:
    for name in ("CutawayLayer.tsx", "VideoStyle.tsx", "VideoRemake.tsx"):
        source = _remotion_source_root() / "compositions" / name
        dest = project / "src" / "compositions" / name
        if source.is_file() and source.resolve() != dest.resolve():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)


def sync_remake_sources(project: Path) -> None:
    """Register remakes without replacing a customized job's existing compositions."""
    _sync_shared_layers(project)
    root = project / "src" / "Root.tsx"
    text = root.read_text("utf-8")
    if "<VideoRemakeComposition" in text:
        return
    if "</>" not in text:
        raise RuntimeError("当前出片工程无法注册复刻画面，请检查 Remotion 入口")
    before, end = text.rsplit("</>", 1)
    registration = "import {VideoRemakeComposition} from './compositions/VideoRemake';\n"
    root.write_text(registration + before + "<VideoRemakeComposition />\n</>" + end, encoding="utf-8")


def sync_narrated_sources(project: Path) -> None:
    """Fill a missing NarratedCut, or replace the stock composition with the current one."""
    _sync_shared_layers(project)
    source = _remotion_source_root() / "compositions" / "NarratedCut.tsx"
    dest = project / "src" / "compositions" / "NarratedCut.tsx"
    if not source.is_file():
        return
    if dest.is_file():
        current = dest.read_text(encoding="utf-8")
        if "effect-library:8" in current:
            return
        if "effect-library:" not in current and "const WordLine" not in current:
            return
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)


def sync_motion_micro(project: Path) -> None:
    """Copy MotionMicro composition and Root entry from the bundled Remotion project."""
    bundle = _remotion_source_root()
    micro_src = bundle / "compositions" / "MotionMicro.tsx"
    micro_dest = project / "src" / "compositions" / "MotionMicro.tsx"
    if micro_src.is_file():
        micro_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(micro_src, micro_dest)
    root_src = bundle / "Root.tsx"
    root_dest = project / "src" / "Root.tsx"
    if root_src.is_file():
        if not root_dest.is_file() or "MotionMicro" not in root_dest.read_text(encoding="utf-8"):
            shutil.copyfile(root_src, root_dest)


def sync_digital_human_news_sources(project: Path) -> None:
    """Install the app's digital-news composition in an existing job project."""
    _sync_shared_layers(project)
    source_root = _remotion_source_root()
    source_component = source_root / "compositions" / "DigitalHumanNews.tsx"
    root_source = source_root / "Root.tsx"
    if not source_component.is_file() or not root_source.is_file():
        return

    destination = project / "src" / "compositions" / "DigitalHumanNews.tsx"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source_component.resolve() != destination.resolve():
        shutil.copyfile(source_component, destination)
    motion_source = source_component.with_name("DigitalNewsMotion.tsx")
    motion_destination = destination.with_name(motion_source.name)
    if motion_source.is_file() and motion_source.resolve() != motion_destination.resolve():
        shutil.copyfile(motion_source, motion_destination)

    root_destination = project / "src" / "Root.tsx"
    if not root_destination.is_file():
        shutil.copyfile(root_source, root_destination)
        return

    root_text = root_destination.read_text(encoding="utf-8")
    if 'id="DigitalHumanNews"' in root_text:
        return

    source_text = root_source.read_text(encoding="utf-8")
    import_match = re.search(
        r"^import \{[^\n]*DigitalHumanNews[^\n]*\} from './compositions/DigitalHumanNews';$",
        source_text,
        re.MULTILINE,
    )
    props_start = source_text.find("const defaultDigitalHumanProps:")
    root_start = source_text.find("export const RemotionRoot")
    composition_start = source_text.find('      <Composition\n        id="DigitalHumanNews"')
    composition_end = source_text.find("      />", composition_start) if composition_start >= 0 else -1
    if import_match is None or props_start < 0 or root_start < 0 or composition_start < 0 or composition_end < 0:
        raise RuntimeError("数字人口播 Composition 源文件结构不完整。")

    props_block = source_text[props_start:root_start].strip()
    composition_block = source_text[composition_start:composition_end + len("      />")]
    if not re.search(r"import\s+\{[^}]*\bComposition\b[^}]*\}\s+from\s+['\"]remotion['\"]", root_text):
        root_text = "import {Composition} from 'remotion';\n" + root_text
    if "./compositions/DigitalHumanNews" not in root_text:
        import_end = max(match.end() for match in re.finditer(r"^import .*;$", root_text, re.MULTILINE))
        root_text = root_text[:import_end] + "\n" + import_match.group(0) + root_text[import_end:]
    if "defaultDigitalHumanProps" not in root_text:
        root_start = root_text.find("export const RemotionRoot")
        if root_start < 0:
            raise RuntimeError("Remotion Root 缺少 RemotionRoot 入口。")
        root_text = root_text[:root_start] + props_block + "\n\n" + root_text[root_start:]

    closing_fragment = root_text.rfind("</>")
    if closing_fragment < 0:
        raise RuntimeError("Remotion Root 缺少 JSX Fragment，无法注册数字人口播画面。")
    root_text = root_text[:closing_fragment] + composition_block + "\n    " + root_text[closing_fragment:]
    root_destination.write_text(root_text, encoding="utf-8")


def ensure_job_remotion(job_id: str) -> Path:
    """Return the job's Remotion project directory, seeding from the bundle once."""
    target = job_remotion_root(job_id) / "project"
    marker = job_remotion_root(job_id) / ".seeded"
    if not (marker.is_file() and (target / "package.json").is_file()):
        source = _bundle_project()
        if not (source / "package.json").is_file():
            raise RuntimeError("没有找到出片项目。请先在程序里完成出片环境准备。")
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(
            source,
            target,
            ignore=shutil.ignore_patterns("out", ".cache", "build", "node_modules"),
            dirs_exist_ok=False,
        )
        marker.write_text("ok\n", encoding="utf-8")
    ensure_project_dependencies(target)
    sync_narrated_sources(target)
    sync_motion_micro(target)
    sync_digital_human_news_sources(target)
    return target


def link_project_into_workspace(workspace: Path, job_id: str) -> Path:
    project = ensure_job_remotion(job_id)
    link = workspace / "video-project"
    if link.exists() or link.is_symlink():
        return project.resolve() if link.is_symlink() else project
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(project)],
            capture_output=True,
            text=True,
            encoding="mbcs",
            errors="replace",
        )
        if result.returncode != 0:
            # Fallback: copy path hint file when junction fails (e.g. permissions).
            (workspace / "video-project-path.txt").write_text(str(project), encoding="utf-8")
            return project
    else:
        link.symlink_to(project, target_is_directory=True)
    return project


def project_for_job(job_id: str | None) -> Path | None:
    if not job_id:
        return None
    target = job_remotion_root(job_id) / "project"
    if (target / "package.json").is_file():
        return target
    return None
