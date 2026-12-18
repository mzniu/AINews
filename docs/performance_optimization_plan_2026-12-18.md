# 性能优化实施计划与技术方案

本方案基于 [性能优化审计](./performance_audit_2026-12-18.md)，目标是在保留现有接口字段、排序、筛选、媒体内容和桌面部署行为的前提下，降低查询放大、重复配置解析、文件 I/O 和前端空转请求。

计划按阶段推进，并在文末记录实际落地、回归和仍需观察的事项。优化以保留现有业务行为为验收条件。

## 一、当前基线和目标

审计使用了约 8619 篇文章、36971 张文章图片、8618 条故事关联、7572 个故事、652 条发布任务和 4359 条发布指标快照。

| 场景 | 当前基线 | 已验证候选结果 | 第一阶段验收目标 |
| --- | --- | --- | --- |
| 文章列表，50 条 | SQLite 约 817 ms、104 条 SQL | 约 73 ms、5 条 SQL | SQL 不超过 8 条，响应字段、顺序和筛选完全相同 |
| 故事详情，35 篇文章 | 约 333 ms、143 条 SQL | 约 16 ms、6 条 SQL | SQL 不超过 8 条，成员顺序和图片信息完全相同 |
| 相关文章 | 约 368 ms、140 条 SQL | 约 24 ms、7 条 SQL | SQL 不超过 9 条，主文章排除规则保持不变 |
| 发布任务列表，50 条失败任务 | 约 743 ms、51 次 YAML 解析 | 约 33 ms、2 次 YAML 解析 | 每个请求最多读取配置 1 次，SQL 数量不增加 |
| 已发布内容指标，500 条样本 | 约 10004 ms | 约 128 ms，进一步候选约 63 ms | 每个任务只取一个最新快照，响应值完全相同 |
| 本地视频上传 | 整体读取后写文件 | 64 MiB 路由对照哈希一致，Python 跟踪峰值约 64.0→2.0 MiB | 保留格式校验、200 MiB 限制、错误详情、临时文件清理和响应字段 |
| 图片下载，10 MiB 模拟 | 约 1570 ms | 约 25 ms | 返回字节和 content type 相同，超限行为相同 |
| 日志读取 | 读取整个日志文件，峰值约 40 至 57 MiB | 流式读取，峰值低于 1 MiB | 截断、文件顺序和错误行为相同 |
| 隐藏标签页 | 隐藏 iframe 仍周期请求 | 隐藏后无周期请求 | 切回后立即刷新一次，筛选状态和 iframe 保留 |
| 聚类任务查故事成员，单篇文章 | 每故事逐次读取故事、链接和成员文章 | 候选 354→5 SQL，样本中位数约 682→529 ms | 选择结果、匹配分数和锚点一致，保留主文章优先和成员上限 |
| 故事素材展开，35 篇成员 | 每篇成员文章单独查询图片 | 39→5 条总 SQL，9 次测量的 p50 约 234→40 ms；SELECT 为 37→3 条 | 已 flush 后逐条比较持久化的来源文章、payload_json、is_selected 和 sort_order，完全相同 |
| 知识图谱搜索，400 节点 | 每节点读取别名 | 401→21 SQL，合成样本中位数约 102→17 ms | 搜索结果与旧路径相同，支持回退和影子模式 |
| 知识图谱邻边，1000 条关联边 | 每条边读取节点、证据和证据文章 | 2010→6 SQL，合成样本中位数约 514→30 ms | 关系、证据文本和缺失关联处理与旧路径相同 |

上传数据有两个测量层次。审计中的 209 ms 到 83 ms 来自预先进入上传对象的 64 MiB 文件，另一次包含完整端点调用的样本约为 591 ms 到 116 ms。落地验收必须同时记录 multipart 解析、分块落盘和最终响应，不能只引用其中一个数字。

这些数字是本机样本，不是生产 SLA。生产验收应使用 p50、p95、查询数、峰值内存和错误率，并与同一数据集的基线进行对照。

## 二、总原则

### 1. 先保持行为，再替换执行方式

每个候选实现都要保留原有 JSON 字段、字段的空值表现、排序、筛选、分页、状态码、错误详情和文件命名规则。批量读取只能改变读取方式，不能顺便改变业务规则。

### 2. 先做读路径，再做索引和缓存

