# AI 产业知识图谱

> 日期：2026-10-17
> 状态：修订版，待审阅
> 范围：从已入库资讯整理出一张可浏览的产业图谱。这一版不读取图谱去做选题、聚类、出片或写稿。

## 已定决策

- 这一版只做两件事：把资讯整理成节点和边，以及在页面上查看和纠正。
- 现有抓取、打分、聚类、出片、写稿、事实闸门、发布的步骤保持原样。这些模块不调用图谱，图谱也不写它们的表。
- 存储用现有 Postgres。节点、边、提及、出处都在业务库里。相近名称用 pgvector 产生待处理候选，不自动并成同一个节点。不引入 Neo4j。
- 向量列沿用配图检索：由 Postgres 引导脚本用 SQL 增加，不进 SQLAlchemy 模型，因此不参与 `schema_parity`。SQLite 测试只走别名精确匹配。
- 嵌入调用 `services/ingestion/embedding_service.py` 的 `embed_texts`。维度只看本规格的配置，默认 1536。不使用故事聚类的 hashing 客户端。
- 节点类型和关系是封闭清单。金额、参数量、跑分、日期、别名是属性，不是节点。
- 文章只出现在提及和出处里，不做成产业节点。
- `enabled` 默认 false。关闭时不调用抽取模型，页面显示未开启。打开后也只增加图谱自己的调度，不改变 `poll_jobs` 里的抓取和出片顺序。
- 每条自动采纳的边至少有一处文章原文片段，且该片段能在该文送给模型的文本里找到。
- 全部图谱写入经过 `services/knowledge_graph/`。其它包只调用这个包的函数，不直接写这些表。

## 目标

1. 从一篇资讯抽出产业对象和关系，记下原文出处。
2. 打开 `/knowledge-graph` 能搜索节点、看一跳邻居、点开出处文章。
3. 能处理重名候选、合并两个节点、拒绝一条边。纠正之后，页面立即按新结果展示。

## 这一版不做

- 不改 `apply_score_to_article`、`should_run_media_pipeline`、`assign_article_to_story`、`generate_one_draft`、`_generate_pipeline_draft`、`generate_video_content`。
- 不写 `score_breakdown_json`，不加行业分，不入队出片，不给口播加简报，不改事实闸门的核对材料。
- 不建 `kg_story_links`，不建 `kg_node_salience`。系列、热度、播放归因留到以后决定是否使用图谱时再做。
- 不从 `config/article_scoring.yaml` 的 `tier1_companies` 或 `tier2_companies` 导入节点。36氪、雷锋网、量子位这类媒体名，以及「字节」「阿里」这类短名，都不会因此进图谱。
- 不自动合并节点，包括余弦达到 0.97 的情况，也包括跨文章的事件。
- 不把抽取放进 `IngestionWorker.poll_jobs` 的 `_poll_lock`。
- 不做两跳画面，不做社区发现。

以后若要在某个场景使用图谱，另写一节规格，并单独开关。使用方只能读 `accepted` 边和 `active` 节点。

## 模块

| 位置 | 职责 |
|------|------|
| `services/knowledge_graph/` | 配置、抽取、解析、合并、查询。唯一写入方 |
| `services/ingestion/embedding_service.py` `embed_texts` | 只负责把文本变成向量 |
| `src/db/postgres_extensions.py` `ensure_pgvector` | 复用扩展安装 |
| `src/db/image_search_schema.py` | 向量列的安装方式照此实现 |
| `services/ingestion/worker.py` | 只新增一个独立 cron，调用图谱包的「处理一条」。不修改 `poll_jobs` |
| `api/routes/main_routes.py` | 增加 `GET /knowledge-graph` |
| `static/js/shared/app_nav.js` | 在「内容」组增加「知识图谱」，指向 `/knowledge-graph` |

`score_service`、`media_pipeline`、`story_cluster`、`drafts.py`、`worker.poll_jobs` 的源码不出现对 `services.knowledge_graph` 的引用。测试用检索守住这一点。

