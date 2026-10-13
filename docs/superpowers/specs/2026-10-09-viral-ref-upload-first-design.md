# 爆款参考 · 上传优先全流程设计

> 日期：2026-10-09  
> 状态：**设计稿（产品已拍板；首席架构师 2026-10-09 Request changes 已纳入）**  
> 审阅：首席架构师（见 §17）  
> 关联：资讯库 `media_pipeline`、`video_draft_json`、`media_generation_jobs`、工作台 Dashboard、配图素材库 relevance-first  
> 原则：**不自动下载平台视频**；用户自备 MP4；拆结构 → 绑选题 → **仅草稿** → 用户点 **一键渲染**

---

## 0. 已拍板产品决策（2026-10-09）

| ID | 议题 | 决策 |
|----|------|------|
| P1 | 绑定后换参考片 | **允许更换**。一篇文章同时只有一条**当前**参考；换新任务覆盖当前链接。已生成成片文件**不自动删除**。 |
| P2 | Dashboard | **要「最近参考任务」**卡片（与热榜并列量级），外加快捷操作「爆款参考」。Phase 1 **只读文件任务列表**，不依赖链接表、不要 `linked_article_count`。 |
| P3 | Phase 3 出片 | **默认仅生成草稿**。UI 另提供 **「一键渲染」**。生成草稿**禁止**写入 `media_generation_jobs`。 |

---

## 1. 问题与目标

### 1.1 背景

运营要复刻爆款的**节奏与结构**，而不是像素/旁白。平台自动下载不稳定，V1 不做。AINews 已有资讯入库 → 文案/配图/Remotion，缺「参考片 → 可执行蓝图 → 绑文章」这一位。

### 1.2 用户故事

1. 手动保存 MP4 → **制作 → 爆款参考**（或工作台最近任务）上传并拆解。  
2. 资讯库绑定已 `analyzed` 的任务（可随时换成另一条）。  
3. **生成草稿**：写 `video_draft_json` + 选图 + 时长快照；**不入渲染队列**。  
4. 核对后 **一键渲染** → `enqueue_media_job(..., force=True)`。  
5. 换参考或重拆解后草稿变 **未对齐**，渲染按钮禁用，须再生成草稿。

### 1.3 目标

| ID | 目标 | 可验收 |
|----|------|--------|
| G1 | 上传可靠 | ≤200MB；错误明确 |
| G2 | 结构可解释 | 时间轴 + hook/body/cta + 关键帧 |
| G3 | 成片打通 | 对齐草稿后渲染；镜头数 = 选图数；总时长相对参考允许 ±15%（受模板 min/max 钳制时以配置为准并打日志） |
| G4 | 可替换 | 一篇文章一条当前参考；更换立即未对齐 |
| G5 | 蓝图可演进 | schema `version` + 内容 `blueprint_revision` |
| G6 | 可观测 | 任务状态、analyze.log；生成/渲染失败可重试 |

### 1.4 非目标

| 非目标 | 说明 |
|--------|------|
| 自动下载 | 抖音/视频号 URL、wx_channels |
| 像素级复刻 / 多参考混剪 | 当前仅一条参考 |
| 自动渲染 / 自动发布 | 草稿 ≠ 成片 |
| 用 `media_generation_jobs` 跑草稿 | 该表只表示渲染队列 |
| 替换 `viral_scorer` | 分域并列 |
| 删除成片 | 换绑/删任务不删 `generated_video_path` |

---

## 2. 产品决策

| # | 议题 | V1 |
|---|------|-----|
| D1 | 媒体 | 文件 `data/viral_ref/jobs/{id}/`，大文件不进 SQLite |
| D2 | 当前绑定 | 表 `viral_ref_article_link`，`UNIQUE(ingestion_article_id)`；一条任务可绑多篇文章 |
| D3 | 拆解 | L1：ffprobe + 场景切分 + 关键帧 |
| D4 | 文案 | copy_agent / `generate_video_content`，不抄旁白 |
| D5 | 配图 | **只在 generate-draft 选一次**；渲染不得重选 |
| D6 | 时长 | **对齐且有效**的草稿快照优先；否则模板查表。`resolve_ingested_clip_durations(count, template)` **保持查表**，不读 viral_ref 目录 |
| D7 | 打法 | 可选 playbook |
| D8 | 删除任务 | 删文件 + 解除所有当前链接；成片保留；快照变无效（见对齐不变量） |
| D9 | 换参考 | upsert 链接；`replaced_from_job_id` **立刻写在链接行** |
| D10 | 草稿 vs 渲染 | P3；一键渲染是 ingestion 专用 enqueue，**不是** `/media-pipeline/retry` |
| D11 | Dashboard | `GET /api/viral-ref/jobs?limit=5` 瘦字段 |

