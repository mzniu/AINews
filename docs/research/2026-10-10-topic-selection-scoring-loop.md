# 选题评分为何漏爆款，以及如何做成可动态优化的机制

> 日期：2026-10-10  
> 类型：调研（只读代码、规格、本机 Postgres 实测）  
> 范围：选题 / 出片门控 / 发布后指标；**不含口播与成片动效**  
> 结论先看 §1；出处一律落到仓库路径或本次查询。

---

## 1. 结论（先看这里）

1. **漏爆款是真的，而且主要不是「权重微调没调准」，是门开错了。**  
   传播分 `viral_score` 和档位 `publish_tier` 已经算出来并写进 `score_breakdown_json`，但自动出片、自动发布仍然只看行业分 `score_grade` / `score_total`。2026-09-05 的双维度设计只落地了「算」，没有落地「用」。

2. **行业 S 级几乎不能预测爆款。**  
   本机 2026-10-10 查询：804 条已发布且有播放的帖，行业 S 的 1 万+ 命中率 17.7%（105/593），行业 A 是 17.4%（36/207）。两者持平。这与 2026-09-05 设计文档对当时 489 条样本的判断一致（各播放档位 `score_total` 中位数都在 86±1；A 的 1 万+ 命中率还高于 S）。

3. **漏选发生在库里，不只发生在已发帖里。**  
   近 21 天、尚无成片的稿里，行业不是 S、但传播分为 S 或 A 的有 **646** 条（扫描 3817 条）。典型是人物冲突、融资数字、离职创业——传播层已经打满分，出片闸仍要求行业 S 或 ≥80。

4. **误伤的经典样本仍在。**  
   「库克卸任苹果 CEO」行业 **D / 34.6 分**，视频号播放 **42710**。公共议题豁免写在双维度设计里，这条仍被打成 D。说明规则词表和豁免没有被指标闭环修正。

5. **没有从播放回到选题的自动学习环。**  
   指标会进 Pattern Lab / 打法排序 / 平台 kill-switch，**不会**改 `article_scoring.yaml` 的维度权重，也不会改出片门槛。所谓「动态」目前只是：人改 YAML、人改词表、`scoring_signal_tuning.py` 里一份写死的词表增量。

6. **不该一上来上回归/大模型重训权重。**  
   未发布内容没有播放标签（反事实缺失）；已发布集合被「只发 S」严重选择偏差。正确顺序是：先让传播分参与出片门控 + 留探索槽，再每周用已成熟指标做离线校准，最后才考虑自动调权。

口播（M1）与本题正交，本调研期间建议继续停掉。

---

## 2. 现在选题实际怎么被选中

入库后的决策链（代码）：

```
抓取 / 热榜发现
  → 聚类进 Story（orchestrator）
  → apply_score_to_article          # score_service.py
       行业规则分 score_article
       传播规则分 score_viral_potential
       可选 LLM 只改行业分
       写入 score_total / score_grade = 行业分
       viral 与 publish_tier 只进 JSON
  → 代表篇：同题里 score_total 最高者
  → should_run_media_pipeline        # 只看行业 S 或 ≥80
  → 出片成功 → maybe_enqueue_auto_publish_jobs
       publish_policy 默认关闭
       走 legacy：只要行业 S
```

权威出处：

- 行业分列：`services/ingestion/score_service.py`（`article.score_total = final_total`）
- 出片闸：`services/ingestion/media_pipeline_trigger.py` `should_run_media_pipeline`
- YAML：`config/article_scoring.yaml` → `post_score_automation.media_pipeline.trigger`（`min_grade: S`，`min_score: 80`，`logic: or`）
- 发布闸：`services/publishing/auto_publish.py` `_enqueue_legacy_jobs`（`auto_publish.min_grade: S`）
- `publish_tier` 注释写明影子模式：`services/ingestion/publish_tier.py`

行业维度（现行权重，已按 09-05 设计改过）：时效 0.14、显著性 0.16、事件张力 0.20、突破 0.12、产品热度 0.10、相关 0.14、数据 0.04、可创作 0.04、热榜 0.06。S 门槛 88。传播层单独算社交货币 / 情绪 / 身份 / 公共议题。

设置页可以改词表和权重，写入 `article_scoring.local.yaml`。这是人工旋钮，不是学习环。

---

## 3. 本机库实测（2026-10-10）

查询：`publish_jobs` 已发布 ∩ 最新 `publish_post_metric_snapshots.view_count` ∩ `ingested_articles`。

### 3.1 已发帖：行业分 vs 播放

| 行业等级 | 帖数 | 播放中位数 | 1万+ | 1万+率 | 10万+ |
|----------|------|------------|------|--------|-------|
| S | 593 | 1575 | 105 | 17.7% | 11 |
| A | 207 | 1494 | 36 | 17.4% | 6 |
| D | 3 | 8100 | 1 | — | 0 |

142 条 1万+ 里，**37 条行业不是 S**（约 26%）。它们能发出去，多半是历史门槛更松、或人工重新出片，不是当前自动闸会放行的。

