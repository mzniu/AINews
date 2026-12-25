# AI 产业知识图谱 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 从已入库资讯抽出一张可浏览、可纠正的产业图谱，且不改抓取、打分、聚类、出片、写稿和发布。

**Architecture:** `services/knowledge_graph/` 是唯一写入方。表由 SQLAlchemy 建在现有库里。抽取由 worker 上的独立 30 秒 cron 调用，不进入 `poll_jobs`。向量只在 PostgreSQL 上建列，相近名称只写成候选。页面只读这些接口。

**Tech Stack:** FastAPI、SQLAlchemy、现有 SQLite/PostgreSQL、pgvector、`embed_texts`、原生 HTML/JS、pytest。

## Global Constraints

- 这一版只整理图谱并查看。`apply_score_to_article`、`should_run_media_pipeline`、`assign_article_to_story`、`generate_one_draft`、`_generate_pipeline_draft`、`generate_video_content` 不改。
- `score_service.py`、`media_pipeline.py`、`story_cluster.py`、`drafts.py` 不引用 `services.knowledge_graph`。`poll_jobs` 的函数体不调用抽取。
- 全部图谱写入只经过 `services/knowledge_graph/`。
- `enabled` 默认 false。打开只写 `Config.CONFIG_DIR / "knowledge_graph.local.yaml"`，也就是 `data/config/knowledge_graph.local.yaml`，与热榜本地配置同一目录。不改仓库里的 `config/knowledge_graph.yaml`。
- 不从 `config/article_scoring.yaml` 导入节点。`seed_organizations` 默认为空。
- 不建 `kg_story_links`，不建 `kg_node_salience`。
- 不自动合并节点。余弦达到 0.97 也只记 `near_duplicate`。事件不跨文章合并。
- `alias_norm` 短于 3 不入库。同一 `alias_norm` 只指向一个 `active` 节点。
- `span` 必须是本次输入文本的连续子串。`high` 且子串命中才是 `accepted`，其它置信度是 `proposed`。
- 后到的文章只追加出处，不覆盖已有 `props_json`。
- 日上限 40，待处理上限 100，正文短于 200 记 `skipped`。模型超时 60 秒，失败最多 3 次。
- 调度间隔 30 秒，每次最多 1 条抽取和 8 个嵌入。不进入 `poll_jobs` 的锁。
- 嵌入调用 `services.ingestion.embedding_service.embed_texts`。维度看 `knowledge_graph.yaml` 的 `embedding.dimensions`，默认 1536。
- 合并要求双方最终都是 `active`，且 `node_type` 与 `subtype` 都相同。`merged_into_id` 最多跟随 5 次。
- 页面路径 `/knowledge-graph`，导航在「内容」组、资讯库下面。文章链接是 `/ingestion-library?article_id=`。
- 测试注入完成函数，不调用真实模型和真实嵌入接口。

---

## 文件

| 文件 | 职责 |
|------|------|
| `config/knowledge_graph.yaml` | 默认配置，`enabled: false` |
| `src/db/models/knowledge_graph.py` | 图谱表 |
| `src/db/kg_schema.py` | 仅 PostgreSQL 创建向量表 |
| `services/knowledge_graph/catalog.py` | 封闭类型、关系和中文名 |
| `services/knowledge_graph/config.py` | 读配置、写本地开关 |
| `services/knowledge_graph/normalize.py` | 别名规范化 |
| `services/knowledge_graph/store.py` | 解析、抽取落库、合并 |
| `services/knowledge_graph/jobs.py` | 回填、手工抽取、状态、单次调度 |
| `services/knowledge_graph/embeddings.py` | 嵌入文本、候选 |
| `services/knowledge_graph/query.py` | 搜索、邻居、候选列表 |
| `api/routes/knowledge_graph_routes.py` | JSON API |
| `static/knowledge_graph.html` | 页面 |
| `static/js/knowledge_graph.js` | 页面行为 |
| `tests/kg_support.py` | 内存库和样例文章 |

修改：`src/db/engine.py`、`src/db/schema_parity.py`、`web_server.py`、`api/routes/main_routes.py`、`services/ingestion/worker.py`、`static/js/shared/app_nav.js`、`static/js/shared/tab_session.js`。

---

### Task 1: 表、目录和默认配置

**Files:**
- Create: `config/knowledge_graph.yaml`
- Create: `src/db/models/knowledge_graph.py`
- Create: `services/knowledge_graph/__init__.py`
- Create: `services/knowledge_graph/catalog.py`
- Create: `services/knowledge_graph/config.py`
- Create: `tests/kg_support.py`
- Create: `tests/test_knowledge_graph_schema.py`
- Modify: `src/db/engine.py`
- Modify: `src/db/schema_parity.py`

**Interfaces:**
- Consumes: `src.db.engine.Base`，`src.utils.config.Config`
- Produces:
  - 模型 `KgNode` `KgAlias` `KgEdge` `KgEdgeEvidence` `KgMention` `KgResolutionCandidate` `KgExtractionJob`
  - `KgNode.name_norm`：规范化后的规范名，用来做非事件唯一约束
  - `load_knowledge_graph_config() -> dict`
  - `NODE_TYPES` `ORG_SUBTYPES` `EVENT_SUBTYPES` `RELATIONS` `RELATION_LABELS`
  - `tests.kg_support.kg_session()` 和 `make_article(session, **kwargs) -> IngestedArticle`

- [ ] **Step 1: Write the failing test**

`tests/test_knowledge_graph_schema.py`：

