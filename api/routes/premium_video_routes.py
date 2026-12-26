"""HTTP API for premium video jobs."""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from services.premium_video.dsh_runner import run_director
from services.premium_video import (
    remake, remake_library, remake_media, remake_production, remake_release, remake_storyboard, remake_styles, remake_writing,
)
from services.premium_video.cutaway_assets import asset_path, import_asset
from services.premium_video.cutaways import CutawayEdit, editor_rows, save_edit
from services.premium_video.image_analysis import production_analyze
from services.premium_video.jobs import (
    agree, is_standard_work, list_finished, open_or_create_with_status, production_mode_for_job,
    touch, update_materials,
)
from services.premium_video.reference import ReferenceChoice, VideoStyle, effective_style
from services.premium_video.video_review import Window, review
from services.premium_video.video_recipes import (
    NewRecipe, RecipeChoice, RecipeSettings, RecipeSource, list_recipes, preview_source, resolve_reference,
    retire, save_recipe, WorkPreviewChanged,
)
from services.premium_video.plan import DEFAULT_PRODUCTION_MODE, DIGITAL_HUMAN_NEWS_MODE, REMAKE_MODE
from services.premium_video.plan import validate_plan
from services.premium_video.skills import run_production
from services.premium_video.turns import handle_text, select_profile
from src.db.models.ingestion import IngestedArticle
from src.db.models.premium_video import PresenterProfile, PremiumVideoJob, PremiumVideoMessage

router = APIRouter(prefix="/api/premium-videos", tags=["精品视频"])

_BUSY: set[str] = set()
_WRITING: set[str] = set()
_WRITE_LOCK = Lock()


def job_is_busy(job_id: str) -> bool:
    return job_id in _BUSY


@contextmanager
def busy(job_id: str, *, director: bool = True):
    # Reserve before loading the job. Only a director turn may use the director bridge.
    with _WRITE_LOCK:
        if job_id in _WRITING or job_is_busy(job_id):
            raise HTTPException(status_code=409, detail="这一步还在进行，请稍后再试")
        _WRITING.add(job_id)
        if director:
            _BUSY.add(job_id)
    try:
        yield
    finally:
        with _WRITE_LOCK:
            _BUSY.discard(job_id)
            _WRITING.discard(job_id)


def _reserve_edit(job_id: str):
    # Resolve before get_db so the transaction commits before releasing the reservation.
    with busy(job_id, director=False):
        yield


def _reserve_turn(job_id: str):
    with busy(job_id):
        yield


class CreateJob(BaseModel):
    article_id: str
    reference: ReferenceChoice | RecipeChoice | None = None
    production_mode: Literal["narrated_cut", "digital_human_news"] = DEFAULT_PRODUCTION_MODE


class UserText(BaseModel):
    text: str
    plan_only: bool = False


class LineLock(BaseModel):
    line_id: str
    locked: bool


class DshInvoke(BaseModel):
    skill: str
    params: dict = {}


class ProfileChoice(BaseModel):
    profile_id: str = ""


class PlanBody(BaseModel):
    profile_id: str = ""
    lines: list[dict]
    title_lines: list[str] | None = None
    template_id: str | None = None
    production_mode: Literal["narrated_cut", "digital_human_news"] | None = None


class ModeBody(BaseModel):
    mode: str


class OpenPathBody(BaseModel):
    path: str
    reveal: bool = False


def get_db():
    from src.db.engine import get_session_factory

    db = get_session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _plan_json_for_client(raw: str | None) -> str:
    from services.premium_video.text_encoding import repair_plan_text

    try:
        plan = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return raw or "{}"
    if not isinstance(plan, dict):
        return raw or "{}"
    return json.dumps(repair_plan_text(plan), ensure_ascii=False)


def _job_payload(job: PremiumVideoJob) -> dict:
    return {
        "id": job.id,
        "story_id": job.story_id,
        "entry_article_id": job.entry_article_id,
        "stage": job.stage,
        "status": job.status,
        "plan_json": _plan_json_for_client(job.plan_json),
        "profile_id": job.profile_id,
        "materials_json": job.materials_json,
        "timeline_json": job.timeline_json,
        "video_path": job.video_path,
        "qa_json": job.qa_json,
        "error": job.error,
        "mode": job.mode or "execute",
        "production_mode": production_mode_for_job(job),
        "created_at": job.created_at.isoformat() if job.created_at else "",
    }


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def agree_enabled(db, job: PremiumVideoJob) -> bool:
    if production_mode_for_job(job) == REMAKE_MODE:
        return False
    plan = _load(job.plan_json)
    materials = _load(job.materials_json)
    from services.premium_video.profiles import split_passed_profiles

    avatar_ids, voice_ids = split_passed_profiles(db)
    loaded = {
        row["id"]: row.get("text") or ""
        for row in materials.get("articles") or []
        if isinstance(row, dict) and row.get("loaded")
    }
    errors = validate_plan(
        plan,
        loaded_article_text=loaded,
        image_ids={row["id"] for row in materials.get("images") or [] if isinstance(row, dict) and row.get("id")},
        passed_profile_ids=avatar_ids,
        voice_only_profile_ids=voice_ids,
    )
    return not any("试听已通过" in item for item in errors)


