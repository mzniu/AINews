# 素材库传播判断入选 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 成片从素材库补图时，有传播判断就按判断入选，没有判断的旧图才用传播分地板。

**Architecture:** `library_admit_by_verdict` 只解析配置，缺键为真。`image_assets_query` 和 `knn_image_evaluations` 的参数默认关闭，自己不读 yaml。成片的向量主池、关键词主池、槽位关键词三处传入合并后的开关，用同一条谓词换掉 `relevance_score >= 地板`。浏览页和本文、同题池不传。

**Tech Stack:** SQLAlchemy、PostgreSQL `jsonb`（成片向量 SQL）、SQLite `json_extract`（关键词查询的自动测试）、现有 `select_video_flash_images`、`config/image_scoring.yaml`。

**Spec:** `docs/superpowers/specs/2026-10-18-library-verdict-gate-design.md`

## Global Constraints

- 本机成片库是 PostgreSQL。SQLite 只出现在自动测试把 `INGESTION_DATABASE_URL` 指到临时文件的时候。向量 SQL 只写 PostgreSQL，不要为了测试去改成 SQLite。
- 开关为真时，用这一条换掉 `relevance_score >= 地板`，两道不要同时上：`frame_verdict IS DISTINCT FROM 'weak_for_spread' AND (frame_verdict IN ('readable', 'fixable') OR relevance_score >= :min_score)`。
- 判断只读 `breakdown_json` 顶层 `frame_verdict`。不读表上的 `verdict` 列，不从 `frames` 现算，不用 `is_weak_for_spread` 取反。
- 「没有判断」只包括：列值 SQL NULL；合法 JSON 没有这个键；值为 JSON null；值为 `""`。列值是空串、空白或非法 JSON 时查询失败，这版不捕获，也不要写「非法 JSON 仍按分数入选」的测试。
- `knn_image_evaluations` 与 `image_assets_query` 的参数默认 `False`，不读 yaml。成片三处传入 `library_admit_by_verdict(sel_cfg)`，缺键为真。
- 谓词写在 `LIMIT` 之前。最近邻回退从谓词之后的命中里取最近 12 条，不再套分数地板。
- 浏览页 `min_score` 仍只比传播分。`list_assets_by_vector` 和路由 `_image_assets_query` 不传开关。
- 不改本文池、同题池、`pick_auto_selected`、`_evaluation_entry`、占比公式、选题档、动图加分、余弦、短语、冷却、MMR、同源张数上限、`library_sort_key`。
- 设置页不新增控件，不改「库内最低综合分」这几个字。`collectVideoSelection` 不发送 `library_admit_by_verdict`，`_VIDEO_SELECTION_UI_KEYS` 不收它。
- 不把 2026-10-18 的张数写成测试断言。
- 测试命令用 `python -m pytest`。提交信息用一行中文，说明为什么改。

---

### Task 1: 配置开关

**Files:**
- Modify: `services/ingestion/library_image_ranking.py`（`library_min_relevance_score` 后面）
- Modify: `config/image_scoring.yaml`（`video_selection` 上方注释，以及 `library_min_relevance_score` 附近）
- Test: `tests/test_library_verdict_gate.py`

**Interfaces:**
- Consumes: 无
- Produces: `library_admit_by_verdict(sel_cfg: dict) -> bool`。缺键返回 `True`。键存在时返回 `bool(值)`。YAML 的 `false` 是布尔，不是字符串。

- [x] **Step 1: Write the failing test**

创建 `tests/test_library_verdict_gate.py`：

```python
from pathlib import Path

from services.ingestion.library_image_ranking import library_admit_by_verdict


def test_library_admit_by_verdict_defaults_true_when_key_missing():
    assert library_admit_by_verdict({}) is True
    assert library_admit_by_verdict({"library_min_relevance_score": 60}) is True


def test_library_admit_by_verdict_respects_explicit_false():
    assert library_admit_by_verdict({"library_admit_by_verdict": False}) is False
    assert library_admit_by_verdict({"library_admit_by_verdict": True}) is True


def test_repo_yaml_turns_library_verdict_gate_on():
    text = Path("config/image_scoring.yaml").read_text(encoding="utf-8")
    assert "library_admit_by_verdict: true" in text
    assert "仅作展示参考，不参与自动选图" not in text
    assert "文章内自动勾选仍可在优先档不够时用它补张数" in text
```

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_library_verdict_gate.py -v`

Expected: FAIL。`library_admit_by_verdict` 尚未定义，yaml 里还没有这个键。

- [x] **Step 3: Write minimal implementation**

在 `services/ingestion/library_image_ranking.py` 的 `library_min_relevance_score` 后面加上：

```python
def library_admit_by_verdict(sel_cfg: dict[str, Any]) -> bool:
    """Missing key means on. Query functions do not call this; video selection does."""
    if "library_admit_by_verdict" not in sel_cfg:
        return True
    return bool(sel_cfg.get("library_admit_by_verdict"))