```python
from pathlib import Path

from services.knowledge_graph.config import load_knowledge_graph_config
from src.db.schema_parity import expected_orm_columns
from tests.kg_support import kg_session, make_article


def test_default_config_is_off_and_does_not_seed():
    cfg = load_knowledge_graph_config()
    assert cfg["enabled"] is False
    assert cfg["daily_extract_cap"] == 40
    assert cfg["max_pending"] == 100
    assert cfg["min_content_chars"] == 200
    assert cfg["min_alias_chars"] == 3
    assert cfg["seed_organizations"] == []
    assert cfg["embedding"]["dimensions"] == 1536
    assert cfg["embedding"]["candidate_cosine"] == 0.92


def test_tables_exist_and_article_is_unchanged():
    from sqlalchemy import inspect

    session = kg_session()
    article = make_article(session, title="苹果发布新模型", content_text="正文足够长。" * 30)
    session.commit()
    names = set(inspect(session.get_bind()).get_table_names())
    for table in (
        "kg_nodes",
        "kg_aliases",
        "kg_edges",
        "kg_edge_evidence",
        "kg_mentions",
        "kg_resolution_candidates",
        "kg_extraction_jobs",
    ):
        assert table in names
    assert "kg_story_links" not in names
    assert "kg_node_salience" not in names
    assert article.score_total is None
    assert article.story_id is None


def test_schema_parity_knows_kg_columns():
    expected = expected_orm_columns()
    assert "name_norm" in expected["kg_nodes"]
    assert "source_article_id" in expected["kg_nodes"]
    assert "proposed_name" in expected["kg_resolution_candidates"]


def test_existing_pipeline_modules_do_not_import_knowledge_graph():
    root = Path(__file__).resolve().parents[1]
    for rel in (
        "services/ingestion/score_service.py",
        "services/ingestion/media_pipeline.py",
        "services/ingestion/story_cluster.py",
        "services/copy_agent/drafts.py",
    ):
        assert "services.knowledge_graph" not in (root / rel).read_text(encoding="utf-8")
    kg = "".join(path.read_text(encoding="utf-8") for path in (root / "services/knowledge_graph").glob("*.py"))
    assert "article_scoring.yaml" not in kg
```

`tests/kg_support.py` 在这一步先写成会失败的空文件即可；Step 3 再填实现。先把测试文件写上。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_knowledge_graph_schema.py -v`

Expected: FAIL，`services.knowledge_graph` 或表不存在。

- [ ] **Step 3: Write minimal implementation**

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

`services/knowledge_graph/catalog.py` 导出规格里的 16 类、机构子类（含 `media`）、事件子类、15 种关系的合法端点，以及规格里的关系中文。`RELATIONS["employed_by"] == (("person",), ("organization",))`。`competes_with` 的两端用 `("*",)` 表示任意类型，落库时再检查同类型。

`services/knowledge_graph/config.py`：

```python
def load_knowledge_graph_config() -> dict:
    base = yaml.safe_load(BASE_PATH.read_text(encoding="utf-8")) or {}
    local = {}
    if LOCAL_PATH.is_file():
        local = yaml.safe_load(LOCAL_PATH.read_text(encoding="utf-8")) or {}
    merged = {**base, **local}
    merged["embedding"] = {**(base.get("embedding") or {}), **(local.get("embedding") or {})}
    merged["seed_organizations"] = list(local.get("seed_organizations", base.get("seed_organizations") or []))
    return merged
```

`BASE_PATH = Config.ROOT_DIR / "config" / "knowledge_graph.yaml"`。`LOCAL_PATH = Config.CONFIG_DIR / "knowledge_graph.local.yaml"`。

`src/db/models/knowledge_graph.py` 用与 `ingestion.py` 相同的 `String(32)` 主键和 `_uuid`。非事件活跃节点的唯一约束在应用层执行，不建部分索引。给 `kg_aliases.alias_norm` 和 `kg_extraction_jobs.article_id` 建普通唯一约束：`article_id` 唯一；`alias_norm` 先不设数据库唯一，避免 `merged` 节点搬迁时撞车，由 Task 2 的代码保证活跃节点之间不重复。

`KgExtractionJob.article_id` 使用 `unique=True`。`KgEdge.props_json` 默认 `"{}"`。

`src/db/engine.py` 的 `init_db` 和 `src/db/schema_parity.py` 的 `register_orm_models` 各增加一行 `import src.db.models.knowledge_graph`。

`tests/kg_support.py`：

```python
def kg_session():
    engine = create_engine("sqlite://")
    import src.db.models.ingestion  # noqa: F401
    import src.db.models.knowledge_graph  # noqa: F401
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def make_article(session, **kwargs):
    source = session.get(IngestionSource, "src")
    if source is None:
        source = IngestionSource(
            id="src", slug="src", display_name="src", adapter_class="test"
        )
        session.add(source)
        session.flush()
    article = IngestedArticle(
        source_id="src",
        canonical_url=kwargs.pop("canonical_url", "https://example.com/a"),
        title=kwargs.pop("title", "标题"),
        summary=kwargs.pop("summary", ""),
        content_text=kwargs.pop("content_text", "正文"),
        industry_id=kwargs.pop("industry_id", "tech/ai"),
        published_at=kwargs.pop("published_at", datetime(2026, 10, 17)),
    )
    session.add(article)
    session.flush()
    return article
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_knowledge_graph_schema.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add config/knowledge_graph.yaml src/db/models/knowledge_graph.py src/db/engine.py src/db/schema_parity.py services/knowledge_graph tests/kg_support.py tests/test_knowledge_graph_schema.py
git commit -m "feat: add dormant knowledge graph tables and config"
```

---

### Task 2: 精确解析

**Files:**
- Create: `services/knowledge_graph/normalize.py`
- Create: `services/knowledge_graph/store.py`
- Create: `tests/test_knowledge_graph_resolve.py`
- Test: `tests/kg_support.py`

**Interfaces:**
- Consumes: `normalize` 无。`store` 使用 `catalog`、`load_knowledge_graph_config`、`KgNode`、`KgAlias`、`KgResolutionCandidate`
- Produces:
  - `normalize_alias(value: str) -> str`
  - `resolve_entity(session, *, node_type: str, subtype: str, canonical_name: str, aliases: list[str], summary: str) -> str | None`

`resolve_entity` 返回节点 id。名称被冲突挡住、节点未创建时返回 `None`。

- [ ] **Step 1: Write the failing test**

```python
from services.knowledge_graph.normalize import normalize_alias
from services.knowledge_graph.store import resolve_entity
from src.db.models.knowledge_graph import KgAlias, KgNode, KgResolutionCandidate
from tests.kg_support import kg_session


def test_normalize_strips_company_suffix_and_case():
    assert normalize_alias("OpenAI Inc.") == "openai"
    assert normalize_alias("苹果公司") == "苹果"
    assert normalize_alias(" 阿里巴巴 ") == "阿里巴巴"


def test_short_alias_is_dropped_and_exact_name_reuses_node():
    session = kg_session()
    first = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="苹果公司",
        aliases=["苹果", "Apple Inc"],
        summary="",
    )
    session.commit()
    assert first is not None
    aliases = {row.alias_norm for row in session.query(KgAlias).all()}
    assert "苹果" not in aliases
    assert "apple" in aliases
    second = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="苹果",
        aliases=["Apple"],
        summary="",
    )
    assert second == first
    assert session.query(KgNode).filter_by(status="active").count() == 1