批量读取直接消除 N+1 查询。索引和缓存属于后续放大收益的措施，需要额外考虑写入维护、内存上限、迁移锁和热更新行为。

### 3. 每个阶段都有开关和回退点

建议为批量文章读取、指标最新快照、视频流式上传和标签页轮询分别提供环境变量或配置开关。开关至少支持 `off`、`shadow` 和 `on` 三种状态。

`shadow` 模式只执行候选计算并记录摘要，不改变响应。摘要应包含响应哈希、SQL 数量和耗时，不能把完整文章正文或媒体内容写入日志。

### 4. 不把当前基线失败算作候选回归

审计中的配对测试结果是基线副本和候选副本各 180 项通过、6 项失败，失败集合相同。另一次更大范围运行有 128 项通过、55 项失败和 3 个错误，其中发布测试出现网络 I/O 错误。实施时要保留两类结果，分别记录为已知基线问题、环境问题和候选新增问题。

## 三、阶段计划

建议按 10 至 15 个工作日安排。后端读路径、指标查询和前端轮询可以部分并行，数据库迁移必须在查询代码通过对照后进行。

### 阶段 0  建立基线和观测能力

建议用 1 至 2 个工作日完成。

#### 工作内容

1. 建立固定数据集。保留 SQLite 副本和临时 PostgreSQL 数据集，记录行数、索引、数据库版本和配置版本。
2. 为以下接口记录路由耗时、SQL 数量、SQL 总耗时、返回条数、错误状态和峰值内存。
   - `/api/ingestion/articles`
   - `/api/ingestion/stories/{story_id}/articles`
   - `/api/ingestion/articles/{article_id}/related`
   - `/api/publishing/jobs`
   - `/api/publishing/published-posts`
   - `/api/publishing/metrics/summary`
   - `/upload-local-video`
3. SQL 记录只在开发、测试或采样请求启用。生产默认只记录聚合指标。
4. 为候选响应建立稳定摘要。摘要应覆盖 JSON 结构、文章 ID 顺序、图片计数、封面路径和指标数值。
5. 在测试报告中拆分基线失败和候选新增失败。

#### 完成标准

- 同一数据集重复运行的 p50 和 p95 波动可解释。
- 能从一条请求日志定位到 SQL 数量和主要阶段耗时。
- 已知失败有测试名称、失败原因和是否阻塞上线的结论。

### 阶段 1  优化文章列表和故事读取

建议用 3 至 4 个工作日完成。该阶段收益最高，也最适合先落地。

#### 1.1 抽取批量文章摘要读取器

建议新增一个内部读取模块，例如 `services/ingestion/article_read_model.py`，由文章列表、故事详情和相关文章共用。它负责以下步骤。

1. 先读取文章行和原查询顺序。
2. 读取当前结果集的 `article_images`，一次返回 `article_id`、`download_status`、`local_path` 和 `sort_order`。
3. 在内存中计算每篇文章的图片总数。总数必须继续包含当前实现统计的所有图片状态。
4. 按 `sort_order` 选择第一张 `download_status == "ok"` 且 `local_path` 非空的封面。
5. 批量读取故事主文章映射和已发布文章 ID。
6. 按原文章顺序调用摘要组装函数，不对结果重新排序。

当前 `_article_brief` 会调用 `restore_generated_media_paths`，解析评分 JSON，并计算生成封面修订值。第一版只批量图片、故事和发布状态，保留完整文章 ORM 行，避免 `load_only` 造成隐式懒加载或遗漏字段。第二版再根据 SQL 观测结果增加显式字段投影。

#### 1.2 文章列表实现要求

- 保留 8 组已有排序、筛选、分页和空结果行为。
- `q` 的包含式匹配保持不变，不因为性能优化改成全文搜索。
- `published_desc` 继续使用发布时间、空值规则和文章 ID 的现有排序。
- 评分排序继续使用 `score_total`、`editorial_score_total`、发布时间和文章 ID 的现有组合。
- 对没有图片、图片路径为空、图片下载失败和故事不存在的记录增加覆盖测试。

#### 1.3 故事详情和相关文章实现要求

