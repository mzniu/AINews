"""Link per-job video project into director workspace (keeps engine names out of turns.py)."""

from __future__ import annotations

import os
from pathlib import Path


def link_job_video_project(workspace: Path, job_id: str) -> None:
    from services.premium_video.remotion_workspace import ensure_job_remotion, link_project_into_workspace

    try:
        link_project_into_workspace(workspace, job_id)
    except Exception:
        ensure_job_remotion(job_id)


def director_audit_roots(workspace: Path, job_id: str) -> list[Path]:
    """Roots where absolute paths are allowed in plan.json and native file tools."""
    from services.premium_video.remotion_workspace import job_remotion_root
    from src.utils.paths import get_data_dir, get_resource_dir

    roots: list[Path] = [
        workspace,
        workspace / "session",
        job_remotion_root(job_id),
        get_data_dir(),
        get_resource_dir(),
    ]
    git_root = (os.getenv("AINEWS_GIT_ROOT") or "").strip()
    if git_root:
        roots.append(Path(git_root))
    localappdata = (os.environ.get("LOCALAPPDATA") or "").strip()
    if localappdata:
        bundle = Path(localappdata) / "AINews" / "bundle-resources"
        app = bundle / "app"
        if app.is_dir():
            roots.append(app)
        if bundle.is_dir():
            roots.append(bundle)
    seen: list[Path] = []
    for root in roots:
        try:
            resolved = root.resolve()
        except OSError:
            continue
        if resolved not in seen:
            seen.append(resolved)
    return seen or [workspace.resolve()]


def sync_render_props_draft(workspace: Path, job_id: str) -> None:
    props_sync = workspace / "drafts" / "render-props.json"
    if not props_sync.is_file():
        return
    from services.premium_video.remotion_workspace import ensure_job_remotion

    project = ensure_job_remotion(job_id)
    draft_dir = project / "drafts"
    draft_dir.mkdir(parents=True, exist_ok=True)
    (draft_dir / "render-props.json").write_text(
        props_sync.read_text(encoding="utf-8-sig"),
        encoding="utf-8",
    )