def test_different_subtype_does_not_reuse_and_records_conflict():
    session = kg_session()
    resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="OpenAI",
        aliases=[],
        summary="",
    )
    created = resolve_entity(
        session,
        node_type="organization",
        subtype="lab",
        canonical_name="OpenAI",
        aliases=[],
        summary="",
    )
    assert created is None
    assert session.query(KgNode).count() == 1
    candidate = session.query(KgResolutionCandidate).one()
    assert candidate.reason == "alias_conflict"
    assert candidate.right_node_id is None
    assert candidate.proposed_subtype == "lab"


def test_occupied_secondary_alias_is_not_attached():
    session = kg_session()
    org = resolve_entity(
        session,
        node_type="organization",
        subtype="company",
        canonical_name="苹果",
        aliases=[],
        summary="",
    )
    product = resolve_entity(
        session,
        node_type="product",
        subtype="",
        canonical_name="Apple Vision",
        aliases=["苹果"],
        summary="",
    )
    assert product is not None
    assert product != org
    norms = {row.alias_norm for row in session.query(KgAlias).filter_by(node_id=product)}
    assert "苹果" not in norms
    assert session.query(KgResolutionCandidate).filter_by(reason="alias_conflict").count() == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_knowledge_graph_resolve.py -v`

Expected: FAIL，`normalize_alias` 未定义。

- [ ] **Step 3: Write minimal implementation**

`normalize_alias`：NFKC，小写，去掉空白和 Unicode 标点，再去掉结尾的 `公司` `集团` `inc` `ltd` `llc` `corp`。空结果返回 `""`。

`resolve_entity` 按规格「解析一个非事件节点」的四步执行。规范名规范化后短于 `min_alias_chars` 时返回 `None`。类型或子类不在 `catalog` 里时返回 `None`。命中已有节点时只追加 `alias_norm` 尚未被任何活跃节点占用的别名。冲突写入 `KgResolutionCandidate(status="open", reason="alias_conflict", proposed_name=原始写法, proposed_type, proposed_subtype)`。同一 `left_node_id`、`proposed_name`、`reason` 已有 `open` 行时不重复插入。

`name_norm` 写入节点。显示名保留调用方传入的 `canonical_name`。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_knowledge_graph_resolve.py tests/test_knowledge_graph_schema.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/knowledge_graph/normalize.py services/knowledge_graph/store.py tests/test_knowledge_graph_resolve.py
git commit -m "feat: resolve knowledge graph names without automatic merges"
```

---

### Task 3: 开关和状态接口

**Files:**
- Create: `api/routes/knowledge_graph_routes.py`
- Create: `tests/test_knowledge_graph_api.py`
- Modify: `services/knowledge_graph/config.py`
- Modify: `web_server.py`

**Interfaces:**
- Consumes: `load_knowledge_graph_config`
- Produces:
  - `set_knowledge_graph_enabled(enabled: bool) -> dict`
  - `status_payload(session) -> dict`，键为 `enabled` `done_today` `daily_extract_cap` `pending` `failed` `pgvector`
  - `PUT /api/knowledge-graph/settings` 体 `{"enabled": bool}`
  - `GET /api/knowledge-graph/status`

- [ ] **Step 1: Write the failing test**

```python
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.knowledge_graph_routes import router
from services.knowledge_graph import config as kg_config
from services.knowledge_graph.config import set_knowledge_graph_enabled


def test_enable_writes_local_file_only(tmp_path, monkeypatch):
    base = tmp_path / "knowledge_graph.yaml"
    local = tmp_path / "knowledge_graph.local.yaml"
    base.write_text("enabled: false\nseed_organizations: []\nembedding:\n  dimensions: 1536\n  candidate_cosine: 0.92\n", encoding="utf-8")
    monkeypatch.setattr(kg_config, "BASE_PATH", base)
    monkeypatch.setattr(kg_config, "LOCAL_PATH", local)
    set_knowledge_graph_enabled(True)
    assert "enabled: true" in local.read_text(encoding="utf-8")
    assert "enabled: false" in base.read_text(encoding="utf-8")


def test_status_endpoint_reports_disabled(monkeypatch, tmp_path):
    base = tmp_path / "knowledge_graph.yaml"
    base.write_text(
        "enabled: false\ndaily_extract_cap: 40\nmax_pending: 100\nmin_content_chars: 200\nmin_alias_chars: 3\nseed_organizations: []\nembedding:\n  dimensions: 1536\n  candidate_cosine: 0.92\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(kg_config, "BASE_PATH", base)
    monkeypatch.setattr(kg_config, "LOCAL_PATH", tmp_path / "missing.yaml")
    app = FastAPI()
    app.include_router(router)
    res = TestClient(app).get("/api/knowledge-graph/status")
    assert res.status_code == 200
    body = res.json()
    assert body["enabled"] is False
    assert body["done_today"] == 0
    assert body["pending"] == 0
    assert body["pgvector"] is False
```

状态接口在没有数据库时仍要返回配置。测试不启动完整 `web_server`。路由内部用 `get_session_factory`；这一步若会话不可用，`done_today`、`pending`、`failed` 返回 0。Task 4 再把计数接到真实任务表。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_knowledge_graph_api.py -v`

Expected: FAIL，路由或 `set_knowledge_graph_enabled` 不存在。

- [ ] **Step 3: Write minimal implementation**

`set_knowledge_graph_enabled` 读取已有 local YAML，只更新 `enabled`，用 `yaml.safe_dump` 写回 `LOCAL_PATH`，并 `mkdir(parents=True)`。

`status_payload` 先返回配置值和 0。`pgvector` 调用 `src.db.postgres_extensions` 里现有的检测；检测函数若只接受 engine，就用 `get_engine()`，SQLite 或异常时为 false。不要在这个任务里安装扩展。

`web_server.py` 在其它 `include_router` 旁注册 `knowledge_graph_router`。

`PUT` 返回更新后的 `status_payload`。`enabled` 不是布尔时返回 400。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_knowledge_graph_api.py tests/test_knowledge_graph_schema.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/knowledge_graph/config.py api/routes/knowledge_graph_routes.py web_server.py tests/test_knowledge_graph_api.py
git commit -m "feat: add a default-off knowledge graph switch"
```

---

### Task 4: 抽取队列

**Files:**
- Create: `services/knowledge_graph/jobs.py`
- Modify: `tests/test_knowledge_graph_api.py`
- Test: `tests/kg_support.py`

