"""Model configuration API (language + vision + speech)."""
from __future__ import annotations

from typing import Any, Generator

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.schemas.model_config_models import ModelsConfigIn, ModelTestResponse, SpeechEnableIn
from services.model_config.registry import (
    load_models_config,
    merge_incoming_config,
    public_config,
    save_models_config,
    test_language_model,
    test_speech_model,
    test_vision_model,
)
from src.db.engine import get_session_factory

router = APIRouter(prefix="/api/models", tags=["模型配置"])


def get_db() -> Generator[Session, None, None]:
    factory = get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _enrich_display_names(summary: dict[str, Any]) -> dict[str, Any]:
    cfg = load_models_config(migrate_env=False)
    names: dict[tuple[str, str | None], str] = {}
    for kind in ("language", "vision", "speech"):
        for profile in (cfg.get(kind) or {}).get("profiles") or []:
            pid = profile.get("id")
            if not pid:
                continue
            names[(kind, str(pid))] = str(profile.get("display_name") or profile.get("model") or pid)
    for row in summary.get("by_model") or []:
        name = names.get((row.get("kind"), row.get("profile_id")))
        if name:
            row["display_name"] = name
    return summary


@router.get("/config")
def get_models_config():
    return {"success": True, **public_config()}


@router.put("/config")
def update_models_config(body: ModelsConfigIn):
    try:
        merged = merge_incoming_config(body.model_dump(exclude_none=True))
        save_models_config(merged)
        return {"success": True, "message": "模型配置已保存", **public_config(merged)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/test/language", response_model=ModelTestResponse)
def test_language():
    result = test_language_model()
    return ModelTestResponse(**result)


@router.post("/test/vision", response_model=ModelTestResponse)
def test_vision():
    result = test_vision_model()
    return ModelTestResponse(**result)


@router.post("/test/speech", response_model=ModelTestResponse)
def test_speech():
    result = test_speech_model()
    return ModelTestResponse(**result)


@router.get("/speech/local")
def get_local_speech():
    from services.funasr_local.install import reconcile_stale_install

    return {"success": True, **reconcile_stale_install()}


@router.post("/speech/local/install")
def install_local_speech():
    from services.funasr_local.install import start_install

    return {"success": True, **start_install()}


@router.post("/speech/local/cancel")
def cancel_local_speech():
    from services.funasr_local.install import cancel_install

    return {"success": True, **cancel_install()}


@router.post("/speech/local/enable")
def enable_local_speech(body: SpeechEnableIn):
    from services.funasr_local.infer import set_enabled

    result = set_enabled(body.enabled)
    ok = result.pop("ok", True)
    if not ok:
        raise HTTPException(status_code=400, detail=result.get("message") or "无法启用")
    return {"success": True, **result}


class MuseTalkInitIn(BaseModel):
    root: str = ""
    python: str = ""


@router.get("/lipsync/musetalk")
def get_musetalk():
    from services.lip_sync.musetalk_engine import musetalk_status

    return {"success": True, **musetalk_status()}


@router.post("/lipsync/musetalk")
def init_musetalk(body: MuseTalkInitIn):
    from services.lip_sync.musetalk_engine import initialize_musetalk

    try:
        saved = initialize_musetalk(body.root, body.python)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, **saved}


@router.post("/lipsync/musetalk/python")
def prepare_musetalk_python(body: MuseTalkInitIn):
    from services.lip_sync.musetalk_python import start_prepare

    try:
        started = start_prepare(body.root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, **started}


@router.post("/lipsync/musetalk/python/cancel")
def cancel_musetalk_python():
    from services.lip_sync.musetalk_python import cancel_prepare

    return {"success": True, **cancel_prepare()}


@router.get("/lipsync")
def lipsync_overview():
    from services.lip_sync.wav2lip_setup import engine_overview

    return engine_overview()


@router.post("/lipsync/wav2lip/download")
def lipsync_wav2lip_download():
    from services.lip_sync.wav2lip_setup import start_download

    return start_download()


@router.post("/lipsync/wav2lip/cancel")
def lipsync_wav2lip_cancel():
    from services.lip_sync.wav2lip_setup import cancel_download

    return cancel_download()


@router.post("/lipsync/echomimic/download")
def lipsync_echomimic_download():
    from services.lip_sync.echomimic_setup import start_deploy
    from services.lip_sync.wav2lip_setup import engine_overview

    start_deploy()
    return engine_overview()


@router.post("/lipsync/echomimic/cancel")
def lipsync_echomimic_cancel():
    from services.lip_sync.echomimic_setup import cancel_deploy
    from services.lip_sync.wav2lip_setup import engine_overview

    cancel_deploy()
    return engine_overview()


@router.get("/usage")
def get_model_usage(
    range: str = Query("7d", alias="range"),
    db: Session = Depends(get_db),
):
    from services.model_config.token_usage import query_token_usage

    try:
        summary = query_token_usage(db, range_key=range)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "range": range, **_enrich_display_names(summary)}


@router.post("/usage/clear")
def clear_model_usage(db: Session = Depends(get_db)):
    from services.model_config.token_usage import clear_token_usage

    deleted = clear_token_usage(db)
    return {"success": True, "deleted": deleted}