```

把 `config/image_scoring.yaml` 里这一行：

```yaml
# 传播判定「不适合硬发」(weak_for_spread) 仅作展示参考，不参与自动选图。
```

换成：

```yaml
# 素材库 tier：有传播判断时，不适合硬发不入选。文章内自动勾选仍可在优先档不够时用它补张数。
```

在 `library_min_relevance_score: 60` 下面加上：

```yaml
  library_admit_by_verdict: true
```

不要把这个键放进 `_VIDEO_SELECTION_UI_KEYS`。

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_library_verdict_gate.py -v`

Expected: PASS。3 passed。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/library_image_ranking.py config/image_scoring.yaml tests/test_library_verdict_gate.py
git commit -m "素材库入选默认按传播判断放行，缺配置时视为打开。"
```

---

### Task 2: 关键词查询谓词

**Files:**
- Modify: `services/ingestion/image_asset_query.py`
- Test: `tests/test_library_verdict_gate.py`

**Interfaces:**
- Consumes: 无（这个函数不调用 `library_admit_by_verdict`）
- Produces:
  - `frame_verdict_expr(dialect_name: str)`：`postgresql` 用 `breakdown_json::jsonb ->> frame_verdict`；其它方言用 `json_extract(breakdown_json, '$.frame_verdict')`
  - `image_assets_query(..., min_score: float | None = None, admit_by_verdict: bool = False)`
  - `admit_by_verdict=True` 且 `min_score is None` 时抛 `ValueError("admit_by_verdict requires min_score")`
  - 开关为真时用谓词替换分数比较。开关为假时仍是 `relevance_score >= min_score`

- [x] **Step 1: Write the failing test**

在 `tests/test_library_verdict_gate.py` 追加。用临时 SQLite，不要连本机 PostgreSQL。

```python
import json
from datetime import datetime

import pytest
from sqlalchemy.dialects import postgresql, sqlite

from services.ingestion.image_asset_query import frame_verdict_expr, image_assets_query
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle, IngestionSource
from src.utils.paths import get_data_dir