## 节点

类型封闭。模型输出了清单以外的类型时，整条丢弃，不入库。

| 类型 | 子类 | 说明 |
|------|------|------|
| `person` | 无 | 研究者、创始人、高管、投资人、监管相关个人 |
| `organization` | `company` `lab` `university` `regulator` `fund` `media` `other` | 子类必填。媒体可以是抽取结果，但不会从评分词表种进来 |
| `product` | 无 | 面向用户的产品，如 ChatGPT |
| `model` | 无 | 模型本身，如 GPT-5。与产品分开 |
| `paper` | 无 | 论文。规范名用标题，arXiv 号或 DOI 做别名 |
| `dataset` | 无 | 数据集 |
| `benchmark` | 无 | 基准，如 MMLU |
| `project` | 无 | 开源项目或仓库 |
| `framework` | 无 | 框架或工具，如 PyTorch、vLLM |
| `chip` | 无 | 芯片或硬件，如 H100 |
| `compute` | 无 | 云或算力平台 |
| `method` | 无 | 方法或架构，如 MoE、Transformer |
| `capability` | 无 | 能力主题，如 Agent、多模态、推理、具身 |
| `scene` | 无 | 应用场景，如编程、医疗、教育、视频 |
| `policy` | 无 | 政策或规则文本，如欧盟 AI 法案 |
| `event` | `release` `funding` `personnel` `acquisition` `incident` `lawsuit` `open_source` `policy_action` `other` | 子类必填 |

`product` 与 `model` 保持为两个节点。机构子类不同也保持为两个节点，直到人工合并，而人工合并同样要求子类相同。

## 关系

关系封闭，方向固定。未知关系丢弃。

| 关系 | 起点 | 终点 |
|------|------|------|
| `employed_by` | `person` | `organization` |
| `founded` | `person` | `organization` |
| `invested_in` | `person` 或 `organization` | `organization`、`project` 或 `product` |
| `acquired` | `organization` | `organization`、`product` 或 `project` |
| `released` | `organization` 或 `person` | `product`、`model`、`project`、`framework`、`chip`、`paper` 或 `dataset` |
| `built_on` | `model`、`product` 或 `method` | `model`、`method` 或 `framework` |
| `trained_on` | `model` | `dataset` |
| `evaluated_on` | `model` | `benchmark` |
| `runs_on` | `model` 或 `product` | `chip` 或 `compute` |
| `implements` | `product`、`framework` 或 `project` | `method` 或 `capability` |
| `competes_with` | 任意产业节点 | 同类型节点 |
| `succeeds` | `product` 或 `model` | 同类型节点 |
| `regulates` | `policy` 或 `organization` | 任意产业节点 |
| `part_of` | 任意产业节点 | 任意产业节点 |
| `involves` | `event` | 任意产业节点，且终点不是 `event` |

`competes_with` 入库时把两个端点按 ID 排序，小的一端做起点。

边的属性放在 `props_json`，只允许这些键：`occurred_on`（`YYYY-MM-DD` 或空）、`amount`、`currency`、`quantity`、`unit`、`role`。先写入的属性保留。后到的文章只追加出处，不覆盖 `props_json`。

关系中文，供页面使用：`employed_by` 任职于，`founded` 创立，`invested_in` 投资，`acquired` 收购，`released` 发布，`built_on` 基于，`trained_on` 训练使用，`evaluated_on` 评测于，`runs_on` 运行于，`implements` 实现，`competes_with` 竞争，`succeeds` 接替，`regulates` 约束，`part_of` 属于，`involves` 涉及。

## 表

主键与现有库一致，32 位字符串。

### `kg_nodes`

| 列 | 含义 |
|----|------|
| `id` | 主键 |
| `node_type` | 上表类型 |
| `subtype` | 允许子类，否则空字符串 |
| `canonical_name` | 显示名 |
| `summary` | 不超过 200 字，可空 |
| `status` | `active` `merged` `rejected` |
| `merged_into_id` | 被合并后指向保留节点 |
| `source_article_id` | 仅事件使用，指向抽出它的文章。其它类型为空 |
| `created_at` `updated_at` | 时间 |

