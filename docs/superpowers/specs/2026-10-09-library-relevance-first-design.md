# 配图素材库 · 相关性优先检索与成片库 tier 设计

> 日期：2026-10-09  
> 状态：**Phase 0–4（核心）已落地**；黄金集指标与 embedding backfill SOP 仍可选  
> 审阅：首席架构师（2026-10-09 评审结论已纳入）  
> 关联：`2026-10-06-desktop-pgvector-image-search-design.md`、`2026-08-01-image-relevance-scoring-design.md`

---

## 1. 问题与目标

### 1.1 用户痛点

- 配图素材库搜索与成片「素材库 tier」补充时，**高分通用图反复出现**，与当前文章主题弱相关。
- 向量 KNN 已按余弦近邻召回，但成片路径在 phrase 过滤后仍用 **VL 综合分 `relevance_score` 重排**，语义顺序被抹平。

### 1.2 目标

| 目标 | 说明 |
|------|------|
| G1 | **仅 library tier**（及带 `q` 的素材库浏览）采用 **relevance-first** 排序 |
| G2 | own / story tier **行为不变**（仍按文章内 `relevance_score`） |
| G3 | 成片仍 **仅 A/B**；不开放 C/D 进成片 |
| G4 | 可观测：库路径召回 / 过滤 / 排序可追踪（`stats.library_trace`） |
| G5 | 浏览与成片 **同一套库排序键**（配置 `video_selection.library_sort_mode`） |

### 1.3 非目标（本规格 V1）

- 全局修改 `rank_evaluations` / 文章内自动勾选顺序
- publish / platform_jobs 路径 MMR
- 未 backfill 前提下切换 embedding 模型或维度
- C 级例外进成片

---

## 2. 产品决策（默认可实施；可后续改配置）

| # | 议题 | V1 决策 |
|---|------|---------|
| 1 | 质量地板 | **等级 A/B** + SQL `library_min_relevance_score`（默认 60）+ 可选 **max cosine distance**（由 `min_cosine` 推导） |
| 2 | phrase 护栏 | **保留** `_library_phrase_hits_eval`；`library_phrase_required: true` |
| 3 | 跨稿复用 | **软降权**（默认）：冷却期内排到队尾；可配置 `library_usage_hard_exclude` |
| 4 | 浏览 vs 成片 | **同一排序逻辑**；UI 有搜索词时默认 `similarity_desc` |
| 5 | preset 重跑 | 排序仅用已有 `breakdown_json` 内 `topic_relevance`，**不触发重评** |
| 6 | 回滚 | `library_sort_mode: score_first` 恢复旧 `_sort_pool` 行为 |

---

## 3. 排序键（library only）

当 `library_sort_mode=relevance_first`（默认）：

1. `library_cosine_distance` **升序**（无向量时视为 `1.0`）
2. `topic_relevance` 维度分 **降序**（来自 `evaluation.breakdown.dimensions.topic_relevance.score`）
3. `library_phrase_rank` **升序**（keyword 路径短语优先级）
4. `relevance_score` **降序**
5. `relevance_rank` **升序**

向量路径：**保持 KNN 召回顺序** 等价于 (1)；phrase 与 cosine 门槛在入池前过滤。

---

## 4. 配置

### 4.1 `config/image_scoring.yaml` → `video_selection`

```yaml
video_selection:
  library_sort_mode: relevance_first   # relevance_first | score_first
  library_min_relevance_score: 60      # KNN/SQL 总分下限（原 library_min_score 别名仍兼容）
  library_min_cosine: null             # null → 使用 image_search.search.min_cosine
  library_phrase_required: true
```

兼容：未写 `library_min_relevance_score` 时读取 `library_min_score`。

### 4.2 `config/image_search.yaml` → `search.min_cosine`

运行时接入：**max_distance = 1 - min_cosine**（pgvector cosine distance）。

---

## 5. API

### 5.1 `GET /api/ingestion/image-assets`

| 变更 | 说明 |
|------|------|
| `ImageAssetListResponse.sort_applied` | 实际使用的 sort |
| `ImageAssetOut.cosine_distance` | 仅 `search_mode=vector` 时填充 |
| 有 `q` 时 | 客户端默认 `sort=similarity_desc`（服务端默认仍为 `score_desc` 保兼容） |

---

## 6. 验收（Phase 0 + 1）

- 单元测试：`sort_library_pool` 在相同等级下 **更高 topic / 更低 cosine** 优先于更高总分。
- 回归：`tests/test_video_image_selection.py` 全绿；own/story 顺序不变。
- `select_video_flash_images` 的 `stats.library_trace` 含各 grade 的 knn / post_filter 计数。
- 素材库 UI：排序项含「语义相关 ↓」；有搜索词时自动选用。

---

## 7. 后续阶段（本规格附录）

| 阶段 | 内容 |
|------|------|
| Phase 2 | MMR、`image_eval_video_usage`、per-source cap（`library_max_per_source_article`） |
| Phase 3 | `build_video_query_text` 含 `video_draft.main_line1`；backfill：`scripts/backfill_image_search_embeddings.py` |
| Phase 4 | 设置 · 配图评分 ·「成片素材库」卡片 |
