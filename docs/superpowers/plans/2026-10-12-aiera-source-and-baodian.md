# 新智元 aiera 源 + ASI 爆点 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans in this session (tasks are sequential; later tasks depend on Task 1 snapshot key). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 aiera.com.cn 接进现有 ingestion（启示录长文 + 秒追快讯）和 hot_radar（ASI 爆点自定义板）。

**Architecture:** 两个 SourceAdapter（`AieraArticlesAdapter` / `AieraAsiAdapter`）走现有 `discover_list` / `fetch_detail`。热榜身份收口到 `hot_radar_boards.board_snapshot_key`；BOARD HTML 解析藏在 `aiera_baodian.fetch_aiera_baodian_items`。禁止假 TopHub hashid，禁止改表、改设置页 JS、改 orchestrator。

**Tech Stack:** Python 3、SQLAlchemy、BeautifulSoup、现有 `get_text` HTTP、pytest、YAML catalog + industry packs。

**Spec:** `docs/superpowers/specs/2026-10-12-aiera-source-and-baodian-design.md` v0.2

## Global Constraints

- 不改 DB schema；`HotRadarSnapshot.board` / `board_hashid` 为 `String(32)`，board id 锁定 `aiera_baodian`
- 不改 `orchestrator.py`、`static/js/settings_hot_radar.js`、`static/js/hot_radar.js`、评分 YAML 门槛、`packs/finance/macro.yaml`
- 根 `hot_radar.yaml` 的 `provider: tophub` 不动；板级 `provider: aiera` 才是分发键
- 设置页 PUT 体与 `collectBoards()` 同形：`{id, hashid, name, display, enabled}`，aiera 的 `hashid` 为 `""`，**无 `provider` 字段也必须 200**
- 聚合 JSON 的 `source` 仍为 `"tophub"`；单板 snapshot 行的 source 为 `"aiera"`
- 禁止把 `aiera.com.cn` 写入 `domain_source_map`
- `view_count` 必须写在 `ArticleRef` 与 `ArticleDetail` 上，不能只放 `extra`
- 不打真实 aiera.com.cn 作为 CI 默认；夹具驱动
- 本会话不自动 git commit（除非用户另行要求）

## File map

| 文件 | 职责 |
| --- | --- |
| `services/ingestion/hot_radar_boards.py` | `board_provider` / `board_snapshot_key` / `board_is_enabled` / `fetch_board_items` |
| `services/ingestion/aiera_baodian.py` | 解析首页 `var BOARD=` + fetch |
| `services/ingestion/adapters/aiera_asi.py` | 秒追 `feed.json` + interactions |
| `services/ingestion/adapters/aiera_articles.py` | 启示录 WP REST |
| `services/ingestion/hot_radar_settings.py` | `enabled_boards`、normalize/save 按 catalog id 放行 |
| `services/ingestion/hot_radar_service.py` | refresh / match / `_board_snapshot_view` 用 snapshot key |
| `services/ingestion/hot_radar_batch.py` | `evaluate_pair.board = board_key`；match source 跟 key |
| `services/ingestion/hot_radar_discovery.py` | snapshot key；x.com 拦截 |
| `config/ingestion_sources.yaml` | 两条源 |
| `config/hot_radar.yaml` | `aiera_baodian` + blocked x.com/twitter.com |
| `packs/tech/ai.yaml` | add 两条源 + 一块板 |
| `services/ingestion/registry.py` | 注册两个 adapter |

---

### Task 1: 热榜身份缝 + 空 hashid 保存放行

**Files:**
- Create: `services/ingestion/hot_radar_boards.py`
- Modify: `services/ingestion/hot_radar_settings.py` (`enabled_boards`, `_normalize_board_row`, `_apply_selected_payload`)
- Modify: `config/hot_radar.yaml`（追加 `aiera_baodian` 板，先不接 fetch）
- Test: `tests/test_hot_radar_boards.py`、`tests/test_hot_radar_settings.py`

**Interfaces:**
- Produces: `board_provider(board: dict) -> str`；`board_snapshot_key(board: dict) -> tuple[str, str]`；`board_is_enabled(board: dict) -> bool`
- Consumes: catalog yaml `provider` / `id` / `hashid` / `enabled`

- [ ] **Step 1: 写失败测试** `tests/test_hot_radar_boards.py`