---

## 3. 架构选型

**采用：文件任务 + 轻量当前链接表 + 草稿内快照。**

- 任务 = 媒体/拆解实体。  
- 链接 = 文章的当前 `job_id`。  
- `video_draft_json.viral_ref` = 渲染唯一允许读取的结构快照，且须满足 **对齐不变量**，否则 **inert**（当不存在）。

否决：视频进 DB；只把蓝图塞进 draft（无法在未选题前沉淀、无法 Dashboard 列任务）。

---

## 4. 流程与状态

```mermaid
flowchart LR
  U[本地 MP4] --> UP[上传] --> AN[拆解] --> BP[blueprint.json]
  IL[资讯文章] --> LNK[当前链接]
  BP --> LNK
  LNK --> GEN[生成草稿]
  GEN --> EDIT[核对]
  EDIT --> REN[一键渲染 enqueue]
```

### 4.1 对齐不变量（渲染与时长的唯一开关）

快照 **有效（aligned）** 当且仅当：

1. 存在 `viral_ref_article_link` 行；且  
2. `link.job_id == draft.viral_ref.job_id`；且  
3. `draft.viral_ref.blueprint_revision ==` 该 job **当前** `blueprint_revision`；且  
4. 该 job 状态为 `analyzed`（磁盘上仍有 `blueprint.json`）。

否则快照 **inert**：`resolve` 时长走模板表；一键渲染 **409**。  
解绑或删任务：**不**要求清掉 `main_line*`；可将 `viral_ref.unlinked_at` 写入或保留旧对象——无论哪种，因无 live link，快照 inert。禁止「无链接但仍按 leftover 快照渲节奏」。

### 4.2 任务状态（仅文件侧）

| 状态 | 含义 |
|------|------|
| `uploaded` | 已落盘 |
| `analyzing` | 须 **先落盘 status=analyzing 再跑 ffmpeg**；并发 analyze **409** |
| `analyzed` | 可绑定 |
| `failed` | 可重试 |

重新拆解 / 改 segments·roles 的 PATCH：`blueprint_revision` +1。所有已链接文章立刻未对齐（链接 `job_id` 不变，快照 revision 落后）。

绑定、草稿、渲染**不是**任务枚举。`jobs.py` **不算** `linked_article_count`。

### 4.3 文章侧派生

| 派生 | 判定 |
|------|------|
| 未绑定 | 无链接行 |
| 未对齐 | 有链接但快照不满足 §4.1 |
| 草稿已对齐 | §4.1 为真 |
| 渲染中 / 已成片 | 既有 `media_pipeline_status` / `generated_video_path` |

### 4.4 UI

| 页面 | 职责 |
|------|------|
| 工作台 `/` | 最近 5 条任务（标题、来源、status、duration、segment_count、`created_at`）；快捷「爆款参考」；点击 `/viral-ref?job=` |
| `/viral-ref` | 上传、列表、蓝图、关键帧、重拆解；Phase 1 起文件删除 |
| 资讯库 | Phase 2 绑定/更换/解绑；Phase 3 生成草稿、一键渲染（未对齐则 disabled） |
| 草稿编辑 | 摘要条 + 未对齐提示 |
| 发布队列 | 不变 |

---

## 5. 领域模型

### 5.1 文件

```
data/viral_ref/jobs/{job_id}/
  source.mp4
  job.json          # 元数据；不含完整 segments
  blueprint.json    # 蓝图唯一权威
  frames/seg_XX.jpg
  analyze.log
```