除事件外，活跃节点上 `node_type`、`subtype`、规范化之后的 `canonical_name` 三者唯一。没有子类时 `subtype` 为空字符串。事件不参与这组唯一约束。事件的唯一键是 `source_article_id`、子类、参与节点 ID 排序、日期。

### `kg_aliases`

| 列 | 含义 |
|----|------|
| `id` | 主键 |
| `node_id` | 节点 |
| `alias` | 原文写法 |
| `alias_norm` | 规范化写法 |
| `source` | `seed` `extract` `manual` |

同一 `alias_norm` 只能指向一个 `active` 节点。

规范化：NFKC，转小写，去掉空白和标点，去掉结尾的「公司」「集团」「Inc」「Ltd」「LLC」「Corp」。`alias_norm` 短于 `min_alias_chars`（默认 3）的写法不入库。

### `kg_edges`

| 列 | 含义 |
|----|------|
| `id` | 主键 |
| `src_id` `dst_id` | 端点，必须是 `active` 节点 |
| `relation` | 上表关系 |
| `props_json` | 允许的属性 |
| `date_bucket` | `occurred_on`；没有日期则为空 |
| `status` | `proposed` `accepted` `rejected` |
| `confidence` | `high` `medium` `low` |
| `created_at` `updated_at` | 时间 |

同一对端点、同一关系、同一 `date_bucket`、同一规范化金额只保留一条边。金额都空视为同一金额键。后到的文章给这条边加出处。金额不同则两条边并存。

### `kg_edge_evidence`

| 列 | 含义 |
|----|------|
| `id` | 主键 |
| `edge_id` | 边 |
| `article_id` | `ingested_articles.id` |
| `span` | 原文片段，最长 240 字 |
| `extractor` | `kg-extract-v1` |
| `created_at` | 时间 |

同一边、同一文章只留一条出处。

### `kg_mentions`

| 列 | 含义 |
|----|------|
| `id` | 主键 |
| `article_id` | 文章 |
| `node_id` | 节点 |
| `alias_id` | 命中的别名，可空 |
| `industry_id` | 复制该文的 `industry_id`，这一版页面不按它过滤 |
| `method` | `extract` |
| `created_at` | 时间 |

同一文章、同一节点只留一条。已是 `extract` 的行保持 `extract`。

提及只在抽取采纳节点时写入，对应该文实际抽出的名称。不用短别名在正文里做子串扫描。

### `kg_resolution_candidates`

| 列 | 含义 |
|----|------|
| `id` | 主键 |
| `left_node_id` | 已存在的活跃节点 |
| `right_node_id` | 另一个活跃节点；仅有名称冲突、还没有第二个节点时为空 |
| `proposed_name` | 这次没能单独占用的名称 |
| `proposed_type` `proposed_subtype` | 这次输出里的类型和子类 |
| `cosine` | 有向量时填写，否则空 |
| `reason` | `alias_conflict` 或 `near_duplicate` |
| `status` | `open` `merged` `dismissed` |
| `created_at` | 时间 |

同一对节点、同一 `proposed_name`、同一 `reason` 在 `open` 状态下只留一条。

### `kg_extraction_jobs`

| 列 | 含义 |
|----|------|
| `id` | 主键 |
| `article_id` | 文章，唯一 |
| `reason` | `manual` 或 `backfill` |
| `status` | `pending` `running` `done` `failed` `skipped` |
| `attempt` | 已尝试次数 |
| `last_error` | 最长 500 字 |
| `created_at` `started_at` `finished_at` | 时间 |

### `kg_node_embeddings`

只在 PostgreSQL 且 pgvector 可用时创建。

| 列 | 含义 |
|----|------|
| `node_id` | 主键 |
| `search_embedding` | `vector(1536)`，维度以配置为准 |
| `embedding_model` | 实际模型名 |
| `updated_at` | 时间 |

