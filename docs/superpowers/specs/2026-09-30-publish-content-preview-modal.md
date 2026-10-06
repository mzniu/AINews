# 发布内容预览 Modal（M1）

## 目标

候选池与发布队列表格标题可点开 Modal，查看平台化发布文案、封面与成片。

## 架构

- **深模块** `services/publishing/content_preview.py`：小接口 `preview_for_candidate` / `preview_for_job`，隐藏 path_guard、平台 limits、draft 解析。
- **公共 seam** `auto_publish.plan_ingestion_publish_job`：入队与候选预览共用规划（标题/封面/首评/合规）。
- **前端** `static/js/shared/publish_content_preview.js`：按需拉取 `GET /api/publishing/preview/*`，60s 内存缓存。

## API

- `GET /api/publishing/preview/candidate/{candidate_id}`
- `GET /api/publishing/preview/job/{job_id}`

响应模型：`PublishContentPreviewResponse`（`api/schemas/publishing_models.py`）。

## M1 范围

- 候选池、发布队列（含首评重试）标题点击。
- 文章组行预览 **代表 job**（`representativeJobId`）；M2 再做平台切换。
- Job 预览仅 **快照** + 素材库链接；M3 草稿对照。

## P2（2026-09-30）

- Job 预览：`live_draft_extras` + `draft_extras_label` 区分素材库草稿与入队快照。
- Job 预览：`platform_switch_options` 支持同篇多平台切换。
- `ContentPreviewError.http_status` + `raise_preview_http_error` 统一路由映射。

- Modal 内改稿、改封面。
- 列表 API 增加 cover 字段（避免列表变重）。