`job.json`：`id`, `title`, `source_platform`, `status`, `blueprint_revision`, `analyzed_at`, `duration_sec`, `segment_count`, `original_filename`, `created_at`, `error`。  
列表/Dashboard **禁止**附带完整 blueprint。  
`/data/viral_ref/...` 与其它 data 资源一样走本机 StaticFiles。

### 5.2 链接表（Phase 2）

`ingestion_article_id` = `ingested_articles.id`（**String(32)**）。

```text
viral_ref_article_link
  id                     PK String(32)
  job_id                 TEXT NOT NULL
  ingestion_article_id   String(32) NOT NULL FK ingested_articles.id
                         ON DELETE CASCADE（或删文章时显式 unlink，禁止孤儿占用 UNIQUE）
  created_at             DATETIME
  updated_at             DATETIME
  replaced_from_job_id   TEXT NULL     # upsert 时若旧 job_id 不同则立即写入
  UNIQUE(ingestion_article_id)
  INDEX(job_id)
```

**不要** `industry_id` 冗余。按行业过滤文章时 join `ingested_articles`。

### 5.3 蓝图 v1

`version` = **schema**（现在是 1）。内容变更用 `blueprint_revision`（任务级单调整数，从 1 起，成功 analyze / 改段 PATCH 时 +1）。

段字段同前：`index`, `start_sec`, `end_sec`, `duration_sec`, `role`, `visual_type`, `keyframe_rel`。

v2（Phase 4）：`transcript` / `visual_intent` / `pace` / OCR hint；不进 V1。

### 5.4 草稿快照

```json
{
  "job_id": "abc…",
  "blueprint_version": 1,
  "blueprint_revision": 4,
  "duration_sec": 42.5,
  "segment_roles": ["hook", "body", "cta"],
  "target_clip_durations": [2.8, 4.1, 3.0],
  "applied_at": "2026-10-09T12:00:00Z",
  "replaced_from_job_id": "old…",
  "unlinked_at": null
}
```

`replaced_from_job_id`：generate-draft 时从 **链接行** 拷入，不依赖「还没被第二次更换擦掉的旧快照」。

### 5.5 更换 / 解绑 / 删除

1. `PUT .../link` upsert 同一行；若 `job_id` 变化，立刻设 `replaced_from_job_id = 旧 job_id`。  
2. 绑定目标必须 `status==analyzed`，否则 409。  
3. **不**自动改文案字段。  
4. 解绑：删链接行；可选 `viral_ref.unlinked_at`；快照 inert。  
5. 删任务：删目录；unlink **全部**指向该 job 的行；进行中的 generate-draft **409 且不写库**；**进行中的渲染可继续**（只读已写入的对齐快照与选图，不读 `source.mp4`）。  
6. 再次生成草稿覆盖快照与选图；已有 `main_line*` 须 `confirm_overwrite=true`。

### 5.6 generate-draft CAS

开始时记下 `expected_job_id` + `expected_revision`。持久化前再读链接与 job：不一致或 job 非 `analyzed` → **409，不写** `video_draft_json`。SQLite session **不得**跨 LLM/ffmpeg 线程持有。

---

## 6. 拆解（L1）

校验扩展名/大小/时长上限 → ffprobe → scene 切分（阈值可配）→ 短段合并、长段 cap → 启发式 role → 关键帧。  
失败：`failed` + error + log 尾。并发 analyze 409。

---

## 7. 再创作

### 7.1 段 → 槽位 → 图（G3）

模板默认 `video.max_selected_images`（现 **5**），`min_selected_images`（现 3）。

- `M = min(segment_count, max_selected_images, remix.max_flash_slots)`。  
- `M < segment_count` 时 **合并相邻 body**，保留首 hook、末 cta（若有）。  
- 选图张数必须 = `M` = `len(target_clip_durations)`。generate-draft 调用选图时传入该 cap，与渲染 `max_selected_images` 对齐。  
- `target_clip_durations[i] = collapsed_duration[i] * scale`。  
  - `max_total_sec`：配置项，默认 `min(参考 duration_sec, 90)`（与「>120s 警告、可用前 90s」一致）。  
  - `scale = min(duration_scale_cap, max_total_sec / sum)`；`duration_scale_cap` 默认 1.0（不放大）。  
  - 之后若启用模板 `ensure_min_total_duration`（现约 10s 量级），**允许**把总时长抬到下限；这会使相对参考的比例偏离 ±15%，须打日志 `duration_guard=min_total`。V1 不把 G3 写成硬失败。