- 先读取 `StoryArticle` 链接，再使用 `IN` 一次读取文章。
- 使用字典做文章定位，但遍历链接列表组装响应，确保链接顺序不变。
- 相关文章继续排除当前文章。
- 相关文章的 `StoryAsset` 查询保持独立，继续按 `sort_order` 返回。
- 如果未来显式加入链接排序，必须先确认前端和现有数据是否依赖数据库当前返回顺序。

#### 1.4 阶段 1 的索引

建议新增以下索引，先在隔离副本中检查执行计划。

```sql
-- SQLite
CREATE INDEX IF NOT EXISTS ix_article_images_article_sort
ON article_images(article_id, sort_order);

CREATE INDEX IF NOT EXISTS ix_ingested_articles_industry_published_id
ON ingested_articles(industry_id, published_at DESC, id ASC);

CREATE INDEX IF NOT EXISTS ix_ingested_articles_industry_score_published_id
ON ingested_articles(industry_id, score_total DESC, published_at DESC, id ASC);

CREATE INDEX IF NOT EXISTS ix_ingested_articles_industry_editorial_published_id
ON ingested_articles(industry_id, editorial_score_total DESC, published_at DESC, id ASC);
```

PostgreSQL 排序索引需要把空值规则写进索引定义，并与查询的 `NULLS LAST` 保持一致。

```sql
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_ingested_articles_industry_published_id
ON ingested_articles(industry_id, published_at DESC NULLS LAST, id ASC);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_ingested_articles_industry_score_published_id
ON ingested_articles(industry_id, score_total DESC NULLS LAST, published_at DESC NULLS LAST, id ASC);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_ingested_articles_industry_editorial_published_id
ON ingested_articles(industry_id, editorial_score_total DESC NULLS LAST, published_at DESC NULLS LAST, id ASC);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_article_images_article_sort
ON article_images(article_id, sort_order);
```

SQLite 和 PostgreSQL 的索引不应只依赖 `Base.metadata.create_all`。建议新增幂等的性能索引迁移模块。

- SQLite 在备份完成后执行 `CREATE INDEX IF NOT EXISTS`，桌面启动时显示迁移状态。
- PostgreSQL 使用独立迁移命令，以自动提交连接执行 `CREATE INDEX CONCURRENTLY`，避免把并发建索引放进现有事务。
- 新数据库创建和旧数据库升级都要经过同一组索引断言。
- 不要因为复合索引存在就立即删除现有单列 `industry_id` 索引。先用 `EXPLAIN` 和写入测量确认没有其他查询依赖它。

### 阶段 2  优化发布配置和指标查询

建议用 2 至 3 个工作日完成。

#### 2.1 请求级配置快照

当前 `get_platform_config` 会通过 `list_platforms` 重复读取并解析 YAML。建议在请求入口读取一次配置，建立如下内存映射。

```text
platform_id -> platform_config
defaults    -> default_config
```

将映射作为可选参数传给 `_job_to_response`、`list_jobs` 和指标序列化函数。没有传入映射时继续调用旧逻辑，方便渐进切换。

请求级缓存可以保留配置文件热更新能力。不要先做无过期的进程级全局缓存，否则配置修改后可能需要重启服务才能生效。

需要覆盖以下调用路径。

- 平台列表
- 账号列表
- 发布任务列表
- 已发布内容列表
- 指标汇总
- 二维码登录和适配器构建

#### 2.2 批量取每个任务的最新指标

`get_latest_metrics_by_job_ids` 当前会读取所有匹配快照，再在 Python 中保留每个任务的第一条。建议使用 SQLAlchemy 窗口函数构造子查询。

```sql
ROW_NUMBER() OVER (
    PARTITION BY job_id
    ORDER BY snapshot_date DESC, fetched_at DESC, id DESC
) AS row_number
```

外层只取 `row_number = 1`，返回结构保持为 `job_id -> snapshot`。SQLite 和 PostgreSQL 都支持窗口函数，保留一个旧数据库不支持窗口函数时的降级路径会更稳妥。

建议新增指标索引。

```sql
CREATE INDEX IF NOT EXISTS ix_publish_metric_job_date_fetched
ON publish_post_metric_snapshots(job_id, snapshot_date DESC, fetched_at DESC, id DESC);
```

`publish_post_metric_snapshots` 已有 `(job_id, snapshot_date)` 唯一约束。新索引主要服务于批量取最新快照和按抓取时间排序的查询。写入量较高时要通过同步任务测量索引维护成本。