索引是 HNSW，余弦距离。改维度时删列重建，做法与 `reconcile_search_embedding_dimension` 相同。

节点是全局的。行业只抄在提及上，留待以后按行业使用。

## 解析

解析一个非事件节点时：

1. 丢掉 `alias_norm` 短于 `min_alias_chars` 的写法。规范名也被丢掉时，不创建该节点。
2. 用规范名的 `alias_norm` 查找活跃节点。类型和子类都相同：使用这个已有节点，并追加尚未被占用的别名。某个别名的 `alias_norm` 已属于别的活跃节点时，丢掉该别名，写一条 `alias_conflict`，`left_node_id` 指向占用它的节点。
3. 规范名的 `alias_norm` 已属于不同类型或不同子类的活跃节点：不创建新节点，写一条 `alias_conflict`，`right_node_id` 为空，记下这次的名称、类型和子类。
4. 都没有命中：创建新节点。它自己的别名若撞上已有 `alias_norm`，按第 2 步丢掉并记候选。

这是精确名称命中。向量不参与这一步。

事件不走上面的跨文章复用。先解析完同一次输出里的非事件节点。事件的参与者是它的 `involves` 边的另一端。同一篇文章里，相同子类、相同参与节点、相同日期只建一个事件，并写入 `source_article_id`。日期取这些边上最早的 `occurred_on`；没有则用文章 `published_at` 的日期；再没有则用抽取当天。另一篇文章即使抽出同名事件，也另建一个节点。

向量：节点写入之后计算嵌入。同类型、同子类里余弦大于等于 `candidate_cosine`（默认 0.92）时，写 `near_duplicate` 候选，两个节点都保持 `active`。低于阈值不写候选。任何余弦都不自动合并，事件不参与向量候选。嵌入失败时节点保留，等待补嵌入。pgvector 不可用时跳过这一步，精确名称规则仍然有效。

人工合并：请求给出保留节点。双方都须为 `active`，`node_type` 相同，`subtype` 相同。被合并节点改为 `merged`，`merged_into_id` 指向保留节点。别名、提及、边端点改指向保留节点。合并后按边的去重键折叠，出处并到保留的那条边上。相关 `open` 候选改为 `merged`。保留节点若已是 `merged`，沿 `merged_into_id` 最多走 5 次；仍未到 `active` 则返回 400。

拒绝边：状态改为 `rejected`。页面默认不画它。

## 种子

默认不种任何节点。`config/knowledge_graph.yaml` 的 `seed_organizations` 默认为空列表。

以后若要预置，每一项手写 `canonical_name`、`subtype` 和 `aliases`，并遵守最短别名和解析规则。不从评分词表生成这个列表。重复启动不得复制已有节点。

## 抽取

### 何时跑

`enabled` 为 false：不建任务，cron 直接返回。

打开后有两个入口，都只写 `kg_extraction_jobs` 和随后的图谱表：

- 页面上的「整理最近稿件」：按发布时间从新到旧，为还没有任务的文章建 `backfill`。
- 单篇文章的「抽取」：建 `manual`。已有 `pending` 或 `running` 时不重复建。已有 `done` 时再点一次则把该任务重置为 `pending`，`attempt` 归零。

正文短于 `min_content_chars`（默认 200）的任务直接 `skipped`。

`pending` 数量达到 `max_pending`（默认 100）后，不再新建任务。超出的文章留在原处，不写一条永远排不掉的 `pending`。日上限 `daily_extract_cap`（默认 40）按本地当天 `finished_at` 的 `done` 计数。达到上限后，当天不再把 `pending` 改成 `running`。

调度与热榜一样，注册到现有 worker 的 scheduler 上，间隔 30 秒。回调只调用图谱包，不进入 `poll_jobs` 的锁。每次最多处理 1 条抽取，以及最多 8 个缺嵌入的节点。单次模型调用超时 60 秒。`attempt` 达到 3 次仍失败则保持 `failed`。失败一次把任务放回 `pending` 并增加 `attempt`。