文案：M 段映射到有限槽位（hook→`main_line1`，中间→`main_line2`/`sub_title`，cta→`sub_title2`/首评提示）；**不**假设 12 段对应 12 行标题。

### 7.2 生成草稿

`remix.py(article, blueprint) → draft dict`（含选图 id 与 durations）。ingestion 写库。  
**禁止** `enqueue_media_job`。V1 = `asyncio.to_thread` + 一次短事务写 JSON。不要「render:false 的 media job」。

### 7.3 一键渲染（独立 ingestion 入口）

`POST /api/ingestion/articles/{article_id}/render-media`（名称示例；**不要**写成不存在的 `/retry-media`，也 **不要**直接复用 `POST .../media-pipeline/retry`）。

既有 retry：`force=True` 有用，但 **无对齐检查**，缺 `score_grade` 时会 **同步** `run_media_pipeline`，且 `prepare_video` 会 **重选图**，张数变化后快照长度对不上，时长退回查表，G3 静默失败。

本入口必须：

| 约束 | 值 |
|------|-----|
| 对齐 | 不满足 §4.1 → 409 |
| 队列 | 始终 `enqueue_media_job(..., force=True)`，**禁止** inline `run_media_pipeline` |
| 文案 | `generate_content: false` |
| 配图 | 若 draft 已持久化 `selected_images_json` 且张数 = durations 长度，**跳过** `select_video_flash_images` |
| 时长 | pipeline 适配器：对齐且 `len(target)==image_count` 则用快照；否则查表 + 日志。`video_render_service` **不**打开 `data/viral_ref/jobs` |

---

## 8. API

### Phase 0（已有）

`GET/POST` `/api/viral-ref/jobs`、`/jobs/{id}`、`/upload`、`/analyze`。  
列表响应瘦身（Phase 1 与 Dashboard 共用）：不要嵌完整 blueprint。

### Phase 1

- `DELETE /api/viral-ref/jobs/{id}`：**仅文件**（此时无链接表）。Phase 2 起同一 DELETE 还要 unlink。  
- `PATCH /api/viral-ref/jobs/{id}`：title/platform/段 role（改段则 revision+1）。

### Phase 2–3（以 **article_id** 为键，禁止 job 级 generate-draft）

| 方法 | 路径 | 说明 |
|------|------|------|
| PUT | `/api/viral-ref/articles/{article_id}/link` | `{ job_id }` upsert |
| DELETE | `/api/viral-ref/articles/{article_id}/link` | 解绑 |
| GET | `/api/viral-ref/articles/{article_id}/link` | 当前绑定 + `aligned` 布尔 |
| POST | `/api/viral-ref/articles/{article_id}/generate-draft` | 仅草稿；CAS；`confirm_overwrite` |
| POST | `/api/ingestion/articles/{article_id}/render-media` | 一键渲染（§7.3） |

绑定/生成草稿放在 `/api/viral-ref` 下可以（文章 id 已是主键）。渲染放 ingestion，因其操作 media 队列。

---

## 9. 配置 `config/viral_ref.yaml`

```yaml
upload:
  max_bytes: 209715200
  max_duration_sec: 600
  allowed_ext: [".mp4", ".mov", ".webm", ".mkv"]

analyze:
  scene_threshold: 0.32
  fallback_segment_sec: 3.5
  min_segment_sec: 0.2
  max_segment_sec: 12.0
  extract_keyframes: true

remix:
  max_flash_slots: 5          # 与模板 max_selected_images 对齐；勿默认 12
  duration_scale_cap: 1.0
  max_total_sec: 90
  prefer_playbook: true
  auto_render_on_draft: false # 硬约束

dashboard:
  recent_jobs_limit: 5
```

---

## 10. 异步

| 步骤 | V1 |
|------|-----|
| 拆解 | `to_thread`；先写 `analyzing` |
| 生成草稿 | `to_thread` + 短事务；**零** `media_generation_jobs` 行 |
| 渲染 | 仅一键渲染 → `enqueue_media_job` |