#### 2.3 指标成熟度查询

成熟度定义必须继续使用 `fetched_at >= published_at + horizon`，并按 `fetched_at` 取第一条满足条件的快照。不能把 `snapshot_date` 当成成熟时间。

推荐实现方式是按平台和窗口批量取得已发布任务，再用窗口函数或分组查询筛选每个任务的第一条合格快照。日期运算放在一个方言适配函数中。

- PostgreSQL 使用时间间隔表达式。
- SQLite 使用 `datetime` 表达式。
- 若数据库方言无法安全表达时间间隔，采用两次查询加 Python 分组作为兼容降级路径。

先保持原有结果做 shadow 对照，再开启候选路径。测试数据要包含发布时间、快照日期和抓取时间顺序不一致的情况。

### 阶段 3  优化文件 I/O 和日志读取

建议用 2 至 3 个工作日完成。

#### 3.1 本地视频上传

修改 `api/routes/main_routes.py` 的 `upload_local_video`，保留当前扩展名、MIME 类型和错误文案。

建议流程如下。

1. 先执行现有 MIME 和扩展名校验。
2. 在 `Config.DATA_DIR/local_uploads/YYYYMMDD` 创建同目录临时文件。
3. 以 1 MiB 左右的块从 `UploadFile.file` 读取。
4. 每次写入前累计大小，超过 200 MiB 立即抛出现有 400 错误。
5. 写入成功后使用 `os.replace` 原子改名为最终文件名。
6. 在所有异常路径删除 `.part` 文件。
7. 返回现有 `success`、`message`、`video_path`、`image_path`、`filename` 和 `size` 字段。

临时文件必须与最终文件位于同一文件系统，否则原子替换可能退化为复制。`import-local-video-path` 当前是本地路径复制接口，建议单独评估，不要在本阶段改变它的校验语义。

multipart 解析可能在路由执行前就产生临时文件或内存占用。因此验收要分别记录请求解析峰值和路由落盘峰值，必要时再调整 Starlette 的上传临时文件配置。

#### 3.2 图片下载

将 `_fetch_image_bytes` 的累加容器改为 `bytearray`，保留以下行为。

- 过滤空块。
- 每块写入后检查最大字节数。
- 超限时使用现有异常类型和错误路径。
- 结束时转换为 `bytes`，保持返回类型。
- 保留响应的 content type 处理。

#### 3.3 日志流式读取

将 `tail_logs_for_media_job` 改为逐行读取，使用固定容量 `deque` 保存最后 `line_cap` 行。为保持原行为，需要特别处理三个边界。

- 恰好达到上限时，`truncated` 的值要和原实现相同。
- 超过上限时只返回最后 `line_cap` 行。
- 单个文件读取中途失败时，撤回该文件已经暂存的匹配行，再继续处理后续文件。

测试要覆盖单文件、多文件、稠密匹配、稀疏匹配、空文件、不同换行符和读取异常。`log_files_scanned`、`path`、`matched_lines` 和文本顺序都要对照。

### 阶段 4  暂停隐藏标签页轮询

建议用 1 至 2 个工作日完成。

当前外壳已经为 iframe 设置 `data-active` 和 `inert`。建议把活动状态通过同源 `postMessage` 发送给 iframe 页面。

#### 外壳侧

- `showOnly` 更新 iframe 的 `data-active` 后发送 `{ type: "ainews-tab-visibility", active }`。
- iframe 完成加载后再次发送当前活动状态，避免监听器尚未注册造成丢失。
- 保留 iframe，不通过销毁页面来节省轮询请求。

#### 页面侧

- `media_jobs.js`、`crawl_jobs.js` 和 `publish_queue.js` 将定时器封装成 `startPolling` 和 `stopPolling`。
- 收到非活动消息时清除定时器。
- 收到活动消息时先刷新一次，再按原间隔启动定时器。
- 直接打开业务页面时默认视为活动页面，保留现有行为。
- 同一页面重复收到活动消息时不能创建多个定时器。

发布队列当前约每 5 秒刷新，出片任务约每 4 秒刷新，爬取任务约每 8 秒刷新。间隔不在本阶段调整，先只改变活动状态条件。

### 阶段 5  限制哈希向量缓存并开展二期剖析

