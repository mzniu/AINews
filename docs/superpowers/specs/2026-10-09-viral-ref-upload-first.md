# 爆款参考：上传优先（索引）

> **完整设计**见 [`2026-10-09-viral-ref-upload-first-design.md`](./2026-10-09-viral-ref-upload-first-design.md)。
>
> 已拍板：允许更换当前参考；Dashboard 展示最近参考任务；Phase 3 **仅生成草稿（不入渲染队列）**，另提供一键渲染。

## 目标

用户自行下载 MP4，在 **制作 → 爆款参考** 上传，系统生成结构蓝图（时长、分镜、hook/body/cta），再绑定资讯库文章生成草稿；渲染由用户单独触发。

## 非目标（本阶段）

- 抖音 / 视频号链接自动抓取与解密下载
- wx_channels_download 深度集成
- ASR / Whisper（Phase 4）
- 生成草稿时自动 `enqueue_media_job`

## 数据

- 目录：`data/viral_ref/jobs/{job_id}/`
  - `source.mp4`
  - `job.json` — 瘦元数据（不含完整分镜）
  - `blueprint.json` — 蓝图权威副本

## API（Phase 0）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/viral-ref/jobs` | 列表（Dashboard `limit=5`） |
| GET | `/api/viral-ref/jobs/{id}` | 详情 |
| POST | `/api/viral-ref/jobs/upload` | multipart |
| POST | `/api/viral-ref/jobs/analyze` | ffprobe + 场景切分 |

## 拆解逻辑 v1

1. `ffprobe` 时长与分辨率
2. `ffmpeg` `select=gt(scene,0.32)`
3. 切点不足则按约 3.5s 均分
4. 首段短 → `hook`，末段短 → `cta`，其余 `body`

## 后续（见完整设计分阶段）

- Phase 1：Dashboard 最近任务、列表瘦字段、文件删除
- Phase 2：当前链接表、更换参考、对齐/stale
- Phase 3：`generate-draft`（不入队）+ ingestion `render-media` 一键渲染