抽取不读取分数，不写文章、选题、出片任务或稿件。

### 模型输入与输出

输入只有标题、摘要、正文纯文本前 4000 字。不送 HTML。

```json
{
  "nodes": [
    {
      "temp_id": "n1",
      "node_type": "person",
      "subtype": "",
      "canonical_name": "蒂姆·库克",
      "aliases": ["Tim Cook"],
      "summary": ""
    }
  ],
  "edges": [
    {
      "src": "n1",
      "dst": "n2",
      "relation": "employed_by",
      "confidence": "high",
      "span": "库克担任苹果公司首席执行官",
      "props": {"role": "首席执行官"}
    }
  ]
}
```

`temp_id` 只在这次输出内部有效。`span` 必须是这次输入文本的连续子串，否则丢弃该边。`confidence` 为 `high` 且子串命中的边写成 `accepted`。其它置信度写成 `proposed`。页面默认只画 `accepted`。

类型或方向不合法的边丢弃。整篇没有任何合法节点时，任务失败并重试。有合法节点、边全部丢弃时，任务仍为 `done`。抽取器版本为 `kg-extract-v1`。测试注入完成函数，不调用真实模型，也不调用真实嵌入接口。

## 页面

路径 `/knowledge-graph`。导航在「内容」组，放在「资讯库」下面。

`enabled` 为 false 时，页面说明图谱未开启，并提供打开开关的按钮。打开写入 `config/knowledge_graph.local.yaml` 的 `enabled: true`，不改被 Git 跟踪的那份配置，也不触发打分或出片。

开启后：

- 状态条：今日已完成数、日上限、待处理数、失败数、pgvector 是否可用。
- 「整理最近稿件」按钮，一次最多排入 `max_pending` 允许的数量。
- 搜索框按别名和规范名包含匹配，可按类型过滤，最多 20 条。只列出 `active` 节点。
- 节点页：规范名、类型、子类、别名、已采纳边。边按关系分组，列出属性、原文片段和文章标题。标题指向 `/ingestion-library?article_id=` 加文章 ID。
- 同一页用原生 SVG 画一跳。点击邻居后以该节点为中心重新请求。不画两跳。`proposed` 默认隐藏，有一个开关可以显示。
- 候选列表：打开的 `alias_conflict` 和 `near_duplicate`。可以合并（双方都已是节点时），或标为 `dismissed`。
- 两个纠正动作：并入另一个同类型、同子类的活跃节点；把一条边标为 `rejected`。

## API

均在现有应用鉴权下。

| 方法 | 路径 | 行为 |
|------|------|------|
| GET | `/api/knowledge-graph/status` | `enabled`、今日完成数、日上限、待处理数、失败数、pgvector 是否可用 |
| PUT | `/api/knowledge-graph/settings` | 体 `{enabled: bool}`。只改图谱开关 |
| POST | `/api/knowledge-graph/backfill` | 排入最近尚未建任务的文章 |
| POST | `/api/knowledge-graph/articles/{article_id}/extract` | 手工抽取 |
| GET | `/api/knowledge-graph/nodes?q=&type=&limit=` | 搜索，`limit` 最大 20 |
| GET | `/api/knowledge-graph/nodes/{id}` | 节点、别名、边、出处 |
| GET | `/api/knowledge-graph/nodes/{id}/neighbors` | 一跳，默认不含 `rejected` 和 `proposed` |
| GET | `/api/knowledge-graph/candidates?status=open` | 候选列表 |
| POST | `/api/knowledge-graph/candidates/{id}/dismiss` | 候选改为 `dismissed` |
| POST | `/api/knowledge-graph/nodes/{id}/merge` | 体 `{into_id}` |
| POST | `/api/knowledge-graph/edges/{id}/reject` | 边改为 `rejected` |

未知节点、边或候选返回 404。类型或子类不同的合并返回 400。`enabled` 为 false 时，抽取和回填返回 409。查询在关闭时返回空列表和 `enabled: false`。

## 配置

`config/knowledge_graph.yaml`：