已发 1万+、行业非 S 的高播放例子：

| 播放 | 行业 | 传播 | 标题（截断） |
|------|------|------|----------------|
| 1,074,394 | A 84.8 | （旧稿无 viral） | 突发？Meta核心研究员离职 |
| 172,952 | A 85.7 | S / viral_priority | OpenAI总裁255亿进富豪榜 |
| 169,906 | A 81.9 | — | 宇树科技1万到2万资助天才少年 |
| 160,710 | A 83.8 | — | 清华博士神经接口融资5亿 |
| 42,710 | **D 34.6** | — | 库克卸任苹果CEO特努斯接任 |

行业 S 且播放 <1000：**227** 条。自动闸在持续把「行业好看、传播一般」的稿送出去占坑。

传播分在**已发集合**上区分力也不强（S 的 1万+率 17.3%，C 反而是 20.5%）。这不能说明传播分无用，只能说明：**拿已经被行业闸筛过的样本，无法评价传播分**——没发出去的高传播稿根本不在表里。约 350/804 条还是双维度上线前的旧 breakdown（viral=`?`）。

### 3.2 库内漏选（近 21 天无成片）

3817 条无成片稿中，行业非 S 且传播 S/A：**646** 条。当天仍在漏的例子：

- 被字节开除的实习生，融资2亿：挑战李飞飞（传播 S 100，行业 A 80.9，`viral_priority`）
- 巨头加码AI办公，字节TRAE负责人离职创业
- OpenAI 195 起并购 / Manus 融资 5 亿 / 营收预期差

这些正是用户说的「爆款内容没有被选出来」：规则已经认出传播信号，流水线当它不存在。

资讯库存量（有评分）：S 1014（517 有成片），A 3230（1277 有成片），B/C/D 合计约 1.5 万，成片可忽略。A 有成片多半是手动或旧策略；当前自动出片触发仍是 S 或 ≥80。

### 3.3 与 2026-09-05 设计的对照

`docs/superpowers/plans/2026-09-05-dual-dimension-scoring-design.md` 当时就写了：评分与播放无关、A 命中率高于 S、7/10 维度无区分力。Phase 1 明确要改 `should_run_media_pipeline` 读 `publish_tier`，并做平台分流。  

**已做：** viral 规则、JSON 双写、S=88、hook 从行业分挪走、影子 `publish_tier`、`publish_policy` 配置骨架。  
**没做：** 出片/发布改用双维度；`publish_policy.enabled` 仍为 false；LLM 不评传播分；没有指标回写权重。

所以「最大问题是选题」——在工程上应读成：**算过的传播信号没有资格开门**，而不是「还没有传播模型」。

---

## 4. 现有「学习」各走了哪条路

| 回路 | 学什么 | 是否改选题 |
|------|--------|------------|
| Pattern Lab / 打法排序 | 文案模式、战报、人工/dsh 策展 | 否。只影响**怎么写**（`pattern_ranking.py`） |
| 指标 sync → kill-switch | 某平台中位数播放/完播过差 | 否。只关平台（`rollout_guard.py` → local YAML） |
| `scoring_signal_tuning.py` | 一次性词表（GPT-6、宇树、泄露…） | 间接。人把报告写进代码，加载时合并 |
| 设置页规则编辑 | 人改权重/词表 | 是，但是人工 |
| `backtest_phase1a_scoring.py` / `compare_scoring_10k.py` | 离线看 industry vs viral 的 precision | 否。只出 JSON 报告 |
| 热榜雷达 | 发现 URL + 给命中稿加分 | 半个发现层，不是播放闭环 |
| 选题闸本身 | — | 静态 YAML |

Playbook 设计把「不改打分门槛」写成非目标（`docs/superpowers/specs/2026-09-22-playbook-loop-design.md`）。这在当时合理，现在成了缺口：文案在学、选题不学。

---

## 5. 漏选的机制拆解（不只门槛）

按影响排序：

1. **出片/发布只认行业分**（主因，见 §3.2）。  
2. **同题只出代表篇**，代表篇按 `score_total`（行业分）选举（`story_primary.py`）。传播更强的转载/角度可能被行业分更高的「通稿」压掉。  
3. **词表驱动的传播分会饱和**：融资+亿+离职很容易 100 分；同时会把「行业正确但没人看」的名企稿打成 S。  
4. **未发布无标签**：646 条高传播未出片永远不会出现在 1万+ 统计里，离线调参会越调越偏。  
5. **时效维在入库瞬间锁定**：爆款后验与打分时的「新不新」不是同一回事。  
6. **来源覆盖**：热榜能发现 URL，但发现之后仍要过行业闸。  
7. **平台差异大于分数差异**（09-05 文档：快手高分 1万+ 为 0，视频号占 10万+ 大头）。单一 `min_grade: S` 无法表达「视频号要公共议题、抖音要情绪」。`publish_policy` 已经按平台写了 `industry_min_grade` / `viral_min_grade`，但没开。

---

## 6. 「动态优化选题评分」可以指什么（分层，避免一步上 ML）