```python
from services.ingestion.hot_radar_boards import (
    board_is_enabled,
    board_provider,
    board_snapshot_key,
)

def test_aiera_snapshot_key_uses_id_not_hashid():
    board = {"id": "aiera_baodian", "provider": "aiera", "enabled": True}
    assert board_provider(board) == "aiera"
    assert board_snapshot_key(board) == ("aiera", "aiera_baodian")
    assert board_is_enabled(board) is True

def test_tophub_snapshot_key_uses_hashid():
    board = {"id": "sina_ai", "hashid": "MZd77QpdrO", "enabled": True}
    assert board_snapshot_key(board) == ("tophub", "MZd77QpdrO")
    assert board_is_enabled(board) is True

def test_empty_hashid_without_aiera_provider_is_disabled():
    board = {"id": "orphan", "enabled": True}
    assert board_is_enabled(board) is False
```

- [ ] **Step 2: 写失败测试** 保存无 provider 的 aiera 卡（夹具 catalog 含该板）

在 `tests/test_hot_radar_settings.py` 增加 `test_save_aiera_card_without_provider`：base yaml 含 `id: aiera_baodian` / `provider: aiera`、无 hashid；PUT `boards: [{id, hashid: "", name, display, enabled: true}]` 不带 provider；`save_hot_radar_settings` 不抛；`selected_by_industry` 含该 id；`enabled_boards` 在选中启用时包含它。另测无 hashid 且 catalog 不是 aiera 的板仍 raise `每个热榜必须填写 hashid`。

`enabled_boards` 测试：provider=aiera 无 hashid 的启用板出现；无 provider 无 hashid 排除。

- [ ] **Step 3: 跑测试确认红**

Run: `python -m pytest tests/test_hot_radar_boards.py tests/test_hot_radar_settings.py::test_save_aiera_card_without_provider -v`

- [ ] **Step 4: 最小实现**

`hot_radar_boards.py` 按 spec §4.3 三个函数。`enabled_boards` 改为 `[b for b in boards if board_is_enabled(b)]`。

`_normalize_board_row(row, *, catalog_by_id=None)`：hashid 非空走现逻辑；hashid 空时用 `id`，若 catalog 该行 `provider==aiera` 且 `id` 匹配 `^[A-Za-z0-9_]+$` 则返回 `id/hashid="" /name/display/enabled`，**不要求 row 带 provider**。否则仍 `ValueError("每个热榜必须填写 hashid")`。

`_apply_selected_payload`：先 `_repo_board_index`；hashid 空时 `resolved_id = payload id`；normalize 时传入 catalog。catalog 内的 id 不写入 extras（不把空 hashid 写进 local.boards）。`hash_to_id` 不登记空 hashid。

`config/hot_radar.yaml` boards 追加：

```yaml
  - id: aiera_baodian
    provider: aiera
    name: 新智元
    display: ASI爆点
    enabled: true
    weight: 1.0
```

- [ ] **Step 5: 跑测试确认绿**

Run: `python -m pytest tests/test_hot_radar_boards.py tests/test_hot_radar_settings.py -v`

---

### Task 2: BOARD 解析 + snapshot 读写改 key

**Files:**
- Create: `services/ingestion/aiera_baodian.py`
- Create: `tests/fixtures/aiera/home_board.html`
- Modify: `services/ingestion/hot_radar_boards.py`（加 `fetch_board_items`）
- Modify: `services/ingestion/hot_radar_service.py`、`hot_radar_batch.py`、`hot_radar_discovery.py`
- Modify: `config/hot_radar.yaml` `blocked_domains` 加 `x.com`、`twitter.com`
- Test: `tests/test_hot_radar_aiera.py`、必要时 `tests/test_hot_radar_discovery.py`

**Interfaces:**
- Consumes: Task 1 `board_snapshot_key` / `board_provider`
- Produces: `parse_aiera_board_html(html: str) -> list[dict]`；`fetch_aiera_baodian_items(*, list_url: str | None = None) -> list[dict]`；`fetch_board_items(board, config) -> list[dict]`。item dict 键：`rank, title, url, heat_label, heat_value, external_id`

- [ ] **Step 1: 夹具 + 失败测试**

`home_board.html` 含 `var BOARD = [` 至少 2 条：一条 `t` 含 `]`（例如 `GPT-6] leaked`），`rd: "1088万"`，`q.u` 为 x.com status；第二条普通标题。