def _active_job(db, story_id: str | None, article_id: str | None) -> PremiumVideoJob | None:
    query = db.query(PremiumVideoJob).filter(PremiumVideoJob.status == "active")
    if story_id:
        query = query.filter(PremiumVideoJob.story_id == story_id)
    elif article_id:
        query = query.filter(PremiumVideoJob.entry_article_id == article_id, PremiumVideoJob.story_id.is_(None))
    else:
        return None
    return next((row for row in query.order_by(PremiumVideoJob.created_at.desc()) if is_standard_work(row)), None)


@router.post("")
def create_job(payload: CreateJob, db=Depends(get_db)):
    article = db.get(IngestedArticle, payload.article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="稿件不存在")
    try:
        reference = resolve_reference(db, payload.reference)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    job, created = open_or_create_with_status(db, article.id, payload.production_mode, reference=reference)
    job_id = job.id
    if created:
        db.commit()
    return {
        "job_id": job_id,
        "created": created,
        "production_mode": payload.production_mode,
    }


def _article_only(job):
    if production_mode_for_job(job) == REMAKE_MODE:
        raise HTTPException(status_code=409, detail="请在复刻工作台编辑或制作此作品")


def _remake_job(db, job_id: str, *, edit=False):
    job = _editable_work(db, job_id) if edit else db.get(PremiumVideoJob, job_id)
    if not job or production_mode_for_job(job) != REMAKE_MODE:
        raise HTTPException(status_code=404, detail="复刻作品不存在")
    return job


@router.post("/remakes")
def new_remake(payload: remake.CreateRemake, db=Depends(get_db)):
    try:
        job = remake.create(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"job_id": job.id, "production_mode": REMAKE_MODE}


@router.post("/{job_id}/remake/duplicate", dependencies=[Depends(_reserve_edit)])
def duplicate_remake(job_id: str, payload: remake.Version, db=Depends(get_db)):
    from services.premium_video.remake_versions import duplicate

    job = _remake_job(db, job_id)
    try:
        return {"job_id": duplicate(db, job, payload.version)}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(409, "复制素材失败，请检查磁盘空间和文件权限") from exc