建议用 1 至 2 个工作日完成缓存改动，后续热点另行排期。

#### 5.1 故事聚类哈希缓存

将 `services/ingestion/story_cluster_embedding.py` 的无界字典改为有上限的 LRU。

- 缓存键使用 `(text, dimensions)`。
- 默认容量建议从 1024 项开始，可用环境变量调整。
- 用 `OrderedDict` 或等价结构实现命中后移动到队尾。
- 如果聚类可能由多个线程调用，读写需要一个轻量锁。
- 记录命中、未命中、淘汰和当前条目数。
- 保持返回向量的数值和维度不变。

上线前要增加不同维度、缓存淘汰后重新计算和空文本的等价性测试。容量不能只按模拟数据决定，应观察真实聚类批次的命中率。

#### 5.2 暂不直接改动的热点

以下区域先加观测，再决定是否批量改写。

- `find_best_story_match` 的候选成员和 `expand_story_assets` 的图片读取已完成批量化，详情与实测见第八节。
- `services/knowledge_graph/query.py` 的搜索别名和邻边证据现已按节点页与边页批量读取。图快照中端点已由节点列表加载进 ORM identity map，没有 N+1 SQL。合成图基准中图快照旧实现与过滤候选均为 3 SQL，候选查询略慢，本轮保留旧实现。
- `hot_radar_batch.py` 现在会按 snapshot ID 复用榜单条目列表，减少重复条目查询。每篇文章仍会重新读取最新快照，以便批次中途发布新快照时后续文章立即采用新结果。进一步合并最新快照查询会改变这种可见时机，暂不扩展。
- Remotion 子进程的图像解码、合成、编码和启动耗时。

故事聚类批量化时要保持主文章优先、成员相似度顺序、`max_members` 限制和现有评分门槛。故事资产批量化时要保持成员顺序、图片 `sort_order`、URL 去重和 `StoryAsset.sort_order`。这两条读取路径已经实现，并分别提供 `AINEWS_STORY_MATCH_BATCH_READS` 与 `AINEWS_STORY_ASSET_BATCH_READS` 的 `off`、`shadow`、`on` 模式。默认使用批量路径，影子模式返回旧路径数据并只记录差异数量。

## 四、数据库迁移方案

### SQLite

建议新增一个幂等的索引检查函数，由 `init_db` 在表结构列迁移完成后调用。

1. 先检查数据库文件是否可写。
2. 执行备份或确认桌面升级已经生成备份。
3. 对每个目标索引执行 `CREATE INDEX IF NOT EXISTS`。
4. 每个索引完成后记录名称和耗时。
5. 迁移失败时保留原数据库，下一次启动可以重试。

SQLite 当前启用了 WAL、`synchronous=NORMAL` 和 60 秒 busy timeout。索引创建期间仍可能增加写入等待，桌面升级应在没有后台抓取和发布写入时进行。

### PostgreSQL

建议使用独立迁移命令，不把并发建索引放进 `init_db` 的事务。

1. 连接目标数据库并检查 PostgreSQL 版本。
2. 运行 `EXPLAIN` 确认目标查询能使用索引。
3. 暂时设置有界的 `lock_timeout` 和 `statement_timeout`，并在迁移后恢复原会话值。
4. 使用自动提交连接逐个执行 `CREATE INDEX CONCURRENTLY IF NOT EXISTS`。
5. 迁移后重新 `ANALYZE` 相关表。
6. 记录索引大小、创建耗时和迁移期间锁等待。遇到同名无效索引先确认没有进行中的并发构建，再人工执行 `DROP INDEX CONCURRENTLY`，然后重跑迁移。

若并发创建失败，应保留错误信息并允许安全重试。不要在业务事务中使用普通 `CREATE INDEX` 阻塞正在写入的生产表。

## 五、回归和性能验收

### 功能回归

文章读取至少覆盖以下场景。

- 默认排序、评分排序和编辑评分排序
- 行业筛选、来源筛选、状态筛选和等级筛选
- 包含式标题搜索
- 首页、深分页、单条结果和空结果
- 无图片、失败图片、空路径图片和多个相同 `sort_order` 图片
- 大故事、单文章故事、缺失文章链接
- 没有故事的相关文章请求

发布和指标至少覆盖以下场景。