可选后续：文章上独立 `viral_ref_draft` 状态，**不是** media job。

---

## 11. 安全

参考片仅供内部结构学习。路径限制 hex `job_id`。文件名消毒。大小/时长校验。

---

## 12. 分阶段

| 阶段 | 范围 | 验收 |
|------|------|------|
| **0** | 上传、L1、页预览 | 已有；**本阶段不删任务**（无链接表语义）。补关键帧、yaml 可放到 1 |
| **1** | yaml、PATCH、关键帧、analyze.log、**文件删除**、**Dashboard 最近任务 + 快捷入口**、列表瘦字段 | 工作台 5 条；`GET /jobs?limit=5` 无 blueprint blob |
| **2** | 链接表、绑定/更换/解绑、对齐展示、删任务 unlink、文章 FK | 更换立即未对齐；删文章无孤儿链接 |
| **3** | generate-draft（断言 **无新 media job**）+ 时长适配器 + **render-media** | 网络：generate-draft 不入队；对齐后点渲染才入队；retry 旧接口行为不变 |
| **4** | v2 ASR/VL、pattern_lab | 非阻塞 |

---

## 13. 测试

- 单元：切段、upsert、对齐谓词、revision、inert 快照不驱动时长、CAS。  
- API：generate-draft 不 enqueue；未对齐 render 409；更换后 aligned=false。  
- Dashboard：limit=5 瘦字段。  
- 回归：`/media-pipeline/retry` 保持原行为（可重选图）。

---

## 14. 风险

| 风险 | 缓解 |
|------|------|
| leftover 快照驱动时长 | §4.1 inert |
| 同 job 重拆解看不见 | revision |
| retry 重选图 | 独立 render-media |
| 草稿进渲染队列 | §10 禁止 |
| 换绑与 LLM 竞态 | CAS |
| ffmpeg 缺失 | 拆解错误提示 |

---

## 15. 模块缝

| 模块 | 接口 | 不该知道 |
|------|------|----------|
| `jobs.py` | 上传、落盘、瘦列表、删文件、revision/status | 文章、SQLite 链接、渲染、playbook |
| `analyze.py` | 文件 → blueprint | HTTP、DB |
| `links.py` | upsert/解绑；**对齐谓词**（job_id ∧ revision ∧ live link） | ffmpeg、LLM、enqueue |
| `remix.py` | article + blueprint → draft dict + 选图 | enqueue |
| HTTP `viral_ref_routes` | 组合 jobs+links 富化（若 Phase 2+ 需要） | 把 count 塞进 jobs.py |
| ingestion `render-media` | 对齐检查 + `force` enqueue + 禁止重选图 | 场景检测、任务目录 |
| 时长适配器（pipeline 或 remix 调用方） | 对齐快照 vs 查表 | `data/viral_ref/jobs` |
| `resolve_ingested_clip_durations` | **仅** count + template 查表 | viral_ref 任何概念 |

---

## 16. 文档映射

| 能力 | 模块 |
|------|------|
| 上传/拆解 | `services/viral_ref/*`，`viral_ref_routes.py` |
| 工作台 | `static/dashboard.html` + 现有 jobs GET |
| 绑定/草稿 | `links.py`，`remix.py` |
| 渲染 | **新** `render-media` → `enqueue_media_job` |

索引：`2026-10-09-viral-ref-upload-first.md`。本文件为完整设计源。

---

## 17. 首席架构师审阅（2026-10-09）

**初审结论：Request changes。** 任务 / 链接 / 快照三分法予以保留；须堵住 leftover 快照、同 id 重拆解、以及把一键渲染误接成 `media-pipeline/retry` / 草稿误入 `media_generation_jobs`。

本修订已吸收其列出的规格修改（对齐不变量、revision、inert、独立 render-media、禁止草稿 media job、jobs 不查链接、去掉 link.industry_id、replaced_from 写在链接行、blueprint 权威文件、CAS、槽位与 `max_selected_images`、时长适配器、FK、阶段划分与索引措辞）。

**产品锁（P1–P3）未重开。** 实现前若再审，只应核对这些不变量是否仍写在正文里，而不是重新讨论是否自动下载。
