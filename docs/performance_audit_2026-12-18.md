# 性能优化审计

评估日期为 2026 年 12 月 18 日。

本审计针对当前工作区梳理性能热点，优先选择能保留 API 字段、排序、筛选和媒体内容的优化方向。性能数字来自本机数据库副本和临时测试环境，用于比较候选方案，不能直接视为生产 SLA。

## 评估范围

本机 SQLite 数据库包含 8619 篇文章、36971 张文章图片、8618 条故事关联、7572 个故事、652 条发布任务和 4359 条发布指标快照。查询使用数据库只读副本。临时 PostgreSQL 实例用于验证候选查询和索引，测试结束后已停止。

本轮没有改动业务源码或测试文件。回归测试在隔离副本中运行，候选副本只包含本审计涉及的临时改动。SQLite 副本的筛选和排序索引仅建立在内存数据库中。

## 已测量的候选优化

| 优先级 | 区域 | 候选变化 | 本机结果 | 功能对照 |
| --- | --- | --- | --- | --- |
| 最高 | 文章列表 | 一次批量读取当前页的图片数量与封面，并只读取响应需要的文章字段。位置在 api/routes/ingestion_routes.py 的 list_articles 与 _article_brief | 50 篇列表从 104 条 SQL 降到 5 条。无图片索引的 SQLite 样本约从 817 ms 降到 73 ms。临时 PostgreSQL 样本约从 577 ms 降到 26 ms | 8 种排序、筛选、分页和空结果完全相同 |
| 最高 | 故事详情和相关文章 | 按故事批量读取文章、主文章信息和图片元数据，按原 StoryArticle 顺序组装响应。位置在 api/routes/ingestion_routes.py 的 story_articles 与 related_articles | 35 篇故事详情从 143 条 SQL、约 333 ms 降到 6 条 SQL、约 16 ms。相关文章从 140 条 SQL、约 368 ms 降到 7 条 SQL、约 24 ms | 20 个大故事和 15 个相关文章场景的响应字段与顺序相同 |
| 高 | 发布任务列表 | 每次请求读取一次平台 YAML 并建立平台配置表。位置在 api/routes/publishing_routes.py 的 list_jobs | 50 条失败任务从 51 次 YAML 解析降到 2 次，约从 743 ms 降到 33 ms。SQL 数量保持 4 条 | 候选副本中的发布接口测试通过，响应相同 |
| 高 | 已发布内容指标 | 每次请求复用平台配置，并只读取每个任务最新日期的指标快照。位置在 services/publishing/metrics/query.py | 500 条样本约从 10004 ms 降到 128 ms。再把历史快照扫描改为按任务聚合最新日期后约为 63 ms | 响应一致。publish_post_metric_snapshots 对 job_id 和 snapshot_date 有唯一约束，支持每任务每日取一条快照 |
| 高 | 本地视频上传 | 分块写入同目录临时文件，验证大小后原子重命名。位置在 api/routes/main_routes.py 的 upload_local_video | 64 MiB 预先分块存储的上传文件，3 次中位耗时约从 209 ms 降到 83 ms，Python 峰值约从 64 MiB 降到 2 MiB | 成功响应字段、文件大小和 SHA-256 相同。超限请求状态、详情和临时文件清理相同。测量不包含 HTTP multipart 解析和网络传输 |
| 高 | 图片下载 | 用 bytearray.extend 累积响应块，结束时转成 bytes。位置在 services/ingestion/asset_downloader.py 的 _fetch_image_bytes | 10 MiB 图片模拟耗时约从 1570 ms 降到 25 ms | 返回内容和类型相同。峰值内存约 20 MiB，和当前实现接近，主要收益是减少反复复制 |
| 中 | 日志读取 | 用固定长度 deque 保存结果，并按原逻辑读完当前文件后再按累计匹配数决定是否读取旧文件。位置在 services/ingestion/media_job_query.py 的 tail_logs_for_media_job | 三个 9.45 MiB 日志文件的密集匹配场景约从 83 ms、40.8 MiB 降到 55 ms、0.27 MiB。稀疏匹配场景约从 238 ms、56.6 MiB 降到 146 ms、0.07 MiB | 多文件跨上限、刚好达到上限、超过上限和读到一半报错均与原响应一致。遇到单文件读取错误时需撤回该文件已暂存的行 |
| 中 | 标签页轮询 | media jobs、crawl jobs 和发布队列只在 shell iframe 处于活动标签时执行定时请求。保留 iframe 和页面状态 | Headless Edge 模拟中，页面隐藏后的 16 秒观察窗没有周期请求。11 个页面打开、8 个标签显示时，隐藏任务页仍保留在 iframe 中且没有周期请求 | 活动页的筛选值在切换标签后仍保留。验证只覆盖模拟数据和三个轮询页面 |
| 较低 | 图片库汇总和健康计数 | 复用图片评估汇总中的总数，并把三条 embedding 统计查询合并成一条 | 图片库列表从 5 条 SQL、约 56.8 ms 降到 3 条 SQL、约 41.1 ms。embedding 统计从 3 条 SQL、约 8.9 ms 降到 1 条、约 4.5 ms | 7 组图片库筛选结果相同，embedding 计数相同 |
| 视场景 | 成熟度指标 | 按任务批量寻找达到时间窗口后的第一条快照，避免逐任务查询。位置在 services/publishing/metrics/mature_metrics.py | 14 天样本约从 20.5 ms、7 条 SQL 降到 4.8 ms、2 条 SQL。全历史样本约从 911 ms、2123 条 SQL 降到 122 ms、4 条 SQL | 当前数据库样本输出相同。全历史范围的收益较大，默认短窗口收益有限 |