- 多状态任务列表
- 不存在平台配置
- 配置文件缺失、空文件和热更新后首次请求
- 没有指标、单条指标和多个历史指标
- `snapshot_date` 与 `fetched_at` 顺序不一致
- 24 小时和 72 小时成熟度窗口

I/O 和前端至少覆盖以下场景。

- 小文件、接近 200 MiB 和超过 200 MiB 的上传
- 非法 MIME、合法扩展名和临时文件清理
- 图片空响应、分块响应和超限响应
- 日志截断边界、跨文件读取和读取异常
- iframe 活动、隐藏、重新激活、关闭和直接打开页面

### 性能验收

- 记录 p50、p95、SQL 数量和峰值内存。
- 文章列表、故事详情和相关文章必须达到阶段 1 目标。
- 发布任务列表每个请求只解析一次 YAML。
- 最新指标查询返回的快照数不超过任务数。
- 64 MiB 上传的路由内存峰值不随文件大小线性增长。
- 日志读取峰值主要由 `line_cap` 决定，不由日志文件总大小决定。
- 隐藏 iframe 在 16 秒观察窗口内没有周期请求。

### 数据库验收

- 新数据库和现有数据库升级后索引都存在。
- SQLite 与 PostgreSQL 的响应字段、顺序和空值行为相同。
- PostgreSQL `EXPLAIN` 使用目标索引或有明确的统计信息原因不使用。
- 索引迁移不会导致不可接受的锁等待或启动超时。

## 六、发布和回滚

### 发布步骤

1. 在隔离副本运行阶段 0 基线。
2. 发布批量读取代码，开关保持 `shadow`。
3. 对照候选和旧实现的响应摘要，确认无差异后切换 `on`。
4. 在低写入窗口执行 SQLite 索引迁移，或执行 PostgreSQL 并发迁移。
5. 发布指标和 I/O 优化，分别观察一个完整业务周期。
6. 最后启用隐藏标签页轮询暂停和 LRU 缓存。

### 回滚步骤

- 查询和指标候选通过开关恢复旧实现，已创建的索引可以先保留。
- 上传候选失败时关闭流式入口，删除残留 `.part` 文件，再恢复整文件路径。
- 前端轮询出现刷新或状态丢失时关闭活动消息处理，恢复原定时器。
- LRU 缓存异常时把容量设为 0，保留计算逻辑。
- 索引只有在确认写入维护成本或磁盘占用不可接受时才删除。删除前要再次确认没有查询计划依赖它。

## 七、建议交付拆分

建议拆成以下独立提交，便于审查和回滚。

1. 观测和基准脚本
2. 文章列表批量读取
3. 故事详情和相关文章批量读取
4. SQLite 与 PostgreSQL 索引迁移
5. 发布配置请求级快照
6. 最新指标和成熟度批量查询
7. 视频上传、图片下载和日志流式读取
8. iframe 活动状态和轮询暂停
9. 哈希向量 LRU
10. 二期热点剖析和后续优化

每个提交都应附带受影响接口、SQL 数量、p50 和 p95、功能对照结果以及回滚开关。这样可以在不改变正常功能的前提下逐步扩大优化范围。

## 八、实施进度与验证结果

实施日期为 2026 年 12 月 18 日。代码改动和基准都在当前工作副本及隔离的 SQLite 内存副本上完成，没有对应用数据目录中的 SQLite 数据库执行迁移。

