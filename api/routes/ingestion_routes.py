"""资讯入库 API。"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Generator, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from loguru import logger
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from services.industry.query_filter import apply_active_industry_filter, resolve_list_industry_id
from src.utils.beijing_time import as_beijing_wallclock
from src.utils.paths import to_data_url_path
from src.utils.shadow_reads import shadow_read_scope

from api.schemas.ingestion_models import (
    BatchSelectRequest,
    BatchScoreRequest,
    BatchEditorialScoreRequest,
    IngestedArticleOut,
    IngestionSourceOut,
    JobOut,
    MergeStoriesRequest,
    SplitStoryArticleRequest,
    PatchVideoDraftRequest,
    PlaybookFlagsRequest,
    PrepareVideoResponse,
    ArticleImageOut,
    ImageAssetListResponse,
    ImageAssetOut,
    CrawlJobDetailResponse,
    CrawlJobListResponse,
    MediaGenerationJobCancelResponse,
    MediaGenerationJobRetryResponse,
    MediaGenerationJobDetailResponse,
    MediaGenerationJobListResponse,
    MediaJobLogTailResponse,
    DeleteArticleImageResponse,
    RescoreImageAssetResponse,
    ScoreArticleRequest,
    ScoreImagesRequest,
    ScoreImagesResponse,
    StoryAssetOut,
    StoryOut,
)
from services.ingestion.bridge import prepare_video_metadata
from services.ingestion.cover_retry import render_cover_for_article
from services.ingestion.editorial_scorer import EDITORIAL_EXCERPT_LIMIT, resolve_editorial_fit
from services.ingestion.media_job_query import (
    get_media_job_detail,
    list_media_jobs,
    tail_logs_for_media_job,
)
from services.ingestion.media_job_service import (
    cancel_media_job,
    enqueue_media_job,
    has_active_media_job,
    retry_media_job,
)
from services.ingestion.article_read_model import (
    article_brief_load_option,
    article_batch_read_mode,
    load_articles_for_brief,
    load_article_image_info,
    load_article_read_metadata,
    load_story_primary_map,
)
from services.ingestion.media_pipeline import run_media_pipeline
from services.ingestion.media_paths import restore_generated_media_paths
from services.ingestion.publish_status import published_ingestion_ids
from services.ingestion.image_score_service import score_article_images
from services.ingestion.score_service import apply_score_to_article, score_article_by_id
from services.ingestion.job_enqueue import enqueue_ingestion_job, enqueue_article_recrawl, find_active_ingestion_job, find_active_article_recrawl_job
from services.ingestion.job_recovery import recover_stale_jobs
from services.ingestion.registry import sync_sources_to_db
from services.ingestion.settings import (
    build_local_from_public,
    public_ingestion_settings,
    save_ingestion_local,
)
from services.ingestion.story_cluster import (
    expand_story_assets,
    merge_articles_into_story,
    split_article_from_story,
    undo_story_correction,
)
from api.routes.hot_radar_routes import router as hot_radar_router
from src.db.models.ingestion import (
    MediaGenerationJob,
    ArticleImage,
    CrawlRun,
    ImageRelevanceEvaluation,
    IngestedArticle,
    IngestionJob,
    IngestionSource,
    Story,
    StoryArticle,
    StoryAsset,
    StoryClusterCorrection,
)

router = APIRouter(prefix="/api/ingestion", tags=["资讯入库"])
router.include_router(hot_radar_router)


def get_db() -> Generator[Session, None, None]:
    from fastapi import HTTPException
    from src.db.session import yield_db_session

    try:
        yield from yield_db_session()
    except RuntimeError as exc:
        if str(exc) == "database busy, retry shortly":
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        raise


@router.get("/sources", response_model=List[IngestionSourceOut])
def list_sources(db: Session = Depends(get_db)):
    sync_sources_to_db(db)
    rows = db.query(IngestionSource).order_by(IngestionSource.id).all()
    return [
        IngestionSourceOut(
            id=r.id,
            slug=r.slug,
            display_name=r.display_name,
            adapter_class=r.adapter_class,
            enabled=r.enabled,
            schedule_cron=r.schedule_cron,
            last_run_at=r.last_run_at,
            last_success_at=r.last_success_at,
            last_error=r.last_error,
        )
        for r in rows
    ]


def _ingestion_job_queue_counts(db: Session) -> tuple[int, int]:
    rows = (
        db.query(IngestionJob.status, func.count(IngestionJob.id))
        .filter(IngestionJob.status.in_(("pending", "running")))
        .group_by(IngestionJob.status)
        .all()
    )
    counts = dict(rows)
    return int(counts.get("pending", 0)), int(counts.get("running", 0))


def _media_job_queue_counts(db: Session) -> tuple[int, int]:
    rows = (
        db.query(MediaGenerationJob.status, func.count(MediaGenerationJob.id))
        .filter(MediaGenerationJob.status.in_(("pending", "running")))
        .group_by(MediaGenerationJob.status)
        .all()
    )
    counts = dict(rows)
    return int(counts.get("pending", 0)), int(counts.get("running", 0))


@router.get("/health")
def ingestion_health(request: Request, db: Session = Depends(get_db)):
    from services.ingestion.worker import build_ingestion_worker_status

    embedded_worker = getattr(request.app.state, "ingestion_worker", None)
    pending, running = _media_job_queue_counts(db)
    crawl_pending, crawl_running = _ingestion_job_queue_counts(db)
    return build_ingestion_worker_status(
        embedded_worker=embedded_worker,
        media_pending_count=pending,
        media_running_count=running,
        crawl_pending_count=crawl_pending,
        crawl_running_count=crawl_running,
    )


@router.post("/worker/restart")
def restart_ingestion_worker_route(request: Request):
    from services.ingestion.worker import get_ingestion_worker_mode, restart_embedded_ingestion_worker

    if get_ingestion_worker_mode() != "embedded":
        raise HTTPException(
            status_code=409,
            detail="独立 Worker 模式无法在网页内重启，请结束并重新运行 python -m services.ingestion.worker",
        )
    try:
        return restart_embedded_ingestion_worker(request.app)
    except Exception as exc:
        logger.exception("Ingestion worker restart failed")
        raise HTTPException(status_code=500, detail=f"Worker 重启失败: {exc}") from exc


@router.get("/settings")
def get_ingestion_settings():
    return {"success": True, **public_ingestion_settings()}


@router.put("/settings")
def update_ingestion_settings(body: dict, request: Request, db: Session = Depends(get_db)):
    try:
        local = build_local_from_public(body)
        save_ingestion_local(local)
        from services.industry.config_loader import refresh_effective_cache

        refresh_effective_cache()
        sync_sources_to_db(db)
        worker = getattr(request.app.state, "ingestion_worker", None)
        if worker is not None:
            worker.refresh_schedules()
        return {"success": True, "message": "爬取配置已保存并同步", **public_ingestion_settings()}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/media-pipeline/settings")
def get_media_pipeline_settings_route():
    from services.ingestion.scoring_settings import get_media_pipeline_settings

    return {"success": True, **get_media_pipeline_settings()}


@router.put("/media-pipeline/settings")
def update_media_pipeline_settings_route(body: dict):
    from services.ingestion.scoring_settings import save_media_pipeline_settings

    if not any(key in body for key in ("min_grade", "min_score", "logic")):
        raise HTTPException(status_code=400, detail="min_grade、min_score 或 logic 至少提供一个")
    try:
        settings = save_media_pipeline_settings(
            min_grade=body.get("min_grade") if "min_grade" in body else None,
            min_score=body.get("min_score") if "min_score" in body else None,
            logic=body.get("logic") if "logic" in body else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, **settings}


@router.get("/scoring/settings")
def get_scoring_criteria_settings_route():
    from services.ingestion.scoring_settings import get_scoring_criteria_settings

    return {"success": True, **get_scoring_criteria_settings()}


@router.get("/scoring/rules")
def get_scoring_rules_settings_route():
    from services.ingestion.scoring_rules_settings import get_scoring_rules_settings

    return {"success": True, **get_scoring_rules_settings()}


@router.put("/scoring/rules")
def update_scoring_rules_settings_route(body: dict):
    from services.ingestion.scoring_rules_settings import save_scoring_rules_patch

    patch = body.get("patch")
    if not isinstance(patch, dict) or not patch:
        raise HTTPException(status_code=400, detail="请提供 patch 对象")
    try:
        settings = save_scoring_rules_patch(patch)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "message": "评分规则已保存", **settings}


@router.post("/scoring/preview")
def preview_scoring_route(body: dict):
    from datetime import datetime

    from services.ingestion.scoring_rules_settings import preview_article_scoring

    title = str(body.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title 必填")
    published_at = None
    raw_pub = body.get("published_at")
    if raw_pub:
        try:
            published_at = datetime.fromisoformat(str(raw_pub).replace("Z", "+00:00"))
        except ValueError:
            raise HTTPException(status_code=400, detail="published_at 格式无效") from None
    try:
        preview = preview_article_scoring(
            title=title,
            summary=body.get("summary"),
            content_text=body.get("content_text"),
            keywords=body.get("keywords"),
            published_at=published_at,
            image_count=int(body.get("image_count") or 0),
            rules_patch=body.get("rules_patch"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "preview": preview}


@router.put("/scoring/settings")
def update_scoring_criteria_settings_route(body: dict):
    from services.ingestion.scoring_settings import save_scoring_criteria_settings

    if not any(
        key in body
        for key in (
            "profile",
            "weights",
            "grades",
            "auto_llm_enabled",
            "auto_llm_min_grade",
        )
    ):
        raise HTTPException(
            status_code=400,
            detail="profile、weights、grades、auto_llm_enabled 或 auto_llm_min_grade 至少提供一个",
        )
    try:
        settings = save_scoring_criteria_settings(
            profile=body.get("profile") if "profile" in body else None,
            weights=body.get("weights") if "weights" in body else None,
            grades=body.get("grades") if "grades" in body else None,
            auto_llm_enabled=body.get("auto_llm_enabled")
            if "auto_llm_enabled" in body
            else None,
            auto_llm_min_grade=body.get("auto_llm_min_grade")
            if "auto_llm_min_grade" in body
            else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "message": "评分配置已保存", **settings}


@router.get("/image-scoring/settings")
def get_image_scoring_criteria_settings_route():
    from services.ingestion.image_scoring_settings import get_image_scoring_criteria_settings

    return {"success": True, **get_image_scoring_criteria_settings()}


@router.put("/image-scoring/settings")
def update_image_scoring_criteria_settings_route(body: dict):
    from services.ingestion.image_scoring_settings import save_image_scoring_criteria_settings

    if not any(
        key in body
        for key in (
            "profile",
            "weights",
            "editorial_weights",
            "spread_weights",
            "grades",
            "prefer_gif_boost",
            "video_include_asset_library",
            "video_selection",
        )
    ):
        raise HTTPException(
            status_code=400,
            detail="profile、weights、grades、prefer_gif_boost、video_include_asset_library 或 video_selection 至少提供一个",
        )
    try:
        settings = save_image_scoring_criteria_settings(
            profile=body.get("profile") if "profile" in body else None,
            weights=body.get("weights") if "weights" in body else None,
            editorial_weights=body.get("editorial_weights") if "editorial_weights" in body else None,
            spread_weights=body.get("spread_weights") if "spread_weights" in body else None,
            grades=body.get("grades") if "grades" in body else None,
            prefer_gif_boost=body.get("prefer_gif_boost") if "prefer_gif_boost" in body else None,
            video_include_asset_library=(
                body.get("video_include_asset_library")
                if "video_include_asset_library" in body
                else None
            ),
            video_selection=body.get("video_selection") if "video_selection" in body else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "message": "配图评分配置已保存", **settings}


@router.post("/sources/run-all")
def run_all_sources(db: Session = Depends(get_db)):
    """为所有已启用数据源各提交一个抓取任务。"""
    recover_stale_jobs(db)
    sources = (
        db.query(IngestionSource)
        .filter_by(enabled=True)
        .order_by(IngestionSource.id)
        .all()
    )
    if not sources:
        raise HTTPException(status_code=404, detail="No enabled sources")

    jobs: list[dict] = []
    enqueued = 0
    for source in sources:
        active = find_active_ingestion_job(db, source.id)
        if active:
            jobs.append(
                {
                    "source_id": source.id,
                    "display_name": source.display_name,
                    "job_id": active.id,
                    "status": active.status,
                    "reused": True,
                }
            )
            continue
        job, created = enqueue_ingestion_job(db, source_id=source.id, job_type="manual")
        if job is None:
            continue
        if created:
            enqueued += 1
        jobs.append(
            {
                "source_id": source.id,
                "display_name": source.display_name,
                "job_id": job.id,
                "status": job.status,
                "reused": not created,
            }
        )

    return {
        "success": True,
        "message": f"已为 {len(sources)} 个数据源提交抓取（新增 {enqueued} 个任务）",
        "total_sources": len(sources),
        "enqueued": enqueued,
        "jobs": jobs,
    }


@router.post("/sources/{source_id}/run")
def run_source(source_id: str, db: Session = Depends(get_db)):
    source = db.get(IngestionSource, source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")
    recover_stale_jobs(db)
    active = find_active_ingestion_job(db, source_id)
    if active is not None:
        message = (
            "已有任务运行中，请稍候或等待 worker 完成"
            if active.status == "running"
            else "任务已在队列中，请等待 worker 执行"
        )
        return {
            "success": True,
            "job_id": active.id,
            "message": message,
            "status": active.status,
        }
    job, _created = enqueue_ingestion_job(db, source_id=source_id, job_type="manual")
    if job is None:
        raise HTTPException(status_code=500, detail="无法创建抓取任务")
    return {
        "success": True,
        "job_id": job.id,
        "message": "已加入队列，请确保 ingestion worker 正在运行",
        "status": job.status,
    }


@router.get("/crawl-jobs", response_model=CrawlJobListResponse)
def list_crawl_jobs_route(
    status: Optional[str] = Query(None, description="pending|running|succeeded|failed"),
    source_id: Optional[str] = Query(None),
    job_type: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    from services.ingestion.crawl_job_query import list_crawl_jobs

    data = list_crawl_jobs(
        db,
        status=status,
        source_id=source_id,
        job_type=job_type,
        limit=limit,
        offset=offset,
    )
    return {"success": True, **data}


@router.get("/crawl-jobs/{job_id}", response_model=CrawlJobDetailResponse)
def get_crawl_job_route(job_id: str, db: Session = Depends(get_db)):
    from services.ingestion.crawl_job_query import get_crawl_job_detail

    detail = get_crawl_job_detail(db, job_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="抓取任务不存在")
    return {"success": True, "job": detail}


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobOut(
        id=job.id,
        job_type=job.job_type,
        source_id=job.source_id,
        status=job.status,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        error_message=job.error_message,
    )


@router.get("/runs")
def list_runs(
    source_id: Optional[str] = None,
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    q = db.query(CrawlRun).order_by(CrawlRun.started_at.desc())
    if source_id:
        q = q.filter_by(source_id=source_id)
    rows = q.limit(limit).all()
    return {
        "success": True,
        "runs": [
            {
                "id": r.id,
                "source_id": r.source_id,
                "status": r.status,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "stats": json.loads(r.stats_json or "{}"),
                "error_message": r.error_message,
            }
            for r in rows
        ],
    }


def _legacy_linked_article_rows(db: Session, links: list[StoryArticle]):
    rows = []
    for link in links:
        article = db.get(IngestedArticle, link.article_id)
        if article is not None:
            rows.append((article, link))
    return rows


def _serialize_linked_articles(
    db: Session,
    rows,
    published_ids: set[str],
    *,
    include_similarity: bool = False,
    image_info: dict | None = None,
    primary_map: dict | None = None,
) -> list[dict]:
    result = []
    for article, link in rows:
        item = _article_brief(
            article,
            db,
            story_primary_map=primary_map,
            has_published=article.id in published_ids,
            image_info=(image_info or {}).get(article.id, (0, None))
            if image_info is not None
            else None,
        )
        item["role"] = link.role
        if include_similarity:
            item["similarity_score"] = link.similarity_score
        result.append(item)
    return result


@router.get("/articles")
def list_articles(
    source_id: Optional[str] = None,
    status: Optional[str] = None,
    q: Optional[str] = None,
    sort: Optional[str] = Query(None, description="score_desc | editorial_desc | published_desc"),
    min_grade: Optional[str] = Query(None, description="S|A|B|C|D|unscored"),
    industry_id: Optional[str] = Query(
        None, description="L2 path; defaults to active industry profile"
    ),
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    mode = article_batch_read_mode()
    query = apply_active_industry_filter(
        db.query(IngestedArticle), IngestedArticle, resolve_list_industry_id(industry_id)
    )
    if mode == "on":
        query = query.options(article_brief_load_option())
    if source_id:
        query = query.filter_by(source_id=source_id)
    if status:
        query = query.filter_by(status=status)
    if min_grade:
        if min_grade.lower() == "unscored":
            query = query.filter(IngestedArticle.score_grade.is_(None))
        else:
            query = query.filter_by(score_grade=min_grade.upper())
    if q:
        like = f"%{q}%"
        query = query.filter(IngestedArticle.title.like(like))
    total = query.count()
    order = {
        "score_desc": (IngestedArticle.score_total.desc().nullslast(),),
        "editorial_desc": (IngestedArticle.editorial_score_total.desc().nullslast(),),
    }.get(sort, ())
    rows = (
        query.order_by(*order, IngestedArticle.published_at.desc().nullslast(), IngestedArticle.id.asc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    story_ids = {row.story_id for row in rows if row.story_id}
    legacy_primary_map = (
        load_story_primary_map(db, story_ids)
        if mode in {"off", "shadow"}
        else None
    )
    published_ids = published_ingestion_ids(db, [r.id for r in rows])
    if mode in {"off", "shadow"}:
        articles = [
            _article_brief(
                row,
                db,
                story_primary_map=legacy_primary_map,
                has_published=row.id in published_ids,
            )
            for row in rows
        ]
        if mode == "shadow":
            try:
                with shadow_read_scope(db) as can_compare:
                    if can_compare:
                        primary_map = load_story_primary_map(db, story_ids)
                        image_info = load_article_image_info(db, [row.id for row in rows])
                        batch_articles = [
                            _article_brief(
                                row,
                                db,
                                story_primary_map=primary_map,
                                has_published=row.id in published_ids,
                                image_info=image_info.get(row.id, (0, None)),
                            )
                            for row in rows
                        ]
                        if batch_articles != articles:
                            logger.warning("article batch response mismatch path=list_articles")
            except Exception as exc:
                logger.warning(
                    "article batch shadow candidate failed path=list_articles error_type={}",
                    type(exc).__name__,
                )
    else:
        image_info, primary_map = load_article_read_metadata(db, rows)
        articles = [
            _article_brief(
                row,
                db,
                story_primary_map=primary_map,
                has_published=row.id in published_ids,
                image_info=image_info.get(row.id, (0, None)),
            )
            for row in rows
        ]
    return {
        "success": True,
        "total": total,
        "articles": articles,
    }


@router.get("/articles/{article_id}", response_model=IngestedArticleOut)
def get_article(article_id: str, db: Session = Depends(get_db)):
    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    return _article_full(row, db)


@router.post("/articles/{article_id}/recrawl")
def recrawl_article(article_id: str, db: Session = Depends(get_db)):
    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if not row.canonical_url:
        raise HTTPException(status_code=400, detail="该文章缺少原文链接，无法重新抓取")
    recover_stale_jobs(db)
    active = find_active_article_recrawl_job(db, article_id)
    if active is not None:
        message = (
            "正在重新抓取，请稍候"
            if active.status == "running"
            else "重新抓取已在队列中，请等待 worker 执行"
        )
        return {
            "success": True,
            "job_id": active.id,
            "created": False,
            "message": message,
            "status": active.status,
        }
    job, created = enqueue_article_recrawl(db, article_id=article_id, source_id=row.source_id)
    if job is None:
        raise HTTPException(status_code=500, detail="无法创建重新抓取任务")
    return {
        "success": True,
        "job_id": job.id,
        "created": created,
        "message": "已加入重新抓取队列，请确保 ingestion worker 正在运行",
        "status": job.status,
    }


@router.post("/articles/{article_id}/video-draft/regenerate", response_model=IngestedArticleOut)
def regenerate_video_draft(article_id: str, db: Session = Depends(get_db)):
    from services.ingestion.video_draft_regenerate import regenerate_video_draft_content

    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    try:
        regenerate_video_draft_content(db, row)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return _article_full(row, db)


@router.patch("/articles/{article_id}/video-draft", response_model=IngestedArticleOut)
def patch_video_draft(
    article_id: str,
    body: PatchVideoDraftRequest,
    db: Session = Depends(get_db),
):
    from services.ingestion.video_draft_patch import apply_video_draft_patch

    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if not row.video_draft_json:
        raise HTTPException(status_code=400, detail="该文章尚无出片文案")
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="请提供要保存的文案字段")
    try:
        draft = json.loads(row.video_draft_json)
        if not isinstance(draft, dict):
            raise ValueError("invalid draft")
        apply_video_draft_patch(draft, updates)
    except (json.JSONDecodeError, ValueError) as exc:
        detail = str(exc) if isinstance(exc, ValueError) else "出片文案格式无效"
        raise HTTPException(status_code=400, detail=detail) from exc
    row.video_draft_json = json.dumps(draft, ensure_ascii=False)
    db.commit()
    db.refresh(row)
    return _article_full(row, db)


@router.patch("/articles/{article_id}/playbook-flags", response_model=IngestedArticleOut)
def patch_article_playbook_flags(
    article_id: str,
    body: PlaybookFlagsRequest,
    db: Session = Depends(get_db),
):
    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    row.playbook_force_current = bool(body.force_current_playbook)
    db.commit()
    db.refresh(row)
    return _article_full(row, db)


@router.post("/articles/{article_id}/playbook-draft", response_model=IngestedArticleOut)
def article_playbook_draft(article_id: str, db: Session = Depends(get_db)):
    from api.routes.copy_agent_routes import production_complete
    from services.copy_agent.pattern_ranking import production_rank_complete
    from services.copy_agent.drafts import DraftNotSelectable, NoPlaybook
    from services.ingestion.playbook_draft import apply_playbook_draft_to_article

    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    try:
        apply_playbook_draft_to_article(
            db,
            row,
            complete=production_complete,
            complete_rank=production_rank_complete,
        )
    except NoPlaybook as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DraftNotSelectable as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _article_full(row, db)


@router.post("/articles/{article_id}/select")
def select_article(article_id: str, db: Session = Depends(get_db)):
    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    row.status = "selected"
    return {"success": True, "article_id": article_id, "status": "selected"}


@router.post("/articles/batch-select")
def batch_select(body: BatchSelectRequest, db: Session = Depends(get_db)):
    updated = 0
    for aid in body.article_ids:
        row = db.get(IngestedArticle, aid)
        if row:
            row.status = "selected"
            updated += 1
    return {"success": True, "updated": updated}


@router.post("/articles/{article_id}/score")
def score_article_endpoint(
    article_id: str,
    body: ScoreArticleRequest,
    db: Session = Depends(get_db),
):
    try:
        result = score_article_by_id(db, article_id, use_llm=body.use_llm)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"success": True, **result}


def _image_assets_query(
    db: Session,
    *,
    industry_id: str | None,
    q: str | None = None,
    grade: str | None = None,
    article_id: str | None = None,
    min_score: float | None = None,
    search_in_url: bool = True,
):
    from services.ingestion.image_asset_query import image_assets_query

    return image_assets_query(
        db,
        industry_id=industry_id,
        q=q,
        grade=grade,
        article_id=article_id,
        min_score=min_score,
        search_in_url=search_in_url,
    )


def _image_assets_summary(db: Session, industry_id: str | None) -> dict:
    base = _image_assets_query(db, industry_id=industry_id)
    articles = (
        base.with_entities(func.count(func.distinct(ImageRelevanceEvaluation.article_id))).scalar()
        or 0
    )
    grade_rows = (
        base.with_entities(ImageRelevanceEvaluation.relevance_grade, func.count())
        .group_by(ImageRelevanceEvaluation.relevance_grade)
        .all()
    )
    by_grade = {str(g or "?"): int(c) for g, c in grade_rows}
    total = sum(int(count) for _grade, count in grade_rows)
    for letter in ("A", "B", "C", "D"):
        by_grade.setdefault(letter, 0)
    return {
        "total_evaluated": int(total),
        "articles_with_evals": int(articles),
        "by_grade": by_grade,
    }


def _image_asset_out(
    ev: ImageRelevanceEvaluation,
    article_title: str,
    *,
    cosine_distance: float | None = None,
) -> ImageAssetOut:
    extra = _evaluation_image_extra(ev)
    return ImageAssetOut(
        id=ev.id,
        article_id=ev.article_id,
        article_title=article_title or "",
        source_type=ev.source_type,
        source_id=ev.source_id,
        original_url=ev.original_url,
        local_path=to_data_url_path(ev.local_path) if ev.local_path else None,
        relevance_score=ev.relevance_score,
        relevance_grade=ev.relevance_grade,
        relevance_rank=ev.relevance_rank,
        caption=ev.caption,
        content_description=_evaluation_content_description(ev),
        verdict=ev.verdict,
        scored_at=as_beijing_wallclock(ev.scored_at),
        scorer_version=ev.scorer_version,
        cover_fit_score=extra.get("cover_fit_score"),
        figure_prominence_score=extra.get("figure_prominence_score"),
        flash_fit_score=extra.get("flash_fit_score"),
        spread_score=extra.get("spread_score"),
        frame_verdict=extra.get("frame_verdict"),
        intended_message=extra.get("intended_message"),
        orientation=extra.get("orientation"),
        is_animated=extra.get("is_animated"),
        width=extra.get("width"),
        height=extra.get("height"),
        score_breakdown=extra.get("score_breakdown"),
        cosine_distance=cosine_distance,
    )


@router.get("/image-assets/summary")
def image_assets_summary(
    industry_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    return {
        "success": True,
        "summary": _image_assets_summary(db, industry_id),
    }


@router.get("/image-assets", response_model=ImageAssetListResponse)
def list_image_assets(
    q: Optional[str] = None,
    grade: Optional[str] = Query(None, description="A|B|C|D"),
    article_id: Optional[str] = None,
    min_score: Optional[float] = Query(None, ge=0, le=100),
    sort: Optional[str] = Query(
        "score_desc",
        description="score_desc | scored_at_desc | rank_asc | similarity_desc",
    ),
    industry_id: Optional[str] = Query(
        None, description="L2 path; defaults to active industry profile"
    ),
    limit: int = Query(48, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    search_mode = "keyword"
    total_is_approximate = False
    sort_applied = (sort or "score_desc").strip()
    use_vector = bool(q and q.strip()) and sort_applied == "similarity_desc"
    if use_vector and offset > 0:
        raise HTTPException(
            status_code=400,
            detail="语义搜索（similarity_desc）不支持 offset>0，请使用 offset=0 或改用 score_desc",
        )

    if use_vector:
        from services.ingestion.image_search.list_assets import list_assets_by_vector

        vector_rows, vmeta = list_assets_by_vector(
            db,
            q.strip(),
            industry_id=industry_id,
            grade=grade,
            article_id=article_id,
            min_score=min_score,
            limit=limit,
        )
        if vmeta.get("search_mode") == "vector" and vector_rows:
            search_mode = "vector"
            total_is_approximate = bool(vmeta.get("total_is_approximate"))
            total = int(vmeta.get("total", len(vector_rows)))
            include_summary = not grade and not article_id and min_score is None
            summary = _image_assets_summary(db, industry_id) if include_summary else {}
            return ImageAssetListResponse(
                success=True,
                total=total,
                summary=summary,
                items=[
                    _image_asset_out(ev, title, cosine_distance=dist)
                    for ev, title, dist in vector_rows
                ],
                search_mode=search_mode,
                total_is_approximate=total_is_approximate,
                sort_applied=sort_applied,
            )

    query = _image_assets_query(
        db,
        industry_id=industry_id,
        q=q,
        grade=grade,
        article_id=article_id,
        min_score=min_score,
        search_in_url=False if q else True,
    )
    include_summary = offset == 0 and not q and not grade and not article_id and min_score is None
    summary = _image_assets_summary(db, industry_id) if include_summary else {}
    total = summary["total_evaluated"] if include_summary else query.count()
    if sort == "scored_at_desc":
        query = query.order_by(
            ImageRelevanceEvaluation.scored_at.desc().nullslast(),
            ImageRelevanceEvaluation.relevance_score.desc().nullslast(),
        )
    elif sort == "rank_asc":
        query = query.order_by(
            ImageRelevanceEvaluation.relevance_rank.asc().nullslast(),
            ImageRelevanceEvaluation.relevance_score.desc().nullslast(),
        )
    elif sort == "similarity_desc" and q:
        query = query.order_by(
            ImageRelevanceEvaluation.relevance_score.desc().nullslast(),
            ImageRelevanceEvaluation.relevance_rank.asc().nullslast(),
        )
    else:
        query = query.order_by(
            ImageRelevanceEvaluation.relevance_score.desc().nullslast(),
            ImageRelevanceEvaluation.relevance_rank.asc().nullslast(),
        )
    rows = query.offset(offset).limit(limit).all()
    return ImageAssetListResponse(
        success=True,
        total=total,
        summary=summary,
        items=[_image_asset_out(ev, title) for ev, title in rows],
        search_mode=search_mode,
        total_is_approximate=total_is_approximate,
        sort_applied=sort_applied,
    )


@router.delete("/article-images/{article_image_id}", response_model=DeleteArticleImageResponse)
def delete_article_image_route(
    article_image_id: str,
    db: Session = Depends(get_db),
):
    from services.ingestion.article_image_delete import delete_article_image

    try:
        result = delete_article_image(db, article_image_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return DeleteArticleImageResponse(**result)


@router.delete("/image-assets/{evaluation_id}", response_model=DeleteArticleImageResponse)
def delete_image_asset_by_evaluation(
    evaluation_id: str,
    db: Session = Depends(get_db),
):
    """配图素材库：按评估记录 ID 删除底层 article_image（仅 source_type=article_image）。"""
    ev = db.get(ImageRelevanceEvaluation, evaluation_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="配图评估记录不存在")
    if ev.source_type != "article_image":
        raise HTTPException(status_code=400, detail="仅支持删除文章配图（article_image）")
    return delete_article_image_route(ev.source_id, db)


@router.post("/image-assets/{evaluation_id}/rescore", response_model=RescoreImageAssetResponse)
def rescore_image_asset(
    evaluation_id: str,
    db: Session = Depends(get_db),
):
    ev = db.get(ImageRelevanceEvaluation, evaluation_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="配图评估记录不存在")
    article_id = ev.article_id
    source_key = (ev.source_type, ev.source_id)
    try:
        result = score_article_images(
            db,
            article_id,
            force=True,
            include_story_images=True,
            only_keys=[source_key],
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        if "视觉模型" in str(exc):
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        raise
    ev = (
        db.query(ImageRelevanceEvaluation)
        .filter_by(article_id=article_id, source_type=source_key[0], source_id=source_key[1])
        .one_or_none()
    )
    if ev is None:
        raise HTTPException(status_code=404, detail="重新评估后未找到配图记录")
    article = db.get(IngestedArticle, article_id)
    return RescoreImageAssetResponse(
        success=True,
        article_id=article_id,
        scored_count=int(result.get("scored_count") or 0),
        skipped_count=int(result.get("skipped_count") or 0),
        vl_calls=int(result.get("vl_calls") or 0),
        duration_ms=int(result.get("duration_ms") or 0),
        scorer_version=str(result.get("scorer_version") or ev.scorer_version or ""),
        item=_image_asset_out(ev, article.title if article else ""),
    )


@router.post("/articles/{article_id}/score-images", response_model=ScoreImagesResponse)
def score_images_endpoint(
    article_id: str,
    body: ScoreImagesRequest,
    db: Session = Depends(get_db),
):
    try:
        result = score_article_images(
            db,
            article_id,
            force=body.force,
            include_story_images=body.include_story_images,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        if "视觉模型" in str(exc):
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        raise
    return ScoreImagesResponse(**result)


@router.post("/articles/score-batch")
def score_batch(body: BatchScoreRequest, db: Session = Depends(get_db)):
    if body.article_ids:
        targets = []
        for aid in body.article_ids:
            row = db.get(IngestedArticle, aid)
            if row:
                targets.append(row)
    else:
        query = db.query(IngestedArticle).order_by(IngestedArticle.created_at.desc())
        if body.source_id:
            query = query.filter_by(source_id=body.source_id)
        targets = query.limit(body.limit).all()

    results = []
    for row in targets:
        try:
            results.append(apply_score_to_article(db, row, use_llm=body.use_llm))
        except Exception as exc:
            results.append({"article_id": row.id, "error": str(exc)})
    return {"success": True, "count": len(results), "results": results}


@router.post("/articles/editorial-score-batch")
def score_editorial_batch(body: BatchEditorialScoreRequest, db: Session = Depends(get_db)):
    """Backfill the sortable content score without running the production pipeline."""
    missing = apply_active_industry_filter(
        db.query(IngestedArticle).filter(IngestedArticle.editorial_score_total.is_(None)),
        IngestedArticle,
    )
    if body.source_id:
        missing = missing.filter_by(source_id=body.source_id)
    selected = (
        missing.with_entities(IngestedArticle.id)
        .order_by(IngestedArticle.created_at.desc(), IngestedArticle.id.asc())
        .limit(body.limit)
        .subquery()
    )
    rows = (
        db.query(
            IngestedArticle.id,
            IngestedArticle.title,
            IngestedArticle.summary,
            func.substr(IngestedArticle.content_text, 1, EDITORIAL_EXCERPT_LIMIT),
        )
        .join(selected, selected.c.id == IngestedArticle.id)
        .all()
    )
    updated = 0
    for article_id, title, summary, excerpt in rows:
        assessment = resolve_editorial_fit(stored=None, title=title, summary=summary, content_text=excerpt)
        updated += (
            db.query(IngestedArticle)
            .filter(IngestedArticle.id == article_id, IngestedArticle.editorial_score_total.is_(None))
            .update({IngestedArticle.editorial_score_total: assessment["score"]}, synchronize_session=False)
        )
    return {"success": True, "updated": updated, "remaining": missing.count()}


@router.post("/articles/{article_id}/prepare-video", response_model=PrepareVideoResponse)
def prepare_video(
    article_id: str,
    include_story_images: bool = Query(True),
    auto_select: bool = Query(True),
    sort_by_relevance: bool = Query(True),
    db: Session = Depends(get_db),
):
    try:
        result = prepare_video_metadata(
            db,
            article_id,
            include_story_images=include_story_images,
            auto_select=auto_select,
            sort_by_relevance=sort_by_relevance,
        )
        return PrepareVideoResponse(**result)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/media-jobs", response_model=MediaGenerationJobListResponse)
def list_media_jobs_route(
    status: Optional[str] = Query(None, description="pending|running|succeeded|failed"),
    article_id: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    data = list_media_jobs(
        db,
        status=status,
        article_id=article_id,
        limit=limit,
        offset=offset,
    )
    return {"success": True, **data}


@router.post("/media-jobs/{job_id}/cancel", response_model=MediaGenerationJobCancelResponse)
def cancel_media_job_route(job_id: str, db: Session = Depends(get_db)):
    result = cancel_media_job(db, job_id)
    if not result.get("ok"):
        reason = result.get("reason")
        if reason == "not_found":
            raise HTTPException(status_code=404, detail="出片任务不存在")
        raise HTTPException(
            status_code=400,
            detail=f"无法取消：{reason}" + (f" ({result.get('status')})" if result.get("status") else ""),
        )
    db.commit()
    return {"success": True, **{k: v for k, v in result.items() if k != "ok"}}


@router.post("/media-jobs/{job_id}/retry", response_model=MediaGenerationJobRetryResponse)
def retry_media_job_route(
    job_id: str,
    include_story_images: bool = Query(False),
    force_score_images: bool = Query(False),
    db: Session = Depends(get_db),
):
    result = retry_media_job(
        db,
        job_id,
        include_story_images=include_story_images,
        force_score_images=force_score_images,
    )
    if not result.get("ok"):
        reason = result.get("reason")
        if reason == "not_found":
            raise HTTPException(status_code=404, detail="出片任务不存在")
        if reason == "article_not_found":
            raise HTTPException(status_code=404, detail="关联文章不存在")
        if reason == "still_active":
            raise HTTPException(
                status_code=409,
                detail=f"任务仍在{result.get('status') or '执行'}中，请先停止或等待完成后再重试",
            )
        raise HTTPException(status_code=409, detail="无法重新入队")
    db.commit()
    return {
        "success": True,
        "job_id": result.get("job_id"),
        "article_id": result["article_id"],
        "source_job_id": result["source_job_id"],
        "already_running": bool(result.get("already_running")),
        "enqueued": not result.get("already_running"),
    }


@router.get("/media-jobs/{job_id}", response_model=MediaGenerationJobDetailResponse)
def get_media_job_route(job_id: str, db: Session = Depends(get_db)):
    detail = get_media_job_detail(db, job_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="出片任务不存在")
    return {"success": True, "job": detail}


@router.get("/media-jobs/{job_id}/logs", response_model=MediaJobLogTailResponse)
def get_media_job_logs_route(
    job_id: str,
    lines: int = Query(400, ge=50, le=1500),
    log_name: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    job = db.get(MediaGenerationJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="出片任务不存在")
    tail = tail_logs_for_media_job(
        job_id=job_id,
        article_id=job.article_id,
        lines=lines,
        log_name=log_name,
    )
    return {"success": True, **tail}


@router.post("/articles/{article_id}/render-media")
def render_media_from_aligned_draft(
    article_id: str,
    db: Session = Depends(get_db),
):
    """One-click render for aligned viral-ref drafts. Does not reuse /media-pipeline/retry."""
    import json as _json

    from services.viral_ref import jobs as viral_jobs
    from services.viral_ref.links import get_link, snapshot_is_aligned

    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    link = get_link(db, article_id=article_id)
    snapshot = None
    if row.video_draft_json:
        try:
            draft = _json.loads(row.video_draft_json)
            snapshot = draft.get("viral_ref") if isinstance(draft, dict) else None
        except _json.JSONDecodeError:
            snapshot = None
    job = viral_jobs.get_job(link["job_id"]) if link else None
    if not snapshot_is_aligned(link=link, snapshot=snapshot, job=job):
        raise HTTPException(status_code=409, detail="参考结构未对齐，请先生成草稿")
    if has_active_media_job(db, article_id):
        return {"success": True, "enqueued": True, "already_running": True}
    pipeline_config = {
        "skip_if_done": False,
        "generate_content": False,
        "reuse_selected_images": True,
        "prepare_video": True,
        "render_video": True,
    }
    media_job = enqueue_media_job(
        db,
        article_id,
        trigger_reason="viral_ref_render",
        final_grade=row.score_grade or "C",
        final_total=float(row.score_total or 0),
        pipeline_config=pipeline_config,
        force=True,
    )
    if not media_job:
        raise HTTPException(status_code=409, detail="无法入队渲染")
    return {"success": True, "enqueued": True, "job_id": media_job.id}


@router.post("/articles/{article_id}/media-pipeline/retry")
def retry_media_pipeline(
    article_id: str,
    include_story_images: bool = Query(False),
    force_score_images: bool = Query(False),
    template_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    from services.ingestion.media_pipeline_trigger import build_manual_media_retry_config

    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if include_story_images and not row.story_id:
        raise HTTPException(status_code=400, detail="该文章无同题聚类，无法使用同题图片出片")

    from services.ingestion.media_pipeline import article_has_persisted_video_draft

    pipeline_config = build_manual_media_retry_config(
        include_story_images=include_story_images,
        has_video_draft=article_has_persisted_video_draft(row),
        force_score_images=force_score_images,
    )
    if template_id:
        pipeline_config["render_template_id"] = template_id
        pipeline_config["post_score_automation"] = {
            "media_pipeline": {"render_template_id": template_id}
        }
    if has_active_media_job(db, article_id):
        return {
            "success": True,
            "enqueued": True,
            "already_running": True,
            "include_story_images": include_story_images,
            "force_score_images": force_score_images,
        }
    if row.score_grade and row.score_total is not None:
        job = enqueue_media_job(
            db,
            article_id,
            trigger_reason="manual_retry",
            final_grade=row.score_grade,
            final_total=float(row.score_total),
            pipeline_config=pipeline_config,
            force=True,
        )
        if job:
            db.commit()
            return {
                "success": True,
                "enqueued": True,
                "job_id": job.id,
                "include_story_images": include_story_images,
                "force_score_images": force_score_images,
            }
    try:
        result = run_media_pipeline(db, article_id, config=pipeline_config)
        db.commit()
        return {
            "success": True,
            "enqueued": False,
            "include_story_images": include_story_images,
            "force_score_images": force_score_images,
            **result,
        }
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/articles/{article_id}/rerender-playbook")
def rerender_playbook(
    article_id: str,
    template_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    from services.ingestion.media_pipeline import playbook_rerender_config

    row = db.get(IngestedArticle, article_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Article not found")
    config = playbook_rerender_config()
    wanted = (template_id or "").strip()
    if wanted:
        config["render_template_id"] = wanted
        media = config.setdefault("post_score_automation", {}).setdefault("media_pipeline", {})
        media["render_template_id"] = wanted
    result = run_media_pipeline(db, article_id, config=config)
    db.commit()
    return {"success": True, **result}


@router.post("/articles/{article_id}/cover/retry")
def retry_article_cover(
    article_id: str,
    template_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    try:
        result = render_cover_for_article(db, article_id, template_id=template_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if not result.get("success"):
        raise HTTPException(
            status_code=400,
            detail=result.get("message") or result.get("error") or "封面生成失败",
        )
    db.commit()
    return result


@router.get("/stories")
def list_stories(
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(Story).order_by(Story.updated_at.desc())
    total = query.count()
    rows = query.offset(offset).limit(limit).all()
    return {
        "success": True,
        "total": total,
        "stories": [_story_brief(r) for r in rows],
    }


@router.get("/stories/{story_id}", response_model=StoryOut)
def get_story(story_id: str, db: Session = Depends(get_db)):
    row = db.get(Story, story_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Story not found")
    return _story_brief(row)


@router.get("/stories/{story_id}/articles")
def story_articles(story_id: str, db: Session = Depends(get_db)):
    if db.get(Story, story_id) is None:
        raise HTTPException(status_code=404, detail="Story not found")
    links = db.query(StoryArticle).filter_by(story_id=story_id).all()
    mode = article_batch_read_mode()
    if mode == "shadow":
        legacy_rows = _legacy_linked_article_rows(db, links)
        legacy_published = published_ingestion_ids(db, [article.id for article, _link in legacy_rows])
        articles = _serialize_linked_articles(db, legacy_rows, legacy_published, include_similarity=True)
        try:
            with shadow_read_scope(db) as can_compare:
                if can_compare:
                    article_map = load_articles_for_brief(db, [link.article_id for link in links])
                    batch_rows = [
                        (article_map[link.article_id], link)
                        for link in links
                        if link.article_id in article_map
                    ]
                    batch_published = published_ingestion_ids(
                        db, [article.id for article, _link in batch_rows]
                    )
                    image_info, primary_map = load_article_read_metadata(
                        db, [article for article, _link in batch_rows]
                    )
                    batch_articles = _serialize_linked_articles(
                        db,
                        batch_rows,
                        batch_published,
                        include_similarity=True,
                        image_info=image_info,
                        primary_map=primary_map,
                    )
                    if [a.id for a, _ in batch_rows] != [a.id for a, _ in legacy_rows] or batch_articles != articles:
                        logger.warning("article batch response mismatch path=story_articles story_id={}", story_id)
        except Exception as exc:
            logger.warning(
                "article batch shadow candidate failed path=story_articles story_id={} error_type={}",
                story_id,
                type(exc).__name__,
            )
    else:
        if mode == "off":
            article_rows = _legacy_linked_article_rows(db, links)
            articles = _serialize_linked_articles(
                db,
                article_rows,
                published_ingestion_ids(db, [article.id for article, _link in article_rows]),
                include_similarity=True,
            )
        else:
            article_map = load_articles_for_brief(db, [link.article_id for link in links])
            article_rows = [
                (article_map[link.article_id], link)
                for link in links
                if link.article_id in article_map
            ]
            image_info, primary_map = load_article_read_metadata(
                db, [article for article, _link in article_rows]
            )
            published_ids = published_ingestion_ids(db, [article.id for article, _ in article_rows])
            articles = _serialize_linked_articles(
                db,
                article_rows,
                published_ids,
                include_similarity=True,
                image_info=image_info,
                primary_map=primary_map,
            )
    return {"success": True, "story_id": story_id, "articles": articles}


@router.get("/stories/{story_id}/assets")
def story_assets(story_id: str, db: Session = Depends(get_db)):
    if db.get(Story, story_id) is None:
        raise HTTPException(status_code=404, detail="Story not found")
    rows = (
        db.query(StoryAsset)
        .filter_by(story_id=story_id)
        .order_by(StoryAsset.sort_order)
        .all()
    )
    return {
        "success": True,
        "story_id": story_id,
        "assets": [_story_asset_out(r) for r in rows],
    }


@router.post("/stories/{story_id}/expand")
def expand_story(story_id: str, db: Session = Depends(get_db)):
    if db.get(Story, story_id) is None:
        raise HTTPException(status_code=404, detail="Story not found")
    count = expand_story_assets(db, story_id)
    return {"success": True, "story_id": story_id, "image_assets": count}


@router.post("/stories/merge")
def merge_stories(body: MergeStoriesRequest, db: Session = Depends(get_db)):
    if len(body.article_ids) < 2:
        raise HTTPException(status_code=400, detail="至少需要 2 篇文章")
    try:
        story_id, correction_id = merge_articles_into_story(
            db, body.article_ids, return_correction_id=True
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "story_id": story_id, "correction_id": correction_id}


@router.post("/stories/{story_id}/split")
def split_story_article(
    story_id: str,
    body: SplitStoryArticleRequest,
    db: Session = Depends(get_db),
):
    try:
        new_story_id, correction_id = split_article_from_story(
            db,
            story_id,
            body.article_id,
            expected_article_ids=body.expected_article_ids,
        )
    except ValueError as exc:
        detail = str(exc)
        status_code = 409 if "changed" in detail.lower() else 404
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return {
        "success": True,
        "story_id": story_id,
        "new_story_id": new_story_id,
        "correction_id": correction_id,
    }


@router.post("/stories/corrections/{correction_id}/undo")
def undo_story_correction_endpoint(
    correction_id: str,
    db: Session = Depends(get_db),
):
    try:
        result = undo_story_correction(db, correction_id)
    except ValueError as exc:
        detail = str(exc)
        status_code = 409 if "changed" in detail.lower() or "already" in detail.lower() else 404
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return {"success": True, **result}


@router.get("/stories/corrections/latest")
def latest_story_correction(db: Session = Depends(get_db)):
    row = (
        db.query(StoryClusterCorrection)
        .filter_by(active=True)
        .order_by(StoryClusterCorrection.created_at.desc(), StoryClusterCorrection.id.desc())
        .first()
    )
    if row is None:
        return {"success": True, "correction": None}
    return {
        "success": True,
        "correction": {
            "id": row.id,
            "action": row.action,
            "created_at": row.created_at,
        },
    }


@router.post("/stories/ai-review")
def ai_review_stories(
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
):
    from services.ingestion.story_cluster_review import run_cluster_review

    result = run_cluster_review(db, limit=limit)
    return {"success": True, **result}


@router.post("/stories/{story_id}/ai-review")
def ai_review_story(story_id: str, db: Session = Depends(get_db)):
    from services.ingestion.story_cluster_review import review_single_story

    try:
        result = review_single_story(db, story_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"success": True, **result}


@router.get("/articles/{article_id}/related")
def related_articles(article_id: str, db: Session = Depends(get_db)):
    article = db.get(IngestedArticle, article_id)
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if not article.story_id:
        return {"success": True, "story_id": None, "articles": [], "assets": []}
    links = (
        db.query(StoryArticle)
        .filter_by(story_id=article.story_id)
        .filter(StoryArticle.article_id != article_id)
        .all()
    )
    mode = article_batch_read_mode()
    if mode == "shadow":
        legacy_rows = _legacy_linked_article_rows(db, links)
        legacy_published = published_ingestion_ids(db, [other.id for other, _link in legacy_rows])
        articles = _serialize_linked_articles(db, legacy_rows, legacy_published)
        try:
            with shadow_read_scope(db) as can_compare:
                if can_compare:
                    article_map = load_articles_for_brief(db, [link.article_id for link in links])
                    batch_rows = [
                        (article_map[link.article_id], link)
                        for link in links
                        if link.article_id in article_map
                    ]
                    batch_published = published_ingestion_ids(
                        db, [other.id for other, _link in batch_rows]
                    )
                    image_info, primary_map = load_article_read_metadata(
                        db, [other for other, _link in batch_rows]
                    )
                    batch_articles = _serialize_linked_articles(
                        db,
                        batch_rows,
                        batch_published,
                        image_info=image_info,
                        primary_map=primary_map,
                    )
                    if [a.id for a, _ in batch_rows] != [a.id for a, _ in legacy_rows] or batch_articles != articles:
                        logger.warning("article batch response mismatch path=related_articles article_id={}", article_id)
        except Exception as exc:
            logger.warning(
                "article batch shadow candidate failed path=related_articles article_id={} error_type={}",
                article_id,
                type(exc).__name__,
            )
    elif mode == "off":
        others = _legacy_linked_article_rows(db, links)
        articles = _serialize_linked_articles(
            db,
            others,
            published_ingestion_ids(db, [other.id for other, _link in others]),
        )
    else:
        article_map = load_articles_for_brief(db, [link.article_id for link in links])
        others = [
            (article_map[link.article_id], link)
            for link in links
            if link.article_id in article_map
        ]
        image_info, primary_map = load_article_read_metadata(
            db, [other for other, _link in others]
        )
        articles = _serialize_linked_articles(
            db,
            others,
            published_ingestion_ids(db, [other.id for other, _link in others]),
            image_info=image_info,
            primary_map=primary_map,
        )
    assets = (
        db.query(StoryAsset)
        .filter_by(story_id=article.story_id, asset_type="image")
        .order_by(StoryAsset.sort_order)
        .all()
    )
    return {
        "success": True,
        "story_id": article.story_id,
        "articles": articles,
        "assets": [_story_asset_out(a) for a in assets],
    }


@router.post("/reload-config")
def reload_config(db: Session = Depends(get_db)):
    rows = sync_sources_to_db(db)
    return {"success": True, "count": len(rows)}


def _cover_local_path(db: Session, article_id: str) -> str | None:
    row = (
        db.query(ArticleImage)
        .filter_by(article_id=article_id, download_status="ok")
        .filter(ArticleImage.local_path.isnot(None))
        .order_by(ArticleImage.sort_order)
        .first()
    )
    if row and row.local_path:
        return to_data_url_path(row.local_path)
    return None


def _parse_breakdown(row: IngestedArticle) -> dict | None:
    if not row.score_breakdown_json:
        return None
    try:
        breakdown = json.loads(row.score_breakdown_json)
        return breakdown if isinstance(breakdown, dict) else None
    except (TypeError, json.JSONDecodeError):
        return None


def _dual_score_fields(row: IngestedArticle) -> dict:
    breakdown = _parse_breakdown(row)
    if not breakdown:
        return {}
    final = breakdown.get("final") or {}
    viral = breakdown.get("viral") or {}
    return {
        "viral_score_total": final.get("viral_total", viral.get("total")),
        "viral_score_grade": final.get("viral_grade", viral.get("grade")),
        "publish_tier": final.get("publish_tier"),
    }


def _parse_video_draft(row: IngestedArticle) -> dict | None:
    if not row.video_draft_json:
        return None
    try:
        data = json.loads(row.video_draft_json)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def _parse_video_prep_status(row: IngestedArticle) -> dict | None:
    if not row.video_prep_status_json:
        return None
    try:
        data = json.loads(row.video_prep_status_json)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


def _parse_selected_images(row: IngestedArticle) -> list[dict]:
    if not row.selected_images_json:
        return []
    try:
        data = json.loads(row.selected_images_json)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _story_primary_map(db: Session, story_ids: set[str]) -> dict[str, str | None]:
    if not story_ids:
        return {}
    rows = (
        db.query(Story.id, Story.primary_article_id)
        .filter(Story.id.in_(story_ids))
        .all()
    )
    return {row.id: row.primary_article_id for row in rows}


def _cover_display_revision(path: str | None) -> str | None:
    from services.publishing.path_guard import cover_display_revision

    return cover_display_revision(path)


def _article_brief(
    row: IngestedArticle,
    db: Session,
    *,
    story_primary_map: dict[str, str | None] | None = None,
    has_published: bool = False,
    image_info: tuple[int, str | None] | None = None,
) -> dict:
    restore_generated_media_paths(row)
    if image_info is None:
        img_count = db.query(ArticleImage).filter_by(article_id=row.id).count()
        cover_local = _cover_local_path(db, row.id)
    else:
        img_count, cover_local = image_info
    primary_id = None
    if row.story_id:
        if story_primary_map is not None:
            primary_id = story_primary_map.get(row.story_id)
        else:
            story = db.get(Story, row.story_id)
            primary_id = story.primary_article_id if story else None
    return {
        "id": row.id,
        "source_id": row.source_id,
        "title": row.title,
        "summary": row.summary,
        "canonical_url": row.canonical_url,
        "published_at": as_beijing_wallclock(row.published_at),
        "theme": row.theme,
        "status": row.status,
        "cover_image_url": row.cover_image_url,
        "cover_local_path": cover_local,
        "view_count": row.view_count,
        "score_total": row.score_total,
        "score_grade": row.score_grade,
        "editorial_score_total": row.editorial_score_total,
        **_dual_score_fields(row),
        "score_comment": row.score_comment,
        "scored_at": row.scored_at,
        "image_count": img_count,
        "story_id": row.story_id,
        "story_primary_article_id": primary_id,
        "is_story_primary": bool(primary_id and primary_id == row.id),
        "created_at": row.created_at,
        "video_draft_generated_at": row.video_draft_generated_at,
        "video_prep_at": row.video_prep_at,
        "video_prep_ready": row.video_prep_at is not None,
        "media_pipeline_status": row.media_pipeline_status,
        "generated_video_path": row.generated_video_path,
        "generated_cover_path": row.generated_cover_path,
        "generated_cover_rev": _cover_display_revision(row.generated_cover_path),
        "has_generated_video": bool(row.generated_video_path),
        "has_published": bool(has_published),
    }


def _evaluation_content_description(ev: ImageRelevanceEvaluation | None) -> str | None:
    if ev is None:
        return None
    if ev.content_description:
        return ev.content_description
    if ev.breakdown_json:
        try:
            value = json.loads(ev.breakdown_json).get("content_description")
            if value:
                return str(value)
        except json.JSONDecodeError:
            pass
    return ev.caption


def _evaluation_image_extra(ev: ImageRelevanceEvaluation | None) -> dict:
    if ev is None or not ev.breakdown_json:
        return {}
    try:
        breakdown = json.loads(ev.breakdown_json)
    except json.JSONDecodeError:
        return {}
    dims = breakdown.get("dimensions") or {}
    cover = dims.get("cover_fit") or {}
    figure = dims.get("figure_prominence") or {}
    flash = dims.get("flash_fit") or {}
    width = int(breakdown.get("width") or 0)
    height = int(breakdown.get("height") or 0)
    orientation = None
    if width > 0 and height > 0:
        ratio = width / height
        if ratio >= 1.25:
            orientation = "landscape"
        elif ratio <= 1.0:
            orientation = "portrait"
        else:
            orientation = "square"
    spread = breakdown.get("spread_score")
    named = (breakdown.get("editorial") or {}).get("named_figure")
    figure_score = figure.get("score") if named not in (None, "", "n/a") else None
    return {
        "cover_fit_score": spread if spread is not None else cover.get("score"),
        "figure_prominence_score": figure_score,
        "flash_fit_score": spread if spread is not None else flash.get("score"),
        "spread_score": spread,
        "frame_verdict": breakdown.get("frame_verdict"),
        "intended_message": breakdown.get("intended_message"),
        "orientation": orientation,
        "is_animated": bool(breakdown.get("is_animated")),
        "width": width or None,
        "height": height or None,
        "score_breakdown": breakdown,
    }


def _article_full(row: IngestedArticle, db: Session) -> IngestedArticleOut:
    restore_generated_media_paths(row)
    images = (
        db.query(ArticleImage)
        .filter_by(article_id=row.id)
        .order_by(ArticleImage.sort_order)
        .all()
    )
    evals = {
        (e.source_type, e.source_id): e
        for e in db.query(ImageRelevanceEvaluation).filter_by(article_id=row.id).all()
    }
    breakdown = _parse_breakdown(row)
    editorial = resolve_editorial_fit(
        stored=(breakdown or {}).get("editorial_fit"),
        title=row.title,
        summary=row.summary,
        content_text=row.content_text,
    )
    return IngestedArticleOut(
        id=row.id,
        source_id=row.source_id,
        canonical_url=row.canonical_url,
        title=row.title,
        summary=row.summary,
        published_at=as_beijing_wallclock(row.published_at),
        theme=row.theme,
        status=row.status,
        created_at=row.created_at,
        cover_image_url=row.cover_image_url,
        view_count=row.view_count,
        score_total=row.score_total,
        score_grade=row.score_grade,
        editorial_score_total=editorial["score"],
        editorial_fit=editorial,
        **_dual_score_fields(row),
        score_breakdown=breakdown,
        score_comment=row.score_comment,
        scored_at=row.scored_at,
        content_text=row.content_text,
        video_draft_generated_at=row.video_draft_generated_at,
        video_prep_at=row.video_prep_at,
        video_draft=_parse_video_draft(row),
        video_prep_status=_parse_video_prep_status(row),
        generated_video_path=row.generated_video_path,
        generated_cover_path=row.generated_cover_path,
        generated_cover_rev=_cover_display_revision(row.generated_cover_path),
        generated_video_at=row.generated_video_at,
        selected_bgm_path=row.selected_bgm_path,
        media_pipeline_status=row.media_pipeline_status,
        playbook_force_current=bool(row.playbook_force_current),
        selected_images=_parse_selected_images(row),
        images=[
            ArticleImageOut(
                id=i.id,
                original_url=i.original_url,
                local_path=to_data_url_path(i.local_path) if i.local_path else None,
                download_status=i.download_status,
                sort_order=i.sort_order,
                relevance_score=ev.relevance_score if (ev := evals.get(("article_image", i.id))) else None,
                relevance_grade=ev.relevance_grade if ev else None,
                relevance_rank=ev.relevance_rank if ev else None,
                caption=ev.caption if ev else None,
                content_description=_evaluation_content_description(ev),
                verdict=ev.verdict if ev else None,
                **_evaluation_image_extra(ev if (ev := evals.get(("article_image", i.id))) else None),
            )
            for i in images
        ],
    )


def _story_brief(row: Story) -> StoryOut:
    return StoryOut(
        id=row.id,
        canonical_title=row.canonical_title,
        article_count=row.article_count,
        primary_article_id=row.primary_article_id,
        cluster_method=row.cluster_method,
        cluster_score=row.cluster_score,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _story_asset_out(row: StoryAsset) -> StoryAssetOut:
    payload = {}
    try:
        payload = json.loads(row.payload_json or "{}")
    except json.JSONDecodeError:
        pass
    local_path = payload.get("local_path")
    return StoryAssetOut(
        id=row.id,
        asset_type=row.asset_type,
        source_article_id=row.source_article_id,
        original_url=payload.get("original_url"),
        local_path=to_data_url_path(local_path) if local_path else None,
        download_status=payload.get("download_status"),
        sort_order=row.sort_order,
    )