**Interfaces:**
- Consumes: `load_knowledge_graph_config`、`make_article`、`KgExtractionJob`、`IngestedArticle`
- Produces:
  - `enqueue_backfill(session) -> dict`，键 `enqueued` `skipped_pending_full`
  - `enqueue_manual(session, article_id: str) -> dict`，键 `status` `job_id`
  - `status_payload(session)` 改为返回真实的 `done_today` `pending` `failed`

- [ ] **Step 1: Write the failing test**

追加到 `tests/test_knowledge_graph_api.py`：

```python
from datetime import datetime, timedelta

from services.knowledge_graph.jobs import enqueue_backfill, enqueue_manual
from src.db.models.ingestion import MediaGenerationJob
from src.db.models.knowledge_graph import KgExtractionJob
from tests.kg_support import kg_session, make_article


def test_backfill_skips_short_text_and_stops_at_pending_cap(monkeypatch):
    session = kg_session()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {"enabled": True, "max_pending": 1, "min_content_chars": 200, "daily_extract_cap": 40},
    )
    make_article(session, canonical_url="https://example.com/new", title="新", content_text="甲" * 200, published_at=datetime(2026, 10, 17))
    make_article(session, canonical_url="https://example.com/old", title="旧", content_text="乙" * 200, published_at=datetime(2026, 10, 16))
    make_article(session, canonical_url="https://example.com/short", title="短", content_text="太短", published_at=datetime(2026, 10, 18))
    result = enqueue_backfill(session)
    session.commit()
    assert result["enqueued"] == 1
    assert result["skipped_pending_full"] == 1
    jobs = session.query(KgExtractionJob).all()
    assert len(jobs) == 2
    assert {job.status for job in jobs} == {"pending", "skipped"}
    assert session.query(MediaGenerationJob).count() == 0


def test_disabled_backfill_creates_nothing(monkeypatch):
    session = kg_session()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {"enabled": False, "max_pending": 100, "min_content_chars": 200, "daily_extract_cap": 40},
    )
    make_article(session, content_text="甲" * 200)
    assert enqueue_backfill(session)["enqueued"] == 0
    assert session.query(KgExtractionJob).count() == 0


def test_manual_reset_of_done_job(monkeypatch):
    session = kg_session()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {"enabled": True, "max_pending": 100, "min_content_chars": 200, "daily_extract_cap": 40},
    )
    article = make_article(session, content_text="甲" * 200)
    first = enqueue_manual(session, article.id)
    job = session.get(KgExtractionJob, first["job_id"])
    job.status = "done"
    job.attempt = 2
    session.commit()
    again = enqueue_manual(session, article.id)
    session.refresh(job)
    assert again["job_id"] == job.id
    assert job.status == "pending"
    assert job.attempt == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_knowledge_graph_api.py::test_backfill_skips_short_text_and_stops_at_pending_cap -v`

Expected: FAIL，`enqueue_backfill` 未定义。

- [ ] **Step 3: Write minimal implementation**

`enqueue_backfill`：`enabled` 为 false 时返回 `{enqueued: 0, skipped_pending_full: 0}`。按 `published_at` 倒序、空发布时间排后，再按 `created_at` 倒序扫描还没有 `KgExtractionJob` 的文章。正文长度用 `len(content_text or "")`。短正文建 `skipped`，不占 `max_pending`。`pending` 达到上限后停止，剩余长文计入 `skipped_pending_full`，不插入行。`reason` 为 `backfill`。

`enqueue_manual`：文章不存在抛 `LookupError`。已有 `pending` 或 `running` 时返回该任务。已有 `done` 或 `failed` 时重置为 `pending`、`attempt=0`、清空 `last_error`。没有任务时新建 `reason="manual"`。短正文直接 `skipped`。`enabled` 为 false 时抛 `PermissionError`，路由把它变成 409。

`done_today` 统计 `status=="done"` 且 `finished_at` 落在 `Asia/Shanghai` 当天的行。`finished_at` 按现有库的 naive UTC 存储，比较时把上海零点转成 UTC。

把 `GET /status` 接到 `status_payload(session)`。`POST /api/knowledge-graph/backfill` 和 `POST /api/knowledge-graph/articles/{article_id}/extract` 调用上述函数。`PermissionError` 为 409，`LookupError` 为 404。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_knowledge_graph_api.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/knowledge_graph/jobs.py api/routes/knowledge_graph_routes.py tests/test_knowledge_graph_api.py
git commit -m "feat: queue knowledge graph extraction without touching articles"
```

---

### Task 5: 把模型 JSON 落成边

**Files:**
- Modify: `services/knowledge_graph/store.py`
- Create: `tests/test_knowledge_graph_extract.py`

**Interfaces:**
- Consumes: `resolve_entity`、`RELATIONS`、`KgEdge`、`KgEdgeEvidence`、`KgMention`
- Produces:
  - `input_text(title: str, summary: str, content: str) -> str`
  - `apply_extraction(session, article, payload: dict) -> dict`，键 `nodes` `accepted_edges` `proposed_edges` `dropped_edges`
  - `build_extract_prompt(title: str, summary: str, content: str) -> str`

- [ ] **Step 1: Write the failing test**

```python
from services.knowledge_graph.store import apply_extraction, input_text
from src.db.models.knowledge_graph import KgEdge, KgMention, KgNode
from tests.kg_support import kg_session, make_article


def _payload():
    return {
        "nodes": [
            {"temp_id": "n1", "node_type": "person", "subtype": "", "canonical_name": "蒂姆·库克", "aliases": ["Tim Cook"], "summary": ""},
            {"temp_id": "n2", "node_type": "organization", "subtype": "company", "canonical_name": "苹果", "aliases": [], "summary": ""},
            {"temp_id": "e1", "node_type": "event", "subtype": "personnel", "canonical_name": "库克任职", "aliases": [], "summary": ""},
        ],
        "edges": [
            {"src": "n1", "dst": "n2", "relation": "employed_by", "confidence": "high", "span": "库克担任苹果公司首席执行官", "props": {"role": "首席执行官"}},
            {"src": "e1", "dst": "n1", "relation": "involves", "confidence": "medium", "span": "库克担任苹果公司首席执行官", "props": {}},
            {"src": "n1", "dst": "n2", "relation": "acquired", "confidence": "high", "span": "模型编造的句子", "props": {}},
        ],
    }