@pytest.fixture
def gate_db(tmp_path, monkeypatch):
    db_path = tmp_path / "gate.db"
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("INGESTION_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("AINEWS_DATA_DIR", str(data_dir))
    get_data_dir.cache_clear()
    init_db()
    session = get_session_factory()()
    session.add(IngestionSource(id="src1", slug="src1", display_name="Test", adapter_class="noop"))
    session.flush()
    session.add(
        IngestedArticle(
            id="art_lib",
            source_id="src1",
            canonical_url="https://example.com/lib",
            title="英伟达配图",
            industry_id="tech/ai",
        )
    )
    session.commit()
    yield session
    session.close()
    get_data_dir.cache_clear()


def _add_eval(session, eval_id, score, breakdown):
    session.add(
        ImageRelevanceEvaluation(
            id=eval_id,
            article_id="art_lib",
            source_type="article_image",
            source_id=eval_id,
            original_url=f"https://cdn.example/{eval_id}.jpg",
            local_path=f"data/ingested/{eval_id}.jpg",
            relevance_score=score,
            relevance_grade="A",
            relevance_rank=1,
            breakdown_json=None if breakdown is None else json.dumps(breakdown),
            scorer_version="2.0",
            scored_at=datetime.utcnow(),
        )
    )
    session.commit()


def _ids(session, **kwargs):
    rows = image_assets_query(session, industry_id="tech/ai", grade="A", **kwargs).all()
    return {row[0].id for row in rows}


def test_frame_verdict_expr_uses_jsonb_only_for_postgresql():
    pg_sql = str(frame_verdict_expr("postgresql").compile(dialect=postgresql.dialect()))
    sqlite_sql = str(frame_verdict_expr("sqlite").compile(dialect=sqlite.dialect()))
    assert "frame_verdict" in pg_sql
    assert "json_extract" not in pg_sql
    assert "json_extract" in sqlite_sql


def test_verdict_gate_admits_fixable_and_keeps_score_floor_for_missing(gate_db):
    _add_eval(gate_db, "fixable_low", 40, {"frame_verdict": "fixable"})
    _add_eval(gate_db, "readable_low", 40, {"frame_verdict": "readable"})
    _add_eval(gate_db, "weak_high", 80, {"frame_verdict": "weak_for_spread"})
    _add_eval(gate_db, "null_low", 40, None)
    _add_eval(gate_db, "null_high", 80, None)
    _add_eval(gate_db, "empty_obj_high", 80, {})
    _add_eval(gate_db, "blank_verdict_high", 80, {"frame_verdict": ""})
    _add_eval(gate_db, "blank_verdict_low", 40, {"frame_verdict": ""})
    _add_eval(gate_db, "json_null_high", 80, {"frame_verdict": None})
    _add_eval(gate_db, "json_null_low", 40, {"frame_verdict": None})
    _add_eval(gate_db, "other_high", 80, {"frame_verdict": "other"})
    _add_eval(gate_db, "other_low", 40, {"frame_verdict": "other"})
    found = _ids(gate_db, min_score=60, admit_by_verdict=True)
    assert found == {
        "fixable_low",
        "readable_low",
        "null_high",
        "empty_obj_high",
        "blank_verdict_high",
        "json_null_high",
        "other_high",
    }


def test_score_floor_returns_when_verdict_gate_is_off(gate_db):
    _add_eval(gate_db, "weak_high", 80, {"frame_verdict": "weak_for_spread"})
    _add_eval(gate_db, "fixable_low", 40, {"frame_verdict": "fixable"})
    found = _ids(gate_db, min_score=60, admit_by_verdict=False)
    assert found == {"weak_high"}


def test_admit_by_verdict_requires_min_score():
    with pytest.raises(ValueError, match="admit_by_verdict requires min_score"):
        image_assets_query(None, industry_id="tech/ai", admit_by_verdict=True)
```

`image_assets_query(None, ...)` 会在读 dialect 之前就因为 `min_score is None` 抛错。实现时先检查参数，再碰 `db`。

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_library_verdict_gate.py::test_verdict_gate_admits_fixable_and_keeps_score_floor_for_missing -v`

Expected: FAIL。`image_assets_query` 不接受 `admit_by_verdict`，或仍然按分数把 40 分的可修图滤掉。

- [x] **Step 3: Write minimal implementation**

`services/ingestion/image_asset_query.py` 全文改成这样（保留文件顶部的模块说明）：

```python
"""Shared query builder for配图素材库 (image-assets API and video library tier)."""
from __future__ import annotations

from sqlalchemy import cast, func, or_
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Query, Session

from services.industry.query_filter import apply_active_industry_filter, resolve_list_industry_id
from src.db.models.ingestion import ImageRelevanceEvaluation, IngestedArticle


def frame_verdict_expr(dialect_name: str):
    """Top-level breakdown_json.frame_verdict. PostgreSQL uses jsonb; other dialects use json_extract."""
    if dialect_name == "postgresql":
        return cast(ImageRelevanceEvaluation.breakdown_json, JSONB)["frame_verdict"].as_string()
    return func.json_extract(ImageRelevanceEvaluation.breakdown_json, "$.frame_verdict")


def image_assets_query(
    db: Session,
    *,
    industry_id: str | None,
    q: str | None = None,
    grade: str | None = None,
    article_id: str | None = None,
    min_score: float | None = None,
    exclude_article_id: str | None = None,
    search_in_url: bool = True,
    admit_by_verdict: bool = False,
) -> Query:
    if admit_by_verdict and min_score is None:
        raise ValueError("admit_by_verdict requires min_score")
    query = db.query(ImageRelevanceEvaluation, IngestedArticle.title).join(
        IngestedArticle,
        ImageRelevanceEvaluation.article_id == IngestedArticle.id,
    )
    query = apply_active_industry_filter(
        query,
        IngestedArticle,
        resolve_list_industry_id(industry_id),
    )
    if article_id:
        query = query.filter(ImageRelevanceEvaluation.article_id == article_id)
    if exclude_article_id:
        query = query.filter(ImageRelevanceEvaluation.article_id != exclude_article_id)
    if grade:
        query = query.filter(ImageRelevanceEvaluation.relevance_grade == grade.upper())
    if admit_by_verdict:
        verdict = frame_verdict_expr(db.get_bind().dialect.name)
        query = query.filter(
            verdict.is_distinct_from("weak_for_spread"),
            or_(
                verdict.in_(("readable", "fixable")),
                ImageRelevanceEvaluation.relevance_score >= float(min_score),
            ),
        )
    elif min_score is not None:
        query = query.filter(ImageRelevanceEvaluation.relevance_score >= min_score)
    if q:
        like = f"%{q.strip()}%"
        text_filters = [
            IngestedArticle.title.like(like),
            ImageRelevanceEvaluation.caption.like(like),
            ImageRelevanceEvaluation.content_description.like(like),
            ImageRelevanceEvaluation.verdict.like(like),
        ]
        if search_in_url:
            text_filters.append(ImageRelevanceEvaluation.original_url.like(like))
        query = query.filter(or_(*text_filters))
    return query
```

不要在这里读 yaml。不要捕获 JSON 解析错误。

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_library_verdict_gate.py tests/test_image_asset_library.py -v`

Expected: PASS。浏览页现有测试不传 `admit_by_verdict`，分数过滤保持原样。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/image_asset_query.py tests/test_library_verdict_gate.py
git commit -m "关键词查库在打开开关时用传播判断换掉传播分地板。"
```

---

### Task 3: 向量 SQL 谓词

**Files:**
- Modify: `services/ingestion/image_search/index.py`（`knn_image_evaluations` 的参数和 `optional_filters`）
- Test: `tests/test_image_search_text.py`

**Interfaces:**
- Consumes: 无
- Produces: `knn_image_evaluations(..., min_relevance_score: float | None = None, admit_by_verdict: bool = False)`
  - 默认 `False`：仍是 `AND e.relevance_score >= :min_score`，SQL 里没有 `frame_verdict`
  - `True`：PostgreSQL 文本谓词放在 `LIMIT` 之前，替换分数比较，不调用 `frame_verdict_expr`
  - `True` 且 `min_relevance_score is None`：在拼 SQL 之前抛 `ValueError("admit_by_verdict requires min_score")`
  - 能力不是 pgvector 时仍直接返回 `[]`，不执行 SQL

- [x] **Step 1: Write the failing test**

在 `tests/test_image_search_text.py` 追加。沿用该文件里已有的 `_Session` 捕获方式，把捕获类留在测试函数里，避免和现有测试耦合。

```python
def _capture_knn(monkeypatch, **kwargs):
    from services.ingestion.image_search import index as idx

    captured: dict = {}

    class _Result:
        def mappings(self):
            return self

        def all(self):
            return []

    class _Session:
        def execute(self, sql, params=None):
            captured["sql"] = str(sql)
            captured["params"] = dict(params or {})
            return _Result()

    monkeypatch.setattr(idx, "get_image_search_capability", lambda: "pgvector")
    idx.knn_image_evaluations(
        _Session(),
        [0.1] * 8,
        industry_id="tech/ai",
        grade="A",
        exclude_article_id=None,
        **kwargs,
    )
    return captured


def test_knn_default_keeps_score_floor_without_verdict(monkeypatch):
    captured = _capture_knn(monkeypatch, min_relevance_score=60)
    sql = captured["sql"]
    assert "frame_verdict" not in sql
    assert "e.relevance_score >= :min_score" in sql
    assert captured["params"]["min_score"] == 60


def test_knn_verdict_gate_replaces_score_floor_before_limit(monkeypatch):
    captured = _capture_knn(monkeypatch, min_relevance_score=60, admit_by_verdict=True)
    sql = captured["sql"]
    assert "breakdown_json::jsonb->>'frame_verdict'" in sql
    assert "IS DISTINCT FROM 'weak_for_spread'" in sql
    assert "IN ('readable', 'fixable')" in sql
    assert "e.relevance_score >= :min_score" in sql
    assert sql.index("frame_verdict") < sql.index("LIMIT")
    assert captured["params"]["min_score"] == 60


def test_knn_admit_by_verdict_requires_min_score(monkeypatch):
    from services.ingestion.image_search import index as idx

    monkeypatch.setattr(idx, "get_image_search_capability", lambda: "pgvector")
    with pytest.raises(ValueError, match="admit_by_verdict requires min_score"):
        idx.knn_image_evaluations(
            object(),
            [0.1] * 8,
            industry_id="tech/ai",
            grade="A",
            exclude_article_id=None,
            admit_by_verdict=True,
        )
```

文件顶部加上 `import pytest`。现有 `test_knn_image_evaluations_uses_typed_filters_not_null_or` 不改，它不传 `admit_by_verdict`，完成后仍须通过。

- [x] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_image_search_text.py::test_knn_verdict_gate_replaces_score_floor_before_limit -v`

Expected: FAIL。`knn_image_evaluations` 不接受 `admit_by_verdict`。

- [x] **Step 3: Write minimal implementation**

在 `knn_image_evaluations` 的签名末尾加上 `admit_by_verdict: bool = False`。把现在的分数过滤换成：

```python
    if admit_by_verdict and min_relevance_score is None:
        raise ValueError("admit_by_verdict requires min_score")
    if exclude_article_id:
        optional_filters += "          AND e.article_id != :exclude_id\n"
        params["exclude_id"] = exclude_article_id
    if admit_by_verdict:
        optional_filters += (
            "          AND (e.breakdown_json::jsonb->>'frame_verdict') IS DISTINCT FROM 'weak_for_spread'\n"
            "          AND (\n"
            "            (e.breakdown_json::jsonb->>'frame_verdict') IN ('readable', 'fixable')\n"
            "            OR e.relevance_score >= :min_score\n"
            "          )\n"
        )
        params["min_score"] = min_relevance_score
    elif min_relevance_score is not None:
        optional_filters += "          AND e.relevance_score >= :min_score\n"
        params["min_score"] = min_relevance_score
```

`LIMIT :lim` 留在 `optional_filters` 之后，不要把谓词移到 Python。不要调用 `frame_verdict_expr`。不要加 `json_valid` 或数据库函数。

- [x] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_image_search_text.py -v`

Expected: PASS。包含原来的 `test_knn_image_evaluations_uses_typed_filters_not_null_or`。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/image_search/index.py tests/test_image_search_text.py
git commit -m "向量召回在打开开关时于 LIMIT 前按传播判断过滤。"
```

---

### Task 4: 接到成片素材库的三处调用

**Files:**
- Modify: `services/ingestion/video_image_selection.py`
- Test: `tests/test_video_image_selection.py`
- Test: `tests/test_library_verdict_gate.py`（最近邻回退用假 KNN，放这里，避免把 pgvector 假对象塞进选图大文件）

**Interfaces:**
- Consumes:
  - `library_admit_by_verdict(sel_cfg) -> bool`
  - `library_min_relevance_score(sel_cfg) -> float`
  - `image_assets_query(..., admit_by_verdict=...)`
  - `knn_image_evaluations(..., admit_by_verdict=...)`
- Produces:
  - `_library_grade_pool_vector`、`_library_grade_pool` 的关键词查询、`_first_library_for_query` 的关键词查询都传入开关和地板
  - `select_video_flash_images` 在 `library_trace["admit_by_verdict"]` 写一次布尔值，没有 pgvector 时也写
  - 最近邻回退不新增分数过滤

- [x] **Step 1: Write the failing tests**

在 `tests/test_video_image_selection.py` 末尾追加。`selection_db` 已把库指到临时 SQLite，并有 `art_main`、`art_lib`。

```python
def test_keyword_window_keeps_low_score_fixable_behind_weak_rows(selection_db, monkeypatch):
    from PIL import Image

    from services.ingestion.video_image_selection import _library_grade_pool
    from src.utils.paths import get_data_dir

    monkeypatch.setattr(
        "services.ingestion.video_image_selection._library_grade_pool_vector",
        lambda *args, **kwargs: [],
    )
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._library_search_phrases",
        lambda _art: ["英伟达"],
    )
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {
            "library_admit_by_verdict": True,
            "library_min_relevance_score": 60,
            "library_phrase_required": False,
            "library_sort_mode": "relevance_first",
        },
    )
    data_dir = get_data_dir()
    for index in range(24):
        eval_id = f"weak_{index}"
        rel = f"ingested/src1/art_lib/{eval_id}.jpg"
        path = data_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64), color="red").save(path)
        selection_db.add(
            IngestedArticle(
                id=f"art_{eval_id}",
                source_id="src1",
                canonical_url=f"https://example.com/{eval_id}",
                title=f"英伟达配图 {eval_id}",
                industry_id="tech/ai",
            )
        )
        selection_db.flush()
        selection_db.add(
            ImageRelevanceEvaluation(
                id=eval_id,
                article_id=f"art_{eval_id}",
                source_type="article_image",
                source_id=eval_id,
                original_url=f"https://cdn.example/{eval_id}.jpg",
                local_path=f"data/{rel}",
                relevance_score=90,
                relevance_grade="A",
                breakdown_json=json.dumps({"frame_verdict": "weak_for_spread"}),
                scorer_version="2.0",
                scored_at=datetime.utcnow(),
            )
        )
    rel = "ingested/src1/art_lib/fixable_low.jpg"
    path = data_dir / rel
    Image.new("RGB", (64, 64), color="green").save(path)
    selection_db.add(
        IngestedArticle(
            id="art_fixable_low",
            source_id="src1",
            canonical_url="https://example.com/fixable-low",
            title="英伟达配图 fixable",
            industry_id="tech/ai",
        )
    )
    selection_db.flush()
    selection_db.add(
        ImageRelevanceEvaluation(
            id="fixable_low",
            article_id="art_fixable_low",
            source_type="article_image",
            source_id="fixable_low",
            original_url="https://cdn.example/fixable_low.jpg",
            local_path=f"data/{rel}",
            relevance_score=40,
            relevance_grade="A",
            breakdown_json=json.dumps({"frame_verdict": "fixable"}),
            scorer_version="2.0",
            scored_at=datetime.utcnow(),
        )
    )
    selection_db.commit()
    article = selection_db.get(IngestedArticle, "art_main")
    pooled = _library_grade_pool(selection_db, article, "A", industry_id="tech/ai", limit=24)
    assert any(item.get("evaluation_id") == "fixable_low" for item in pooled)
    assert all(item.get("evaluation_id") != "weak_0" for item in pooled)


