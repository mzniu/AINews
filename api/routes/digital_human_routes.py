"""Digital human video generation API routes."""

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from loguru import logger

from services.digital_human_service import digital_human_service


router = APIRouter(prefix="/api/digital-human", tags=["数字人"])


class DigitalHumanGenerateRequest(BaseModel):
    avatar_video: str = Field(..., description="Uploaded avatar video path or /data URL")
    audio_file: str = Field(..., description="Uploaded audio path or /data URL")
    mode: Literal["fast", "ai"] = Field(default="fast", description="Generation mode")
    engine: Literal["auto", "echomimic", "musetalk", "wav2lip"] = Field(default="auto", description="Lip-sync engine")
    use_super_resolution: bool = Field(default=False, description="Reserved for lip-sync engines")
    use_action_generalization: bool = Field(default=False, description="Reserved for lip-sync engines")
    batch_size: int = Field(default=4, ge=1, le=32)


@router.get("/avatars")
async def list_avatars():
    """List uploaded avatar videos and optional MetaHuman reference assets."""
    try:
        return {"success": True, "avatars": digital_human_service.list_avatars()}
    except Exception as exc:
        logger.error(f"列出数字人形象失败: {exc}")
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/audio")
async def list_audio():
    """List uploaded audio files available for driving."""
    try:
        return {"success": True, "audio": digital_human_service.list_audio()}
    except Exception as exc:
        logger.error(f"列出数字人音频失败: {exc}")
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/upload-avatar")
async def upload_avatar(file: UploadFile = File(...)):
    """Upload the source video used as the digital human avatar."""
    result = await digital_human_service.save_upload(file, "avatar")
    return {"success": True, "message": "形象视频上传成功", "file": result}


@router.post("/upload-audio")
async def upload_audio(file: UploadFile = File(...)):
    """Upload the driving audio for digital human generation."""
    result = await digital_human_service.save_upload(file, "audio")
    return {"success": True, "message": "驱动音频上传成功", "file": result}


@router.post("/generate")
async def generate_digital_human(request: DigitalHumanGenerateRequest):
    """Start a digital human generation task."""
    try:
        task = await digital_human_service.create_task(
            avatar_video=request.avatar_video,
            audio_file=request.audio_file,
            mode=request.mode,
            engine=request.engine,
            use_super_resolution=request.use_super_resolution,
            use_action_generalization=request.use_action_generalization,
            batch_size=request.batch_size,
        )
        return {"success": True, "message": "任务已创建", "task": task}
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        logger.exception("创建数字人生成任务失败")
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/generate-form")
async def generate_digital_human_form(
    avatar_video: str = Form(...),
    audio_file: str = Form(...),
    mode: Literal["fast", "ai"] = Form("fast"),
    engine: Literal["auto", "echomimic", "musetalk", "wav2lip"] = Form("auto"),
    use_super_resolution: bool = Form(False),
    use_action_generalization: bool = Form(False),
    batch_size: int = Form(4),
):
    """Form-compatible generation endpoint for plain HTML clients."""
    request = DigitalHumanGenerateRequest(
        avatar_video=avatar_video,
        audio_file=audio_file,
        mode=mode,
        engine=engine,
        use_super_resolution=use_super_resolution,
        use_action_generalization=use_action_generalization,
        batch_size=batch_size,
    )
    return await generate_digital_human(request)


@router.get("/progress/{task_id}")
async def get_progress(task_id: str):
    """Get generation progress for a digital human task."""
    return {"success": True, "task": digital_human_service.get_task(task_id)}


@router.get("/engine-status")
async def get_engine_status():
    """Return availability status of each lip-sync engine."""
    from services.lip_sync import lip_sync_engine_manager
    em = lip_sync_engine_manager._echomimic
    mt = lip_sync_engine_manager._musetalk
    wl = lip_sync_engine_manager._wav2lip
    em_reason = em.availability_reason()
    mt_reason = mt.availability_reason()
    wl_reason = wl.availability_reason()
    recommended = (
        "echomimic" if em_reason is None
        else "musetalk" if mt_reason is None
        else "wav2lip" if wl_reason is None
        else None
    )
    return {
        "success": True,
        "engines": {
            "echomimic": {"available": em_reason is None, "reason": em_reason},
            "musetalk": {"available": mt_reason is None, "reason": mt_reason},
            "wav2lip": {"available": wl_reason is None, "reason": wl_reason},
        },
        "recommended": recommended,
    }


def _profile_payload(profile) -> dict:
    return {
        "id": profile.id,
        "name": profile.name,
        "avatar_kind": profile.avatar_kind,
        "voice_kind": profile.voice_kind,
        "engine": profile.engine,
        "test_status": profile.test_status,
        "resolved_engine": profile.resolved_engine,
        "sample_audio_path": profile.sample_audio_path,
        "sample_video_path": profile.sample_video_path,
        "avatar_path": profile.avatar_path,
        "reference_audio_path": profile.reference_audio_path,
        "preset_voice_id": profile.preset_voice_id,
        "mode": profile.mode,
        "use_super_resolution": bool(profile.use_super_resolution),
        "use_action_generalization": bool(profile.use_action_generalization),
        "batch_size": profile.batch_size,
        "error": profile.error,
        "likeness_authorized": bool(profile.likeness_authorized),
    }


def get_profile_db():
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


@router.post("/profiles")
def create_presenter_profile(payload: dict, db=Depends(get_profile_db)):
    from services.premium_video.profiles import save_profile

    try:
        profile = save_profile(db, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, "profile": _profile_payload(profile)}


@router.get("/profiles")
def list_presenter_profiles(selectable: int = 0, db=Depends(get_profile_db)):
    from services.premium_video.profiles import list_selectable_profiles
    from src.db.models.premium_video import PresenterProfile

    if selectable:
        rows = list_selectable_profiles(db)
    else:
        rows = db.query(PresenterProfile).order_by(PresenterProfile.created_at.desc()).all()
    return {"success": True, "profiles": [_profile_payload(row) for row in rows]}


@router.patch("/profiles/{profile_id}")
def update_presenter_profile(profile_id: str, payload: dict, db=Depends(get_profile_db)):
    from services.premium_video.profiles import update_profile

    try:
        profile = update_profile(db, profile_id, payload)
    except ValueError as exc:
        missing = str(exc) == "方案不存在"
        raise HTTPException(status_code=404 if missing else 400, detail=str(exc)) from exc
    return {"success": True, "profile": _profile_payload(profile)}


@router.delete("/profiles/{profile_id}")
def delete_presenter_profile(profile_id: str, db=Depends(get_profile_db)):
    from services.premium_video.profiles import delete_profile

    try:
        delete_profile(db, profile_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"success": True}


@router.post("/profiles/{profile_id}/test")
def test_presenter_profile(profile_id: str, db=Depends(get_profile_db)):
    from services.premium_video.profiles import production_audition, run_profile_test

    try:
        synthesize, lipsync = production_audition()
        profile = run_profile_test(db, profile_id, synthesize=synthesize, lipsync=lipsync)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"试听没有开始：{exc}")
    return {
        "success": True,
        "passed": profile.test_status == "passed",
        "profile": _profile_payload(profile),
    }