def test_span_must_be_in_input_and_medium_stays_proposed():
    session = kg_session()
    article = make_article(session, title="任职", summary="", content_text="库克担任苹果公司首席执行官，并于今日确认。")
    result = apply_extraction(session, article, _payload())
    assert result["dropped_edges"] == 1
    assert result["accepted_edges"] == 1
    assert result["proposed_edges"] == 1
    employed = session.query(KgEdge).filter_by(relation="employed_by").one()
    assert employed.status == "accepted"
    assert employed.props_json.find("首席执行官") >= 0
    assert session.query(KgMention).count() == 3


def test_second_article_gets_its_own_event_and_does_not_overwrite_props():
    session = kg_session()
    first = make_article(session, canonical_url="https://example.com/1", content_text="库克担任苹果公司首席执行官")
    apply_extraction(session, first, _payload())
    second = make_article(session, canonical_url="https://example.com/2", content_text="库克担任苹果公司首席执行官")
    apply_extraction(session, second, _payload())
    events = session.query(KgNode).filter_by(node_type="event").all()
    assert len(events) == 2
    assert {event.source_article_id for event in events} == {first.id, second.id}
    edge = session.query(KgEdge).filter_by(relation="employed_by").one()
    assert edge.props_json.find("首席执行官") >= 0
    assert input_text("标题", "摘要", "甲" * 5000).count("甲") == 4000


def test_unknown_relation_is_dropped():
    session = kg_session()
    article = make_article(session, content_text="库克担任苹果公司首席执行官")
    payload = _payload()
    payload["edges"][0]["relation"] = "friends_with"
    result = apply_extraction(session, article, payload)
    assert session.query(KgEdge).filter_by(relation="friends_with").count() == 0
    assert result["dropped_edges"] >= 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_knowledge_graph_extract.py -v`

Expected: FAIL，`apply_extraction` 未定义。

- [ ] **Step 3: Write minimal implementation**

`input_text` 把标题、摘要、正文前 4000 字用换行接起来。`span` 必须是这个字符串的连续子串。

非事件节点调用 `resolve_entity`。事件在非事件节点都解析完之后创建：参与者是 `involves` 边的另一端；日期取这些边里最早的合法 `occurred_on`，否则用 `published_at` 的日期，再否则用 `datetime.now(ZoneInfo("Asia/Shanghai")).date()`。同一文章、同一子类、同一组参与者 ID、同一日期复用已有事件。`source_article_id` 必填。事件不调用 `resolve_entity`。

边的方向用 `RELATIONS` 检查。`competes_with` 还要求两端 `node_type` 相同，并按 id 排序后入库。`props_json` 只保留 `occurred_on` `amount` `currency` `quantity` `unit` `role`。已有同一去重键的边不更新 `props_json`，只补一条证据。证据同一边同一文章只一条。

每个成功解析出的节点写一条 `KgMention(method="extract", industry_id=article.industry_id)`。已有行不把 `extract` 改成别的值。

`build_extract_prompt` 把封闭类型、关系和 `input_text` 放进一段用户提示，要求只输出规格里的 JSON。提示词要写明：别名和 `span` 必须来自文末原文。

未知节点类型在解析时丢掉，不抛出。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_knowledge_graph_extract.py tests/test_knowledge_graph_resolve.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/knowledge_graph/store.py tests/test_knowledge_graph_extract.py
git commit -m "feat: store cited knowledge graph edges from extractor JSON"
```

---

### Task 6: 独立调度跑一条任务

**Files:**
- Modify: `services/knowledge_graph/jobs.py`
- Modify: `services/ingestion/worker.py`
- Create: `tests/test_knowledge_graph_tick.py`

**Interfaces:**
- Consumes: `apply_extraction`、`build_extract_prompt`、`input_text`、`KgExtractionJob`
- Produces:
  - `process_one_extraction(session, *, complete) -> dict`
  - `complete(prompt: str) -> str`
  - `production_extract_complete(prompt: str) -> str`
  - worker 方法 `_register_knowledge_graph_schedule` 和 `_tick_knowledge_graph`

- [ ] **Step 1: Write the failing test**

```python
import json
from pathlib import Path

from services.knowledge_graph.jobs import process_one_extraction
from src.db.models.knowledge_graph import KgExtractionJob, KgNode
from tests.kg_support import kg_session, make_article


def test_tick_uses_injected_complete_and_marks_done(monkeypatch):
    session = kg_session()
    article = make_article(session, content_text="库克担任苹果公司首席执行官")
    session.add(KgExtractionJob(article_id=article.id, reason="manual", status="pending"))
    session.commit()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {"enabled": True, "daily_extract_cap": 40, "max_pending": 100, "min_content_chars": 200, "min_alias_chars": 3},
    )

    def complete(prompt: str) -> str:
        assert "库克担任苹果公司首席执行官" in prompt
        return json.dumps({
            "nodes": [
                {"temp_id": "n1", "node_type": "person", "subtype": "", "canonical_name": "蒂姆·库克", "aliases": [], "summary": ""},
                {"temp_id": "n2", "node_type": "organization", "subtype": "company", "canonical_name": "苹果", "aliases": [], "summary": ""},
            ],
            "edges": [
                {"src": "n1", "dst": "n2", "relation": "employed_by", "confidence": "high", "span": "库克担任苹果公司首席执行官", "props": {"role": "首席执行官"}},
            ],
        }, ensure_ascii=False)

    result = process_one_extraction(session, complete=complete)
    session.commit()
    assert result["status"] == "done"
    assert session.query(KgNode).count() == 2
    assert session.get(KgExtractionJob, session.query(KgExtractionJob).one().id).attempt == 1


def test_invalid_json_retries_then_fails(monkeypatch):
    session = kg_session()
    article = make_article(session, content_text="甲" * 200)
    job = KgExtractionJob(article_id=article.id, reason="manual", status="pending", attempt=2)
    session.add(job)
    session.commit()
    monkeypatch.setattr(
        "services.knowledge_graph.jobs.load_knowledge_graph_config",
        lambda: {"enabled": True, "daily_extract_cap": 40, "max_pending": 100, "min_content_chars": 200, "min_alias_chars": 3},
    )
    result = process_one_extraction(session, complete=lambda prompt: "not-json")
    session.commit()
    assert result["status"] == "failed"
    assert job.attempt == 3


def test_poll_jobs_does_not_call_extraction():
    text = Path("services/ingestion/worker.py").read_text(encoding="utf-8")
    poll = text.split("def poll_jobs", 1)[1].split("\n    def ", 1)[0]
    assert "knowledge_graph" not in poll
    assert "process_one_extraction" not in poll
    assert "_register_knowledge_graph_schedule" in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_knowledge_graph_tick.py -v`