```yaml
enabled: false
daily_extract_cap: 40
max_pending: 100
min_content_chars: 200
min_alias_chars: 3
seed_organizations: []
embedding:
  model: text-embedding-3-small
  dimensions: 1536
  candidate_cosine: 0.92
```

本地覆盖用 `config/knowledge_graph.local.yaml`，不提交。

## 失败

| 情况 | 结果 |
|------|------|
| 开关关闭 | 不建任务，不调用模型 |
| 模型超时或不是 JSON | 任务重试，最多 3 次。文章、选题、出片任务不变 |
| 片段不在输入文本中 | 该边不入库 |
| 别名与已有活跃节点冲突 | 不建第二个节点，只记候选 |
| 嵌入失败或没有 pgvector | 节点保留，不做向量候选 |
| 待处理已满 | 不再新建任务 |
| 合并目标类型或子类不同 | 400，两个节点都保持原状 |

## 测试

SQLite 覆盖业务规则。PostgreSQL 用例只在已有 pgvector 环境里验证向量列和候选阈值，没有该环境时跳过。

必须覆盖：

- `score_service.py`、`media_pipeline.py`、`story_cluster.py`、`drafts.py` 不引用 `services.knowledge_graph`。`poll_jobs` 的函数体不调用抽取。
- 开关关闭时回填不建任务。打开后回填不修改文章的 `score_total`、`story_id` 和出片任务。
- 不读取 `article_scoring.yaml` 来创建节点。空 `seed_organizations` 启动后节点数为 0。
- 短于 3 个规范化字符的别名不入库。已占用的 `alias_norm` 不创建第二个节点，并留下 `alias_conflict`。
- 精确规范名命中同类型、同子类时追加别名。子类不同则不命中。
- 余弦达到 0.92 写 `near_duplicate`，两个节点仍是 `active`。达到 0.97 也不自动合并。
- 两篇文章抽出同一天、同一参与者的事件时，得到两个事件节点。
- 片段不是输入子串的边不入库。`medium` 为 `proposed`，默认邻居接口不返回它。
- 日上限和 `max_pending` 生效。短正文为 `skipped`。抽取抛错后文章出片状态不变。
- 后到的出处不覆盖已有 `props_json`。
- 合并后别名和边端点指向保留节点。子类不同返回 400。拒绝边后邻居接口不再返回该边。
- 未知关系、未知类型不入库。

## 实现顺序

前一段的测试通过后再做下一段。

1. 表、配置、图谱包、状态接口和开关。默认关闭。现有流程的代码路径不改。
2. 抽取、精确解析、独立 cron、回填和单篇抽取。
3. 嵌入和候选。只记录，不自动合并。
4. 页面、导航、候选处理、合并和拒绝边。

## 首席架构师审阅的处置

2026-10-17 的评审结论是退回修订。这一版用范围裁剪处理了其中会改动现有流程的部分，并把仍然适用的约束写进正文。

| 原问题 | 这一版 |
|--------|--------|
| 加分绕过 LLM 出片严闸 | 不再加分，不再触碰出片资格 |
| 评分词表把媒体和短名种成公司 | 不导入该词表，种子默认为空 |
| 事件键和 0.97 自动并入不可逆 | 事件不跨文章合并；向量只产生候选 |
| 一个开关就会改选题 | 开关只控制图谱抽取和页面 |
| 口播接错出片路径，嵌入接错客户端 | 这一版不做口播；嵌入改为 `embed_texts` |
| 抽取占住 `poll_jobs` 的锁，补抽饿死出片额度 | 独立 cron，待处理有上限，不再有补抽优先级 |
| 没有单独的图谱模块 | 写入只在 `services/knowledge_graph/` |
| 别名会子串误伤 | 不做正文子串扫描，短别名不入库 |
| 事实闸门吃进其它文章的数字 | 不改闸门 |
| 播放快照没有 `article_id` | 这一版不算热度 |
| 冲突别名和子类不同的合并 | 冲突只记候选；合并要求子类相同 |
