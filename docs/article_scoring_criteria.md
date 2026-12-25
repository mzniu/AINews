# 快讯向文章选题评分标准（规则 + LLM 评语）

## 定位

面向 **AI 快讯** 自媒体：优先时效、名企名人、产品热点与传播钩子，不追求深度长文。

## 评分结构

- **规则分**：0–100，入库时自动计算（无 LLM 成本）
- **LLM 评语**：可选，生成快讯判断、标题角度、风险点（需配置 `DEEPSEEK_API_KEY`）
- **内容价值分**：0–100，根据抓取到的标题、摘要和正文前 2500 字计算，用于资讯库和候选库的人工选题评估。

## 人工选题评估

内容价值分考察具体结果、实用价值、新闻变化和证据线索。前三项取最强项按 40% 计分，前三项均值占 35%，证据线索占 25%。详情页展示命中的原文摘录。传闻、用量限制及研究阶段等会显示核实提醒，部分风险会降低分数。

候选库默认按选题分排序。行业分占 35%，传播分占 35%，内容价值分占 30%。历史素材缺少行业分或传播分时，按可用分项的权重比例计算。候选库仍可切换到原发布优先级排序。

资讯库支持按内容价值排序。历史素材打开详情时即时计算，在列表中可使用「补评内容价值」为当前行业、当前所选数据源下的未评分素材分批补齐，默认每次最多 200 篇。补评只更新内容价值排序使用的分数。

## 维度与权重（快讯 profile）

| 维度 | 权重 | 说明 |
|------|------|------|
| 时效性 | 20% | 24h 内满分，逐档递减 |
| 显著性 | 18% | 名企、名人、二线公司 |
| 突破性 | 18% | 首发/开源/SOTA/融资等信号词 + 关键数字 |
| 产品热度 | 15% | ChatGPT、Kimi、DeepSeek 等热词 |
| 传播钩子 | 12% | 标题数字、反差词、疑问句 |
| 话题相关 | 10% | 与 AI 垂类关键词匹配 |
| 数据信号 | 5% | 浏览量、同题多篇 |
| 热榜雷达 | 4% | 是否命中 TopHub 多榜热榜及排名 |
| 可创作性 | 2% | 摘要/配图数量（≥3 张满分加成） |

## 扣分项

| 情形 | 默认扣分 | 说明 |
|------|----------|------|
| 配图不足 | -6 | 本地成功下载配图 **少于 3 张** |
| 营销稿特征 | -8 | 命中多个营销词 |

## 等级

| 等级 | 分数 | 建议 |
|------|------|------|
| S | ≥85 | 立即出快讯 |
| A | 70–84 | 今日优先 |
| B | 55–69 | 简讯/合集 |
| C | 40–54 | 观察归档 |
| D | <40 | 不建议跟进 |

## 配置

词表与权重见 `config/article_scoring.yaml`，可按账号调优。TopHub 热榜雷达配置见 `config/hot_radar.yaml`（默认每天 8:00 刷新；API Key 保存在 `config/hot_radar.local.yaml` 或环境变量 `TOPHUB_ACCESS_KEY`）。

## 自动流程（抓取后）

1. **入库瞬间**：规则引擎打分并定级（所有文章）
2. **规则分达到出片阈值**（默认行业 S 或 ≥80，**或传播 S**）：自动调用 LLM 评阅（`post_score_automation.auto_llm`；亦可通过 `ingestion_sources` 的 `auto_llm_for_sa_on_ingest` 对 S/A 单独开启）
3. **评阅后仍达出片阈值**（`post_score_automation.media_pipeline.trigger`：行业 `min_grade`/`min_score` **或** `min_viral_grade`）：进入异步媒体流水线：
   - 配图相关度评估（视觉模型）
   - AI 标题/摘要/口播稿生成（写入 `video_draft_json`）
   - `prepare-video` 生成主页导入元数据（含自动勾选配图）
4. 最终结果写入 `score_grade` / `score_total`；主页素材就绪后 `video_prep_at` 有值，资讯库显示「主页就绪」
5. 出片成功后，**行业 S 或传播 S** 写入候选库；发布优先级为行业分与传播分各 50%。自动发布任务仍只认行业 S。

配置见 `config/article_scoring.yaml` → `post_score_automation`。

## API

- `POST /api/ingestion/articles/{id}/score` — body: `{ "use_llm": true }`
- `POST /api/ingestion/articles/score-batch` — 批量规则评分
- `GET /api/ingestion/articles?sort=score_desc` — 按分排序
- `POST /api/ingestion/articles/editorial-score-batch` — 补评历史素材的内容价值，可传 `source_id` 与 `limit`
- `GET /api/ingestion/articles?sort=editorial_desc` — 按内容价值排序
- `GET /api/publishing/candidates?sort_by=editorial` — 按选题分排序

## 脚本

```bash
python scripts/backfill_article_scores.py
python scripts/backfill_article_scores.py --source aitnt_travel --use-llm
```
