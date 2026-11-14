"""HTTP bridge for ainews-premium DSH tools → existing premium skills."""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from sqlalchemy.orm import Session

from services.premium_video.image_analysis import analyze_pack_images
from services.premium_video.skills import apply_material_actions, run_production
BRIDGE_TOKEN_FILE = ".premium-dsh-token"
_ACTIVE_WORKSPACE: dict[str, Path] = {}


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def register_active_workspace(job_id: str, workspace: Path) -> None:
    _ACTIVE_WORKSPACE[str(job_id)] = workspace


def clear_active_workspace(job_id: str) -> None:
    _ACTIVE_WORKSPACE.pop(str(job_id), None)


def active_workspace(job_id: str) -> Path | None:
    return _ACTIVE_WORKSPACE.get(str(job_id))
JOB_META_FILE = "drafts/job.json"


def issue_bridge_token(workspace: Path) -> str:
    token = secrets.token_urlsafe(24)
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / BRIDGE_TOKEN_FILE).write_text(token + "\n", encoding="utf-8")
    return token


def write_job_meta(workspace: Path, job_id: str) -> None:
    drafts = workspace / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    (drafts / "job.json").write_text(
        json.dumps({"job_id": str(job_id)}, ensure_ascii=False),
        encoding="utf-8",
    )


def write_bridge_meta(workspace: Path, job_id: str) -> str:
    """Token file + drafts/bridge.json for Node HTTP tools."""
    token = issue_bridge_token(workspace)
    write_job_meta(workspace, job_id)
    port = int(os.environ.get("PORT", "8088"))
    api_base = (os.environ.get("PREMIUM_DSH_API_BASE") or f"http://127.0.0.1:{port}").rstrip("/")
    drafts = workspace / "drafts"
    drafts.mkdir(parents=True, exist_ok=True)
    (drafts / "bridge.json").write_text(
        json.dumps(
            {"api_base": api_base, "job_id": str(job_id), "token": token},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return token


def verify_bridge_token(workspace: Path, header_token: str | None) -> bool:
    if not header_token:
        return False
    path = workspace / BRIDGE_TOKEN_FILE
    if not path.is_file():
        return False
    expected = path.read_text(encoding="utf-8").strip()
    return bool(expected) and secrets.compare_digest(expected, header_token.strip())


def invoke_skill_action(
    session: Session,
    job,
    *,
    skill: str,
    params: dict,
    analyze=None,
) -> dict:
    """Run one skill action; same semantics as handle_text production loop."""
    from services.premium_video.tool_gate import block_reason

    reason = block_reason(job, skill)
    if reason:
        return {"ok": False, "error": reason}
    pack = _load(job.materials_json)
    action = {"skill": skill, **params}
    notes: list[str] = []

    material_skills = {"open_article", "open_related", "find_related", "exclude_related"}
    production_skills = {
        "describe_images",
        "narrate",
        "avatar",
        "render",
        "studio",
        "remotion_add",
    }

    if skill in material_skills:
        material_notes, pack = apply_material_actions(session, pack, [action])
        job.materials_json = json.dumps(pack, ensure_ascii=False)
        notes.extend(material_notes)
        session.add(job)
    elif skill == "describe_images":
        if analyze is None:
            notes.append("配图说明服务未配置")
        else:
            summary = analyze_pack_images(session, pack, analyze=analyze)
            job.materials_json = json.dumps(pack, ensure_ascii=False)
            notes.append(
                f"已分析 {summary['analyzed']} 张配图，复用 {summary['reused']} 张。"
                if summary
                else "配图说明已完成"
            )
    elif skill in production_skills:
        notes.extend(run_production(session, job, [action]))
    else:
        return {"ok": False, "error": f"未知技能：{skill}"}

    session.flush()
    return {"ok": True, "notes": notes, "stage": job.stage, "error": job.error or ""}
