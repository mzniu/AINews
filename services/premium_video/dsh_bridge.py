"""HTTP bridge for ainews-premium DSH tools → existing premium skills."""
from __future__ import annotations

import json
import os
import secrets
from pathlib import Path

from sqlalchemy.orm import Session

from services.premium_video.image_analysis import analyze_pack_images
from services.premium_video.skills import PLAN_SKILLS, apply_material_actions, run_production
BRIDGE_TOKEN_FILE = ".premium-dsh-token"
_ACTIVE_WORKSPACE: dict[str, Path] = {}
_PLAN_ONLY: set[str] = set()


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def register_active_workspace(job_id: str, workspace: Path, *, plan_only: bool = False) -> None:
    if plan_only:
        _PLAN_ONLY.add(str(job_id))
    _ACTIVE_WORKSPACE[str(job_id)] = workspace


def clear_active_workspace(job_id: str) -> None:
    _ACTIVE_WORKSPACE.pop(str(job_id), None)
    _PLAN_ONLY.discard(str(job_id))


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


def _tool_roots(workspace: Path) -> list[str]:
    """Directories the director may list, read, and write."""
    job_id = ""
    meta = workspace / "drafts" / "job.json"
    if meta.is_file():
        try:
            job_id = str(json.loads(meta.read_text(encoding="utf-8")).get("job_id") or "")
        except json.JSONDecodeError:
            job_id = ""
    from services.premium_video.workspace_video import director_audit_roots

    paths = director_audit_roots(workspace, job_id or "premium")
    return [str(path) for path in paths]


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
            {
                "api_base": api_base,
                "job_id": str(job_id),
                "token": token,
                "roots": _tool_roots(workspace),
            },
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

    if str(job.id) in _PLAN_ONLY and skill not in PLAN_SKILLS:
        return {"ok": False, "error": "本轮只生成分镜计划"}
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
        "export_podcast",
    }

    if skill in material_skills:
        material_notes, pack = apply_material_actions(session, pack, [action])
        from services.premium_video.jobs import update_materials

        update_materials(job, pack)
        notes.extend(material_notes)
        session.add(job)
    elif skill == "describe_images":
        if analyze is None:
            notes.append("配图说明服务未配置")
        else:
            summary = analyze_pack_images(session, pack, analyze=analyze)
            from services.premium_video.jobs import update_materials

            update_materials(job, pack)
            notes.append(
                f"已分析 {summary['analyzed']} 张配图，复用 {summary['reused']} 张。"
                if summary
                else "配图说明已完成"
            )
    elif skill == "search_images":
        from services.premium_video.image_library import search_and_attach

        try:
            hits, note = search_and_attach(
                session,
                pack,
                str(params.get("query") or ""),
                limit=int(params.get("limit") or 8),
                job_id=str(job.id),
            )
        except (TypeError, ValueError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc), "notes": [str(exc)], "stage": job.stage, "images": []}
        from services.premium_video.jobs import update_materials

        update_materials(job, pack)
        from services.premium_video.plan_provenance import attach_hits_to_job_plan

        attach_hits_to_job_plan(job, hits)
        session.add(job)
        session.flush()
        return {"ok": True, "notes": [note], "images": hits, "stage": job.stage, "error": ""}
    elif skill == "remove_watermark":
        from services.premium_video.image_library import _publish_image_index
        from services.premium_video.watermark import remove_watermark

        try:
            note = remove_watermark(session, pack, str(params.get("image_id") or ""))
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "notes": [str(exc)], "stage": job.stage}
        _publish_image_index(pack, str(job.id))
        from services.premium_video.jobs import update_materials

        update_materials(job, pack)
        from services.premium_video.plan_provenance import attach_watermark_removed_to_job_plan

        if not (note.startswith("去水印没有") or "没装好" in note):
            attach_watermark_removed_to_job_plan(job, str(params.get("image_id") or ""))
        session.add(job)
        session.flush()
        failed = note.startswith("去水印没有") or "没装好" in note
        return {
            "ok": not failed,
            "error": note if failed else "",
            "notes": [note],
            "stage": job.stage,
        }
    elif skill == "select_playbook":
        from services.premium_video.playbook_choice import select_playbook

        result = select_playbook(session, job, params)
        session.add(job)
        session.flush()
        return {
            "ok": result["ok"],
            "error": "" if result["ok"] else result["note"],
            "notes": [result["note"]],
            "playbook": result.get("playbook"),
            "stage": job.stage,
        }
    elif skill == "insert_motion":
        from services.premium_video.motion_clip import insert_motion

        result = insert_motion(session, job, params)
        session.add(job)
        session.flush()
        return {
            "ok": result["ok"],
            "error": "" if result["ok"] else result["note"],
            "notes": [result["note"]],
            "stage": job.stage,
        }
    elif skill == "write_copy":
        from services.premium_video.viral_copy import save_viral_copy

        result = save_viral_copy(session, job, params)
        session.add(job)
        session.flush()
        return {
            "ok": result["ok"],
            "error": "" if result["ok"] else result["note"],
            "notes": [result["note"]],
            "files": result.get("files"),
            "stage": job.stage,
        }
    elif skill == "review_frames":
        from services.premium_video.frame_review import review_frames

        result = review_frames(job, workspace=active_workspace(str(job.id)))
        session.add(job)
        session.flush()
        return {
            "ok": result["ok"],
            "error": "" if result["ok"] else result["note"],
            "notes": [result["note"]],
            "frames": result.get("frames"),
            "stage": job.stage,
        }
    elif skill == "look_review_frame":
        from services.premium_video.frame_review import look_review_frame

        frame_meta = {
            k: params.get(k)
            for k in ("chapter", "effect_label", "headline", "copy", "spoken", "slot")
            if params.get(k)
        }
        result = look_review_frame(str(params.get("path") or ""), frame=frame_meta or None)
        return {
            "ok": result["ok"],
            "error": "" if result["ok"] else result["note"],
            "notes": [result["note"]],
            "stage": job.stage,
        }
    elif skill == "select_effects":
        from services.premium_video.effect_library import select_effects

        result = select_effects(job, params)
        session.add(job)
        session.flush()
        return {
            "ok": result["ok"],
            "error": "" if result["ok"] else result["note"],
            "notes": [result["note"]],
            "chapters": result.get("chapters"),
            "stage": job.stage,
        }
    elif skill == "create_publish":
        from services.premium_video.publish_task import create_publish_task

        result = create_publish_task(session, job, params)
        session.add(job)
        session.flush()
        return {
            "ok": result["ok"],
            "error": "" if result["ok"] else result["note"],
            "notes": [result["note"]],
            "jobs": result["jobs"],
            "stage": job.stage,
        }
    elif skill == "studio_suggest":
        from services.premium_video.content_studio_suggest import run_studio_suggest

        result = run_studio_suggest(job, user_phrase=str(params.get("user_intent") or ""))
        return {
            **result,
            "notes": [result["studio_suggest"].get("summary") or "已生成内容工作室建议"],
            "error": "",
            "stage": job.stage,
        }
    elif skill in production_skills:
        notes.extend(run_production(session, job, [action]))
    elif skill in {
        "set_transition",
        "set_look",
        "set_hold",
        "set_shine",
        "pop_number",
        "set_captions",
        "set_caption_plate",
        "set_template",
    }:
        from services.premium_video.skills import apply_effect_actions

        notes.extend(apply_effect_actions(job, [action]))
        session.add(job)
        if notes and any(token in notes[-1] for token in ("只能", "没有", "不是")):
            session.flush()
            return {"ok": False, "error": notes[-1], "notes": notes, "stage": job.stage, "error_text": notes[-1]}
    else:
        return {"ok": False, "error": f"未知技能：{skill}"}

    session.flush()
    return {"ok": True, "notes": notes, "stage": job.stage, "error": job.error or ""}
