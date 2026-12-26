"""API for the WeChat Channels source-validation pilot."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from services.channel_radar import service
from services.channel_radar.settings import load_config, public_config, save_settings

router = APIRouter(prefix="/api/channel-radar/pilot", tags=["视频号雷达试点"])


def get_db():
    from src.db.session import yield_db_session

    yield from yield_db_session()


class TargetCreate(BaseModel):
    kind: str
    label: str
    normalized_value: str
    provider_refs: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = False


class ProbeCreate(BaseModel):
    target_ids: list[str] | None = None


class AccountResolve(BaseModel):
    query: str = Field(min_length=1, max_length=240)


class LabelUpdate(BaseModel):
    label_type: str
    label_value: str
    reason: str | None = Field(default=None, max_length=500)
    reviewer: str = Field(default="operator", max_length=120)


class BaselineCreate(BaseModel):
    target_id: str
    title: str = Field(default="", max_length=2000)
    platform_video_id: str | None = Field(default=None, max_length=512)
    canonical_url: str | None = Field(default=None, max_length=4096)
    platform_account_id: str | None = Field(default=None, max_length=512)
    account_name: str | None = Field(default=None, max_length=240)
    published_at: Any = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    reviewer: str = Field(default="operator", max_length=120)
    reason: str | None = Field(default=None, max_length=500)


@router.get("/settings")
def get_settings():
    return public_config()


@router.put("/settings")
def put_settings(payload: dict[str, Any], db: Session = Depends(get_db)):
    try:
        result = save_settings(payload)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    disabled_sources = [
        provider_id
        for provider_id, provider in (result.get("providers") or {}).items()
        if not provider.get("enabled")
    ]
    service.cancel_pending_runs(
        db,
        all_pending=not result.get("enabled"),
        provider_ids=disabled_sources if result.get("enabled") else None,
        reason="试点或来源已关闭，排队任务已取消",
    )
    db.commit()
    try:
        from services.ingestion.worker import request_ingestion_schedule_reload

        request_ingestion_schedule_reload()
    except Exception:
        pass
    return result


@router.get("/providers")
def get_providers(db: Session = Depends(get_db)):
    from loguru import logger

    keystream_status: dict[str, Any] | None = None
    try:
        from services.wechat_channels_download.keystream import get_keystream_status

        # Diagnostics only: never starts a browser or downloads WASM assets.
        keystream_status = get_keystream_status()
    except Exception as exc:
        logger.warning("Channel radar keystream diagnostics unavailable: {}", type(exc).__name__)
    return {
        "providers": service.provider_status(db),
        "pilot_enabled": bool(load_config().get("enabled")),
        "keystream": keystream_status,
    }


@router.get("/targets")
def get_targets(db: Session = Depends(get_db)):
    targets = service.list_targets(db)
    latest: dict[str, dict[str, Any]] = {}
    rows = service.list_runs(db, limit=200)
    for run in rows:
        if run["target_id"] and run["target_id"] not in latest:
            latest[run["target_id"]] = run
    for target in targets:
        target["latest_run"] = latest.get(target["id"])
    return {"items": targets, "max_targets": int(load_config().get("max_targets") or 15)}


@router.post("/targets")
def post_target(payload: TargetCreate, db: Session = Depends(get_db)):
    try:
        row = service.create_target(
            db,
            kind=payload.kind,
            label=payload.label,
            normalized_value=payload.normalized_value,
            provider_refs=payload.provider_refs,
            config=payload.config,
            enabled=payload.enabled,
        )
        db.commit()
        db.refresh(row)
        return service.serialize_target(row)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/targets/{target_id}")
def put_target(target_id: str, payload: dict[str, Any], db: Session = Depends(get_db)):
    row = db.query(service.ChannelRadarTarget).filter_by(id=target_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="目标不存在")
    try:
        was_enabled = bool(row.enabled)
        service.update_target(db, row, payload)
        if was_enabled and not row.enabled:
            service.cancel_pending_runs(db, target_id=target_id, reason="目标已暂停，排队任务已取消")
        db.commit()
        db.refresh(row)
        return service.serialize_target(row)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/targets/{target_id}")
def delete_target(target_id: str, db: Session = Depends(get_db)):
    row = db.query(service.ChannelRadarTarget).filter_by(id=target_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="目标不存在")
    service.cancel_pending_runs(db, target_id=target_id, reason="目标已删除，排队任务已取消")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": target_id}


@router.post("/targets/resolve-account")
def resolve_account(payload: AccountResolve, db: Session = Depends(get_db)):
    try:
        result = service.enqueue_account_resolution(db, payload.query.strip())
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/probes")
def post_probes(payload: ProbeCreate, db: Session = Depends(get_db)):
    try:
        result = service.enqueue_probes(db, payload.target_ids)
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/runs")
def get_runs(limit: int = Query(default=100, ge=1, le=200), db: Session = Depends(get_db)):
    return {"items": service.list_runs(db, limit=limit)}


@router.get("/runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)):
    result = service.run_detail(db, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="采样记录不存在")
    return result


@router.post("/runs/{run_id}/retry")
def retry_run(run_id: str, db: Session = Depends(get_db)):
    try:
        result = service.retry_run(db, run_id)
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        status_code = 404 if "不存在" in str(exc) else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@router.get("/observations")
def get_observations(
    kind: str | None = None,
    provider_id: str | None = None,
    target_id: str | None = None,
    review_status: str | None = Query(default=None, pattern="^(reviewed|unreviewed)$"),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
):
    if kind and kind not in {"account", "keyword"}:
        raise HTTPException(status_code=400, detail="kind 只支持 account 或 keyword")
    return {
        "items": service.list_observations(
            db,
            kind=kind,
            provider_id=provider_id,
            target_id=target_id,
            status=review_status,
            limit=limit,
        )
    }


@router.get("/observations/review")
def review_observations(
    kind: Literal["account", "keyword"] | None = None,
    provider_id: str | None = None,
    target_id: str | None = None,
    review_status: Literal["reviewed", "unreviewed"] | None = None,
    detail_status: Literal["fetched", "unfetched", "available", "unavailable"] | None = None,
    q: str = Query(default="", max_length=200),
    date_field: Literal["published", "observed"] = "observed",
    start: date | None = None,
    end: date | None = None,
    metric: Literal["likes", "comments", "shares", "favorites", "views"] = "likes",
    minimum: int | None = Query(default=None, ge=0, le=2**53-1),
    label: str | None = Query(default=None, max_length=80),
    sort: Literal["observed", "published", "fetched", "likes", "comments", "shares", "favorites", "views"] = "observed",
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    if start and end and start > end:
        raise HTTPException(status_code=400, detail="开始日期不能晚于结束日期")
    if start == date.min or end == date.max:
        raise HTTPException(status_code=400, detail="日期超出可查询范围")
    return service.review_observations(
        db, kind=kind, provider_id=provider_id, target_id=target_id, status=review_status,
        detail_status=detail_status, q=q.strip(), date_field=date_field, start=start, end=end,
        metric=metric, minimum=minimum, label=label, sort=sort, page=page, limit=limit,
    )


@router.post("/observations/{observation_id}/fetch-detail")
def post_observation_detail(observation_id: str, db: Session = Depends(get_db)):
    if db.query(service.ChannelRadarObservation.id).filter_by(id=observation_id).first() is None:
        raise HTTPException(status_code=404, detail="作品观测记录不存在")
    try:
        result = service.enqueue_video_detail(db, observation_id)
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/baselines")
def get_baselines(
    target_id: str | None = None,
    limit: int = Query(default=300, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return {"items": service.list_baselines(db, target_id=target_id, limit=limit)}


@router.post("/baselines")
def post_baseline(payload: BaselineCreate, db: Session = Depends(get_db)):
    from datetime import datetime

    try:
        published_at = payload.published_at
        if isinstance(published_at, str) and published_at.strip():
            published_at = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        elif published_at in (None, ""):
            published_at = None
        if published_at is not None and not isinstance(published_at, datetime):
            raise ValueError("发布时间格式无效")
        row = service.create_baseline(
            db,
            target_id=payload.target_id,
            title=payload.title,
            platform_video_id=payload.platform_video_id,
            canonical_url=payload.canonical_url,
            platform_account_id=payload.platform_account_id,
            account_name=payload.account_name,
            published_at=published_at,
            metrics=payload.metrics,
            reviewer=payload.reviewer,
            reason=payload.reason,
        )
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "target_id": row.target_id,
            "title": row.title,
            "platform_video_id": row.platform_video_id,
            "canonical_url": row.canonical_url,
            "observed_at": row.observed_at,
        }
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/baselines/{baseline_id}")
def delete_baseline(baseline_id: str, db: Session = Depends(get_db)):
    row = db.query(service.ChannelRadarBaseline).filter_by(id=baseline_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="人工基准记录不存在")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": baseline_id}


@router.put("/labels/{observation_id}")
def put_label(observation_id: str, payload: LabelUpdate, db: Session = Depends(get_db)):
    try:
        row = service.save_label(
            db,
            observation_id=observation_id,
            label_type=payload.label_type,
            label_value=payload.label_value,
            reason=payload.reason,
            reviewer=payload.reviewer,
        )
        db.commit()
        db.refresh(row)
        return {
            "id": row.id,
            "observation_id": row.observation_id,
            "label_type": row.label_type,
            "label_value": row.label_value,
            "reason": row.reason,
            "reviewer": row.reviewer,
            "updated_at": row.updated_at,
        }
    except ValueError as exc:
        db.rollback()
        status_code = 404 if "不存在" in str(exc) else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@router.post("/observations/{observation_id}/download")
def post_observation_download(observation_id: str, db: Session = Depends(get_db)):
    if db.query(service.ChannelRadarObservation.id).filter_by(id=observation_id).first() is None:
        raise HTTPException(status_code=404, detail="作品观测记录不存在")
    try:
        result = service.enqueue_video_download(db, observation_id)
        db.commit()
        return result
    except ValueError as exc:
        db.rollback()
        status_code = 404 if "不存在" in str(exc) else 400
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@router.get("/report")
def get_report(db: Session = Depends(get_db)):
    return service.evaluation_report(db)