### 文章列表索引结果

article_images 当前没有 article_id 索引。SQLite 副本上创建 article_id 和 sort_order 复合索引后，封面查询和图片计数有更好的读取路径。临时 PostgreSQL 测试验证了 article_id 索引对文章列表的收益，尚未在 PostgreSQL 上单独比较复合索引的额外收益。

文章列表默认发布时间排序。加入 industry_id、published_at 和 id 的排序索引后，SQLite 副本中按发布时间的首屏候选约为 8.4 ms，深分页候选约为 11 ms。内容评分排序和编辑评分排序各需要自己的排序索引。SQLite 副本增加对应索引后，评分列表约从 32 ms 降到 16 ms，编辑评分列表约从 51 ms 降到 7.6 ms。临时 PostgreSQL 的 8619 篇文章样本上，两种索引都被查询计划使用，排序结果与建索引前完全相同。

添加索引会增加写入维护和数据库空间。SQLite 副本中建立 8619 篇文章上的单个索引耗时约 9 至 20 ms。生产 PostgreSQL 迁移期间的锁影响没有测量。现有启动初始化使用事务执行 DDL，若线上仍有写入，应在单独迁移窗口建立索引，或使用事务外的并发建索引流程。对于桌面单实例部署，可以先验证启动时间和升级过程。

建议索引方向如下。

- 图片查询使用 article_images(article_id, sort_order)
- 默认文章列表使用 ingested_articles(industry_id, published_at DESC, id ASC)
- 行业评分排序使用 ingested_articles(industry_id, score_total DESC, published_at DESC, id ASC)
- 编辑评分排序使用 ingested_articles(industry_id, editorial_score_total DESC, published_at DESC, id ASC)

PostgreSQL 的排序索引需要显式使用 NULLS LAST 来匹配 API 当前排序。落地前需在目标 PostgreSQL 版本上检查 EXPLAIN，并确认索引在现有数据库升级和新库创建两条路径都会建立。

## 额外发现的内存增长点

services/ingestion/story_cluster_embedding.py 中的 _CACHE 保存所有文本哈希向量，没有容量上限，缓存键也没有包含 dimensions。用 5000 个唯一文本模拟时，当前字典占用约 47.6 MiB。相同算法包装为 1024 项 LRU 后约占 9.9 MiB。默认维度以及 128 和 256 维输入的向量值相同，LRU 淘汰只会增加之后重新计算的次数。

