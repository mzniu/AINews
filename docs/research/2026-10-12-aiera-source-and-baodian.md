# 新智元 aiera.com.cn：如何接入资讯源并抓取爆点

> 日期：2026-10-12  
> 类型：调研（站点实测 + 现有 ingestion / hot_radar 代码）  
> 范围：把 [aiera.com.cn](https://aiera.com.cn/) 接到现有「源 + 热榜雷达」，**不含实现**  
> 结论先看 §1；出处落到本次抓取的 URL 或仓库路径。

---

## 1. 结论

新智元官网不是旧设计里的微信公众号，而是 WordPress + 静态 ASI 门户。站点上至少有 **三类可抓内容**，不能当成一个列表页：

| 产品 | 是什么 | 稳定入口 | 适不适合当「源」 |
| --- | --- | --- | --- |
| **ASI 启示录** | 长文（日更约 10+ 篇，有封面图） | `GET /wp-json/wp/v2/posts`；前端 `asi-post.html?id={wp_id}` | **适合**。对齐量子位 / TechCrunch：全文 + 图 |
| **秒追 ASI** | 近 3 天快讯，约 60 条；约 1/3 有正文和配图 | `GET /feed.json`；详情 `asi-item.html?id={id}` | **适合做快源**。热度走独立 API |
| **ASI 爆点榜** | 24h 窗口的 X 热事件（约 16 条，阅读以「万」计） | 首页内嵌 `var BOARD=[...]`，**没有**独立 JSON | **适合做热榜雷达**，不适合当文章源（外链几乎全是 `x.com`） |

热度接口已公开：`GET /wp-json/aiera/v1/interactions?ids=asi:{id}`，返回 `reads` / `heat` / `up` / `down`。页面文案写明公式：`2001 + round(400×ln(1+累计阅读) + 120×ln(1+赞+踩))`。

现有热榜雷达只接 TopHub（`config/hot_radar.yaml` + `services/ingestion/hot_radar_service.py`）。新智元 **不在** TopHub 板列表里，要接爆点必须加 **自定义 provider**，不能只填一个 `hashid`。

仓库里新智元仍停在旧待办：`docs/03-爬虫设计.md` 写的是微信 `__biz=`，`PROJECT_STATUS.md`「更多爬虫源」里仍是未勾选。现网入口已经换成 `aiera.com.cn`。

---

## 2. 站点结构（实测 2026-10-11/12）

导航四栏：ASI 爆点 / ASI 启示录 / ASI 坐标 / ASI 新天地。首页 `https://aiera.com.cn/`（与 `asi-baodian.html` 同构）左侧是秒追，右侧是爆点榜。

脚本资源：

- `present.js`、`interactions.js`、`mobile.js`、`share-image.js`
- 秒追详情会再拉 `https://aiera.com.cn/feed.json`
- 热度轮询 `https://aiera.com.cn/wp-json/aiera/v1/interactions`

自定义 REST 命名空间只有两条：`/aiera/v1/interactions`（GET）、`/aiera/v1/vote`（POST）。**没有**列表 API。

站点是 WordPress 7.1.3（RSS generator）+ `wp-content/themes/blocksy-child`。

---

## 3. 三类内容的抓取契约

### 3.1 启示录长文（建议：ingestion source）

- 列表：`/wp-json/wp/v2/posts?per_page=20&page=1&_fields=id,date,date_gmt,link,slug,title,excerpt,content,featured_media`
- 单篇：`/wp-json/wp/v2/posts/{id}`
- 封面：`/wp-json/wp/v2/media/{featured_media}` → `source_url`（例：`/wp-content/uploads/2026/10/aiera_img_99e2d36537.webp`）
- RSS：`https://aiera.com.cn/feed/` 仅有 title + description，**没有** `content:encoded`，不能当正文源
- `link` 字段是 `https://aiera.com.cn/asi-post.html?id=118075`；WP 旧 permalink 仍在 `/2026/10/11/other/admin/{id}/{slug}/`
- 正文 HTML 是微信稿风格（多层 `<section>`），需要清洗，和现有 `TechcrunchNewsAdapter` 的 WP REST 路径同类

实现上应 **克隆 TechCrunch 适配器**：列表走 WP REST，正文优先用 payload 里的 `content.rendered`，HTML 详情页作 fallback。规范化 URL 用 `asi-post.html?id=`，避免同一篇进库两次。

### 3.2 秒追快讯（建议：第二条源，或同一 adapter 的 list_url 模式）

`feed.json` 是 `{item_id: object}`，本次 60 条。单条字段：

| 键 | 含义（实测） |
| --- | --- |
| `t` | 标题 |
| `d` | 摘要段落列表 |
| `s` | 信源名：`新智元` / `RSS` / `X/theinformation` / `WSJ` / 站点域名 |
| `r` | 外部相关一句（聚合条常见） |
| `b` | 正文块 `[[type, payload], ...]`：`p` 段、`h` 小标题、`i` 相对图路径 |
| `e` | 编辑署名（如「大卫」） |
| `hm` / `md` / `ymd` | `17:28` / `10/11` / `2026-10-11` |

本次分布：信源 `新智元` 17 条、空 `b`（无正文块）43/60、正文块合计约 194 张图。置顶条 ID 多带 `tg` 前缀。详情 URL：`https://aiera.com.cn/asi-item.html?id={id}`。

热度另拉：`/wp-json/aiera/v1/interactions?ids=asi:tgcdf381,asi:3aa4ed28,...`  
样例：`{"reads":30,"heat":3375,"heat_version":"v1-log-2001","up":0,"down":0}`。

**不需要 Playwright。** 列表 + 正文都在 `feed.json`；热度是第二个 GET。空 `b` 的聚合条只有标题和摘要，入库时应用 `d` 拼正文，避免空 `content_text`。

首页还有内嵌 `var FEED=[time, date, title, summary, source, id, pinned]`，与 `feed.json` 同源、字段更瘦，适配器应读 JSON 而不是刮 HTML。

### 3.3 爆点榜 BOARD（建议：hot_radar 自定义板）

首页 HTML 注释为 `/* ── 数据:爆点榜 ── */ var BOARD=[...]`。本次 16 条，字段：

- `t` 标题、`rd` 热度标签（如 `1088万`）、`ago`、`cat`（产品与生态 / 模型与能力 / …）
- `p` 摘要、`b` 要点列表、`q.u` 原帖（均为 `https://x.com/.../status/...`）

没有稳定 `board.json`。刷新热榜 = 拉首页（或 `asi-baodian.html`）解析 `var BOARD=`。

`parse_chinese_heat("1088万")` 已存在于 `hot_radar_service.py`，可直接用。

**不要**走现有 `hot_radar_discovery` 去抓 `x.com`：`config/hot_radar.yaml` 的 `domain_source_map` 没有 X，且社交域本就在 `blocked_domains` 思路里。爆点榜的价值是 **标题热度去匹配已入库文章**，和微博/新浪热搜同一角色。

秒追自己的站内热度（`heat` 3375 这种）是另一套分，可以在入库时写入 `view_count` / `extra`，不必塞进 TopHub 快照。

---

## 4. 接到现有体系要改什么

现有加源路径（已有 12 个 adapter）：

1. `services/ingestion/adapters/<name>.py`：`discover_list` + `fetch_detail`
2. `ADAPTER_CLASSES`（`services/ingestion/registry.py`）
3. `config/ingestion_sources.yaml` 一条 `id/slug/adapter/base_url/list_url/schedule_cron`
4. Worker 启动时 `sync_sources_to_db`
5. `tests/test_ingestion_<name>_adapter.py` + `tests/fixtures/<name>/`

热榜路径目前写死 `source="tophub"`：

- `fetch_tophub_board_items` → `HotRadarSnapshot(source=tophub, board=hashid)`
- discovery 只认 `domain_source_map`

要接新智元爆点，需要：

- `hot_radar.yaml` 增加 `provider: aiera` 的 board（或 boards 级 `provider` 覆盖）
- `hot_radar_service.refresh` 按 provider 分支，不要把 aiera 的 HTML 解析塞进 TopHub 客户端
- `domain_source_map` 增加 `aiera.com.cn: aiera_asi`（或所选 source id），只对 **秒追/启示录 URL** 做 discovery
- `blocked_domains` 加上 `x.com` / `twitter.com`，避免 BOARD 原帖被当成待抓文章

调度建议：启示录 cron 对齐量子位（约每小时）；秒追可更密（15–30 分钟），因为首页文案是「秒追滚动最近 3 天」；爆点榜刷新可与热雷达同一 cron，或更短（BOARD 是 24h 窗口）。

---

## 5. 风险

- `feed.json` / `BOARD` 是前端私有契约，字段名单字母缩写，站点改版会破解析；要用 fixture 锁结构。
- 启示录正文是微信 HTML，图片可能在 `content.rendered` 里，也可能只在 featured media。
- 秒追与启示录标题会撞车（同一事件先快讯后长文）。现有 `story_cluster` 应能合并；URL 必须分 `asi-item.html` vs `asi-post.html`。
- 热度 API 的 `token` 字段看起来像会话/防刷，GET 列表目前无需登录，但仍应限频、批量 `ids=`。
- `asi-item.html` 无 JS 时 WebFetch 几乎只有标题；**不要**把详情解析绑在这份 HTML 上，以 `feed.json` 为准。

---

## 6. 建议怎么做（未实施）

**推荐：拆成「一条长文源 + 一条快讯源 + 一块自定义热榜」。**

1. `aiera_articles`：WP REST，对标 `techcrunch_news`。  
2. `aiera_asi`：`feed.json` + interactions 热度写入 `view_count`/`extra`。  
3. hot_radar board `aiera_baodian`：解析首页 `BOARD`，标题匹配已入库稿；discovery 只放行 `aiera.com.cn`。

不推荐只刮首页 HTML 当唯一源（缺正文、缺图、缺 WP 长文）。不推荐把 X 原帖当文章抓。

---

## 7. 出处

- 首页 / 秒追 / 爆点：https://aiera.com.cn/ 、https://aiera.com.cn/asi/ 、https://aiera.com.cn/asi-baodian.html
- 长文列表：https://aiera.com.cn/asi-articles.html 、https://aiera.com.cn/2026/
- WP：https://aiera.com.cn/wp-json/ 、https://aiera.com.cn/wp-json/wp/v2/posts 、https://aiera.com.cn/feed/
- 快讯：https://aiera.com.cn/feed.json 、https://aiera.com.cn/asi-item.html?id=tgcdf381
- 热度：https://aiera.com.cn/wp-json/aiera/v1/interactions
- 现有加源：`config/ingestion_sources.yaml`、`services/ingestion/registry.py`、`services/ingestion/adapters/techcrunch_news.py`
- 热榜：`config/hot_radar.yaml`、`services/ingestion/hot_radar_service.py`
- 旧待办：`docs/03-爬虫设计.md`、`PROJECT_STATUS.md`
