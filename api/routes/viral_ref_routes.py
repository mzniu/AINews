"""爆款拆解：手动上传 → 结构 / 语音 / 关键帧拆解 API。"""
from __future__ import annotations

import asyncio
from collections.abc import Generator
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from services.viral_ref import jobs as viral_jobs
from services.viral_ref import links as viral_links
from services.viral_ref.jobs import ConcurrentAnalyzeError
from services.viral_ref.links import LinkError

router = APIRouter(prefix="/api/viral-ref", tags=["viral-ref"])


def get_db() -> Generator[Session, None, None]:
    from src.db.session import yield_db_session

    try:
        yield from yield_db_session()
    except RuntimeError as exc:
        if str(exc) == "database busy, retry shortly":
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        raise


class FromScriptRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)
    title: str | None = None
    source_platform: str | None = None


class AnalyzeRequest(BaseModel):
    job_id: str = Field(..., min_length=8, max_length=64)


class ReferenceAnalysis(AnalyzeRequest):
    vision: bool = False
    resume: bool = True


class PatchJobRequest(BaseModel):
    title: str | None = None
    source_platform: str | None = None
    segments: list[dict[str, Any]] | None = None


class LinkRequest(BaseModel):
    job_id: str = Field(..., min_length=8, max_length=64)


class GenerateDraftRequest(BaseModel):
    confirm_overwrite: bool = False


@router.get("/jobs")
async def list_viral_ref_jobs(limit: int = 50):
    limit = max(1, min(limit, 100))
    return {"jobs": viral_jobs.list_jobs(limit=limit)}


@router.get("/jobs/{job_id}")
async def get_viral_ref_job(job_id: str):
    job = viral_jobs.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job


@router.post("/radar/{observation_id}")
def from_radar(observation_id: str, background: BackgroundTasks, db: Session = Depends(get_db)):
    from services.channel_radar.service import cached_reference_video, radar_reference_key
    from src.db.models.channel_radar import ChannelRadarObservation

    row = db.get(ChannelRadarObservation, observation_id)
    if not row or row.provider_id != "tikhub":
        raise HTTPException(404, "未找到该视频号作品")
    key = radar_reference_key(row)
    existing = viral_jobs.radar_references().get(key)
    if existing:
        return viral_jobs.get_job(existing)
    try:
        path = cached_reference_video(db, row)
        if not path:
            raise HTTPException(410, "缓存已过期，请从参考库选择本地视频")
        job = viral_jobs.import_reference(path, title=row.title or "", radar_key=key)
        if job["status"] == "uploaded":
            job = viral_jobs.reserve_job(job["id"])
            background.add_task(viral_jobs.run_reserved, job["id"])
        return job
    except ConcurrentAnalyzeError:
        return viral_jobs.get_job(job["id"])
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(409, "无法保存参考片，请检查缓存与磁盘空间") from exc


@router.post("/jobs/start")
def start_reference(body: ReferenceAnalysis, background: BackgroundTasks):
    try:
        job = viral_jobs.reserve_job(body.job_id)
    except ConcurrentAnalyzeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
    background.add_task(viral_jobs.run_reserved, body.job_id, local_only=not body.vision, resume=body.resume)
    return job


@router.post("/jobs/{job_id}/cancel")
def cancel_reference(job_id: str):
    try:
        return viral_jobs.cancel_job(job_id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/jobs/upload")
async def upload_viral_ref(
    video: UploadFile = File(...),
    title: str | None = Form(None),
    source_platform: str | None = Form(None),
    reuse: bool = Form(False),
):
    content = await video.read(viral_jobs._upload_limits()[0] + 1)
    try:
        job = await asyncio.to_thread(
            viral_jobs.create_job_from_upload,
            filename=video.filename or "source.mp4",
            content=content,
            title=title,
            source_platform=source_platform,
            reuse=reuse,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return job


@router.post("/jobs/from-script")
async def create_viral_ref_from_script(body: FromScriptRequest):
    try:
        job = await asyncio.to_thread(
            viral_jobs.create_job_from_script,
            text=body.text,
            title=body.title,
            source_platform=body.source_platform,
        )
        job = await asyncio.to_thread(viral_jobs.analyze_job, job["id"])
    except ConcurrentAnalyzeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return job


@router.post("/jobs/analyze")
async def analyze_viral_ref(body: AnalyzeRequest):
    try:
        job = await asyncio.to_thread(viral_jobs.analyze_job, body.job_id)
    except ConcurrentAnalyzeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        msg = str(exc)
        status = 404 if "不存在" in msg else 400
        raise HTTPException(status_code=status, detail=msg) from exc
    return job


@router.patch("/jobs/{job_id}")
async def patch_viral_ref_job(job_id: str, body: PatchJobRequest):
    try:
        job = viral_jobs.patch_job(
            job_id,
            title=body.title,
            source_platform=body.source_platform,
            segments=body.segments,
        )
    except ValueError as exc:
        msg = str(exc)
        status = 404 if "不存在" in msg else 400
        raise HTTPException(status_code=status, detail=msg) from exc
    return job


@router.delete("/jobs/{job_id}")
async def delete_viral_ref_job(job_id: str, db: Session = Depends(get_db)):
    try:
        viral_jobs.delete_job(job_id)
        viral_links.unbind_job(db, job_id=job_id)
    except ConcurrentAnalyzeError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


def _link_http(exc: LinkError) -> HTTPException:
    msg = str(exc)
    if "尚未拆解" in msg:
        return HTTPException(status_code=409, detail=msg)
    return HTTPException(status_code=404, detail=msg)


@router.put("/articles/{article_id}/link")
def put_article_viral_ref_link(article_id: str, body: LinkRequest, db: Session = Depends(get_db)):
    try:
        return viral_links.upsert_link(db, article_id=article_id, job_id=body.job_id)
    except LinkError as exc:
        raise _link_http(exc) from exc


@router.get("/articles/{article_id}/link")
def get_article_viral_ref_link(article_id: str, db: Session = Depends(get_db)):
    data = viral_links.get_link(db, article_id=article_id)
    if not data:
        return {
            "linked": False,
            "article_id": article_id,
            "aligned": False,
            "job_id": None,
            "job": None,
        }
    return {**data, "linked": True}


@router.delete("/articles/{article_id}/link")
def delete_article_viral_ref_link(article_id: str, db: Session = Depends(get_db)):
    try:
        viral_links.unbind_article(db, article_id=article_id)
    except LinkError as exc:
        raise _link_http(exc) from exc
    return {"ok": True}


@router.post("/articles/{article_id}/generate-draft")
def generate_viral_ref_draft(
    article_id: str,
    body: GenerateDraftRequest | None = None,
    db: Session = Depends(get_db),
):
    from services.viral_ref.remix import DraftConflictError, generate_article_draft

    payload = body or GenerateDraftRequest()
    try:
        return generate_article_draft(
            db,
            article_id=article_id,
            confirm_overwrite=payload.confirm_overwrite,
        )
    except DraftConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LinkError as exc:
        raise _link_http(exc) from exc