def test_slot_keyword_passes_verdict_gate(selection_db, monkeypatch):
    from services.ingestion.image_asset_query import image_assets_query as real_query
    from services.ingestion.video_image_selection import _first_library_for_query

    seen: dict = {}

    def capture(session, **kwargs):
        seen.update(kwargs)
        return real_query(session, **kwargs)

    monkeypatch.setattr(
        "services.ingestion.video_image_selection._library_grade_pool_vector",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr("services.ingestion.video_image_selection.image_assets_query", capture)
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {"library_admit_by_verdict": True, "library_min_relevance_score": 60},
    )
    article = selection_db.get(IngestedArticle, "art_main")
    _first_library_for_query(
        selection_db,
        article,
        "英伟达",
        "A",
        seen_urls=set(),
        industry_id="tech/ai",
    )
    assert seen["admit_by_verdict"] is True
    assert seen["min_score"] == 60


def test_library_trace_records_admit_by_verdict_without_pgvector(selection_db, monkeypatch):
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {"include_asset_library": True, "library_phrase_required": False},
    )
    article = selection_db.get(IngestedArticle, "art_main")
    result = select_video_flash_images(
        selection_db,
        article,
        max_count=2,
        min_count=1,
        include_story_images=False,
    )
    trace = result.stats.get("library_trace") or {}
    assert trace.get("admit_by_verdict") is True

    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {
            "include_asset_library": True,
            "library_admit_by_verdict": False,
            "library_phrase_required": False,
        },
    )
    closed = select_video_flash_images(
        selection_db,
        article,
        max_count=2,
        min_count=1,
        include_story_images=False,
    )
    assert (closed.stats.get("library_trace") or {}).get("admit_by_verdict") is False
