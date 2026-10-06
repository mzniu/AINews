# 桌面内置 PostgreSQL + pgvector 配图语义检索：架构设计

> 日期：2026-10-06  
> 范围：配图素材库与短视频成片 · API text embedding · 仅桌面内置 PG（不外置 PG 首发）  
> 状态：**有条件批准（Approve with changes）** — 见文末首席架构师审阅  
> 前置：`video_image_selection` 规则检索（本文→同题→素材库）、`image_relevance_evaluations`、嵌入式 PG 16.6（`55432`）

---

## 0. 决策摘要

| 项 | 决策 |
|----|------|
| 向量存储 | **PostgreSQL `pgvector`**，列 `vector(1536)`，索引 **HNSW + cosine** |
| 向量来源 | **API embedding**（默认 `text-embedding-3-small`，与 `story_cluster_embedding` 同客户端） |
| 部署目标 | **仅桌面内置 PG**；不依赖外置/云 PG 作为交付前提 |
| SQLite | 开发/部分 pytest；**不承诺** SQLite 上向量索引，检索降级为规则路径 |
| 成片策略 | 保持 **min_own_story** 与 A/B 等级；向量仅优化 **素材库 tier** 排序与 `/image-assets` 搜索 |
| 规模假设 | **3万～10万** 条 `image_relevance_evaluations`（可检索子集更小） |

---

## 1. 背景与目标

### 1.1 问题

- 素材库与成片补图使用 SQL `LIKE` + token 规则，同义改写、中英混写、标题与 VL 描述不一致时 **召回差或误召**。
- 数据量已达 **几万条**，全表应用层余弦可工作但 CPU/延迟随数据线性上升。
- 产品要求：**至少 1～2 张本文/同题图**，其余再从素材库补；素材库需要 **更高语义相关度**。

### 1.2 目标

1. 在 **桌面内置 PG** 上提供 **稳定、可索引** 的配图语义检索（Top-K）。
2. 评分入库或回填时 **异步/批量写入 embedding**，查询时 **单次 query embed + KNN**。
3. 扩展与表结构 **随 NSIS 安装包交付**；老用户 data 目录 **升级可迁移**。
4. 可观测：`/api/health` 暴露 `pgvector` / `embedding_backfill` 状态。

### 1.3 非目标（V1）

- 外置 PostgreSQL 安装文档与首发支持（代码可兼容，运维不承诺）。
- 多模态 CLIP / 图像像素向量。
- 替换 VL 配图打分流程。
- 入库时自动 embed（仅在 **已有 relevance 评估行** 上建向量）。
- 独立向量数据库（Milvus/Qdrant）。

---

## 2. 现有资产（复用）

| 模块 | 用途 |
|------|------|
| `services/ingestion/story_cluster_embedding.py` | `api_embedding` / hashing、`build_language_client` |
| `services/ingestion/image_asset_query.py` | 素材库 SQL 查询（将增加向量路径） |
| `services/ingestion/video_image_selection.py` | 成片三级 tier + `video_selection` 配置 |
| `embedded_postgres.rs` + `stage-embedded-postgres.ps1` | PG 16.6 Windows 二进制 |
| `src/db/schema_parity.py` | PG/SQLite 表结构对齐门禁 |
| `image_relevance_evaluations` | `caption`, `content_description`, `verdict`, `relevance_grade/score` |

---

## 3. 架构总览

```
┌─────────────────────────────────────────────────────────────────┐
│  VL 评分完成 / Backfill 脚本                                     │
│    → build_search_text(eval, article)                           │
│    → EmbeddingService.embed_document(text)  [API]               │
│    → UPDATE image_relevance_evaluations SET search_embedding=…  │
└─────────────────────────────────────────────────────────────────┘
                              │
┌─────────────────────────────────────────────────────────────────┐
│  检索（成片 library tier / GET image-assets）                    │
│    → query_text = article title + summary + keywords            │
│    → EmbeddingService.embed_query(text)                         │
│    → ImageSearchIndex.knn(query_vec, filters, k)  [pgvector]  │
│    → 后处理：phrase 校验、min_score、industry、exclude_article   │
└─────────────────────────────────────────────────────────────────┘
```

### 3.1 深度模块（建议 seam）

**`ImageSearchIndex`**（新包 `services/ingestion/image_search/`）