| 工作项 | 当前实现 | 验证结果 |
| --- | --- | --- |
| 采样观测 | `AINEWS_PERF_SAMPLE_RATE` 默认 0；采样请求记录路由、状态、时长和 SQL 数量/耗时，不记录 SQL 文本或查询参数；未匹配路由使用固定名称，日志异常仍会重置请求上下文 | 异常清理、日志敏感信息、未匹配路由和日志 sink 故障测试通过 |
| 文章、故事和相关文章 | 批量图片、故事主文章、发布状态读取；摘要行字段投影；`off/shadow/on` 开关，默认 `on` | 50 篇文章从 104 SQL 降为 5 SQL，典型 35 篇故事从 143 降为 6，相关文章从 140 降为 7；回退模式多故事列表的主文章映射仍只执行一条批量查询 |
| 文章索引 | 新增独立 SQLite 幂等迁移；SQLite 可选索引失败会记录错误并允许启动；PostgreSQL 单独并发建索引，限制 5 秒锁等待和 10 分钟语句时间，迁移后恢复原会话设置 | SQLite 新库、旧库升级、重复执行、隔离启动失败处理和执行计划通过；PostgreSQL 临时实例完成迁移、重复执行、有效性检查及 `EXPLAIN`；SQLite 索引创建约 11–25 ms/个（本机隔离副本）。同名无效索引会停止迁移并要求检查，不会自动删除 |
| 发布 YAML | 发布任务列表、账号列表、已发布内容列表、指标汇总和二维码登录按请求构造平台映射；恢复任务共用同一 YAML 快照，二维码登录把同一快照传给适配器 | 50 条任务列表原测量中 YAML 解析 51 次，优化后 1 次；账号和指标请求各自 1 次；二维码登录入口验证为 1 次；热更新在下一请求可见 |
| 指标快照 | 窗口函数每任务取一条最新快照；成熟度按原 `fetched_at` 门槛和 ID 次序批量读取；`AINEWS_METRICS_QUERY_MODE=off/shadow/on` 默认 `on` | 500 个任务的快照查询从约 89 ms 降到 32 ms；成熟度输出与旧算法完全一致，完整样本 SQL 从 2123 条降为 2 条，约 858 ms 降为 83 ms；三个模式均通过一致性检查 |
| 故事聚类成员 | 按候选故事批量读取故事、关联和成员文章；`AINEWS_STORY_MATCH_BATCH_READS=off/shadow/on` 默认 `on` | 合成候选样本 SQL 从 354 条降至 5 条，匹配选择和分数与旧实现一致；主要耗时仍来自评分计算 |
| 故事图片展开 | 按成员批量读取图片；`AINEWS_STORY_ASSET_BATCH_READS=off/shadow/on` 默认 `on` | 35 篇故事、442 张原图的持久化对照中，素材来源、JSON、选中状态、顺序与旧实现一致；SELECT 37 条降至 3 条，图片查询 35 条降至 1 条；9 次本机测量 p50 约 234→40 ms，p95 约 423→147 ms |
| 知识图谱读模型 | `AINEWS_KG_BATCH_READS=off/shadow/on`，默认 `on`；搜索别名按 20 节点分页读取，邻边关联按 500 个 ID 分批读取 | 400 节点搜索 SQL 从 401 降至 21；1000 条邻边 SQL 从 2010 降至 6；合成图返回值与旧实现一致。图快照保留旧实现 |
| 视频上传 | 1 MiB 分块写入同目录临时文件，完成后原子替换；超限或写入错误清理临时文件；`AINEWS_LOCAL_VIDEO_STREAM_UPLOAD=0` 可回退到旧缓冲路径 | 精确 200 MiB、超限、MIME/扩展名、异常清理和响应字段通过；64 MiB 对照哈希相同，Python 跟踪峰值约 64.0 MiB 降为 2.0 MiB |
| 图片与日志 I/O | 图片下载使用 `bytearray`；日志使用逐行扫描和固定容量 `deque` | 图片空响应、分块和超限结果一致；日志精确上限、截断和单文件中途失败行为一致 |
| 隐藏标签页 | 外壳通过同源消息通知 iframe 活动状态，暂停三个任务页定时器，恢复时立即刷新；页面初始化只运行一次，同状态消息不重复刷新；自动刷新勾选和发布预览保护保持有效 | Edge 159 隔离浏览器中隐藏 16 秒无任务轮询；切回立即刷新，筛选值保留，预览期间发布请求为零；直接打开出片页、关闭自动刷新和重复活动消息通过 |
| 聚类向量缓存 | 文本和维度组成键的线程安全 LRU，默认 1024 条，支持环境容量调整和容量 0 | 维度隔离、淘汰、运行时调整、关闭缓存和并发等价性通过 |
| 热榜批量匹配 | `AINEWS_HOT_RADAR_ITEM_CACHE=0` 可回退；默认按 snapshot ID 复用条目列表，同时仍逐篇读取最新快照 | 合成 40 篇文章、3 个榜单时，榜单条目查询从 120 条降到 3 条，最新快照查询仍为 120 条；p50 约 655→516 ms，6 次测量的 p95 约 690 ms；中途切换 snapshot 的结果也与旧实现相同 |
| 次级列表统计 | 图片素材首页复用分级汇总总数；图片搜索覆盖和任务状态由多次计数改为分组/条件聚合 | 图片首页 SQL 从 5 条减为 3 条；覆盖统计从 3 条减为 1 条；队列状态计数由 4 条减为 2 条 |