测试：`parse_aiera_board_html` 得 2 条、`heat_value==10880000`、url 为 x.com、标题完整含 `]`；无 BOARD 的 HTML 抛错。`is_url_blocked("https://x.com/elonmusk/status/1")` True。

refresh 测试：monkeypatch `fetch_aiera_baodian_items`，config 仅 aiera 板、无 TopHub Key；`refresh_hot_radar(force=True)` 写入 `HotRadarSnapshot(source="aiera", board="aiera_baodian")`。`_board_snapshot_view` 列出条目。`batch_match_hot_radar` 对同标题文章写入 `board_hashid=="aiera_baodian"`。`match_candidate_to_hot_radar_match` 的 `source=="aiera"`。聚合 `get_hot_radar_snapshot_view` 顶层 `source` 仍 `"tophub"`。

- [ ] **Step 2: 跑红**

Run: `python -m pytest tests/test_hot_radar_aiera.py -v`

- [ ] **Step 3: 实现解析**

字符串感知括号扫描：找到 `var BOARD` 后跳过空白与 `=`，从 `[` 起按深度计数，字符串内忽略括号。`json.loads`。缺 `t` 跳过。`heat_label=rd`，`heat_value=parse_chinese_heat(rd)`，`url=q.u`，`rank=index+1`，`external_id` 从 status URL 取末段。

`fetch_aiera_baodian_items`：`get_text(list_url or "https://aiera.com.cn/")` 再 parse。

`fetch_board_items`：`board_provider=="aiera"` 则 `fetch_aiera_baodian_items`（**不**调 `resolve_tophub_access_key`）；否则现有 `fetch_tophub_board_items`。

- [ ] **Step 4: 改 snapshot 读写**

所有 `get_latest_snapshot(db, source=_TOPHUB_SOURCE, board=hashid)` 改为 `source, board_key = board_snapshot_key(board)`。清单：`_refresh_single_board`（读新鲜度 + 写 snapshot）、`match_article_hot_radar`、`_board_snapshot_view`、`find_best_match_for_article`、`enqueue_hot_url_discoveries`。

`_refresh_single_board` 调 `fetch_board_items(board, config)` 代替直接 `fetch_tophub_board_items`。返回值仍可带 `hashid` 字段（空字符串可）。

`evaluate_pair`：`board=board_snapshot_key(board)[1]`。`_make_match`：`board=board_key`，`source=board_snapshot_key[0]`。`match_candidate_to_hot_radar_match`：candidate 用 `board_provider`/`board_id` 推断；持久化行若 `board_hashid` 等于某 enabled aiera 板的 key 则为 `"aiera"`，否则 `"tophub"`。

`_item_row_to_dict` 的 `board_hashid` 仍写 `board.get("hashid")`（可空），`board_id` 有值。不要改聚合 `source`。

- [ ] **Step 5: 跑绿**

Run: `python -m pytest tests/test_hot_radar_aiera.py tests/test_hot_radar_service.py tests/test_hot_radar_batch.py tests/test_hot_radar_discovery.py tests/test_hot_radar_api.py -v`

---

### Task 3: 秒追 adapter `AieraAsiAdapter`

**Files:**
- Create: `services/ingestion/adapters/aiera_asi.py`
- Create: `tests/fixtures/aiera/feed.json`、`interactions.json`
- Create: `tests/test_ingestion_aiera_asi_adapter.py`
- Modify: `services/ingestion/registry.py`、`config/ingestion_sources.yaml`

**Interfaces:**
- Produces: `AieraAsiAdapter.adapter_id = "aiera_asi"`；`discover_list` / `parse_feed` / `fetch_detail`
- YAML: `id: aiera_asi`，`list_url: https://aiera.com.cn/feed.json`，`list_pagination.type: single_page`，`schedule_cron: "7,27,47 * * * *"`

夹具 `feed.json`：两条。`full1` 有 `b`（含 `p`/`h`/`i` 相对路径）、`ymd`/`hm`；`empty1` 无 `b` 有 `d`。`interactions.json`：`asi:full1.heat=3375`。

测试：`parse` 后新在前；full 条 URL=`asi-item.html?id=full1`，图绝对化，`view_count==3375` 在 Ref 与 Detail；empty 条不丢、`content_text` 来自 `d`；interactions 抛错仍有 list 且 `view_count is None`；`fetch_detail` 仅 URL（无 extra）从缓存/再拉 feed 组装，不请求 html。