后续可将缓存容量设为有限值，并让文本和维度共同参与缓存键。需观察真实聚类批次的命中率，再选择容量。现有故事聚类功能测试有基线失败项，因此上线前应先修好基线并增加不同维度与淘汰后的等价性检查。

## 建议落地顺序

1. 优先改文章列表与故事详情的批量读取，再加入兼容 SQLite 和 PostgreSQL 的索引迁移。验证接口字段、文章顺序、图片封面、筛选、分页和老数据库升级。
2. 对发布任务配置使用请求级缓存，并优化最新快照查询。请求级缓存保留配置文件的热更新能力，不需要跨请求保留旧配置。
3. 用分块写入和原子重命名替代视频上传的整文件读取。保留扩展名、MIME 类型、200 MiB 限额、错误详情和失败清理。
4. 替换图片字节累积方式，并实现有文件边界回滚保护的日志流式读取。
5. 对隐藏 shell 标签页暂停周期轮询，只通过活动标志控制嵌入页面。保留页面 iframe，用户切换回活动标签后继续刷新。
6. 根据真实故事聚类调用频率，给哈希向量缓存设置容量。
7. 图片库汇总、健康计数和状态计数属于小收益项，可与相关接口修改一起落地。

## 暂列为剖析对象的热点

services/ingestion/story_cluster.py 的 find_best_story_match 会按候选故事加载成员，再对文章和故事成员计算多项相似度。services/ingestion/story_cluster_story_match.py 的 load_story_members 会逐条读取成员文章。services/ingestion/story_cluster.py 的 expand_story_assets 也会按成员文章逐次读取图片。这里适合先记录一次聚类任务的 SQL 次数、CPU 时间和缓存命中情况，再批量读取，保留文章、链接和图片原来的处理顺序。

services/knowledge_graph/query.py 的 graph_snapshot 会读取边后逐条读取端点节点。neighbor_edges 会逐边读取证据和证据文章。services/ingestion/hot_radar_batch.py 会按文章和榜单反复加载快照。它们有批量读取潜力，实际数据量和执行频率还需测量。

Remotion 渲染路径在 services/ingestion/remotion_render_service.py 中通过子进程执行，并捕获完整输出。渲染时间可能主要来自图像解码、合成、编码或子进程启动。建议先记录各阶段耗时、RSS、输出文件大小和失败率，再决定是否调整并发、日志缓冲或复用工作目录。保持图像、视频和评分参数不变有助于把性能改动与内容质量分开验证。

标题搜索使用包含式匹配。数据库普通索引不能直接加速带前置通配符的搜索。全文索引会改变匹配行为，应在确认数据量和用户搜索习惯后单独设计。

## 回归验证情况

在两个隔离副本上运行了 44 个相关测试模块，当前工作区副本和性能候选副本的结果均为 180 项通过、6 项失败，没有候选新增失败。

两份副本都会失败的项目包括一个 PostgreSQL 连接参数断言、两个故事相似度阈值断言和三个故事主文章或出片门禁断言。性能候选没有改动这些逻辑。当前结果不能视为全绿，因此实施时仍需让这些基线失败得到解释，并为每个落地候选补充对应回归验证。

另一次范围更大的测试运行结果为 128 项通过、55 项失败和 3 个错误，并伴有 52 条警告。输出中有发布相关测试报告网络 I/O 错误，也有 asyncio 事件循环清理警告。该运行没有在基线副本和候选副本之间配对比较，不能用来判断这些结果是否由本审计的候选优化造成，仍需单独排查。

本审计验证了文章列表八组场景、20 个大故事、15 个相关文章、发布指标样本、日志截断边界、上传成功和超限响应，以及浏览器标签页的隐藏和恢复行为。验证使用本地副本与模拟文件，未覆盖生产并发、满 200 MiB 上传和实际视频渲染时长。