- 接口（示意）：
  - `capability() -> Literal["pgvector", "disabled", "degraded"]`（**启动时探测并进程内缓存**，health 只读缓存）
  - `upsert_embedding(session, eval_id, text, vector, model_id) -> None`
  - `knn(session, query_vector, *, industry_id, grade, exclude_article_id, limit) -> list[EvalHit]`  
    （**每个 relevance grade A/B 各调一次**，与现 `_library_grade_pool` 一致；返回含 `eval_id`、cosine、VL `relevance_score`、来源标题）
- 实现：
  - `PgvectorImageSearchIndex`（桌面内置 PG 唯一生产路径）
  - 调用方在 `capability != pgvector` 时 **不得**把空 KNN 当「无命中」，应 **显式 fallback** 到 `image_assets_query` keyword

**`EmbeddingService`**

- `embed_documents(texts: list[str]) -> list[list[float]]`（批量，限速）
- `embed_query(text: str) -> list[float]`
- 配置：`config/image_scoring.yaml` 或新 `config/image_search.yaml` 的 `embedding` 段

调用方（`video_image_selection`、`ingestion_routes`）**不直接写 SQL vector 运算符**。

---

## 4. 数据模型

### 4.1 表变更：`image_relevance_evaluations`

| 列 | PG 类型 | SQLite（dev） | 说明 |
|----|---------|---------------|------|
| `search_text` | `TEXT` | `TEXT` | 入库时拼接的检索文档（可重算） |
| `search_embedding` | `vector(1536)` | **不建列**（ORM 按方言排除） | 仅 PG；`sqlalchemy-pgvector` |
| `embedding_last_error` | `TEXT` | 可选 | 与 VL 错误字段分离 |
| `embedding_model` | `VARCHAR(64)` | 同左 | 如 `text-embedding-3-small` |
| `embedded_at` | `TIMESTAMP` | 同左 | UTC |

**`search_text` 拼接规则（稳定、可版本化）**

```
{source_article_title}\n
{caption}\n
{content_description}
```

截断 **≤ 2000 字符**（API 输入安全）；空文档不写向量。

### 4.2 索引（仅 PG）

**阶段 A（同步启动，`engine.begin()` 可用）**

```sql
CREATE EXTENSION IF NOT EXISTS vector;
-- ADD COLUMN search_text, embedding_model, embedded_at, embedding_last_error
-- PG only: ADD COLUMN search_embedding vector(1536)  （经 _ensure_postgres_image_search_columns）
```

**阶段 B（异步 job，autocommit 连接；禁止放在 `begin()` 事务内）**

- **空表新装**：允许普通 `CREATE INDEX ... USING hnsw`。
- **已有数据升级**：`CREATE INDEX CONCURRENTLY ...`；且 **延迟至** `embedded / eligible ≥ 80%` 或首次全量 backfill 完成（此前 KNN 用 `ORDER BY <=> LIMIT k` 顺序扫描，<1 万行可接受）。

```sql
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_image_eval_embedding_hnsw
  ON image_relevance_evaluations
  USING hnsw (search_embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);
```

**过滤**：`apply_active_industry_filter` + 单次 `grade` + `exclude_article_id` + `search_embedding IS NOT NULL`；KNN 后 **再** `relevance_score >= library_min_score`（配置 68）。`k` 默认 80。

> P2：按 `industry_id` partial HNSW；查询侧可 `SET hnsw.ef_search`（版本 pin 后写入运维说明）。

### 4.3 Schema parity

- 新增 `expected_columns(engine)`：**SQLite 期望集不含 `search_embedding`**；**PG 期望集含**。
- ORM：`search_text` / `embedding_*` 全方言；`search_embedding` **仅 PG metadata**（条件 Column 或迁移后注册 `Vector(1536)`）。
- `init_db()` → `_ensure_postgres_image_search_columns` → `ensure_pgvector()` → 缓存 `capability`。

---

## 5. 桌面内置 PG + pgvector 打包

### 5.1 交付物

新脚本 **`desktop/scripts/stage-pgvector.ps1`**（发版前执行，依赖已 stage 的 `pgsql`）：

1. 下载 **与 EDB PG 16.6-1 匹配的** pgvector Windows amd64 构建（脚本常量：`PG_VERSION=16.6-1`、`PGVECTOR_VERSION` pin、**SHA256** 校验）。
2. 复制：
   - `vector.dll` → `bundle-resources/pgsql/lib/`
   - `vector.control`, `vector--*.sql` → `bundle-resources/pgsql/share/extension/`