```

四个测试都写在 `tests/test_video_image_selection.py` 末尾，这样能用已有的 `selection_db`。不要在 `tests/test_library_verdict_gate.py` 再定义一份。最近邻这条用假 KNN：返回一张 40 分、余弦距离 0.9 的可修图。0.9 大于 `1 - 0.58`，会走进最近邻回退。断言这张图仍在池里，并且调用 KNN 时传了 `admit_by_verdict=True`。

```python
def test_nearest_fallback_keeps_fixable_below_score_floor(selection_db, monkeypatch):
    from PIL import Image

    from services.ingestion.image_search.index import ImageSearchHit
    from services.ingestion.video_image_selection import _library_grade_pool_vector
    from src.utils.paths import get_data_dir

    rel = "ingested/src1/art_lib/near_fixable.jpg"
    path = get_data_dir() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), color="blue").save(path)
    selection_db.add(
        ImageRelevanceEvaluation(
            id="near_fixable",
            article_id="art_lib",
            source_type="article_image",
            source_id="l1",
            original_url="https://cdn.example/near-fixable.jpg",
            local_path=f"data/{rel}",
            relevance_score=40,
            relevance_grade="A",
            breakdown_json=json.dumps({"frame_verdict": "fixable"}),
            scorer_version="2.0",
            scored_at=datetime.utcnow(),
        )
    )
    selection_db.commit()
    captured: dict = {}

    def fake_knn(*args, **kwargs):
        captured.update(kwargs)
        return [
            ImageSearchHit(
                eval_id="near_fixable",
                cosine_distance=0.9,
                relevance_score=40,
                source_article_title="英伟达配图",
            )
        ]

    monkeypatch.setattr(
        "services.ingestion.image_search.index.knn_image_evaluations",
        fake_knn,
    )
    monkeypatch.setattr(
        "services.ingestion.embedding_service.embed_query",
        lambda _text: [0.1, 0.2],
    )
    monkeypatch.setattr(
        "services.ingestion.image_search.capability.get_image_search_capability",
        lambda: "pgvector",
    )
    monkeypatch.setattr(
        "services.ingestion.video_image_selection._video_selection_cfg",
        lambda: {
            "library_admit_by_verdict": True,
            "library_min_relevance_score": 60,
            "library_min_cosine": 0.58,
            "library_phrase_required": False,
        },
    )
    article = selection_db.get(IngestedArticle, "art_main")
    pooled = _library_grade_pool_vector(
        selection_db,
        article,
        "A",
        industry_id="tech/ai",
        limit=12,
    )
    assert captured["admit_by_verdict"] is True
    assert captured["min_relevance_score"] == 60
    assert pooled is not None
    assert any(item.get("evaluation_id") == "near_fixable" for item in pooled)