Expected: FAIL，`process_one_extraction` 未定义，或 worker 源码没有注册函数。

- [ ] **Step 3: Write minimal implementation**

`process_one_extraction`：开关关闭或当日 `done` 已达上限时返回 `{status: "idle"}`。取最早的 `pending`，改为 `running`，`attempt += 1`。用文章构造提示并调用 `complete`。`json.loads` 失败、结果不是对象、或 `nodes` 为空时：`attempt < 3` 则回到 `pending`，否则 `failed`，`last_error` 截断到 500 字。成功则 `apply_extraction`，状态 `done`，写 `finished_at`。任何异常同样按重试规则处理，不修改文章的 `score_total` 和 `story_id`。

`production_extract_complete` 使用 `services.content_generation_service._build_openai_client` 和 `utils.content_compliance._complete_json_text`。`messages` 只有一条 user。`temperature=0.1`，`max_tokens=4096`，`response_format={"type": "json_object"}`，请求 `timeout=60`，`task="kg_extract"`。测试不调用它。

`IngestionWorker._tick_knowledge_graph` 开自己的 session，调用 `process_one_extraction(session, complete=production_extract_complete)`，然后 `commit`。异常只记日志。

`_register_knowledge_graph_schedule` 用 `IntervalTrigger(seconds=30)` 注册 id 为 `knowledge_graph_tick` 的任务，`max_instances=1`，`replace_existing=True`。在 `start_embedded`、`start`、`refresh_schedules` 里紧挨 `_register_hot_radar_schedule()` 调用。`refresh_schedules` 清任务时把 `knowledge_graph_tick` 和 `hot_radar_refresh` 一起去掉再重新注册。不要把调用放进 `poll_jobs`。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_knowledge_graph_tick.py tests/test_knowledge_graph_extract.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/knowledge_graph/jobs.py services/ingestion/worker.py tests/test_knowledge_graph_tick.py
git commit -m "feat: run knowledge graph extraction on its own schedule"
```

---

### Task 7: 嵌入和重名候选

**Files:**
- Create: `services/knowledge_graph/embeddings.py`
- Create: `src/db/kg_schema.py`
- Modify: `services/knowledge_graph/jobs.py`
- Modify: `src/db/engine.py`
- Create: `tests/test_knowledge_graph_embeddings.py`

**Interfaces:**
- Consumes: `embed_texts(texts: list[str]) -> list[list[float]] | None`，`KgNode`，`KgResolutionCandidate`
- Produces:
  - `embedding_text(node, aliases: list[str]) -> str`
  - `cosine(left: list[float], right: list[float]) -> float`
  - `record_vector_candidates(session, node, vector: list[float], neighbors: list[tuple[str, list[float]]]) -> int`
  - `embed_pending_nodes(session, *, limit: int, embed) -> int`
  - `ensure_kg_embedding_table(engine) -> None`

- [ ] **Step 1: Write the failing test**

```python
from services.knowledge_graph.embeddings import cosine, record_vector_candidates
from services.knowledge_graph.store import resolve_entity
from src.db.models.knowledge_graph import KgNode, KgResolutionCandidate
from tests.kg_support import kg_session


def test_cosine_threshold_records_candidate_without_merge():
    session = kg_session()
    left = resolve_entity(session, node_type="organization", subtype="company", canonical_name="字节跳动", aliases=[], summary="")
    right = resolve_entity(session, node_type="organization", subtype="company", canonical_name="ByteDance", aliases=[], summary="")
    assert cosine([1.0, 0.0], [0.92, 0.3919]) >= 0.92
    count = record_vector_candidates(
        session,
        session.get(KgNode, right),
        [1.0, 0.0],
        [(left, [0.96, 0.28])],
    )
    session.commit()
    assert count == 1
    row = session.query(KgResolutionCandidate).one()
    assert row.reason == "near_duplicate"
    assert row.left_node_id == left
    assert row.right_node_id == right
    assert session.query(KgNode).filter_by(status="active").count() == 2


def test_low_cosine_and_events_do_not_record():
    session = kg_session()
    left = resolve_entity(session, node_type="product", subtype="", canonical_name="ChatGPT", aliases=[], summary="")
    right = resolve_entity(session, node_type="product", subtype="", canonical_name="Sora", aliases=[], summary="")
    assert record_vector_candidates(session, session.get(KgNode, right), [1.0, 0.0], [(left, [0.0, 1.0])]) == 0
    event = KgNode(node_type="event", subtype="release", canonical_name="发布", name_norm="发布", source_article_id="a", status="active")
    session.add(event)
    session.flush()
    assert record_vector_candidates(session, event, [1.0, 0.0], [(left, [1.0, 0.0])]) == 0
```

余弦用单位向量。`[1, 0]` 与 `[0.96, 0.28]` 的点积约为 0.96。阈值从配置读取，测试里 monkeypatch 成 0.92。上面的向量要在实现时先用函数算准：若 `cosine([1,0], [0.96, 0.28])` 因未归一化低于 0.92，测试改为传入已经归一化、点积为 0.96 和 0.97 的两组向量。0.97 那组也必须只产生候选，节点仍是两个 `active`。把这个断言加进第一个测试。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_knowledge_graph_embeddings.py -v`

Expected: FAIL，`record_vector_candidates` 未定义。

- [ ] **Step 3: Write minimal implementation**

`cosine` 对零向量返回 0。`record_vector_candidates` 只比较同 `node_type`、同 `subtype` 的活跃节点。事件直接返回 0。余弦大于等于 `candidate_cosine` 时写 `near_duplicate`，`proposed_name` 用对方规范名。不修改节点状态。已有同一对节点的 `open` 候选则不重复写。

`embedding_text` 拼接类型、子类、规范名、摘要和别名，用换行分隔。`embed_pending_nodes` 找出还没有嵌入记录的活跃非事件节点，最多 `limit` 个。`embed` 的签名与 `embed_texts` 相同。返回 `None`、空列表或维度不等于配置 `dimensions` 时跳过该节点。SQLite 不写向量表，只把得到的向量交给 `record_vector_candidates`；邻居向量由调用方传入。生产路径在 PostgreSQL 上把向量写入 `kg_node_embeddings`，再从表里读出同类型向量作为 neighbors。