3. 校验：`SELECT 1` 可选由 CI smoke 在便携 PG 上 `CREATE EXTENSION vector`。

`build-release-fast.ps1`：**`stage-embedded-postgres` → `stage-pgvector`（hard dependency）**；可选便携 `psql` smoke：`CREATE EXTENSION vector` + 一次 `<=>` 查询，**失败则 fail build**。

### 5.2 运行时启用扩展

**`src/db/postgres_extensions.py`**（新）

```python
def ensure_pgvector(engine) -> bool:
    if is_sqlite_url(engine.url):
        return False
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    return True
```

调用点：`web_server.py` 在 `init_db()` 之后；失败记日志 + health 标记，**不阻断启动**。

### 5.3 升级路径（已有 `pgsql/data`）

| 场景 | 行为 |
|------|------|
| 新装 | initdb → 建库 → init_db → CREATE EXTENSION → 列迁移 |
| 升级安装 | 新二进制覆盖 `pgsql/bin`；**不删 data**；启动后 `CREATE EXTENSION IF NOT EXISTS` + Alembic式 ADD COLUMN |
| 扩展文件缺失 | health `pgvector_enabled=false`；检索降级 |

文档：`docs/desktop/embedded-postgres.md` 增补 pgvector 与回填说明。

---

## 6. Embedding 流水线

### 6.1 配置（`config/image_search.yaml` 建议）

```yaml
embedding:
  enabled: true
  provider: api
  model: text-embedding-3-small
  dimensions: 1536
  batch_size: 32
  max_requests_per_minute: 120
  query_cache_ttl_sec: 300   # 同文章短时间重复出片
```

与 `story_cluster` 共用 API key 解析；模型变更时 bump `embedding_model` 并触发 **选择性 backfill**。

### 6.2 写入时机

1. **主路径**：VL 写库成功 → 更新 `search_text` → **DB 驱动队列**（`embedded_at IS NULL` 且 eligible）+ 周期 worker / APScheduler；**幂等** `eval_id`；非仅一次性后台线程。
2. **回填**：`scripts/backfill_image_search_embeddings.py`；升级后 **设置页或首次 health 提示** 触发（自动夜间 backfill 为 P2）
   - `--batch-size`, `--since-id`, `--dry-run`
   - 仅 `relevance_grade IN ('A','B')` 且 `local_path` 可渲染
   - 失败行写 `embedded_at=NULL` 可重试

### 6.3 成本（量级）

- 5 万行 × ~150 token ≈ 7.5M token → **约 $0.15** 单次全量。
- 每篇出片 1 query embed ≈ 可忽略。

---

## 7. 检索集成

### 7.1 成片 `video_image_selection._library_grade_pool`

1. `build_video_query_text(article)` = title + summary + keywords（与文档 `search_text` 可不对称）。
2. 若 `capability == pgvector`：对每个 **grade ∈ {A,B}** 调用 `knn(..., limit=80)` → **V1 仍跑 `_library_phrase_hits_eval`**（或等价 `min_cosine≥0.72`，二选一写进实现，验收固定一种）→ `relevance_score >= library_min_score`。
3. `stats` 增加：`library_search_mode`、`library_knn_candidates`、`library_after_filter`。
4. 否则：**现有** 多 phrase + `image_assets_query` keyword。

Tier 顺序不变：**阶段一** 仅 own+story 凑 `min_own_story_images`；**阶段二** 含 library（向量排序）。

### 7.2 API `GET /api/ingestion/image-assets`

- 有 `q` 且 pgvector：`sort=similarity_desc`；`total` 可为近似值（`total_is_approximate`）；**`offset>0` 时 fallback keyword 或 400**。
- 响应：`search_mode: "vector" | "keyword"`。

### 7.3 降级矩阵

| 条件 | 行为 |
|------|------|
| SQLite | `search_mode=keyword` |
| PG 但无 extension | keyword + health 警告 |
| API embed 失败 | 跳过向量行；keyword 兜底 |
| `embedding.enabled=false` | 全 keyword |

---

## 8. 可观测与健康

扩展 `GET /api/health`（或 `database` 子对象）：

```json
{
  "database_backend": "postgresql",
  "pgvector_enabled": true,
  "pgvector_version": "0.7.x",
  "image_embeddings": {
    "eligible": 52000,
    "embedded": 48000,
    "pending": 4000
  }
}
```