```

- [x] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_video_image_selection.py::test_keyword_window_keeps_low_score_fixable_behind_weak_rows tests/test_video_image_selection.py::test_slot_keyword_passes_verdict_gate tests/test_video_image_selection.py::test_library_trace_records_admit_by_verdict_without_pgvector tests/test_video_image_selection.py::test_nearest_fallback_keeps_fixable_below_score_floor -v`

Expected: FAIL。调用还没传 `admit_by_verdict`，窗口仍被 90 分的不适合硬发占满；`library_trace` 里没有 `admit_by_verdict`。

- [x] **Step 3: Write minimal implementation**

在 `services/ingestion/video_image_selection.py` 的 `library_image_ranking` 导入里加上 `library_admit_by_verdict`。

`_library_grade_pool_vector` 里，算出 `min_score` 之后：

```python
    admit = library_admit_by_verdict(sel_cfg)
    hits = knn_image_evaluations(
        session,
        query_vec,
        industry_id=industry_id,
        grade=grade,
        exclude_article_id=article.id,
        limit=knn_limit,
        min_relevance_score=min_score,
        admit_by_verdict=admit,
    )
```

`chosen = sorted(hits, ...)[:_VECTOR_NEAREST_FALLBACK]` 这段不要再按 `relevance_score` 过滤。