`ensure_kg_embedding_table`：SQLite 直接返回。PostgreSQL 上用 `format_type` 读出当前维度，查询与 `search_embedding_column_dimensions` 相同，只把表名换成 `kg_node_embeddings`。表不存在或维度不同且表里还没有向量时，建这张表：

```sql
CREATE TABLE kg_node_embeddings (
    node_id VARCHAR(32) PRIMARY KEY,
    search_embedding vector(1536),
    embedding_model VARCHAR(128),
    updated_at TIMESTAMP
)
```

维度数字来自 `load_knowledge_graph_config()["embedding"]["dimensions"]`。然后：

```sql
CREATE INDEX IF NOT EXISTS ix_kg_node_embeddings_hnsw
ON kg_node_embeddings USING hnsw (search_embedding vector_cosine_ops)
```

已有向量且维度不一致时只记警告，不删表。pgvector 不可用时记警告并返回，不阻断启动。`init_db` 在 `ensure_image_search_columns` 之后调用它。

`process_one_extraction` 成功或 idle 之后调用 `embed_pending_nodes(session, limit=8, embed=embed_texts)`。测试 `process_one_extraction` 时 monkeypatch `embed_pending_nodes` 为返回 0 的函数，避免碰网络。把这个 monkeypatch 补进 Task 6 已有测试。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_knowledge_graph_embeddings.py tests/test_knowledge_graph_tick.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/knowledge_graph/embeddings.py services/knowledge_graph/jobs.py src/db/kg_schema.py src/db/engine.py tests/test_knowledge_graph_embeddings.py tests/test_knowledge_graph_tick.py
git commit -m "feat: record near-duplicate graph names without merging them"
```

---

### Task 8: 查询、合并和拒绝

**Files:**
- Create: `services/knowledge_graph/query.py`
- Modify: `services/knowledge_graph/store.py`
- Modify: `api/routes/knowledge_graph_routes.py`
- Modify: `tests/test_knowledge_graph_api.py`

**Interfaces:**
- Consumes: 已落库的节点、边、候选
- Produces:
  - `search_nodes(session, *, q: str, node_type: str | None, limit: int) -> list[dict]`
  - `get_node_detail(session, node_id: str) -> dict | None`
  - `neighbor_edges(session, node_id: str, *, include_proposed: bool) -> list[dict]`
  - `list_candidates(session, *, status: str) -> list[dict]`
  - `merge_nodes(session, node_id: str, into_id: str) -> str`
  - `reject_edge(session, edge_id: str) -> None`
  - `dismiss_candidate(session, candidate_id: str) -> None`
  - 对应 GET/POST 路由，路径与规格 API 表一致

- [ ] **Step 1: Write the failing test**

```python
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routes.knowledge_graph_routes import router
from services.knowledge_graph.store import apply_extraction, merge_nodes, resolve_entity
from src.db.models.knowledge_graph import KgEdge, KgNode
from tests.kg_support import kg_session, make_article


def test_merge_requires_same_subtype_and_moves_aliases():
    session = kg_session()
    keep = resolve_entity(session, node_type="organization", subtype="company", canonical_name="字节跳动", aliases=[], summary="")
    other = resolve_entity(session, node_type="organization", subtype="company", canonical_name="ByteDance", aliases=[], summary="")
    lab = resolve_entity(session, node_type="organization", subtype="lab", canonical_name="某实验室", aliases=[], summary="")
    try:
        merge_nodes(session, lab, keep)
        raised = False
    except ValueError:
        raised = True
    assert raised
    survivor = merge_nodes(session, other, keep)
    assert survivor == keep
    assert session.get(KgNode, other).status == "merged"
    assert session.get(KgNode, keep).status == "active"


def test_neighbors_hide_proposed_and_rejected():
    session = kg_session()
    article = make_article(session, content_text="库克担任苹果公司首席执行官")
    apply_extraction(session, article, {
        "nodes": [
            {"temp_id": "n1", "node_type": "person", "subtype": "", "canonical_name": "蒂姆·库克", "aliases": [], "summary": ""},
            {"temp_id": "n2", "node_type": "organization", "subtype": "company", "canonical_name": "苹果", "aliases": [], "summary": ""},
        ],
        "edges": [
            {"src": "n1", "dst": "n2", "relation": "employed_by", "confidence": "high", "span": "库克担任苹果公司首席执行官", "props": {"role": "首席执行官"}},
            {"src": "n1", "dst": "n2", "relation": "founded", "confidence": "low", "span": "库克担任苹果公司首席执行官", "props": {}},
        ],
    })
    person = session.query(KgNode).filter_by(node_type="person").one()
    from services.knowledge_graph.query import neighbor_edges
    shown = neighbor_edges(session, person.id, include_proposed=False)
    assert [row["relation"] for row in shown] == ["employed_by"]
    edge = session.query(KgEdge).filter_by(relation="employed_by").one()
    from services.knowledge_graph.store import reject_edge
    reject_edge(session, edge.id)
    assert neighbor_edges(session, person.id, include_proposed=False) == []


def test_routes_return_404_and_400(monkeypatch, tmp_path):
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    missing = client.get("/api/knowledge-graph/nodes/missing")
    assert missing.status_code == 404
    bad = client.post("/api/knowledge-graph/nodes/missing/merge", json={"into_id": "also-missing"})
    assert bad.status_code in (404, 400)
```

路由测试要使用 `kg_session` 替换路由里的 session 工厂，否则会连到开发库。在路由模块提供 `get_session()`，测试 monkeypatch 它，让每次请求返回同一个 `kg_session()`。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_knowledge_graph_api.py::test_merge_requires_same_subtype_and_moves_aliases -v`

Expected: FAIL，`merge_nodes` 未定义。

- [ ] **Step 3: Write minimal implementation**

`merge_nodes` 沿 `merged_into_id` 最多 5 次找到最终活跃节点。源节点和目标节点的 `node_type`、`subtype` 必须相同，且不能是同一个 id。否则抛 `ValueError`。搬迁别名时，若 `alias_norm` 已在保留节点上，删除被合并侧的重复别名。边的 `src_id` 和 `dst_id` 改到保留节点，然后按去重键折叠，证据并到保留边。源节点 `status="merged"`。相关 `open` 候选改为 `merged`。返回保留节点 id。

`reject_edge` 把边设为 `rejected`。不存在抛 `LookupError`。

`dismiss_candidate` 把候选设为 `dismissed`。