设置页（可选 P1）：「配图语义索引」显示 pending + 按钮触发 backfill（调用 admin API）。

---

## 9. 测试策略

| 层级 | 内容 |
|------|------|
| 单元 | `build_search_text`、token 截断、cosine 阈值 |
| 集成 | `@pytest.mark.pgvector`：临时 PG + `CREATE EXTENSION` + 插入向量 + KNN 顺序 |
| CI | 默认 SQLite 不测向量；nightly 或 manual job 跑 pgvector 标记 |
| 桌面 smoke | 安装后脚本：`check_postgres_schema_parity` + `SELECT extname FROM pg_extension` |

---

## 10. 实施里程碑

| 阶段 | 交付 | 人日（估） |
|------|------|------------|
| **M1** | `stage-pgvector.ps1`、health、`ensure_pgvector` | 2～3 |
| **M2** | 列迁移、HNSW、`EmbeddingService`、评估后写入 | 3～4 |
| **M3** | `ImageSearchIndex`、成片 + image-assets 接入、配置 | 2～3 |
| **M4** | backfill 脚本、升级安装回归、文档 | 2～3 |

**合计：约 10～12 人日**

依赖：`pgvector` Python 包（`requirements.txt` + desktop bundle）。

---

## 11. 风险与缓解

| 风险 | 影响 | 缓解 |
|------|------|------|
| pgvector DLL 与 PG 16.6 不匹配 | 扩展加载失败 | 版本 pin + 发版 smoke；降级 keyword |
| 老集群无扩展权限 | 罕见（自建 superuser） | 内置 PG 使用 initdb 超级用户 |
| HNSW 建索引锁表 | 安装升级卡顿 | `CONCURRENTLY` + 首次后台任务 |
| 模型升级向量空间变化 | 检索错乱 | `embedding_model` 字段；backfill 按模型过滤 |
| API 限流 | backfill 慢 | 批大小 + 限速 + 断点续跑 |

---

## 12. 开放问题（已裁定）

| # | 裁定 |
|---|------|
| 1 | **延迟 HNSW** 至 backfill ≥80% 或全量完成；此前顺序扫描 + LIMIT |
| 2 | **仅 A/B** 建向量 |
| 3 | Query 内存缓存（`query_cache_ttl_sec`）**V1**；`ingested_articles.query_embedding` **P2** |

---

## 13. 验收标准

1. 新装桌面：health `pgvector_enabled=true`；`image_embeddings.embedded` 在 backfill 后 > 95% eligible。
2. 成片：在仅有素材库可补图场景，library tier 结果与 query 标题 **人工抽检相关度** 优于 keyword 基线（≥10 篇样本）。
3. 性能：单篇 library KNN P95 < **50ms**（本机 5 万行量级）。
4. 无外置 PG 情况下全流程可完成。

---

## 14. 首席架构师审阅

**裁决：有条件批准（Approve with changes）**  
**审阅人**：首席架构师（principal-architect）  
**日期**：2026-10-06

上文 §3～§12 已按审阅意见修订（ORM 双轨、HNSW 分阶段、发版 smoke、成片/API 行为、embed 队列、开放问题裁定）。

### 审阅摘要

| 维度 | 结论 |
|------|------|
| 方向 | 桌面内置 PG + pgvector + API embedding，向量仅优化素材库 tier，**正确** |
| 深度模块 | `ImageSearchIndex` / `EmbeddingService` 接缝合理；需 **capability 缓存**、**显式 keyword fallback** |
| 最高风险 | **Windows `vector.dll` 与 EDB PG 16.6-1 匹配**；漏跑 `stage-pgvector` 导致发版无扩展 |
| 工期 | M1 含 **fail build 的 pgvector smoke** 后，**10～12 人日**仍合理 |

### 实施前门禁

1. `expected_columns(engine)` 与 PG-only `search_embedding` ORM 策略落地。  
2. `build-release-fast` 链：`stage-embedded-postgres` → `stage-pgvector` → smoke。  
3. 成片 library：**每 grade 一次 KNN** + 固定 V1 过滤策略（phrase 或 `min_cosine` 择一验收）。  
4. embed：**DB 队列 + worker**，非仅内存线程。

### 完整审阅记录

详细条目（风险列表、P2 建议、测试/rollout 矩阵）见本会话首席架构师 Agent 输出；实现阶段用 `writing-plans` 拆任务。

---

*下一步：用户确认 spec 后，使用 `writing-plans` 生成实施计划。*