@router.put("/{job_id}/remake", dependencies=[Depends(_reserve_edit)])
def put_remake(job_id: str, payload: remake.Edit, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    try:
        remake.save(db, job, payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return remake.state(job)


@router.post("/{job_id}/remake/undo", dependencies=[Depends(_reserve_edit)])
def undo_remake(job_id: str, payload: remake.Version, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    try:
        remake.rollback(db, job, payload.version)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return remake.state(job)


@router.put("/{job_id}/remake/rights", dependencies=[Depends(_reserve_edit)])
def put_remake_rights(job_id: str, payload: remake_media.Scope, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    try:
        remake_media.change_scope(job, payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return remake.state(job)


@router.post("/{job_id}/remake/inspect", dependencies=[Depends(_reserve_edit)])
def inspect_remake_interval(job_id: str, payload: remake_media.Inspection, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    try:
        return remake_media.inspect_interval(job, payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{job_id}/remake/extract", dependencies=[Depends(_reserve_edit)])
def extract_remake_asset(job_id: str, payload: remake_media.Extraction, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    try:
        asset = remake_media.extract(job, payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _save_asset(db, job, asset)


@router.post("/{job_id}/remake/images", dependencies=[Depends(_reserve_edit)])
def search_remake_images(job_id: str, payload: remake_media.ImageQuery, db=Depends(get_db)):
    from services.premium_video.image_library import search_and_attach

    job = _remake_job(db, job_id, edit=True)
    pack = _load(job.materials_json)
    try:
        hits, note = search_and_attach(db, pack, payload.query)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    update_materials(job, pack)
    touch(job)
    return {"items": hits, "note": note}


@contextmanager
def _library_errors():
    try:
        yield
    except LookupError as exc:
        raise HTTPException(404, "素材已移出，请重新选择") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(409, "素材读写失败，请检查文件和磁盘空间") from exc


@router.post("/{job_id}/remake/storyboard")
def suggest_remake_visuals(job_id: str, payload: remake_storyboard.Request, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    with _library_errors():
        return remake_storyboard.suggest(db, job, payload)


@router.post("/{job_id}/remake/storyboard/apply", dependencies=[Depends(_reserve_edit)])
def apply_remake_visuals(job_id: str, payload: remake_storyboard.Apply, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    with _library_errors():
        return remake_storyboard.apply(db, job, payload)


@router.post("/{job_id}/remake/library", dependencies=[Depends(_reserve_edit)])
def share_remake_media(job_id: str, payload: remake_library.Share, db=Depends(get_db)):
    job = _remake_job(db, job_id)
    with _library_errors():
        return {"item": remake_library.share(db, job, payload)}


@router.post("/{job_id}/remake/library/search")
def search_remake_library(job_id: str, payload: remake_library.Query, db=Depends(get_db)):
    _remake_job(db, job_id)
    return remake_library.search(db, payload)


@router.get("/{job_id}/remake/library/{key}")
def preview_library_item(job_id: str, key: str, db=Depends(get_db)):
    _remake_job(db, job_id)
    with _library_errors():
        _, item, path = remake_library.get_item(db, key)
        return FileResponse(path, media_type="video/mp4" if item["kind"] == "video" else "image/png",
                            headers={"Cache-Control": "no-store"})


@router.post("/{job_id}/remake/library/{key}/use", dependencies=[Depends(_reserve_edit)])
def use_library_item(job_id: str, key: str, payload: remake.Version, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    with _library_errors():
        return _save_asset(db, job, remake_library.use(db, job, key, payload.version))


@router.delete("/{job_id}/remake/library/{key}", dependencies=[Depends(_reserve_edit)])
def remove_library_item(job_id: str, key: str, db=Depends(get_db)):
    _remake_job(db, job_id)
    with _library_errors():
        record, _, path = remake_library.get_item(db, key, verify=False)
        db.delete(record)
        db.flush()
        path.unlink(missing_ok=True)
        db.commit()
    return {"ok": True}


@router.get("/{job_id}/remake/styles")
def list_remake_styles(job_id: str, account_id: str = "", db=Depends(get_db)):
    _remake_job(db, job_id)
    try:
        return remake_styles.catalog(db, account_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/{job_id}/remake/styles")
def save_remake_style(job_id: str, payload: remake_styles.Style, db=Depends(get_db)):
    _remake_job(db, job_id, edit=True)
    try:
        return {"style": remake_styles.save(db, payload)}
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/{job_id}/remake/styles/analyze")
def suggest_personal_style(job_id: str, payload: remake_styles.Examples, db=Depends(get_db)):
    _remake_job(db, job_id, edit=True)
    try:
        return remake_styles.analyze(db, payload)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/{job_id}/remake/writing")
def remake_writing_choices(job_id: str, db=Depends(get_db)):
    _remake_job(db, job_id)
    return remake_writing.choices(db)


@router.post("/{job_id}/remake/brief")
def remake_brief(job_id: str, payload: remake_writing.Request, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    try:
        return remake_writing.brief(db, job, payload)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/{job_id}/remake/suggest", dependencies=[Depends(_reserve_edit)])
def propose_remake(job_id: str, payload: remake_writing.Request, db=Depends(get_db)):
    job = _remake_job(db, job_id, edit=True)
    try:
        return remake_writing.suggest(db, job, payload)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/{job_id}/remake/preview/{key}")
def remake_preview(job_id: str, key: str, db=Depends(get_db)):
    job = _remake_job(db, job_id)
    try:
        path = remake_production.preview_file(job, key)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "no-store"})


@router.post("/{job_id}/remake/produce", dependencies=[Depends(_reserve_edit)])
def produce_remake(job_id: str, payload: remake_production.Production, db=Depends(get_db)):
    import subprocess

    job = _remake_job(db, job_id, edit=True)
    try:
        remake_production.produce(db, job, payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        # A successful narration or continuous avatar is durable even when a later stage fails.
        job.error = str(exc)[:500]
        db.commit()
        raise HTTPException(status_code=400, detail=job.error) from exc
    return {"stage": job.stage, "status": job.status, "remake": remake.state(job)}


@router.get("/{job_id}/remake/compare")
def compare_remake_editions(job_id: str, window: Window = "latest", db=Depends(get_db)):
    from services.premium_video.remake_compare import compare

    return compare(db, _remake_job(db, job_id), window)


@router.get("/{job_id}/remake/accounts")
def remake_accounts(job_id: str, db=Depends(get_db)):
    from services.premium_video.publish_task import account_options

    _remake_job(db, job_id)
    return {"accounts": account_options(db)}


@router.post("/{job_id}/remake/publish", dependencies=[Depends(_reserve_edit)])
def publish_remake(job_id: str, payload: remake_release.Publish, db=Depends(get_db)):
    from services.premium_video.publish_task import create_publish_task

    job = _remake_job(db, job_id)
    result = create_publish_task(db, job, payload.model_dump())
    if not result.get("ok") or not result.get("jobs"):
        raise HTTPException(409, result["note"].removeprefix("技能没有完成："))
    return result


@router.get("/{job_id}/remake/source")
def remake_source(job_id: str, db=Depends(get_db)):
    job = _remake_job(db, job_id)
    try:
        path = remake.source_path(_load(job.materials_json)["remake"], job_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return FileResponse(path, headers={"Cache-Control": "no-store"})


@router.post("/{job_id}/remake/source", dependencies=[Depends(_reserve_edit)])
def relocate_source(job_id: str, file: UploadFile, db=Depends(get_db)):
    job = _remake_job(db, job_id)
    try:
        remake_media.relink(job, file.file)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


@router.get("/video-recipes")
def get_recipes(db=Depends(get_db)):
    return {"items": list_recipes(db)}


@router.get("/video-recipes/{key}/review")
def review_recipe(key: str, window: Window = "latest", db=Depends(get_db)):
    from src.db.models.premium_video import VideoRecipeVersion

    version = db.get(VideoRecipeVersion, key)
    if version is None:
        raise HTTPException(status_code=404, detail="打法不存在")
    return review(db, window, series_id=version.series_id)


@router.get("/{job_id}/review")
def review_video(job_id: str, window: Window = "latest", db=Depends(get_db)):
    if db.get(PremiumVideoJob, job_id) is None:
        raise HTTPException(status_code=404, detail="作品不存在")
    return review(db, window, work_id=job_id)


@router.post("/video-recipes/preview")
def preview_recipe(payload: RecipeSource, db=Depends(get_db)):
    try:
        return preview_source(db, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/video-recipes")
def post_recipe(payload: NewRecipe, db=Depends(get_db)):
    try:
        if payload.work_id:
            with busy(payload.work_id, director=False):
                result = save_recipe(db, payload)
                db.commit()
                return result
        return save_recipe(db, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except WorkPreviewChanged as exc:
        raise HTTPException(status_code=409, detail={"code": "work_preview_changed", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/video-recipes/{key}")
def put_recipe(key: str, payload: RecipeSettings, db=Depends(get_db)):
    try:
        return save_recipe(db, payload, previous=key)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/video-recipes/{key}")
def delete_recipe(key: str, db=Depends(get_db)):
    try:
        retire(db, key)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@router.put("/{job_id}/reference", dependencies=[Depends(_reserve_edit)])
def set_reference(job_id: str, payload: ReferenceChoice | RecipeChoice, db=Depends(get_db)):
    try:
        reference = resolve_reference(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _change_reference(db, job_id, reference)


@router.delete("/{job_id}/reference", dependencies=[Depends(_reserve_edit)])
def detach_reference(job_id: str, db=Depends(get_db)):
    return _change_reference(db, job_id, None)


def _editable_work(db, job_id: str):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    retry = job.status == "qa_failed" and production_mode_for_job(job) == REMAKE_MODE
    if job_is_busy(job_id) or (job.status != "active" and not retry):
        raise HTTPException(status_code=409, detail="仅可修改空闲的创作中作品")
    return job


@router.put("/{job_id}/video-style", dependencies=[Depends(_reserve_edit)])
def put_video_style(job_id: str, payload: VideoStyle, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="作品不存在")
    _article_only(job)
    if job.status not in {"active", "ready", "qa_failed"}:
        raise HTTPException(status_code=409, detail="该作品不可修改")
    pack = _load(job.materials_json)
    style = payload.model_dump()
    if effective_style(pack) != style:
        pack["video_style"] = style
        update_materials(job, pack)
        job.error = ""
        touch(job)
        db.commit()
    return {"ok": True}


@router.put("/{job_id}/cutaways", dependencies=[Depends(_reserve_edit)])
def put_cutaways(job_id: str, payload: CutawayEdit, db=Depends(get_db)):
    job = _editable_work(db, job_id)
    _article_only(job)
    try:
        save_edit(job, payload)
    except LookupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    touch(job)
    db.commit()
    return {"ok": True}


@router.post("/{job_id}/cutaway-assets", dependencies=[Depends(_reserve_edit)])
def upload_cutaway_asset(job_id: str, file: UploadFile, db=Depends(get_db)):
    job = _editable_work(db, job_id)
    try:
        asset = import_asset(job_id, file.filename or "", file.file)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _save_asset(db, job, asset)


def _save_asset(db, job, asset):
    job_id = job.id
    try:
        pack = _load(job.materials_json)
        if pack.get("remake") and not asset.get("sha256"):
            asset["sha256"] = remake.file_digest(asset_path(job_id, asset))
        pack.setdefault("cutaway_assets", []).append(asset)
        update_materials(job, pack)
        touch(job)
        db.commit()
    except Exception:
        asset_path(job_id, asset).unlink(missing_ok=True)
        raise
    return {"asset": asset}


def _cutaway_asset(pack: dict, asset_id: str) -> dict:
    for row in pack.get("cutaway_assets") or []:
        if row.get("id") == asset_id:
            return row
    raise HTTPException(status_code=404, detail="素材不在当前作品中")


@router.get("/{job_id}/cutaway-assets/{asset_id}")
def preview_cutaway_asset(job_id: str, asset_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    pack = _load(job.materials_json)
    asset = _cutaway_asset(pack, asset_id)
    if pack.get("remake"):
        issue = remake_media.asset_issue(job_id, pack, asset)
        if issue:
            raise HTTPException(status_code=409, detail=issue)
    path = asset_path(job_id, asset)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="素材文件已丢失，请重新上传")
    return FileResponse(path, media_type="video/mp4" if asset["kind"] == "video" else "image/png")


@router.delete("/{job_id}/cutaway-assets/{asset_id}", dependencies=[Depends(_reserve_edit)])
def delete_cutaway_asset(job_id: str, asset_id: str, db=Depends(get_db)):
    job = _editable_work(db, job_id)
    pack = _load(job.materials_json)
    asset = _cutaway_asset(pack, asset_id)
    if any(shot.get("asset_id") == asset_id for track in (pack.get("cutaways") or {}).values()
           for shot in track["shots"]):
        raise HTTPException(status_code=409, detail="素材仍在使用，请先替换对应镜头")
    if any(shot.get("asset_id") == asset_id for edit in pack.get("remake_history", [])
           for part in edit["lines"] for shot in part["shots"]):
        raise HTTPException(409, "撤销记录仍在使用此素材")
    pack["cutaway_assets"].remove(asset)
    update_materials(job, pack)
    touch(job)
    db.commit()
    asset_path(job_id, asset).unlink(missing_ok=True)
    return {"ok": True}


@router.put("/{job_id}/line-lock", dependencies=[Depends(_reserve_edit)])
def set_line_lock(job_id: str, payload: LineLock, db=Depends(get_db)):
    job = _editable_work(db, job_id)
    _article_only(job)
    lines = _load(job.plan_json).get("lines") or []
    if not payload.line_id or sum(str(row.get("id")) == payload.line_id for row in lines) != 1:
        raise HTTPException(status_code=409, detail="当前句子已变更，请刷新后再试")
    pack = _load(job.materials_json)
    locked = set(pack.get("locked_line_ids") or [])
    if payload.locked:
        locked.add(payload.line_id)
    else:
        locked.discard(payload.line_id)
    pack["locked_line_ids"] = sorted(locked)
    update_materials(job, pack)
    touch(job)
    db.commit()
    return {"locked_line_ids": pack["locked_line_ids"]}


def _change_reference(db, job_id: str, reference: dict | None):
    job = _editable_work(db, job_id)
    _article_only(job)
    pack = _load(job.materials_json)
    if reference:
        pack["reference"] = reference
        if reference.get("video_style"):
            pack.pop("video_style", None)
    else:
        pack.pop("reference", None)
    update_materials(job, pack)
    touch(job)
    db.commit()
    return {"job_id": job_id}


@router.get("")
def list_jobs(story_id: str = "", db=Depends(get_db)):
    rows = list_finished(db, story_id) if story_id else []
    active = _active_job(db, story_id, None) if story_id else None
    return {
        "jobs": [_job_payload(row) for row in rows],
        "active_job_id": active.id if active is not None else "",
    }


@router.get("/works")
def get_works(db=Depends(get_db)):
    from services.premium_video.jobs import list_agent_works

    return {"works": list_agent_works(db)}


class UserSkillBody(BaseModel):
    name: str
    body: str


@router.get("/agent-skills")
def get_agent_skills():
    from services.premium_video.user_skills import list_user_skills

    return {"skills": list_user_skills()}


@router.post("/agent-skills")
def post_agent_skill(payload: UserSkillBody):
    from services.premium_video.user_skills import save_user_skill

    try:
        return save_user_skill(payload.name, payload.body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/agent-skills/{slug}")
def remove_agent_skill(slug: str):
    from services.premium_video.user_skills import delete_user_skill

    try:
        delete_user_skill(slug)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@router.put("/{job_id}/plan", dependencies=[Depends(_reserve_edit)])
def put_plan(job_id: str, payload: PlanBody, db=Depends(get_db)):
    from services.premium_video.jobs import save_plan

    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    _article_only(job)
    if payload.production_mode and payload.production_mode != production_mode_for_job(job):
        raise HTTPException(status_code=400, detail="不能在已有任务里切换生产模式，请从候选库新建对应模式的任务。")
    errors = save_plan(
        db,
        job,
        payload.lines,
        payload.profile_id,
        payload.template_id,
        payload.title_lines,
    )
    if errors:
        raise HTTPException(status_code=400, detail="；".join(errors))
    return {"plan_json": _plan_json_for_client(job.plan_json), "agree_enabled": agree_enabled(db, job)}


@router.post("/{job_id}/mode", dependencies=[Depends(_reserve_edit)])
def post_mode(job_id: str, payload: ModeBody, db=Depends(get_db)):
    from services.premium_video.jobs import touch

    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if payload.mode not in {"plan", "execute"}:
        raise HTTPException(status_code=400, detail="模式只能是计划或执行")
    job.mode = payload.mode
    touch(job)
    return {"mode": job.mode, "agree_enabled": agree_enabled(db, job)}


@router.get("/{job_id}/director-prompt")
def get_director_prompt(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    from services.premium_video.skills import CATALOG
    from services.premium_video.dsh_profile import native_tools_available, resolve_director_profile
    from services.premium_video.turns import director_system_prompt

    return {
        "system_prompt": director_system_prompt(),
        "dsh_profile": resolve_director_profile(),
        "native_tools": native_tools_available(),
        "skills_catalog": CATALOG,
        "note": "DSH 通过 DSH_SYSTEM_PROMPT 注入 system_prompt；工作区里还有 schema.md 与 skills/*.md 副本。",
    }


def _persist_plan_encoding(job: PremiumVideoJob, db) -> None:
    from services.premium_video.text_encoding import repair_plan_text

    # Re-serializing whitespace or Unicode escapes must not re-plan a finished legacy cut.
    plan = _load(job.plan_json)
    fixed = repair_plan_text(plan)
    if fixed != plan:
        from services.premium_video.jobs import update_plan

        update_plan(job, fixed)
        db.add(job)
        db.commit()
        db.refresh(job)


@router.get("/{job_id}")
def get_job(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if production_mode_for_job(job) != REMAKE_MODE:
        _persist_plan_encoding(job, db)
    messages = (
        db.query(PremiumVideoMessage)
        .filter_by(job_id=job.id)
        .order_by(PremiumVideoMessage.created_at.asc())
        .all()
    )
    passed = (
        db.query(PresenterProfile)
        .filter_by(test_status="passed")
        .order_by(PresenterProfile.created_at.desc())
        .all()
    )
    from services.premium_video.qa import publish_cut

    ready = publish_cut(job)
    payload = _job_payload(job)
    if payload["production_mode"] == REMAKE_MODE:
        payload["remake"] = remake.state(job)
        # The remake editor already receives its own validated timeline and shot list.
        payload["cutaway_editor"] = []
    else:
        payload["cutaway_editor"] = editor_rows(job)
    payload["video_url"] = f"/api/premium-videos/{job.id}/video" if ready else ""
    plan = _load(job.plan_json)
    from services.premium_video.cover_brief import sync_content_studio
    from services.premium_video.publish_copy import publish_copy_for_client

    payload["publish_copy"] = publish_copy_for_client(plan)
    stored_studio = plan.get("content_studio")
    if isinstance(stored_studio, dict) and stored_studio.get("title_suggestions"):
        payload["content_studio"] = stored_studio
    else:
        payload["content_studio"] = sync_content_studio(plan, str(job.id), persist=False)
    return {
        "job": payload,
        "agree_enabled": agree_enabled(db, job),
        "profiles": [
            {
                "id": row.id,
                "name": row.name or "未命名方案",
                "voice_only": row.avatar_kind == "none",
            }
            for row in passed
        ],
        "messages": [
            {"id": row.id, "role": row.role, "stage": row.stage, "body": row.body, "card_json": row.card_json}
            for row in messages
        ],
    }


def _referenced_image_ids(job: PremiumVideoJob) -> set[str]:
    materials = _load(job.materials_json)
    plan = _load(job.plan_json)
    ids = {
        str(row.get("id"))
        for row in materials.get("images") or []
        if isinstance(row, dict) and row.get("id")
    }
    for line in plan.get("lines") or []:
        visual = line.get("visual") if isinstance(line, dict) else None
        if isinstance(visual, dict) and visual.get("image_id"):
            ids.add(str(visual["image_id"]))
    return ids


@router.get("/{job_id}/images/{image_id}")
def get_plan_image(job_id: str, image_id: str, db=Depends(get_db)):
    from services.premium_video.render_props import preferred_image_path, resolve_image_path

    job = db.get(PremiumVideoJob, job_id)
    if job is None or image_id not in _referenced_image_ids(job):
        raise HTTPException(status_code=404, detail="配图不存在")
    image = next((row for row in _load(job.materials_json).get("images") or []
                  if isinstance(row, dict) and str(row.get("id") or "") == image_id), {})
    path = resolve_image_path(db, image_id, preferred_image_path(image))
    if not path:
        raise HTTPException(status_code=404, detail="配图文件不在了")
    suffix = Path(path).suffix.lower()
    media = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
    }.get(suffix, "application/octet-stream")
    return FileResponse(path, media_type=media)


_LINE_MEDIA = {
    "audio": "audio_path",
    "avatar": "avatar_path",
}
_LINE_TYPES = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}


def _timeline_line(job: PremiumVideoJob, line_id: str) -> dict | None:
    for line in _load(job.timeline_json).get("lines") or []:
        if isinstance(line, dict) and str(line.get("id") or "") == line_id:
            return line
    return None


@router.get("/{job_id}/lines/{line_id}/{kind}")
def get_line_media(job_id: str, line_id: str, kind: str, db=Depends(get_db)):
    field = _LINE_MEDIA.get(kind)
    if field is None:
        raise HTTPException(status_code=404, detail="没有这种产物")
    job = db.get(PremiumVideoJob, job_id)
    line = _timeline_line(job, line_id) if job is not None else None
    raw = str((line or {}).get(field) or "").strip()
    path = Path(raw) if raw else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="这一句还没有文件")
    media = _LINE_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media)


@router.get("/{job_id}/video")
def get_video(job_id: str, db=Depends(get_db)):
    from services.premium_video.qa import publish_cut

    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    ready = publish_cut(job)
    if ready is None:
        raise HTTPException(status_code=404, detail="成片还没有生成")
    return FileResponse(ready, media_type="video/mp4", filename=f"{job.id}.mp4")


@router.get("/{job_id}/avatar")
def get_continuous_avatar(job_id: str, db=Depends(get_db)):
    from src.utils.paths import resolve_local_asset_path

    job = db.get(PremiumVideoJob, job_id)
    if job is None or production_mode_for_job(job) != DIGITAL_HUMAN_NEWS_MODE:
        raise HTTPException(status_code=404, detail="任务没有全片数字人视频")
    avatar = _load(job.timeline_json).get("avatar")
    path = resolve_local_asset_path(avatar.get("path")) if isinstance(avatar, dict) else None
    if path is None:
        raise HTTPException(status_code=404, detail="全片数字人还没有生成")
    return FileResponse(path, media_type="video/mp4")


@router.post("/{job_id}/open-path")
def open_conversation_path(job_id: str, payload: OpenPathBody, db=Depends(get_db)):
    from services.premium_video.open_path import OpenPathError, launch_conversation_path, resolve_conversation_path

    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    try:
        target = resolve_conversation_path(job_id, payload.path)
        launch_conversation_path(target, reveal=payload.reveal)
    except OpenPathError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    return {"ok": True}


@router.post("/{job_id}/dsh-invoke")
def dsh_invoke_skill(
    job_id: str,
    payload: DshInvoke,
    db=Depends(get_db),
    x_premium_dsh_token: str = Header(default="", alias="X-Premium-Dsh-Token"),
):
    """Loopback endpoint for ainews-premium DSH tools (active director turn only)."""
    from services.premium_video.dsh_bridge import active_workspace, invoke_skill_action, verify_bridge_token

    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    workspace = active_workspace(job_id)
    if workspace is None:
        raise HTTPException(status_code=409, detail="导演工作区未激活")
    if not verify_bridge_token(workspace, x_premium_dsh_token):
        raise HTTPException(status_code=403, detail="token 无效")
    if not job_is_busy(job.id):
        raise HTTPException(status_code=409, detail="仅在本轮导演运行期间可调用")
    try:
        result = invoke_skill_action(
            db,
            job,
            skill=(payload.skill or "").strip(),
            params=payload.params or {},
            analyze=production_analyze,
        )
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return result


@router.get("/{job_id}/activity")
def get_activity(job_id: str):
    from services.premium_video.activity import activity_label, activity_steps, session_log_tail

    if not job_is_busy(job_id):
        return {"busy": False, "label": "", "steps": []}
    log_text = session_log_tail(job_id)
    label = activity_label(log_text) or "正在思考"
    return {"busy": True, "label": label, "steps": activity_steps(log_text)}


@router.post("/{job_id}/messages", dependencies=[Depends(_reserve_turn)])
def post_message(job_id: str, payload: UserText, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    _article_only(job)
    message = handle_text(
        db,
        job,
        payload.text,
        plan_only=payload.plan_only,
        runner=run_director,
        analyze=production_analyze,
        produce=run_production,
    )
    return {"message": {"role": message.role, "body": message.body, "stage": message.stage}}


@router.post("/{job_id}/profile", dependencies=[Depends(_reserve_edit)])
def post_profile(job_id: str, payload: ProfileChoice, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    _article_only(job)
    if job_is_busy(job.id):
        raise HTTPException(status_code=409, detail="这一步还在进行")
    try:
        message = select_profile(db, job, payload.profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "profile_id": job.profile_id or "",
        "agree_enabled": agree_enabled(db, job),
        "message": {"role": message.role, "body": message.body, "card_json": message.card_json},
    }


@router.post("/{job_id}/agree", dependencies=[Depends(_reserve_turn)])
def post_agree(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    _article_only(job)
    previous = job.stage
    agree(db, job)
    from services.premium_video.advance import advance_after_agree

    notice = advance_after_agree(db, job, previous)
    return {
        "stage": job.stage,
        "status": job.status,
        "error": job.error,
        "notice": notice,
        "agree_enabled": agree_enabled(db, job),
    }


class PublishCopyGenerateBody(BaseModel):
    llm: bool = False


@router.get("/{job_id}/content-studio")
def get_content_studio(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    plan = _load(job.plan_json)
    from services.premium_video.cover_brief import sync_content_studio

    studio = sync_content_studio(plan, str(job.id), persist=True)
    plan["content_studio"] = studio
    from services.premium_video.content_studio_suggest import run_studio_suggest

    suggest = run_studio_suggest(job).get("studio_suggest") or {}
    studio["suggestions"] = suggest
    plan["content_studio"] = studio
    from services.premium_video.jobs import update_plan

    update_plan(job, plan)
    db.add(job)
    db.commit()
    db.refresh(job)
    return {"content_studio": studio, "plan_json": _plan_json_for_client(job.plan_json)}


@router.get("/{job_id}/publish-copy")
def get_publish_copy(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    from services.premium_video.publish_copy import sync_publish_copy

    payload = sync_publish_copy(db, job, persist=False, llm=False)
    return {"publish_copy": payload}


@router.post("/{job_id}/publish-copy/generate", dependencies=[Depends(_reserve_edit)])
def post_publish_copy_generate(job_id: str, payload: PublishCopyGenerateBody, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    from services.premium_video.publish_copy import sync_publish_copy

    result = sync_publish_copy(db, job, persist=True, llm=bool(payload.llm))
    db.commit()
    db.refresh(job)
    return {"publish_copy": result, "plan_json": _plan_json_for_client(job.plan_json)}


@router.delete("/{job_id}", dependencies=[Depends(_reserve_edit)])
def delete_job_route(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    from services.premium_video.cleanup import delete_job

    delete_job(db, job)
    return {"ok": True}


@router.post("/{job_id}/abandon", dependencies=[Depends(_reserve_edit)])
def post_abandon(job_id: str, db=Depends(get_db)):
    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job.status == "active":
        job.status = "abandoned"
    return {"status": job.status}