实现要点：discover 拉 feed + 一次 interactions；heat 写 `ArticleRef.view_count`；`extra` 可带 content/images 供 fetch_detail 免网；`ingest_url` 路径从 query `id` 取键。`published_at`：`ymd`+`hm` 按 Asia/Shanghai。空 `b` 用 `"\n".join(d)`。缺 `t` 跳过。

`registry.ADAPTER_CLASSES["aiera_asi"] = AieraAsiAdapter`。

Run: `python -m pytest tests/test_ingestion_aiera_asi_adapter.py -v`

---

### Task 4: 启示录 adapter `AieraArticlesAdapter`

**Files:**
- Create: `services/ingestion/adapters/aiera_articles.py`
- Create: `tests/fixtures/aiera/posts.json`（≥2 篇，含 `_embedded.wp:featuredmedia` 与 `content.rendered` 带图）
- Create: `tests/test_ingestion_aiera_articles_adapter.py`
- Modify: `services/ingestion/registry.py`、`config/ingestion_sources.yaml`

**Interfaces:**
- Produces: `AieraArticlesAdapter.adapter_id = "aiera_articles"`
- YAML: `list_url: https://aiera.com.cn/wp-json/wp/v2/posts`，`query_paged` `page` start 1，`schedule_cron: "25 * * * *"`，`max_list_pages: 1`

规范 URL：`https://aiera.com.cn/asi-post.html?id={id}`，忽略 REST `link`。不要 `len(title)<8`。`_fields` 必须含 `_embedded`。封面来自 `_embedded["wp:featuredmedia"][0].source_url`，否则正文首图。正文 BeautifulSoup 去 script/style。`date_gmt` → 北京时间。主题 AI，关键词 `["AI", "人工智能", "新智元"]`。`fetch_list_payload` 自己拼 query，不依赖 list_url 已有 `_embed`。

测试：list 规范 URL、封面、正文；`fetch_detail` 不打网；短中文标题保留。

Run: `python -m pytest tests/test_ingestion_aiera_articles_adapter.py -v`

---

### Task 5: 行业包 + 回归

**Files:**
- Modify: `packs/tech/ai.yaml`（sources.add 两条 + boards.add `aiera_baodian`）
- Modify: `tests/test_industry_hot_radar_effective.py`：`test_enabled_boards_follow_effective_pack` 改为成员断言含 `aiera_baodian` 且 `len == 7`（6 个原 pack + 新板）
- 财经包断言仍为 `{sina_ai}` 公开板

测试：`build_effective_config("tech/ai")` 的 sources 含 `aiera_articles`/`aiera_asi`、boards 含 `aiera_baodian`；`build_effective_config("finance/macro")` 的 enabled sources/boards 不含这些 id。

Run:

```
python -m pytest tests/test_industry_hot_radar_effective.py tests/test_hot_radar_aiera.py tests/test_hot_radar_boards.py tests/test_hot_radar_settings.py tests/test_ingestion_aiera_asi_adapter.py tests/test_ingestion_aiera_articles_adapter.py tests/test_hot_radar_service.py tests/test_hot_radar_batch.py tests/test_hot_radar_discovery.py tests/test_hot_radar_api.py tests/test_ingestion_techcrunch_adapter.py tests/test_ingestion_registry_config.py -v
```

Finance 公开板测试不得被改坏。

---

## Spec coverage

| Spec | Task |
| --- | --- |
| §4.3 identity / enabled_boards / save by catalog id | 1 |
| §4.4 BOARD parse, snapshot key 全表, x.com block, evaluate_pair | 2 |
| §4.2 秒追 | 3 |
| §4.1 启示录 | 4 |
| §4.5 pack / industry isolation / 回归 len 断言 | 5 |
| 禁止 domain map / 不改 JS / 聚合 source=tophub | 2 + 5 |

## Self-review

- 无 TBD。签名与 spec 一致：`board_snapshot_key -> (source, board_key)`，board id `aiera_baodian`。
- Task 1 不实现 fetch；Task 2 才接 `fetch_board_items`。
- 保存放行依赖 catalog 已有 aiera 行，故 Task 1 即写入 `hot_radar.yaml` 板定义。