上述耗时来自本机合成数据或隔离副本。知识图谱基准使用 400 个节点和 2000 条边，故事素材持久化对照只写入 SQLite 内存副本。视频上传另用 ASGI 测试应用发送分块 multipart 请求，64 MiB、5 次测量中，旧缓冲路径的 Python 峰值 p50/p95 约为 64.05/64.76 MiB，分块写入路径约为 2.05/2.05 MiB；请求 p50/p95 约为 389/624 ms 和 269/285 ms。响应状态、字段、大小、SHA-256 和临时文件清理一致。该测试通过进程内 ASGI 传输，不包括真实网卡和网络栈，计时期间启用了 tracemalloc。这些数字用于同机比较，不能视为生产吞吐或延迟承诺。热榜 p95 仅有 6 个样本，主要用于观察查询量变化。日志内存收益另有隔离基准，约 9 MiB 日志输入下 Python 跟踪峰值约从 40.8 MiB 降到 0.27 MiB，稀疏匹配时约从 56.6 MiB 降到 0.07 MiB。

目前新增索引自动在 SQLite `init_db` 完成列迁移后创建。SQLite 建索引失败会记录并在下次启动重试。PostgreSQL 不会在服务启动时阻塞建索引，运维人员需在部署前后执行 `python -m src.db.performance_indexes`。本机临时 PostgreSQL 实例上以 8600 篇文章和 36900 张图片完成迁移、重复执行、索引有效性检查及 `EXPLAIN`。发布时间和评分排序计划使用对应索引，图片查询也使用复合索引。迁移保留连接原有的锁和语句超时设置。已有同名无效索引会中止迁移，先检查是否仍在并发构建，再使用 `DROP INDEX CONCURRENTLY` 清理后重跑；同名索引若归属其他表或定义不同也会中止迁移。该验证未触碰用户业务数据库，也未覆盖生产负载下的锁等待。

影子模式已调整为先构造旧路径响应，再于无未提交变更的保存点内运行候选查询。候选异常会回滚保存点并保留旧响应；存在待写对象时跳过影子比较，避免触发额外 flush。文章列表、故事文章、相关文章、指标快照、成熟度指标、故事成员、素材展开和知识图谱搜索/邻边都覆盖该规则。候选漏项和候选 SQL 失败有专门回归。

以实施前工作区备份作为对照，同一组 44 个测试模块在优化前为 180 项通过、6 项失败；当前为 208 项通过、6 项失败，失败名称与优化前一致。新增回归覆盖回退模式、影子事务回滚、发布二维码登录配置快照和故事素材字段顺序。失败项为 PostgreSQL 连接超时参数断言、两项规则分数为 0.5775 的故事阈值断言，以及三项整组运行时才出现的主文章与出片门禁断言。主文章模块在三个固定 `PYTHONHASHSEED` 下分别单独运行均为 5 项通过。没有为了测试通过而修改评分阈值或主文章业务规则。此范围不代表全仓库所有测试通过。发布配置仍按请求读取，保持热更新。

可用环境变量回退或关闭的项目如下。文章读取使用 `AINEWS_ARTICLE_BATCH_READS=off`；故事成员和图片读取分别使用 `AINEWS_STORY_MATCH_BATCH_READS=off`、`AINEWS_STORY_ASSET_BATCH_READS=off`；指标用 `AINEWS_METRICS_QUERY_MODE=off`；知识图谱用 `AINEWS_KG_BATCH_READS=off`；视频上传用 `AINEWS_LOCAL_VIDEO_STREAM_UPLOAD=0`；热榜条目缓存用 `AINEWS_HOT_RADAR_ITEM_CACHE=0`；性能日志采样设为 0 可关闭；聚类缓存设 `AINEWS_STORY_EMBEDDING_CACHE_SIZE=0` 可关闭。影子读取可设置为 `shadow`，候选失败或结果不一致时保留旧路径响应。隐藏页面轮询与发布配置没有新增运行时回退开关。
