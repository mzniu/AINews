"""Pydantic schemas for ingestion API."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class IngestionSourceOut(BaseModel):
    id: str
    slug: str
    display_name: str
    adapter_class: str
    enabled: bool
    schedule_cron: str
    last_run_at: Optional[datetime] = None
    last_success_at: Optional[datetime] = None
    last_error: Optional[str] = None


class ArticleImageOut(BaseModel):
    id: str
    original_url: str
    local_path: Optional[str] = None
    download_status: str
    sort_order: int
    relevance_score: Optional[float] = None
    relevance_grade: Optional[str] = None
    relevance_rank: Optional[int] = None
    caption: Optional[str] = None
    content_description: Optional[str] = None
    verdict: Optional[str] = None
    cover_fit_score: Optional[float] = None
    figure_prominence_score: Optional[float] = None
    flash_fit_score: Optional[float] = None
    spread_score: Optional[float] = None
    frame_verdict: Optional[str] = None
    intended_message: Optional[str] = None
    orientation: Optional[str] = None
    is_animated: Optional[bool] = None
    width: Optional[int] = None
    height: Optional[int] = None
    score_breakdown: Optional[Dict[str, Any]] = None


class IngestedArticleOut(BaseModel):
    id: str
    source_id: str
    canonical_url: str
    title: str
    summary: Optional[str] = None
    published_at: Optional[datetime] = None
    theme: Optional[str] = None
    status: str
    created_at: datetime
    cover_image_url: Optional[str] = None
    view_count: Optional[int] = None
    score_total: Optional[float] = None
    score_grade: Optional[str] = None
    viral_score_total: Optional[float] = None
    viral_score_grade: Optional[str] = None
    editorial_score_total: Optional[float] = None
    editorial_fit: Optional[Dict[str, Any]] = None
    publish_tier: Optional[str] = None
    score_breakdown: Optional[Dict[str, Any]] = None
    score_comment: Optional[str] = None
    scored_at: Optional[datetime] = None
    content_text: Optional[str] = None
    video_draft_generated_at: Optional[datetime] = None
    video_prep_at: Optional[datetime] = None
    video_draft: Optional[Dict[str, Any]] = None
    video_prep_status: Optional[Dict[str, Any]] = None
    generated_video_path: Optional[str] = None
    generated_cover_path: Optional[str] = None
    generated_cover_rev: Optional[str] = None
    generated_video_at: Optional[datetime] = None
    selected_bgm_path: Optional[str] = None
    media_pipeline_status: Optional[str] = None
    selected_images: List[Dict[str, Any]] = Field(default_factory=list)
    images: List[ArticleImageOut] = Field(default_factory=list)
    playbook_force_current: bool = False


class PlaybookFlagsRequest(BaseModel):
    force_current_playbook: bool = False


class ScoreArticleRequest(BaseModel):
    use_llm: bool = True


class BatchScoreRequest(BaseModel):
    article_ids: List[str] = Field(default_factory=list)
    use_llm: bool = False
    source_id: Optional[str] = None
    limit: int = Field(default=50, ge=1, le=200)


class BatchEditorialScoreRequest(BaseModel):
    source_id: Optional[str] = None
    limit: int = Field(default=200, ge=1, le=500)


class MediaGenerationJobSummary(BaseModel):
    id: str
    article_id: str
    article_title: Optional[str] = None
    status: str
    trigger_reason: Optional[str] = None
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    error_message: Optional[str] = None
    success: Optional[bool] = None
    video_rendered: Optional[bool] = None
    render_template_id: Optional[str] = None
    layout_kind: Optional[str] = None


class MediaGenerationJobListResponse(BaseModel):
    success: bool = True
    total: int
    active_count: int
    pending_count: int = 0
    running_count: int = 0
    items: List[MediaGenerationJobSummary]


class MediaGenerationJobCancelResponse(BaseModel):
    success: bool = True
    job_id: str
    article_id: str
    was_running: bool = False


class MediaGenerationJobRetryResponse(BaseModel):
    success: bool = True
    job_id: Optional[str] = None
    article_id: str
    source_job_id: str
    already_running: bool = False
    enqueued: bool = True


class MediaGenerationJobDetailResponse(BaseModel):
    success: bool = True
    job: Dict[str, Any]


class MediaJobLogTailResponse(BaseModel):
    success: bool = True
    text: str = ""
    truncated: bool = False
    path: Optional[str] = None
    matched_lines: int = 0
    log_files_scanned: List[str] = Field(default_factory=list)


class JobOut(BaseModel):
    id: str
    job_type: str
    source_id: str
    status: str
    created_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    error_message: Optional[str] = None


class CrawlJobSummary(BaseModel):
    id: str
    job_type: str
    source_id: str
    source_name: Optional[str] = None
    status: str
    excerpt: str = ""
    created_at: Optional[datetime] = None
    started_at: Optional[datetime] = None
    heartbeat_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
    error_message: Optional[str] = None


class CrawlJobListResponse(BaseModel):
    success: bool = True
    total: int
    pending_count: int = 0
    running_count: int = 0
    items: List[CrawlJobSummary]


class CrawlJobDetailResponse(BaseModel):
    success: bool = True
    job: Dict[str, Any]


class BatchSelectRequest(BaseModel):
    article_ids: List[str]


class HotRadarItemOut(BaseModel):
    rank: int
    title: str
    url: str
    heat_label: Optional[str] = None
    heat_value: Optional[int] = None
    external_id: Optional[str] = None
    board_id: Optional[str] = None
    board_hashid: Optional[str] = None
    board_label: Optional[str] = None
    matched_article_id: Optional[str] = None
    ingested: bool = False


class HotRadarBoardSnapshotOut(BaseModel):
    board_id: Optional[str] = None
    hashid: Optional[str] = None
    name: Optional[str] = None
    display: Optional[str] = None
    snapshot_id: Optional[str] = None
    fetched_at: Optional[datetime] = None
    item_count: int = 0
    error_message: Optional[str] = None
    status: str = "empty"
    items: List[HotRadarItemOut] = Field(default_factory=list)


class HotRadarSnapshotOut(BaseModel):
    snapshot_id: Optional[str] = None
    source: str
    board: str
    fetched_at: Optional[datetime] = None
    item_count: int = 0
    error_message: Optional[str] = None
    status: str = "empty"
    items: List[HotRadarItemOut] = Field(default_factory=list)
    boards: List[HotRadarBoardSnapshotOut] = Field(default_factory=list)
    config: Dict[str, Any] = Field(default_factory=dict)


class HotRadarDiscoveryJobOut(BaseModel):
    job_id: str
    status: str
    source_id: str
    url: Optional[str] = None
    title: Optional[str] = None
    board_id: Optional[str] = None
    board_label: Optional[str] = None
    rank: Optional[int] = None
    heat_label: Optional[str] = None
    article_id: Optional[str] = None
    outcome: Optional[str] = None
    error_message: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


class HotRadarDiscoveryQueueOut(BaseModel):
    items: List[HotRadarDiscoveryJobOut] = Field(default_factory=list)
    summary: Dict[str, int] = Field(default_factory=dict)
    limit: int = 50
    hours: int = 72


class HotRadarArticleMatchOut(BaseModel):
    article_id: str
    article_title: str
    article_url: str
    score_total: Optional[float] = None
    score_grade: Optional[str] = None
    viral_score_total: Optional[float] = None
    viral_score_grade: Optional[str] = None
    publish_tier: Optional[str] = None
    scored_at: Optional[datetime] = None
    matched: bool
    match: Optional[Dict[str, Any]] = None
    stored_match: Optional[Dict[str, Any]] = None
    hot_radar_dimension: Optional[Dict[str, Any]] = None
    snapshot: Dict[str, Any] = Field(default_factory=dict)
    config: Dict[str, Any] = Field(default_factory=dict)


class PatchVideoDraftRequest(BaseModel):
    main_line1: Optional[str] = None
    main_line2: Optional[str] = None
    short_title: Optional[str] = None
    sub_title: Optional[str] = None
    sub_title2: Optional[str] = None
    summary: Optional[str] = None
    tags: Optional[str] = None
    first_comment: Optional[str] = None


class PrepareVideoResponse(BaseModel):
    success: bool
    article_id: str
    metadata: Dict[str, Any]
    metadata_path: str
    content: str
    title: str
    images: List[Dict[str, Any]]
    story_id: Optional[str] = None
    story_merged_images: List[Dict[str, Any]] = Field(default_factory=list)
    auto_selected_images: List[Dict[str, Any]] = Field(default_factory=list)
    video_draft: Optional[Dict[str, Any]] = None
    generated_video_path: Optional[str] = None
    generated_cover_path: Optional[str] = None
    media_pipeline_status: Optional[str] = None


class ScoreImagesRequest(BaseModel):
    force: bool = False
    include_story_images: bool = True


class ImageRelevanceOut(BaseModel):
    source_type: str
    source_id: str
    original_url: str
    local_path: Optional[str] = None
    relevance_score: Optional[float] = None
    relevance_grade: Optional[str] = None
    relevance_rank: Optional[int] = None
    caption: Optional[str] = None
    content_description: Optional[str] = None
    verdict: Optional[str] = None
    auto_selected: bool = False
    spread_score: Optional[float] = None
    frame_verdict: Optional[str] = None
    intended_message: Optional[str] = None
    cover_fit_score: Optional[float] = None
    figure_prominence_score: Optional[float] = None
    flash_fit_score: Optional[float] = None
    breakdown: Optional[Dict[str, Any]] = None


class ScoreImagesResponse(BaseModel):
    success: bool
    article_id: str
    scored_count: int
    skipped_count: int
    vl_calls: int
    duration_ms: int
    vision_profile_id: Optional[str] = None
    scorer_version: str
    from_cache: bool = False
    images: List[ImageRelevanceOut] = Field(default_factory=list)
    summary: Dict[str, Any] = Field(default_factory=dict)


class DeleteArticleImageResponse(BaseModel):
    success: bool
    article_image_id: str
    article_id: str
    deleted_evaluations: int = 0
    deleted_files: List[str] = Field(default_factory=list)


class ImageAssetOut(BaseModel):
    id: str
    article_id: str
    article_title: str
    source_type: str
    source_id: str
    original_url: str
    local_path: Optional[str] = None
    relevance_score: Optional[float] = None
    relevance_grade: Optional[str] = None
    relevance_rank: Optional[int] = None
    caption: Optional[str] = None
    content_description: Optional[str] = None
    verdict: Optional[str] = None
    scored_at: Optional[datetime] = None
    scorer_version: Optional[str] = None
    cover_fit_score: Optional[float] = None
    figure_prominence_score: Optional[float] = None
    flash_fit_score: Optional[float] = None
    spread_score: Optional[float] = None
    frame_verdict: Optional[str] = None
    intended_message: Optional[str] = None
    orientation: Optional[str] = None
    is_animated: Optional[bool] = None
    width: Optional[int] = None
    height: Optional[int] = None
    score_breakdown: Optional[Dict[str, Any]] = None
    cosine_distance: Optional[float] = Field(
        None, description="pgvector cosine distance when search_mode=vector"
    )


class RescoreImageAssetResponse(BaseModel):
    success: bool
    article_id: str
    scored_count: int
    skipped_count: int
    vl_calls: int
    duration_ms: int
    scorer_version: str
    item: ImageAssetOut


class ImageAssetListResponse(BaseModel):
    success: bool
    total: int
    summary: Dict[str, Any] = Field(default_factory=dict)
    items: List[ImageAssetOut] = Field(default_factory=list)
    search_mode: Optional[str] = None
    total_is_approximate: bool = False
    sort_applied: Optional[str] = None


class StoryOut(BaseModel):
    id: str
    canonical_title: str
    article_count: int
    primary_article_id: Optional[str] = None
    cluster_method: str
    cluster_score: float
    created_at: datetime
    updated_at: datetime


class StoryAssetOut(BaseModel):
    id: str
    asset_type: str
    source_article_id: Optional[str] = None
    original_url: Optional[str] = None
    local_path: Optional[str] = None
    download_status: Optional[str] = None
    sort_order: int


class MergeStoriesRequest(BaseModel):
    article_ids: List[str]


class SplitStoryArticleRequest(BaseModel):
    article_id: str
    expected_article_ids: List[str]
