# 新智元 aiera.com.cn：资讯源 + ASI 爆点热榜

> 日期：2026-10-12  
> 状态：**v0.2 有条件批准（首席架构师审阅修订版）**  
> 范围：把 [aiera.com.cn](https://aiera.com.cn/) 接入现有 ingestion 与 hot_radar；**不改选题/成片主流程，不改表，不改设置页 / 热榜页 JS**  
> 前置：调研 `docs/research/2026-10-12-aiera-source-and-baodian.md`（2026-10-11/12 站点实测）。调研 §4 建议把 `aiera.com.cn` 写入 `domain_source_map`，**本规格不采纳**（见 §2 决策 6、§4.5）  
> 产品决策：方案 1 — 长文源 + 快讯源 + 自定义热榜（用户 2026-10-12 确认）  
> 审阅人：首席架构师 Agent

---

## 0. 审阅结论摘要

| 项 | 结论 |
| --- | --- |
| 总体评价 | **有条件批准** — 双 adapter + `provider=aiera` 方向正确；v0.1 的保存 Interface 与 snapshot 读写点未闭合 |
| 架构方向 | 两条源、两块 adapter；爆点榜用 catalog `provider`，禁止假 TopHub `hashid`。**采纳** |
| **关键修正 1** | 设置页保存按 **catalog `id`** 认出 aiera 板。现网 `collectBoards()` 不回传 `provider`，也没有 `hashid`。不得把「PUT 必须带回 provider」当作唯一修法 |
| **关键修正 2** | `board_snapshot_key` 覆盖全部读写，含 `_board_snapshot_view` 与 `evaluate_pair`。聚合响应的 `source` 仍为 `tophub` |
| **关键修正 3** | `selected_by_industry` 只冻结热榜。资讯源没有这张表，随 pack `add` 在 `refresh_effective_cache()` 后出现。禁止把 `aiera.com.cn` 写入 `domain_source_map` |
| 前置门禁 | 单测：无 `hashid`、无 `provider` 的 aiera 卡片 PUT 返回 200；match 与 snapshot view 都能读到 `source=aiera` 的快照。`tech/ai` 成员断言含 `aiera_baodian`，`finance/macro` 不含 |

详见文末「首席架构师审阅」。Blocking #1–#2 与 High #3–#5 已写入正文。

---

## 1. 背景与目标

新智元官网已从微信公众号换成 ASI 门户。仓库旧待办（`docs/03-爬虫设计.md`、`PROJECT_STATUS.md`）仍指向 `__biz=`，与现网不符。

站点三类内容必须拆开，不能当一个列表页：

| 产品 | 入口 | 本轮角色 |
| --- | --- | --- |
| ASI 启示录 | WP REST `/wp-json/wp/v2/posts`；前端 `asi-post.html?id={wp_id}` | ingestion 源 `aiera_articles` |
| 秒追 ASI | `GET /feed.json`；前端 `asi-item.html?id={id}` | ingestion 源 `aiera_asi` |
| ASI 爆点榜 | 首页内嵌 `var BOARD=[...]`，无独立 JSON | hot_radar 自定义板 `aiera_baodian` |

成功标准：

1. `tech/ai` 行业定时能入库启示录长文（全文 + 封面/正文图）和秒追快讯（有正文块则带图）。
2. 秒追站内热度 `heat` 写入 `ingested_articles.view_count`，参与现有浏览加分。
3. 爆点榜刷新后，标题能匹配已入库文章（秒追、启示录、量子位等），匹配结果进现有 `HotRadarArticleMatch` / 评分；热榜页能看到该板条目。
4. 不抓 `x.com` 原帖；不引入 Playwright；不新增表；不改 `static/js/settings_hot_radar.js` 与 `static/js/hot_radar.js`。

非目标：图追 ASI、ASI 坐标、ASI 新天地、X 正文抓取、热度公式重算、改 `view_count` 门槛、给 `IngestedArticle` 加 `extra_json`、Board Picker 支持「添加任意自定义 provider」、热榜页文案改成非 TopHub。

---

## 2. 锁定决策

| # | 决策 |
| --- | --- |
| 1 | 两条源、两个 adapter class，不把 WP 长文和 `feed.json` 快讯塞进同一个解析器 |
| 2 | 爆点榜是 hot_radar **板级 `provider=aiera`** 的 catalog 板，不是 TopHub `hashid` 伪装。根上的 `hot_radar.yaml` `provider: tophub` 仍是 TopHub API 客户端，禁止用根字段分发 |
| 3 | 快讯规范 URL：`https://aiera.com.cn/asi-item.html?id={id}`（`canonicalize_url` 保留非 utm 参数，含 `id`） |
| 4 | 长文规范 URL：`https://aiera.com.cn/asi-post.html?id={wp_id}`，不用 `/2026/10/11/other/admin/...` permalink |
| 5 | `view_count` = interactions.`heat`（页面「热度值」），不是 raw `reads`。`reads/up/down` 不入库。`ArticleRef.extra` 与 `ArticleDetail.author` 都不会进表：orchestrator 只读 `detail.view_count` / `ref.view_count`，`_ingest_one` 不写 `author` |
| 6 | 爆点榜 **不做 URL discovery**。`resolve_source_for_url` 只看 host；`_url_match` 比较路径时丢掉 query。因此 **禁止** 把 `aiera.com.cn` 写入 `domain_source_map`（调研文档的相反建议作废）。秒追/长文只靠各自 cron |
| 7 | 只在 `packs/tech/ai.yaml` 的 `ingestion.sources.add` 与 `hot_radar.boards.add` 引用；财经包不加。隔离靠 `apply_catalog_ref_ops`：有 `add` 时先把 catalog 全部 `enabled=false`，再打开列出的 ref |
| 8 | 不改 orchestrator 主流程；adapter 继续实现现有 `discover_list` / `fetch_detail` |
| 9 | 设置页卡片载荷维持现网四字段加 `enabled`：`{id, hashid, name, display, enabled}`。aiera 卡的 `hashid` 为 `""`。服务端用 catalog `id` 放行，不要求客户端回传 `provider` |

---

## 3. 架构

```text
ingestion-worker cron
  aiera_articles ──WP REST──► SourceAdapter ──► Orchestrator ──► ingested_articles
  aiera_asi ──feed.json + interactions──► SourceAdapter ──► Orchestrator ──► ingested_articles
                                                      view_count = heat
                                                      （读 ArticleDetail.view_count，不读 extra）

hot_radar refresh
  enabled_boards()  ── board_is_enabled（aiera 看 id，TopHub 看 hashid）
       │
       ├─ provider tophub / 缺省 ──► fetch_tophub_board_items(hashid)   # 仍要 API Key
       └─ provider aiera      ──► fetch_aiera_baodian_items(html)      # 不要 API Key
              │
              ▼
       HotRadarSnapshot(source, board) = board_snapshot_key(board)
       HotRadarItem(rank, title, url, heat_label, heat_value)
              │
              ▼
       evaluate_pair / _make_match 的 board = board_key
       _board_snapshot_view / match / discovery 用同一 key 读快照
       聚合 API 的 source 字段仍写 "tophub"
       discovery：x.com 拦截；本板无 aiera.com.cn URL
```

三处 Module（深模块，调用方只看现有 seam）：

| Module | Interface | 调用方 |
| --- | --- | --- |
| `AieraArticlesAdapter` | 与现有 adapter 相同：`discover_list(list_url) -> list[ArticleRef]`，`fetch_detail(ref) -> ArticleDetail` | `build_adapter` / Orchestrator |
| `AieraAsiAdapter` | 同上 | 同上 |
| 热榜 provider 分发 | `board_provider` / `board_snapshot_key(board) -> (source, board_key)` / `board_is_enabled` / `fetch_board_items(board, config) -> list[dict]` | `hot_radar_settings.enabled_boards`、`hot_radar_service`、`hot_radar_batch`、`hot_radar_discovery` |

`var BOARD=` 的解析藏在 `fetch_aiera_baodian_items` 后面，不泄漏给 refresh/match。`hot_radar_boards.py` 只做身份与分发，不解析 HTML。调用方禁止再写 `if provider == "aiera"`。

现网硬伤（必须修，否则自定义板进不了运行路径，保存也会 400）：

```208:208:services/ingestion/hot_radar_settings.py
    return [b for b in cfg.get("boards") or [] if b.get("enabled", True) and b.get("hashid")]
```

```260:266:services/ingestion/hot_radar_settings.py
def _normalize_board_row(row: dict[str, Any]) -> dict[str, Any]:
    hashid = str(row.get("hashid") or "").strip()
    ...
    if not hashid:
        raise ValueError("每个热榜必须填写 hashid")
```

`PUT /api/ingestion/hot-radar/settings` 把这个 `ValueError` 转成 **400**（不是 500）。`static/js/settings_hot_radar.js` 的 `collectBoards()` 只提交 `id/hashid/name/display/enabled`，`renderBoards` 没有 `data-provider`。本轮不改该 JS。

以及 refresh/match/discovery/快照视图全部 `source=_TOPHUB_SOURCE` + `board=hashid`。本轮把「板身份」收口到 `board_snapshot_key`，禁止给新智元发明假 TopHub hashid。

---

## 4. 组件

### 4.1 `AieraArticlesAdapter`（`services/ingestion/adapters/aiera_articles.py`）

对标 `TechcrunchNewsAdapter` 的列表/详情分工：列表走 WP REST，正文优先用 payload 的 `content.rendered`，HTML 详情仅 fallback。不要抄 TechCrunch 的 `len(title) < 8`（那是英文标题启发式，会丢掉短中文标题）。

- `GET {base}/wp-json/wp/v2/posts?per_page=20&page={n}&_embed=wp:featuredmedia&_fields=id,date,date_gmt,link,slug,title,excerpt,content,featured_media,_embedded`
- `_fields` **必须包含 `_embedded`**。WordPress 在字段白名单下会丢掉 `_embed` 的结果；漏掉它时，封面分支是死代码
- 封面：`_embedded["wp:featuredmedia"][0].source_url`；没有则不再 `GET /wp-json/wp/v2/media/{id}`，改为正文首图
- 规范 URL：`https://aiera.com.cn/asi-post.html?id={id}`，忽略 REST `link` 里可能出现的旧 permalink
- 正文：BeautifulSoup 去 `script/style`，`get_text("\n")`；图从 content HTML 的 `img[src]` 收集，跳过 data URI
- 主题 `AI`，关键词 `["AI", "人工智能", "新智元"]`
- `published_at` 用 `date_gmt` 转北京时间（与 TechCrunch 一致）
- **不用 RSS**：`/feed/` 没有 `content:encoded`

YAML：

```yaml
- id: aiera_articles
  slug: aiera_articles
  display_name: 新智元·启示录
  enabled: true
  adapter: aiera_articles
  base_url: https://aiera.com.cn
  list_url: https://aiera.com.cn/wp-json/wp/v2/posts
  list_pagination:
    type: query_paged
    param: page
    start: 1
  schedule_cron: "25 * * * *"
  requires_playwright: false
  max_list_pages: 1
```

`discover_list` 从 `list_url` 读 page（`build_list_page_url` 的 `query_paged`）。`fetch_list_payload` 自己拼 `_embed` / `_fields`，不依赖 list_url 已含这些参数。

### 4.2 `AieraAsiAdapter`（`services/ingestion/adapters/aiera_asi.py`）

- `GET https://aiera.com.cn/feed.json` → `{item_id: object}`
- 排序：`ymd` + `hm` 降序后变成 `ArticleRef` 列表
- 字段映射：`t` 标题；`d` 摘要段落 join；`s` 不入库（无列）；`e` 不入库（`_ingest_one` / 更新路径都不写 `article.author`，尽管列存在）；`b` 正文块；`ymd`+`hm` → `published_at`（北京时间，无 tz 则按 Asia/Shanghai）
- 正文块：`["p", text]` 段落，`["h", text]` 小标题，`["i", "/asi-preview/..."]` 图（`urljoin(base_url, path)`）
- `b` 为空：`content_text` = `"\n".join(d)`，`content_html` 可空，`images` 空。禁止因空 `b` 丢弃该条
- 规范 URL：`https://aiera.com.cn/asi-item.html?id={item_id}`
- 热度：收集本批 id，`GET /wp-json/aiera/v1/interactions?ids=asi:id1,asi:id2,...`（单次，现网首页一次 60 个 id）。失败或缺项 → `view_count=None`，仍入库
- `view_count` = `items["asi:{id}"].heat`（int）。必须写到 **`ArticleRef.view_count` 和 `ArticleDetail.view_count`**。只放进 `extra` 等于没入库
- **禁止**把详情绑在 `asi-item.html`：无 JS 时几乎只有标题

YAML：

```yaml
- id: aiera_asi
  slug: aiera_asi
  display_name: 新智元·秒追
  enabled: true
  adapter: aiera_asi
  base_url: https://aiera.com.cn
  list_url: https://aiera.com.cn/feed.json
  list_pagination:
    type: single_page
  schedule_cron: "7,27,47 * * * *"
  requires_playwright: false
  max_list_pages: 1
```

`list_pagination.type: single_page` 不是 `build_list_page_url` 的已知类型，会原样返回 `list_url`。与现有 36氪等源相同，可用。

`fetch_detail`：若 `ref.extra` 已有 `content_text` / `images` / `view_count`（discover 阶段填入），直接组装 `ArticleDetail`（含 `view_count`），不再打网。`ingest_url` 会先 `canonicalize_url`，`id` 查询参数仍在；此时 `ref.extra` 为空。从 `id` 查询参数取 item_id，再拉 `feed.json` 单条（可缓存整份 JSON 在 adapter 实例上，单次 run 内复用）。找不到该 id 则按现网 detail 失败处理，不要去解析 `asi-item.html`。

### 4.3 热榜 provider 分发

新增 `services/ingestion/hot_radar_boards.py`（名字短、无 TopHub 耦合）：

```python
def board_provider(board: dict) -> str:
    return str(board.get("provider") or "tophub").strip().lower() or "tophub"

def board_snapshot_key(board: dict) -> tuple[str, str]:
    """(HotRadarSnapshot.source, HotRadarSnapshot.board)"""
    if board_provider(board) == "aiera":
        return ("aiera", str(board.get("id") or "").strip())
    hashid = str(board.get("hashid") or "").strip()
    return ("tophub", hashid)

def board_is_enabled(board: dict) -> bool:
    if not board.get("enabled", True):
        return False
    source, key = board_snapshot_key(board)
    return bool(source and key)
```

`enabled_boards` 改为 `board_is_enabled`，去掉「必须有 hashid」。无 `provider`（或 provider 不是 aiera）且无 `hashid` 的板仍然排除。

列宽与唯一约束（不改表，id 必须落在现列里）：

- `HotRadarSnapshot.board` 与 `HotRadarArticleMatch.board_hashid` 都是 `String(32)`。`aiera_baodian` 14 字符，合格。禁止更长的 board id
- 唯一约束是 `uq_hot_radar_article_board (article_id, board_hashid)`，**没有 `source`**。`board_key` 不得与任何 TopHub `hashid` 相同，否则同一篇文章的两板匹配会互相覆盖。`aiera_baodian` 满足这一点

`_normalize_board_row` / `_apply_selected_payload`：

- TopHub 板：维持现有 hashid 规则（`[A-Za-z0-9]+`，空 hashid 400）
- aiera 板：**不要**求请求体带 `provider`。解析顺序：`hashid` 非空时仍走现有 hashid→catalog id；`hashid` 为空时用 payload 的 `id`。若该 `id` 在 `load_hot_radar_base()` 的 catalog 行上 `provider==aiera`，则允许空 hashid，`id` 须匹配 `^[A-Za-z0-9_]+$`。不要把空 hashid 写进 `_repo_board_index`
- catalog 内的 aiera 行已经在 `repo_ids` 里，`_apply_selected_payload` 只把 `{id, enabled}` 写入 `selected_by_industry`，不把缺 `provider` 的 extras 覆盖 yaml。这与「已有 catalog id 不回写 local.boards」一致
- `id` 与 `hashid` 都空：仍然 400
- `public_hot_radar_settings()` 的卡片**可以**多带 `provider`（缺省 `"tophub"`）。现网 `collectBoards()` 会丢掉它。保存成功不得依赖这个字段

`fetch_board_items(board, config)`：aiera → `fetch_aiera_baodian_items`，**不得**调用 `resolve_tophub_access_key`；否则现有 TopHub。缺 Key 时只有 TopHub 板失败，aiera 板仍刷新。失败仍走 `_refresh_single_board` 的 per-board `error_message`，不拖垮其他板。

必须改掉 `source=_TOPHUB_SOURCE` + `board=hashid` 的位置（v0.1 漏了视图和落库）：

| 位置 | 现在 | 改为 |
| --- | --- | --- |
| `hot_radar_service._refresh_single_board` | 用 hashid 查新鲜度，并 `HotRadarSnapshot(source="tophub", board=hashid)` | `source, board_key = board_snapshot_key(board)`，查和写都用这一对 |
| `hot_radar_service._make_match` | `board=hashid`，`source="tophub"` | `board=board_key`，`source` 为 snapshot source |
| `hot_radar_service.match_article_hot_radar` | `get_latest_snapshot(..., source="tophub", board=hashid)` | 同一 key |
| `hot_radar_service._board_snapshot_view` | 同上（热榜页数据源） | 同一 key。漏改则页面永远 empty |
| `hot_radar_batch.evaluate_pair` | `MatchCandidate.board = hashid`（空字符串） | `board=board_key`。这是 `batch_match_hot_radar` 写入 `board_hashid` 的唯一路径；只改 `_make_match` 不够 |
| `hot_radar_batch.find_best_match_for_article` | snapshot 查找用 hashid | 同一 key |
| `hot_radar_batch.match_candidate_to_hot_radar_match` | 两条分支都写 `source="tophub"` | `source` 来自 key（持久化行没有 source 列时：该行 `board_hashid` 若等于某 enabled aiera 板的 key，则为 `aiera`，否则 `tophub`） |
| `hot_radar_discovery.enqueue_hot_url_discoveries` | snapshot 查找用 hashid | 同一 key。`board_hashid` 字段写入 `board_key`（aiera 为 `aiera_baodian`） |

`apply_story_inheritance` **不**调用 `get_latest_snapshot`。它复制来源行的 `board_hashid`。`evaluate_pair` 写对之后，继承不用再改查询。

不要改这些聚合字段（现网多榜响应的合同，测试与页面文案都把它当 TopHub）：

- `refresh_hot_radar` 返回值里的 `"source": "tophub"`
- `get_hot_radar_snapshot_view` 顶层与 `config.source` 的 `"tophub"`

热榜页 `hot_radar.js` 的筛选是 `board.hashid || board.board_id`，条目侧是 `item.board_hashid || item.board_id`。aiera 的 hashid 为空时会落到 `board_id`。本轮不改该文件。页头仍显示「TopHub · N 个榜单」，接受。

`_item_row_to_dict` 继续放 `board_id`。`board_hashid` 可为空；筛选靠 `board_id` 兜底。

### 4.4 `fetch_aiera_baodian_items`（`services/ingestion/aiera_baodian.py`）

- `GET https://aiera.com.cn/`（或 yaml 可配 `list_url`，默认首页；`asi-baodian.html` 同源）
- 从 HTML 取出赋值。现网是 `var BOARD=[...]`（等号两侧可以有空白）。必须用**字符串感知的括号深度**扫描数组，再 `json.loads`。禁止贪婪正则 `\[.*\]`：条目标题或 URL 里的 `]` 会截断
- 条目：`t` 标题；`rd` → `heat_label`；`parse_chinese_heat(rd)` → `heat_value`；`q.u` → `url`（可空）；数组下标 +1 → `rank`；`external_id` 可用 `q.u` 的 status id，没有则空
- 缺 `t` 则跳过；解析失败抛错，由 `_refresh_single_board` 写成 snapshot `error_message`（与 TopHub 失败同路径）
- `rd` 如 `1088万` 放得进 `heat_label String(32)`

YAML 板：

```yaml
  - id: aiera_baodian
    provider: aiera
    name: 新智元
    display: ASI爆点
    enabled: true
    weight: 1.0
```

无 `hashid`。根上的 `provider: tophub` 保持不动。

### 4.5 配置与行业包

`config/ingestion_sources.yaml`：追加 §4.1 / §4.2 两条。catalog 里 `enabled: true` 与其他源相同。`apply_catalog_ref_ops` 在 pack 有 `add` 时会先全部关掉，再打开列出的 ref，所以不会因为 yaml 里 `enabled: true` 漏进财经包。

`config/hot_radar.yaml`：

- `boards` 追加 `aiera_baodian`
- `discovery.blocked_domains` 追加 `x.com`、`twitter.com`
- **不**把 `aiera.com.cn` 写入 `domain_source_map`

原因（实现时不要按调研 §4 加回去）：

1. `resolve_source_for_url`（`hot_radar_discovery.py`）一个 host 只返回一个 `source_id`，分不清 `asi-post.html` 和 `asi-item.html`
2. `hot_radar_service._url_match` 在路径相等时忽略 query。`asi-item.html?id=A` 与 `asi-item.html?id=B` 会被当成同一条。库内身份靠 `canonicalize_url`（保留 `id`）+ `(source_id, canonical_url)`，这和热榜 URL 匹配不是同一套规则
3. 本板 URL 几乎都是 `x.com`，discovery 价值为零

`packs/tech/ai.yaml`：

```yaml
ingestion.sources.add:
  - ref: aiera_articles
  - ref: aiera_asi
hot_radar.boards.add:
  - ref: aiera_baodian
```

`packs/finance/macro.yaml` 不动。它已有非空 `boards.add` / `sources.add`，新 ref 会被关掉。`DEFAULT_BOARDS` 常量不强制同步（运行读 yaml）；若测试夹具手写 boards，要带 `provider`/`hashid` 之一。

设置页 / Board Picker：无 `selected_by_industry.tech/ai` 时，catalog 里已启用的 `aiera_baodian` 随 pack `add` 出现在卡片上。Picker 弹窗仍只搜 TopHub 目录，**不**在弹窗里「添加 aiera」，本轮不改 `settings_hot_radar.js`。用户从已选列表删掉该板与删新浪相同。保存时卡片 `hashid` 为空，服务端按 §4.3 用 `id` 放行。任何人在该卡片可见时点保存（含只改 cron / Key）都不得 400。

`registry.ADAPTER_CLASSES` 注册 `aiera_articles`、`aiera_asi`。

资讯源没有 `selected_by_industry`。`web_server` 启动时会 `refresh_effective_cache()`。pack `add` 之后，`tech/ai` 的两条源会进入 effective sources，再由 `sync_sources_to_db` 启用。不需要在设置页手动勾选新源。热榜才受 selected 冻结（§10）。

---

## 5. 数据流

### 5.1 启示录入库

1. Worker 按 cron 入 `ingestion_jobs`（源须已在 DB 且 `enabled`；启动时的 effective cache 刷新会带上 pack `add`）
2. Orchestrator `discover_list` → 最多 `max_new_articles_per_run`（默认 30），`stop_after_existing` 仍生效
3. `fetch_detail` 用 list 阶段缓存的 `content.rendered`
4. 图片下载走现有 `asset_downloader`；referer `https://aiera.com.cn/`
5. 故事聚类：与秒追/量子位标题相近则进同一 story

### 5.2 秒追入库

1. 拉 `feed.json`（一次）+ interactions（一次）
2. 每条 `ArticleRef.view_count` 与 `extra` 带正文/图/heat，`fetch_detail` 零额外请求，并把 `view_count` 放到 `ArticleDetail`
3. 空 `b` 的聚合条仍入库（摘要当正文）；无图则媒体管线按现有「无图」逻辑
4. 同一事件次日出现启示录长文：URL 不同（路径不同，且 `id` 被 canonical 保留），两条记录，聚类合并

### 5.3 爆点榜刷新与匹配

1. `refresh_hot_radar` 对每块 enabled board 调 `fetch_board_items`
2. aiera 板写入 `HotRadarSnapshot(source="aiera", board="aiera_baodian")`
3. `batch_match_hot_radar` / 单篇匹配 / `_board_snapshot_view` 用 `board_snapshot_key` 取最新 snapshot
4. 匹配算法不变（标题相似 + 时间窗 + 可选 embedding）。落库的 `board_hashid` 是 `aiera_baodian`，不是空字符串
5. discovery 遍历到 aiera 板时：URL 为 x.com → `is_url_blocked` → skip。无 `aiera.com.cn` 可发现
6. 聚合 JSON 的 `source` 仍是 `tophub`；单板快照行的 `source` 是 `aiera`

### 5.4 评分

秒追 `view_count=heat`（实测约 2000–4000，热门可更高）。

- 加分档 `view_count_tier1=5000`（+2）/ `tier2=10000`（+4）多数快讯达不到。这是接受的
- `view_count > 0` 时，`_score_data_signal` 仍会把维度从 5.0 抬到 6.0（`article_scorer.py`）。这不是档位加分，本轮不改
- 爆点榜 `1088万` 走 `heat_value`，由既有 hot_radar 加分，不写入文章 `view_count`

---

## 6. 错误处理

| 失败 | 行为 |
| --- | --- |
| WP REST 非 2xx / 非 list | `discover_list` 抛错，本次 run failed（与 TechCrunch 相同） |
| 单篇 content 空 | 仍入库，`content_text` 用 excerpt；orchestrator 已允许 detail 失败时用 summary |
| `feed.json` 非 object | run failed |
| 单条缺 `t` 或 id | 跳过该条 |
| interactions 4xx/超时 | 打日志，全部 `view_count=None`，不失败整次 run |
| 单个 id 热度缺失 | 该条 `view_count=None` |
| 首页无 `var BOARD=` 或 JSON 坏 | 该板 snapshot `error_message`，**不影响** TopHub 其他板 |
| BOARD 条目无标题 | 跳过 |
| 图片 404 | 现有 download_status=failed |
| 设置页保存含 aiera 板（`hashid` 空、无 `provider`、有 catalog `id`） | **200**。不得 400，也不得 500 |
| 设置页保存的板既无 hashid 也无 catalog aiera id | 400，文案仍可是「每个热榜必须填写 hashid」 |
| TopHub API Key 缺失 | 只失败 TopHub 板；aiera 板仍可刷新 |

限频：沿用源配置 `request_delay_sec`（默认 2）。秒追每次 run 两次 GET（feed + interactions），不再对 60 条逐个打详情。

---

## 7. 测试

夹具放 `tests/fixtures/aiera/`：`posts.json`（≥2 篇 WP，含 `_embedded.wp:featuredmedia`）、`feed.json`（1 条有 `b`+图，1 条空 `b`）、`interactions.json`、`home_board.html`（含 `var BOARD=[...]` 至少 2 条，一条带 `q.u` x.com，**一条标题含 `]`**）。

| 用例 | 断言 |
| --- | --- |
| `test_parse_wp_list` | 规范 URL 含 `asi-post.html?id=`，有 title/summary/content，封面来自 `_embedded` 或正文图 |
| `test_wp_fetch_detail_from_payload` | 不打网能出正文 |
| `test_feed_full_body` | 段落+图 URL 绝对化，published_at 日期正确，`ArticleRef.view_count` 与 `ArticleDetail.view_count` 都是 heat |
| `test_feed_empty_body` | 不丢弃；content_text 来自 `d` |
| `test_feed_sorted` | 新在前 |
| `test_heat_maps_to_view_count` | monkeypatch interactions → `view_count==heat`；heat 只在 extra 里不算通过 |
| `test_heat_failure_still_lists` | interactions 抛错仍有 list |
| `test_parse_board` | rank/title/heat_value（万）、url 为 x.com；标题中的 `]` 不截断数组 |
| `test_parse_board_missing` | 无 BOARD 则抛错 |
| `test_enabled_boards_aiera_without_hashid` | provider=aiera 且 enabled 的板出现在 `enabled_boards`；无 provider 且无 hashid 的板仍排除 |
| `test_snapshot_key_not_tophub` | refresh 写入 `source=aiera, board=aiera_baodian`；无 TopHub Key 时该板仍能成功 |
| `test_match_reads_aiera_snapshot` | 标题能匹配 aiera snapshot；`HotRadarArticleMatch.board_hashid=="aiera_baodian"` |
| `test_snapshot_view_reads_aiera` | `_board_snapshot_view` / 热榜快照接口能列出该板条目，不因 source≠tophub 变成 empty |
| `test_x_blocked` | `is_url_blocked("https://x.com/...")` |
| `test_normalize_aiera_board` | 无 hashid、无 provider、`id=aiera_baodian` 不抛 |
| `test_save_aiera_card_without_provider` | PUT 体与 `collectBoards()` 同形（`hashid: ""`，无 provider）→ 200；`selected_by_industry` 含该 id；`enabled_boards` 在选中且启用时包含它 |
| pack 夹具 | `tech/ai` effective 含两条源 + `aiera_baodian`；`finance/macro` 的 enabled sources/boards 不含这些 id |

不强制打真实 aiera.com.cn（CI 无外网假设）。可另加 `@pytest.mark.integration` 可选测，默认 skip。

回归：

- `tests/test_industry_hot_radar_effective.py` 的 `test_enabled_boards_follow_effective_pack` 今天写死 `len(board_ids) == 7`，而 `packs/tech/ai.yaml` 的 `boards.add` 目前是 6 条。加上 `aiera_baodian` 后长度变为 7。必须改成成员断言：含 `aiera_baodian`，且 `len == 7`。禁止只靠长度碰巧变绿
- `test_public_without_selected_shows_pack_add_subset` 仍断言 finance/macro 公开板为 `{sina_ai}`
- 现有 `test_hot_radar_*`、`test_ingestion_techcrunch_adapter` 在不涉及上述断言时保持绿
- 改 `enabled_boards` 后，无 hashid 且无 aiera provider 的板仍排除
- 不要为了 aiera 去改热榜页「TopHub」文案测试，除非测试开始要求每块板的 hashid 非空

---

## 8. 文件清单

| 路径 | 动作 |
| --- | --- |
| `services/ingestion/adapters/aiera_articles.py` | 新增 |
| `services/ingestion/adapters/aiera_asi.py` | 新增 |
| `services/ingestion/aiera_baodian.py` | 新增（BOARD 解析 + fetch） |
| `services/ingestion/hot_radar_boards.py` | 新增（key / enabled / fetch 分发） |
| `services/ingestion/registry.py` | 注册两个 adapter |
| `services/ingestion/hot_radar_settings.py` | `enabled_boards`、`_normalize_board_row`、`_apply_selected_payload` |
| `services/ingestion/hot_radar_service.py` | snapshot key：refresh、`_make_match`、`match_article_hot_radar`、`_board_snapshot_view`；聚合 `source` 不动 |
| `services/ingestion/hot_radar_batch.py` | `evaluate_pair`、`find_best_match_for_article`、`match_candidate_to_hot_radar_match` |
| `services/ingestion/hot_radar_discovery.py` | snapshot key |
| `config/ingestion_sources.yaml` | 两条源 |
| `config/hot_radar.yaml` | 板 + blocked x.com/twitter.com；不加 domain map |
| `packs/tech/ai.yaml` | add refs |
| `tests/test_ingestion_aiera_articles_adapter.py` | 新增 |
| `tests/test_ingestion_aiera_asi_adapter.py` | 新增 |
| `tests/test_hot_radar_aiera.py` | 新增 |
| `tests/fixtures/aiera/*` | 新增 |
| `tests/test_industry_hot_radar_effective.py` | 成员断言改为含 `aiera_baodian` |
| `tests/test_hot_radar_discovery.py` 等 | 必要时补 x.com blocked |

不改：`orchestrator.py` 主流程、DB models、`static/js/settings_hot_radar.js`、`static/js/hot_radar.js`、Board Picker 弹窗、评分 YAML 门槛、`packs/finance/macro.yaml`、根上的 `provider: tophub`。

---

## 9. 实施顺序

1. 夹具 + `hot_radar_boards.board_is_enabled` / `board_snapshot_key` 单测（红）→ 改 `enabled_boards` 与 normalize/保存（绿）。这一步必须包含「空 hashid、无 provider 的 PUT」
2. `aiera_baodian` 解析 + refresh / match / **snapshot view** 走 snapshot key；`evaluate_pair.board` 写入 `aiera_baodian`；x.com block
3. `AieraAsiAdapter` + YAML + pack ref（`view_count` 在 Ref 与 Detail 上）
4. `AieraArticlesAdapter` + YAML + pack ref（`_embedded` 在 `_fields` 里）
5. 全量相关回归，含 industry effective 的成员断言

每步可单独合。1 不合并则 2 的 aiera 板在运行时仍被 `enabled_boards` 丢掉，且设置页一保存就 400。

---

## 10. 风险

- `feed.json` / `BOARD` 是前端私有契约，缩写字段，改版即破；夹具锁结构，解析必须抗 `]`。
- 启示录 HTML 是微信稿套娃，清洗后可能丢排版，图应仍在。封面依赖 `_embedded` 进 `_fields`。
- 秒追与长文标题撞车依赖现有聚类，不在本轮改阈值。
- 用户若已保存 `selected_by_industry.<行业>`，pack `add` **不会**自动出现新热榜，需在设置里手动加入或清空该行业 selected。这只针对热榜，与 Board Picker v0.2 一致。资讯源没有 selected 冻结；重启（或任何 `refresh_effective_cache()`）后 `tech/ai` 会启用两条新源。设置页文案不必改。
- `heat` 与「浏览量」语义不同，暂用 `view_count` 列是权宜，避免改表。低于 5000 仍有 6.0 的数据信号分。
- 热榜页继续自称 TopHub。aiera 条目靠 `board_id` 筛选。

---

## 11. 修订历史

| 版本 | 日期 | 摘要 |
| --- | --- | --- |
| v0.1 | 2026-10-12 | 初稿：双源 + provider=aiera 爆点榜；收口 snapshot key |
| v0.2 | 2026-10-12 | 首席架构师审阅：保存按 catalog id 放行；补齐 snapshot 读写点；selected 只冻结热榜；禁止 domain map |

---

## 首席架构师审阅

> 审阅日期：2026-10-12  
> 审阅人：首席架构师 Agent  
> 对照：当前工作区（`hot_radar_settings.py`、`hot_radar_service.py`、`hot_radar_batch.py`、`hot_radar_discovery.py`、`orchestrator.py`、`adapters/base.py`、`adapters/techcrunch_news.py`、`registry.py`、`config_loader.apply_catalog_ref_ops`、`IngestedArticle` / `HotRadar*` 模型、`packs/tech/ai.yaml`、`packs/finance/macro.yaml`、`settings_hot_radar.js`、`hot_radar.js`）+ 本文件 v0.1  
> 结论：**有条件批准进入实现** — 方案 1 与现有 adapter / catalog ref 缝对齐，不需要新表，也不需要假 hashid。v0.1 把「PUT 带回 provider」写成保存门禁，但现网卡片根本不提交该字段；同时漏了热榜页读快照和批量落库两条路径。v0.2 已按下列 Blocking / High 修订正文。

### 0.1 审阅发现与处置

| # | 严重度 | 问题 | 处置 |
| --- | --- | --- | --- |
| 1 | **Blocking** | `collectBoards()` 只提交 `id/hashid/name/display/enabled`。`_normalize_board_row` 空 hashid 即 `ValueError`，路由转 **400**。v0.1 要求 PUT 带回 `provider`，又把 JS 列在不改清单里，保存 Interface 无法闭合。aiera 卡片一旦出现，改 cron 也会 400 | **规格必须改，已写入正文。** 按 catalog `id` 放行；不改 JS |
| 2 | **Blocking** | `get_latest_snapshot(..., source="tophub", board=hashid)` 的调用点还包括 `_board_snapshot_view`。持久化 `board_hashid` 来自 `evaluate_pair`，不是 `_make_match`。v0.1 把 inheritance 算进查询点，但它只复制已落库的 `board_hashid`。漏改则热榜页为空，匹配行的 `board_hashid` 为 `""` | **规格必须改，已写入正文。** §4.3 表是完整清单。聚合响应 `source` 仍为 `tophub` |
| 3 | **High** | `test_enabled_boards_follow_effective_pack` 断言 `len(board_ids)==7`，`tech/ai` 的 `boards.add` 现为 6 条。v0.1 写「该测试必须仍绿」。加上新板后长度变成 7，只靠长度会碰巧变绿 | **规格必须改，已写入正文。** 成员断言含 `aiera_baodian`；finance 公开板仍为 `{sina_ai}` |
| 4 | **High** | `selected_by_industry` 只存在于热榜 local。资讯源走 `apply_catalog_ref_ops` + 启动时 `refresh_effective_cache()`。v0.1 §10 把「新源也不会自动出现」写成已接受的事实 | **规格必须改，已写入正文。** 只有热榜受 selected 冻结 |
| 5 | **High** | `match_candidate_to_hot_radar_match` 两条分支都写 `source="tophub"`。评分不看这个字段，但文章热榜 API 会把 aiera 匹配标成 TopHub | **规格必须改，已写入正文。** 单条 match 的 source 跟 `board_snapshot_key`；聚合字段不改 |
| 6 | **Medium** | §4.1 的 `_fields` 没有 `_embedded`，又禁止 `GET media/{id}`。WP 字段白名单会丢掉 `_embed`，封面分支是死代码 | **规格必须改，已写入正文。** `_fields` 加入 `_embedded`；仍不做单独 media GET |
| 7 | **Medium** | 「匹配方括号数组」若用贪婪正则，标题里的 `]` 会截断。现网写法是 `var BOARD=[`，等号两侧空白不固定 | **规格必须改，已写入正文。** 字符串感知的深度扫描；夹具含 `]` |
| 8 | **Medium** | `board` / `board_hashid` 为 `String(32)`；唯一约束没有 `source`。`_url_match` 丢 query；`resolve_source_for_url` 只看 host。调研 §4 要求把 `aiera.com.cn` 映射到秒追 adapter，和决策 6 相反 | **规格必须改，已写入正文。** id 锁定为 `aiera_baodian`；明确拒绝 domain map。库内 canonical 仍保留 `id` |
| 9 | **Medium** | v0.1 说多数快讯「拿不到浏览加分」。`view_count>0` 时数据信号分是 6.0 不是 5.0；+2/+4 才是 5000/10000 档 | **规格必须改，已写入正文。** 接受该行为，不改门槛 |
| 10 | **Low** | 热榜页文案与筛选项假设榜单来自 TopHub，但筛选已有 `board_id` 兜底。根 `provider: tophub` 与板级 provider 不是同一个字段。错误表写成 500，路由是 400 | **接受，并写入正文以免实现时扩 scope。** 不改 JS；aiera fetch 不读 TopHub Key；错误码按 400 写 |
| 11 | **Low** | 不要抄 TechCrunch `len(title)<8` | **接受，已写入 §4.1** |

未另列缺陷、审阅中核对为已闭合的点：

- 两个 adapter 对在现有 `discover_list` / `fetch_detail` 上，不是透传层。`hot_radar_boards.py` 只拥有身份与分发，HTML 留在 `aiera_baodian.py`，调用方不得再分支 provider
- `IngestedArticle` 没有 `extra_json`；`author` 列在，但 `_ingest_one` 与更新路径都不赋值。`e` / `s` / `reads` 不入库是对的
- 空 `b` 仍入库、`canonicalize_url` 保留 `?id=`、`(source_id, canonical_url)` 能分开长文和快讯
- `tech/ai` 与 `finance/macro` 都有非空 `add`。`apply_catalog_ref_ops` 会先关掉未列出的 catalog 行，财经包不会误开这两条源和这块板
- 不改评分门槛、不改表、不做任意 provider 的 Picker，范围合适

### 0.2 Deep module / seam / locality

| 检查 | 评估 |
| --- | --- |
| `AieraArticlesAdapter` / `AieraAsiAdapter` | 深模块。调用方仍是 Orchestrator。热度必须出现在 `ArticleRef.view_count` 与 `ArticleDetail.view_count`，不能只放 `extra` |
| `hot_radar_boards` | 正确的缝：`board_snapshot_key` + `board_is_enabled` + `fetch_board_items`。不是透传，前提是 service/batch/discovery 不再各自读 `hashid` / `_TOPHUB_SOURCE` |
| `aiera_baodian` | BOARD 解析留在这个模块。刷新与匹配只看见与 TopHub 相同的 item dict |
| 保存 | 缝仍是 `_apply_selected_payload`。身份以 catalog `id` 为准，不把 provider 泄漏成前端合同 |
| Pack overlay | 不改 `apply_catalog_ref_ops`。新源/新板只出现在 `tech/ai` 的 `add` 里 |
| 热榜 URL | 不把 `aiera.com.cn` 放进 `domain_source_map`。`?id=` 是库内身份，不是 `_url_match` 身份 |
| YAGNI | 不改 orchestrator、表、评分档、Picker 弹窗、热榜页文案 |

### 0.3 签核

**写入 Blocking #1–#2 与 High #3–#5 之后：可以开工（YES）。**  
下一步：按实施顺序从 `board_is_enabled` / 保存放行单测开始。Medium #6–#9 已在正文，实现时一并遵守，不单独再开一轮审阅。