`search_nodes` 只返回 `active`。`q` 匹配 `canonical_name` 或别名的包含关系，最多 20。`neighbor_edges` 默认排除 `rejected` 和 `proposed`；`include_proposed=true` 时仍排除 `rejected`。每条边带关系中文、属性、`span`、文章 id 和标题。

路由：未知对象 404，`ValueError` 400。`GET /nodes/{id}/neighbors?include_proposed=false`。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_knowledge_graph_api.py tests/test_knowledge_graph_extract.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/knowledge_graph/query.py services/knowledge_graph/store.py api/routes/knowledge_graph_routes.py tests/test_knowledge_graph_api.py
git commit -m "feat: query and correct knowledge graph nodes from the API"
```

---

### Task 9: 浏览页和导航

**Files:**
- Create: `static/knowledge_graph.html`
- Create: `static/js/knowledge_graph.js`
- Modify: `api/routes/main_routes.py`
- Modify: `static/js/shared/app_nav.js`
- Modify: `static/js/shared/tab_session.js`
- Modify: `tests/js/tab_session.test.js`
- Create: `tests/test_knowledge_graph_page.py`

**Interfaces:**
- Consumes: Task 8 的 API
- Produces: `GET /knowledge-graph`，导航项「知识图谱」，`tab_session` 标签名「知识图谱」

- [ ] **Step 1: Write the failing test**

`tests/test_knowledge_graph_page.py`：

```python
from pathlib import Path

from fastapi.testclient import TestClient

from web_server import app

client = TestClient(app)
ROOT = Path(__file__).resolve().parents[1]


def test_knowledge_graph_page_and_nav():
    res = client.get("/knowledge-graph")
    assert res.status_code == 200
    text = res.text
    assert 'id="kg-status"' in text
    assert 'id="kg-enable"' in text
    assert 'id="kg-backfill"' in text
    assert 'id="kg-search"' in text
    assert 'id="kg-graph"' in text
    assert 'id="kg-candidates"' in text
    assert "/static/js/knowledge_graph.js" in text
    nav = (ROOT / "static/js/shared/app_nav.js").read_text(encoding="utf-8")
    library = nav.index("资讯库")
    graph = nav.index("知识图谱")
    assert library < graph
    labels = (ROOT / "static/js/shared/tab_session.js").read_text(encoding="utf-8")
    assert '"/knowledge-graph": "知识图谱"' in labels
    boot = (ROOT / "api/routes/main_routes.py").read_text(encoding="utf-8")
    assert "/knowledge-graph" in boot.split("ALLOW", 1)[1].split(";", 1)[0]
```

`tests/js/tab_session.test.js` 增加：

```javascript
assert(s.isShellPath("/knowledge-graph") === true, "knowledge graph is a shell path");
assert(s.labelFor("/knowledge-graph") === "知识图谱", "knowledge graph label");
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_knowledge_graph_page.py -v`

Expected: FAIL，`GET /knowledge-graph` 为 404。

- [ ] **Step 3: Write minimal implementation**

`main_routes.py` 增加：

```python
@router.get("/knowledge-graph", response_class=HTMLResponse)
async def knowledge_graph_page():
    return _read_static_html("knowledge_graph.html")
```

`_SHELL_BOOT` 的 `ALLOW` 对象加入 `"/knowledge-graph":1`。`tab_session.js` 的 `LABELS` 加入 `"/knowledge-graph": "知识图谱"`。`app_nav.js` 的「内容」组里，紧跟资讯库插入 `{ href: '/knowledge-graph', label: '知识图谱', icon: 'library' }`。

页面用现有 `app-nav-root` 和 `theme.js`。`knowledge_graph.js` 在加载时请求 `GET /api/knowledge-graph/status`。`enabled` 为 false 时显示「图谱未开启」，点击 `#kg-enable` 发送 `PUT /api/knowledge-graph/settings`，体为 `{"enabled": true}`，然后刷新状态。开启后：

- `#kg-backfill` 发送 `POST /api/knowledge-graph/backfill`。
- `#kg-search` 输入后请求 `GET /api/knowledge-graph/nodes?q=`。
- 点击结果请求节点详情和 `neighbors`，在 `#kg-graph` 里用 SVG 画中心节点和一跳邻居。点击邻居把该节点设为中心并重新请求。
- 边列表显示关系中文、属性和片段。文章标题的 `href` 为 `/ingestion-library?article_id=` 加文章 ID。
- `#kg-show-proposed` 勾选后给 neighbors 加 `include_proposed=true`。
- `#kg-candidates` 请求 `GET /api/knowledge-graph/candidates?status=open`。有 `right_node_id` 的候选提供合并按钮，调用 `POST /api/knowledge-graph/nodes/{right}/merge`，体 `{"into_id": left}`。每条候选提供忽略按钮，调用 dismiss。
- 节点页提供拒绝边按钮，调用 `POST /api/knowledge-graph/edges/{id}/reject`。

不引入新的前端框架。SVG 只画一跳。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_knowledge_graph_page.py tests/test_knowledge_graph_api.py -v`

然后：

Run: `node tests/js/tab_session.test.js`

Expected: pytest PASS，node 进程退出码 0。

- [ ] **Step 5: Commit**

```bash
git add static/knowledge_graph.html static/js/knowledge_graph.js static/js/shared/app_nav.js static/js/shared/tab_session.js api/routes/main_routes.py tests/test_knowledge_graph_page.py tests/js/tab_session.test.js
git commit -m "feat: add a page for browsing the knowledge graph"
```

---

## 规格覆盖

| 规格要求 | 任务 |
|----------|------|
| 表、默认关闭、不建系列和热度表 | Task 1 |
| 现有流程不引用图谱 | Task 1、Task 6 |
| 精确解析、短别名、冲突候选 | Task 2 |
| 本地开关和状态 | Task 3 |
| 回填、手工抽取、日上限和待处理上限 | Task 4 |
| 出处、事件按文章分开、属性不覆盖 | Task 5 |
| 独立 cron，不进 `poll_jobs` | Task 6 |
| 向量候选，不自动合并 | Task 7 |
| 搜索、一跳、合并、拒绝、候选 | Task 8 |
| 页面、导航、资讯库链接 | Task 9 |

## 自检

- 计划里的函数名在定义它的任务和后续任务中一致。
- 没有留下待定实现。Task 7 的余弦测试若未归一化向量达不到 0.92，按该任务写明的方式改用点积已达到 0.96 和 0.97 的单位向量，仍不合并节点。
- 选题加分、系列链接、口播简报、播放热度不在任何任务里。