业界可靠做法是 **策略分层 + 反事实处理**，不是每晚用播放回归去改 9 个 YAML 权重。

### 层 A — 立刻能验证、不训练（推荐先做）

把已经算好的信号接到门上：

- 自动出片：`publish_tier in {viral_priority, standard}` 或「行业 S **或** 传播 ≥A 且 hook_gate」
- 代表篇选举同时看 `viral_total`
- 打开 `publish_policy`（先 shadow 对照，再小流量）
- 用现成 `experiment_slots` 每周强制发 N 条「闸外探索」（行业 A、传播 S）——否则永远看不到反事实

验收：21 天窗里「高传播无成片」条数下降；已发集合里 S 的低播占比下降；探索槽的 1万+ 率单独记账。

### 层 B — 每周离线校准（真正的「动态」，但仍人审）

标签（建议同时看，不单看播放）：

- 主：7 日播放是否 ≥1 万 / ≥10 万（按平台分位数更好）
- 辅：完播、分享、转粉（视频号/抖音口径不同，见 `docs/research/2026-08-19-short-video-growth-research.md`）

方法：

1. 只在**成熟快照**上打标（已有 `mature_metrics.py`）。  
2. 把闸外探索槽纳入训练，否则 IPS/权重更新无效。  
3. 输出不是直接改线上 YAML，而是一份 **proposed patch**（词表加减、某维权重 ±、门槛建议）+ holdout 上的 precision/recall。  
4. 人点确认后写入 `article_scoring.local.yaml`（沿用现有 local 覆盖）。  

现成脚本 `backtest_phase1a_scoring.py` 已会按发布时间重打时效分，可扩成「建议补丁」而不是只出分布。

**不要**用全库 1.5 万 B/C/D 当负例——它们从未获得流量，不是「不爆」的证据。

### 层 C — 在线 bandit（更后）

对 `publish_tier` 阈值或探索比例做 Thompson / ε-greedy。`publish_policy` 的 experiment/control slots 已是雏形。样本量（804 有播放帖、142 个 1万+）对「调 9 维连续权重」仍偏小；对「三个档位 + 是否探索」够用。

09-05 设计把「不上回归」写成非目标，理由是样本不够。今天有播放帖约 800、1万+ 约 140，**仍不够稳地自动改权重**，但够做层 A 门控对照和层 B 的词表/门槛建议。

### 明确不要做的

- 用 LLM 每次打一个「爆款分」当主闸：贵、不稳、无法回测。LLM 继续做行业评语即可。  
- 把 Pattern Lab 的打法胜率倒灌进选题：打法是文案，选题是事件。  
- 按单条播放去惩罚某篇的分数：平台噪声极大，且惩罚的是已经发出的决策。

---

## 7. 和成片质量工作的关系

`docs/superpowers/specs/2026-10-10-production-quality-and-research-agent-design.md` 的 M1 口播、Research Agent，都解决不了「先选错题」。Research 甚至可能加剧：只对已过行业闸的 S/A 做核实。

建议产品顺序改为：

1. 选题门控接上传播分 + 探索槽（本调研的层 A）  
2. 指标 → 规则补丁的离线环（层 B）  
3. 再回头做成片密度 / 口播 / 质检  

---

## 8. 出处索引

| 主张 | 出处 |
|------|------|
| 自动出片只看行业 S 或 ≥80 | `config/article_scoring.yaml` `post_score_automation.media_pipeline.trigger`；`media_pipeline_trigger.py` |
| 自动发布只看行业 S | 同文件 `auto_publish.min_grade`；`auto_publish.py` `_enqueue_legacy_jobs` |
| viral / tier 算了不用 | `score_service.py` `_build_dual_breakdown`；`publish_tier.py` 文档字符串 |
| publish_policy 关闭 | `article_scoring.yaml` `publish_policy.enabled: false` |
| 双维度设计未接闸 | `docs/superpowers/plans/2026-09-05-dual-dimension-scoring-design.md` §1、§3.2 |
| 指标不改权重 | `scoring_signal_tuning.py`；`scoring_settings.py` 合并顺序；`rollout_guard.py` 只写 policy |
| 打法环不改选题 | `docs/superpowers/specs/2026-09-22-playbook-loop-design.md` 非目标 |
| 本机 804/142/646/库克 D | 2026-10-10 对 `postgresql://ainews@127.0.0.1:55432/ainews` 的只读查询 |
| 平台算法约束（完播非唯一） | `docs/research/2026-08-19-short-video-growth-research.md` |

---

## 9. 调研未做 / 风险

- 未按平台拆开 1万+ 率（已知视频号与抖音分布不同，应用层 A 时必须分平台看）。  
- 未量化 story_gate 压掉了多少高传播非代表篇。  
- 近 21 天 646 条有重复选题（同一 Manus 融资多源），去重后「独特事件」会少于 646。  
- 部分 A 级 `score_total` ≥88 却仍标 A（LLM 改档或历史门槛），层 A 实现时应用 `grade_from_total` 与列上的 `score_grade` 对齐。