`_library_grade_pool` 的关键词循环里，`image_assets_query(...)` 加上：

```python
            min_score=min_score,
            admit_by_verdict=library_admit_by_verdict(sel_cfg),
```

`sel_cfg` 在这个函数里已经通过 `_video_selection_cfg()` 取过。不要在 `image_assets_query` 外面再滤一次 `weak_for_spread`。

`_first_library_for_query` 的关键词 `image_assets_query(...)` 同样加上 `admit_by_verdict=library_admit_by_verdict(sel_cfg)`。它的向量分支走 `_library_grade_pool_vector`，那里已经会传。

`select_video_flash_images` 里把：

```python
    library_trace: dict[str, Any] = {}
```

换成：

```python
    library_trace: dict[str, Any] = {
        "admit_by_verdict": library_admit_by_verdict(sel_cfg),
    }
```

`sel_cfg = _video_selection_cfg()` 已经在这行之前。不要放进 `_evaluation_entry`。不要改 `_own_grade_pool`、`_story_grade_pool`、`sort_library_pool`。

- [x] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_video_image_selection.py tests/test_library_verdict_gate.py -v`

Expected: PASS。其中 `test_selection_includes_weak_for_spread_when_ab_graded` 仍然通过：本文池在优先档不够时还能用到不适合硬发。

- [x] **Step 5: Commit**

```powershell
git add services/ingestion/video_image_selection.py tests/test_video_image_selection.py
git commit -m "成片素材库三处调用按传播判断入选，并在 trace 里记下开关。"
```

---

### Task 5: 设置说明与浏览页保持分数地板

**Files:**
- Modify: `static/settings.html`（`videoLibraryMinScore` 输入框后面）
- Modify: 不改 `static/js/settings_image_scoring.js` 的 `collectVideoSelection` 字段列表。测试要锁住它没被改。
- Modify: 不改 `services/ingestion/image_scoring_settings.py` 的 `_VIDEO_SELECTION_UI_KEYS`。
- Test: `tests/test_library_verdict_gate.py`
- Test: `tests/test_image_scoring_settings.py`
- Test: `tests/test_image_asset_library.py`

**Interfaces:**
- Consumes: Task 2 的 `image_assets_query` 默认 `admit_by_verdict=False`
- Produces: 设置页一句说明。保存其它视频项时，本地 yaml 里手写的 `library_admit_by_verdict: false` 还在。浏览关键词列表在 `min_score=60` 时不返回 40 分的可修图。`list_assets_by_vector` 调用 KNN 时不传 `admit_by_verdict`。

- [x] **Step 1: Write the failing tests**

`tests/test_library_verdict_gate.py`：

```python
def test_settings_hint_explains_verdict_gate_and_save_payload_omits_flag():
    html = Path("static/settings.html").read_text(encoding="utf-8")
    assert 'for="videoLibraryMinScore"' in html
    assert "库内最低综合分" in html
    assert "有传播判断时，可修和可读不受这个分数限制，不适合硬发不入选" in html
    js = Path("static/js/settings_image_scoring.js").read_text(encoding="utf-8")
    start = js.index("function collectVideoSelection")
    end = js.index("function renderGifBoost")
    assert "library_admit_by_verdict" not in js[start:end]
