# 宏观财经行业包（finance/macro）升级设计

> 日期：2026-11-12\
> 范围：将现有 M0d 骨架升级为可运营的 **国内快讯 + 深度** 垂类包\
> 状态：实施中

## 1. 背景

仓库已有 `packs/finance/macro.yaml`（`finance/macro`）与 taxonomy 条目，但实质为验收用最小配置：

- 资讯源仅 `qq_news_fx` 一条；
- 热榜借用 `sina_ai` 并改显示名，语义不对；
- 无 `industry_examples`、关键词偏少；
- **无** 华尔街见闻 / 财新 / 第一财经等深度源（catalog 无 adapter）。

产品目标（用户确认）：**国内快讯 + 深度**，周期可略慢于纯快讯。

## 2. 行业包机制（必读）

| 层级 | 路径 | 作用 |
|------|------|------|
| 全量目录 | `config/ingestion_sources.yaml`、`config/hot_radar.yaml` | 所有可选 `source_id` / `board_id`（默认 enabled 按 AI 垂类） |
| L1 | `packs/finance/_defaults.yaml` | 财经大类打分/方法论基线 |
| L2 | `packs/finance/macro.yaml` | 宏观包：`add`/`remove`/`patch` 启用子集 |
| 生效 | `IndustryConfigLoader.build_effective_config` | 合并后写入 `%APPDATA%/AINews/cache/effective/` |
| 切换 | `PUT /api/me/industry`、`POST .../sync-pack` | 切换垂类并刷新调度 |

**约束**：pack 只能 `ref` 目录里已有的 id；新源/新榜须先加 catalog，再写入 pack。

## 3. 交付清单（逐项）

### 3.1 配置与包（本迭代）

- [x] 设计文档（本文）
- [x] `config/hot_radar.yaml`：增加财经类 TopHub 榜（默认 `enabled: false`，由 pack 启用）
- [x] `packs/finance/_defaults.yaml`：L1 权重/夸赞标签补强
- [x] `packs/finance/macro.yaml`：`pack_version` 1.1.0；资讯/热榜/打分/方法论/示例
- [x] `packs/taxonomy.yaml`：`finance/macro` 增加 `description`
- [x] 单测：`test_industry_m0d_switch`、`test_industry_hot_radar_effective` 等随启用集更新

### 3.2 资讯深度

- [x] **P0 华尔街见闻**：`wallstreetcn_news` adapter + `wallstreetcn_articles` 源（information-flow + articles API；跳过付费 member 文）
- [x] **P1 第一财经**：`yicai_news` + `yicai_articles`（`getlatest` JSON + 详情 `.m-txt`）
- [ ] **P2 财新**：暂缓（付费墙，本迭代不做）
- [x] **快讯补强**：`yicai_brief`（`getbrieflist`，正文取自列表 JSON，跳过 VIP `LiveType=1`）

 interim：宏观包默认启用 **腾讯财经** + **华尔街见闻** + **第一财经（资讯+快讯）** + 4 路财经热榜。

### 3.3 产品与运营

- [ ] Onboarding 卡片文案（taxonomy `description`）
- [ ] 设置 → 我的垂类：切换后 `runtime_reload`（已有）
- [ ] 打包：`packs/` 随 app bundle 发布；发版后用户点「重新同步行业包」

### 3.4 验收标准

1. `build_effective_config("finance/macro")` 启用 `qq_news_fx` + `wallstreetcn_articles` + `yicai_articles` + `yicai_brief` + ≥3 个财经热榜，且 **不** 启用 AI 专属源/榜。
2. `ai_relevance_keywords` 含宏观 tier（央行、GDP、CPI、PMI 等）。
3. 成片 prompt 注入 `content_methodology`（受众 + 示例）。
4. 切换 `tech/ai` ↔ `finance/macro` 后列表 `industry_id` 隔离不变。

## 4. macro.yaml 目标形态（摘要）

**ingestion.sources.add**：`qq_news_fx`、`wallstreetcn_articles`、`yicai_articles`、`yicai_brief`。

**hot_radar.boards.add**（示例）：

- `wallstreetcn_daily` — 华尔街见闻日排行
- `sina_finance_7x24` — 新浪财经 7×24
- `yicai_news_rank` — 第一财经新闻排行

**scoring**：`flash_news` profile + 宏观 keyword tiers + 略提高 `timeliness` 权重（继承 L1）。

**content_methodology**：受众模板 + `praise_tag_candidates` + 2–3 条 `industry_examples`。

## 5. 非目标

- 用户自定义 L2、云端 zip 分发（仍用 bundled pack）
- 英文宏观源、A 股实时行情
- 财新等付费深度源
- 行业独立 SQLite