```

`tests/test_image_scoring_settings.py`：

```python
def test_save_video_selection_keeps_handwritten_verdict_gate_false(tmp_path, monkeypatch):
    base_path = tmp_path / "config" / "image_scoring.yaml"
    local_path = tmp_path / "config" / "image_scoring.local.yaml"
    _write_base(base_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_text(
        yaml.dump(
            {"video_selection": {"library_admit_by_verdict": False, "library_sort_mode": "relevance_first"}},
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_BASE_PATH", base_path)
    monkeypatch.setattr("services.ingestion.image_scoring_settings.IMAGE_SCORING_LOCAL_PATH", local_path)
    save_image_scoring_criteria_settings(
        video_selection={"library_sort_mode": "score_first", "library_min_relevance_score": 55}
    )
    saved = yaml.safe_load(local_path.read_text(encoding="utf-8"))
    assert saved["video_selection"]["library_admit_by_verdict"] is False
    assert saved["video_selection"]["library_sort_mode"] == "score_first"
```

`tests/test_image_asset_library.py`：

```python
def test_browse_min_score_still_hides_fixable_below_floor(asset_client):
    from datetime import datetime

    from src.db.engine import get_session_factory
    from src.db.models.ingestion import ImageRelevanceEvaluation

    session = get_session_factory()()
    session.add(
        ImageRelevanceEvaluation(
            id="ev-fixable-low",
            article_id="art-chip",
            source_type="article_image",
            source_id="img-fixable",
            original_url="https://cdn.example/fixable.jpg",
            relevance_score=40,
            relevance_grade="A",
            breakdown_json='{"frame_verdict":"fixable"}',
            scorer_version="2.0",
            scored_at=datetime.utcnow(),
        )
    )
    session.commit()
    session.close()
    resp = asset_client.get(
        "/api/ingestion/image-assets",
        params={"q": "芯片", "min_score": 60, "sort": "score_desc"},
    )
    assert resp.status_code == 200
    ids = {item["id"] for item in resp.json()["items"]}
    assert "ev-fixable-low" not in ids


def test_vector_browse_does_not_pass_verdict_gate(monkeypatch):
    from services.ingestion.image_search.list_assets import list_assets_by_vector

    captured: dict = {}

    def fake_knn(*args, **kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(
        "services.ingestion.image_search.list_assets.get_image_search_capability",
        lambda: "pgvector",
    )
    monkeypatch.setattr(
        "services.ingestion.image_search.list_assets.embed_query",
        lambda _text: [0.1],
    )
    monkeypatch.setattr(
        "services.ingestion.image_search.list_assets.knn_image_evaluations",
        fake_knn,
    )
    list_assets_by_vector(
        object(),
        "芯片",
        industry_id="tech/ai",
        grade="A",
        article_id=None,
        min_score=60,
        limit=10,
    )
    assert "admit_by_verdict" not in captured
```

浏览列表项的主键是 `id`，`test_list_image_assets_search_and_grade` 断言的是 `payload["items"][0]["id"]`。不要改接口字段。

- [x] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_library_verdict_gate.py::test_settings_hint_explains_verdict_gate_and_save_payload_omits_flag tests/test_image_scoring_settings.py::test_save_video_selection_keeps_handwritten_verdict_gate_false tests/test_image_asset_library.py::test_browse_min_score_still_hides_fixable_below_floor tests/test_image_asset_library.py::test_vector_browse_does_not_pass_verdict_gate -v`

Expected: 说明文字那条 FAIL。保存保留 `false` 和两条浏览断言应当已经通过；若浏览测试因为 id 字段名失败，只改断言，不改接口。

- [x] **Step 3: Write minimal implementation**

在 `static/settings.html` 的 `videoLibraryMinScore` 输入框后面、下一个 `<div>` 之前加上：

```html
                        <p class="hint" id="videoLibraryMinScoreHint">有传播判断时，可修和可读不受这个分数限制，不适合硬发不入选；没有传播判断的旧图才用这个分数。</p>
```

标签文字保持「库内最低综合分」。不要给 `collectVideoSelection` 增加字段。不要把 `library_admit_by_verdict` 加进 `_VIDEO_SELECTION_UI_KEYS`。

- [x] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_library_verdict_gate.py tests/test_image_scoring_settings.py tests/test_image_asset_library.py tests/test_image_search_text.py tests/test_video_image_selection.py -v`

Expected: PASS。

- [x] **Step 5: Commit**

```powershell
git add static/settings.html tests/test_library_verdict_gate.py tests/test_image_scoring_settings.py tests/test_image_asset_library.py
git commit -m "说明库内最低分只约束没有传播判断的旧图，浏览页仍按分数过滤。"
```

## 上线后看一次

这不是测试断言。装上这版之后，看一条成片选进的素材库图：可以有传播分低于 60、判断为可修或可读的；没有 `frame_verdict = weak_for_spread`。`library_trace.admit_by_verdict` 应为真。不要拿 2026-10-18 的张数当门槛。
