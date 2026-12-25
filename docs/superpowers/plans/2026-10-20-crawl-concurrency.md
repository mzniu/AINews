# 抓取任务并行 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让不同来源的抓取任务同时跑，条数由设置里的 `worker.crawl_concurrency` 控制（1–4，默认 2），并且出片不再被一条抓取堵住。

**Architecture:** `IngestionWorker.poll_jobs` 不再用一把锁包住「出片全部清完 + 一条抓取」。出片保持单线程抽干；抓取按配置补足空槽，每个槽一个守护线程、各自的 SQLAlchemy session，领一条 `IngestionJob` 后跑完再退出。领任务用「pending 条件更新」避免两个线程领到同一行。同一个 `source_id` 已有 running 任务时不再领它的下一条。归类的向量比较继续并行，写 Story / story_assets 时用进程内 `RLock` 串行。

**Tech Stack:** Python `threading`，SQLAlchemy session，现有 `config/ingestion_sources.yaml` + `ingestion.local.yaml` 的 `worker` 段，设置页 `static/settings.html` / `static/js/settings_ingestion.js`，抓取任务页 `static/js/crawl_jobs.js`。

## Global Constraints

- 并行单位是整条抓取任务（一个来源的 `run_source`、一条 `ingest_url` 或一条 `recrawl_article`），不是一篇文章里的多张图，也不是同一来源里的多篇文章。
- `crawl_concurrency` 只接受整数。小于 1 当成 1，大于 4 当成 4，缺省或无法解析当成 2。
- 默认 2。设成 1 时行为与现在相同：同一时刻只有一条抓取。
- 每个任务线程使用 `session_factory()` 的新 session。禁止把同一个 `Session` 交给两个线程。
- 已在跑的任务在调低并发数或重启 Worker 时不杀掉。调低只是不再补新槽。重启仍是 `scheduler.shutdown(wait=False)`，旧线程靠自己的心跳留在 running，新 Worker 只领别的 pending 任务。
- 不改文章内配图下载的顺序，不改 `stop_after_existing` 的单任务语义。
- 生产库是 PostgreSQL。测试用 SQLite。领任务必须在两种库上靠 `UPDATE ... WHERE status='pending'` 的行数判断胜负，不要依赖 `FOR UPDATE SKIP LOCKED`。
- 不提交密钥，不打印数据库 URL。用户没有在本计划里要求 push。

---

## File structure

- Modify `services/ingestion/settings.py`: `DEFAULT_WORKER` 增加 `crawl_concurrency`，新增 `crawl_concurrency_limit(cfg) -> int`。
- Modify `services/ingestion/job_enqueue.py`: `claim_next_ingestion_job` 跳过已有 running 的来源，并用条件更新认领。
- Modify `services/ingestion/worker.py`: 拆出片锁和抓取槽；按配置启动抓取线程；健康状态带上 `crawl_concurrency`。
- Modify `services/ingestion/story_cluster.py`: `_story_write_lock` 只包住写 Story 的段落。
- Modify `static/settings.html`、`static/js/settings_ingestion.js`: 设置项。
- Modify `static/js/crawl_jobs.js`: 状态行显示 `抓取并行 running/limit`。
- Test `tests/test_ingestion_settings.py`、`tests/test_ingestion_job_enqueue.py`（新建）、`tests/test_ingestion_worker_concurrency.py`（新建）、`tests/test_crawl_jobs_api.py`。

---

### Task 1: 配置项与设置页

**Files:**
- Modify: `services/ingestion/settings.py`（`DEFAULT_WORKER` 约第 15 行，以及文件末尾新增函数）
- Modify: `static/settings.html`（`pollIntervalSec` 那一格后面）
- Modify: `static/js/settings_ingestion.js`（`collectConfig` 的 `worker` 与 `applyConfig`）
- Test: `tests/test_ingestion_settings.py`

**Interfaces:**
- Consumes: `load_merged_ingestion_config()` 返回的 dict，其中 `worker` 可缺省。
- Produces: `crawl_concurrency_limit(cfg: dict | None) -> int`。合法值只有 1、2、3、4。缺省为 2。

- [ ] **Step 1: Write the failing test**

在 `tests/test_ingestion_settings.py` 末尾追加：

```python
import pytest

from services.ingestion.settings import crawl_concurrency_limit


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, 2),
        (2, 2),
        (1, 1),
        (4, 4),
        (0, 1),
        (9, 4),
        ("3", 3),
        ("nope", 2),
    ],
)
def test_crawl_concurrency_limit_clamps(raw, expected):
    cfg = {} if raw is None else {"worker": {"crawl_concurrency": raw}}
    assert crawl_concurrency_limit(cfg) == expected


def test_save_worker_crawl_concurrency_roundtrip(tmp_path, monkeypatch):
    from services.ingestion import settings as mod

    base_path = tmp_path / "ingestion_sources.yaml"
    local_path = tmp_path / "ingestion.local.yaml"
    base_path.write_text("version: 1\ndefaults: {}\nsources: []\n", encoding="utf-8")
    monkeypatch.setattr(mod, "INGESTION_BASE_PATH", base_path)
    monkeypatch.setattr(mod, "INGESTION_LOCAL_PATH", local_path)
    mod.save_ingestion_local(
        {"version": 1, "worker": {"poll_interval_sec": 8, "crawl_concurrency": 3}, "defaults": {}, "sources": {}}
    )
    merged = mod.load_merged_ingestion_config()
    assert merged["worker"]["crawl_concurrency"] == 3
    assert mod.crawl_concurrency_limit(merged) == 3
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_ingestion_settings.py::test_crawl_concurrency_limit_clamps tests/test_ingestion_settings.py::test_save_worker_crawl_concurrency_roundtrip -q --tb=short`

Expected: FAIL，`ImportError` 或 `crawl_concurrency_limit` 不存在。

- [ ] **Step 3: Write minimal implementation**

`DEFAULT_WORKER` 改为：

```python
DEFAULT_WORKER = {
    "poll_interval_sec": 5,
    "crawl_concurrency": 2,
}
```

在 `settings.py` 末尾增加：

```python
def crawl_concurrency_limit(cfg: dict[str, Any] | None) -> int:
    """How many crawl jobs may run at once. Clamped to 1..4, default 2."""
    worker = (cfg or {}).get("worker") or {}
    raw = worker.get("crawl_concurrency", DEFAULT_WORKER["crawl_concurrency"])
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = int(DEFAULT_WORKER["crawl_concurrency"])
    return min(4, max(1, value))
```

`static/settings.html` 在 `pollIntervalSec` 的 `</div>` 后增加：

```html
<div>
    <label class="field-label" for="crawlConcurrency">同时抓取的任务数</label>
    <input id="crawlConcurrency" class="form-control" type="number" min="1" max="4">
    <p class="field-hint small text-muted">1 到 4。不同来源可以同时抓。1 表示一次只跑一条。</p>
</div>
```

`static/js/settings_ingestion.js` 的 `worker` 对象改为：

```javascript
const worker = {
    poll_interval_sec: Number($('pollIntervalSec').value) || 5,
    crawl_concurrency: Number($('crawlConcurrency').value) || 2,
};
```

`applyConfig` 里 `pollIntervalSec` 赋值后面加：

```javascript
$('crawlConcurrency').value = (data.worker || {}).crawl_concurrency ?? 2;
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_ingestion_settings.py -q --tb=short`

Expected: PASS。已有只断言 `poll_interval_sec` 的测试保持通过；`load_merged_ingestion_config` 会把缺省的 `crawl_concurrency` 补成 2，不要把这些测试改成要求 worker 里只有旧字段。

- [ ] **Step 5: Commit**

```bash
git add services/ingestion/settings.py static/settings.html static/js/settings_ingestion.js tests/test_ingestion_settings.py
git commit -m "feat: add configurable crawl concurrency setting"
```

---

### Task 2: 原子认领，并且不并行同一个来源

**Files:**
- Modify: `services/ingestion/job_enqueue.py` 的 `claim_next_ingestion_job`
- Create: `tests/test_ingestion_job_enqueue.py`

**Interfaces:**
- Consumes: `IngestionJob.status` 为 `pending` / `running`。排序规则保持现有 `case`：超过 90 秒的 source crawl 优先于 `hot_radar_discovery` / `article_recrawl`，然后 `created_at` 升序。
- Produces: `claim_next_ingestion_job(session) -> IngestionJob | None`。返回的行已经是 `running`，且 `started_at` 与 `heartbeat_at` 已写入。两个调用方竞争同一行时只有一个得到非空返回。已有 `running` 的 `source_id` 不会再被领走，即使它还有 `pending` 行。

- [ ] **Step 1: Write the failing test**

新建 `tests/test_ingestion_job_enqueue.py`：

```python
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.ingestion.job_enqueue import claim_next_ingestion_job
from src.db.engine import Base
from src.db.models.ingestion import IngestionJob, IngestionSource


def _sessions(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'jobs.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as session:
        session.add(IngestionSource(id="src_a", slug="src_a", display_name="A", adapter_class="x"))
        session.add(IngestionSource(id="src_b", slug="src_b", display_name="B", adapter_class="x"))
        session.commit()
    return factory


def test_second_claim_does_not_take_the_same_job(tmp_path):
    factory = _sessions(tmp_path)
    with factory() as session:
        session.add(IngestionJob(id="job-a", job_type="scheduled", source_id="src_a", status="pending"))
        session.commit()
    with factory() as first:
        claimed = claim_next_ingestion_job(first)
        assert claimed is not None
        assert claimed.id == "job-a"
        assert claimed.status == "running"
    with factory() as second:
        assert claim_next_ingestion_job(second) is None


def test_claim_skips_source_that_is_already_running(tmp_path):
    factory = _sessions(tmp_path)
    now = datetime.utcnow()
    with factory() as session:
        session.add(
            IngestionJob(
                id="running-a",
                job_type="scheduled",
                source_id="src_a",
                status="running",
                started_at=now,
                heartbeat_at=now,
            )
        )
        session.add(
            IngestionJob(
                id="pending-a",
                job_type="manual",
                source_id="src_a",
                status="pending",
                created_at=now - timedelta(hours=2),
            )
        )
        session.add(
            IngestionJob(
                id="pending-b",
                job_type="scheduled",
                source_id="src_b",
                status="pending",
                created_at=now - timedelta(minutes=1),
            )
        )
        session.commit()
    with factory() as session:
        claimed = claim_next_ingestion_job(session)
        assert claimed is not None
        assert claimed.id == "pending-b"
    with factory() as session:
        assert session.get(IngestionJob, "pending-a").status == "pending"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_ingestion_job_enqueue.py -q --tb=short`

Expected: `test_claim_skips_source_that_is_already_running` FAIL，当前实现会领走更老的 `pending-a`。

- [ ] **Step 3: Write minimal implementation**

把 `claim_next_ingestion_job` 换成：

```python
def claim_next_ingestion_job(session: Session) -> IngestionJob | None:
    """Claim the next pending job. Overdue source crawls outrank hot-radar discovery."""
    recover_stale_jobs(session)
    running_source_ids = [
        row[0]
        for row in session.query(IngestionJob.source_id)
        .filter(IngestionJob.status == "running")
        .distinct()
    ]
    cutoff = datetime.utcnow() - timedelta(seconds=SOURCE_CRAWL_PRIORITY_AFTER_SEC)
    query = session.query(IngestionJob).filter(IngestionJob.status == "pending")
    if running_source_ids:
        query = query.filter(IngestionJob.source_id.notin_(running_source_ids))
    job = query.order_by(
        case(
            (
                (IngestionJob.job_type.in_(_SOURCE_CRAWL_JOB_TYPES))
                & (IngestionJob.created_at <= cutoff),
                0,
            ),
            (IngestionJob.job_type.in_(_DISCOVERY_JOB_TYPES), 1),
            else_=2,
        ),
        IngestionJob.created_at.asc(),
    ).first()
    if job is None:
        return None
    now = datetime.utcnow()
    updated = (
        session.query(IngestionJob)
        .filter(IngestionJob.id == job.id, IngestionJob.status == "pending")
        .update(
            {"status": "running", "started_at": now, "heartbeat_at": now},
            synchronize_session=False,
        )
    )
    session.commit()
    if updated != 1:
        return None
    session.expire_all()
    return session.get(IngestionJob, job.id)
```

`recover_stale_jobs` 仍在认领前调用一次。不要在更新失败后循环重试；调用方（Task 3）在还有 pending 时会再次调用。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_ingestion_job_enqueue.py tests/test_ingestion_job_recovery.py -q --tb=short`

Expected: PASS。恢复超时任务的旧测试仍然先把超时 running 标失败，然后再认领。

- [ ] **Step 5: Commit**

```bash
git add services/ingestion/job_enqueue.py tests/test_ingestion_job_enqueue.py
git commit -m "fix: claim crawl jobs without double-running one source"
```

---

### Task 3: 出片与抓取分槽，槽数读配置

**Files:**
- Modify: `services/ingestion/worker.py` 的 `IngestionWorker.__init__`、`poll_jobs`、`_process_next_ingestion_job`、`build_ingestion_worker_status`
- Create: `tests/test_ingestion_worker_concurrency.py`
- Modify: `tests/test_crawl_jobs_api.py` 的 `test_health_includes_crawl_queue`
- Modify: `static/js/crawl_jobs.js` 的 `renderWorkerStatus`

**Interfaces:**
- Consumes: `crawl_concurrency_limit`，`claim_next_ingestion_job`，现有 `_process_next_ingestion_job` 的执行体。
- Produces:
  - `IngestionWorker._crawl_limit() -> int`
  - `IngestionWorker._pending_crawl_count() -> int`
  - `IngestionWorker._ensure_media_pump() -> None`
  - `IngestionWorker._ensure_crawl_pumps() -> None`
  - `build_ingestion_worker_status(...)` 的 payload 增加 `crawl_concurrency: int`

槽的规则：`_crawl_slots` 是一组占位对象。`poll_jobs` 每次最多再启动 `min(limit - len(slots), pending_count)` 个线程。线程入口先占槽，再调用现有的 `_process_next_ingestion_job`，`finally` 释放槽。没有 pending 时不启动线程。出片用单独的 `_media_lock`，抓取槽满时仍然可以启动出片泵。

- [ ] **Step 1: Write the failing test**

新建 `tests/test_ingestion_worker_concurrency.py`：

```python
import threading
import time

from services.ingestion.worker import IngestionWorker, build_ingestion_worker_status


def test_two_pending_jobs_open_two_crawl_slots(monkeypatch):
    worker = IngestionWorker(embedded=True)
    entered = []
    release = threading.Event()

    def fake_job() -> None:
        entered.append(threading.current_thread().name)
        release.wait(2)

    monkeypatch.setattr(worker, "_process_next_ingestion_job", fake_job)
    monkeypatch.setattr(worker, "_crawl_limit", lambda: 2)
    monkeypatch.setattr(worker, "_pending_crawl_count", lambda: 2)
    worker._ensure_crawl_pumps()
    deadline = time.time() + 2
    while len(entered) < 2 and time.time() < deadline:
        time.sleep(0.02)
    release.set()
    assert len(entered) == 2
    for thread in list(worker._crawl_threads):
        thread.join(timeout=2)
    assert worker._crawl_slots == set()


def test_concurrency_one_starts_a_single_slot(monkeypatch):
    worker = IngestionWorker(embedded=True)
    entered = []
    release = threading.Event()

    def fake_job() -> None:
        entered.append(1)
        release.wait(2)

    monkeypatch.setattr(worker, "_process_next_ingestion_job", fake_job)
    monkeypatch.setattr(worker, "_crawl_limit", lambda: 1)
    monkeypatch.setattr(worker, "_pending_crawl_count", lambda: 3)
    worker._ensure_crawl_pumps()
    worker._ensure_crawl_pumps()
    time.sleep(0.05)
    release.set()
    for thread in list(worker._crawl_threads):
        thread.join(timeout=2)
    assert len(entered) == 1


def test_media_pump_starts_while_crawl_slot_is_held(monkeypatch):
    worker = IngestionWorker(embedded=True)
    worker._crawl_slots.add(object())
    ran = threading.Event()
    monkeypatch.setattr(worker, "_poll_media_jobs", ran.set)
    worker._ensure_media_pump()
    assert ran.wait(2)
```

在 `tests/test_crawl_jobs_api.py` 的 `test_health_includes_crawl_queue` 里追加：

```python
    assert body["crawl_concurrency"] == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_ingestion_worker_concurrency.py tests/test_crawl_jobs_api.py::test_health_includes_crawl_queue -q --tb=short`

Expected: FAIL，`_ensure_crawl_pumps` / `crawl_concurrency` 不存在。

- [ ] **Step 3: Write minimal implementation**

`IngestionWorker.__init__` 里把 `self._poll_lock = threading.Lock()` 换成：

```python
self._media_lock = threading.Lock()
self._crawl_slots_lock = threading.Lock()
self._crawl_slots: set[int] = set()
self._crawl_threads: set[threading.Thread] = set()
self._next_slot = 0
```

删除对 `_poll_lock` 的使用。`poll_jobs` 改为：

```python
def poll_jobs(self) -> None:
    """Scheduler tick: enqueue due sources, then top up media and crawl pumps."""
    self._touch_heartbeat()
    self._consume_schedule_reload_flag()
    self._enqueue_due_sources()
    self._ensure_media_pump()
    self._ensure_crawl_pumps()
```

新增方法：

```python
def _crawl_limit(self) -> int:
    from services.ingestion.settings import crawl_concurrency_limit, load_merged_ingestion_config

    return crawl_concurrency_limit(load_merged_ingestion_config())

def _pending_crawl_count(self) -> int:
    from src.db.models.ingestion import IngestionJob

    with self.session_factory() as session:
        return int(
            session.query(IngestionJob).filter(IngestionJob.status == "pending").count()
        )

def _ensure_media_pump(self) -> None:
    if not self._media_lock.acquire(blocking=False):
        return

    def _run() -> None:
        try:
            self._poll_media_jobs()
        finally:
            self._media_lock.release()

    threading.Thread(target=_run, daemon=True, name="ingestion-media").start()

def _ensure_crawl_pumps(self) -> None:
    pending = self._pending_crawl_count()
    limit = self._crawl_limit()
    with self._crawl_slots_lock:
        room = max(0, limit - len(self._crawl_slots))
    to_start = min(room, pending)
    for _ in range(to_start):
        self._start_crawl_slot()

def _start_crawl_slot(self) -> None:
    with self._crawl_slots_lock:
        if len(self._crawl_slots) >= self._crawl_limit():
            return
        self._next_slot += 1
        slot = self._next_slot
        self._crawl_slots.add(slot)

    def _run() -> None:
        try:
            self._process_next_ingestion_job()
        finally:
            with self._crawl_slots_lock:
                self._crawl_slots.discard(slot)
                self._crawl_threads.discard(threading.current_thread())

    thread = threading.Thread(target=_run, daemon=True, name=f"ingestion-crawl-{slot}")
    with self._crawl_slots_lock:
        self._crawl_threads.add(thread)
    thread.start()
```

`_process_next_ingestion_job` 在 `claimed` 为空时直接 return，这已经是现有行为，槽会在 `finally` 释放。不要在这个方法里再套 `_poll_lock`。

`build_ingestion_worker_status` 在返回前增加：

```python
from services.ingestion.settings import crawl_concurrency_limit, load_merged_ingestion_config

payload["crawl_concurrency"] = crawl_concurrency_limit(load_merged_ingestion_config())
```

嵌入式 Worker 存在时也可以读 `embedded_worker._crawl_limit()`，两者必须一致。用配置函数，避免健康检查和泵各算各的。

`static/js/crawl_jobs.js` 的 `renderWorkerStatus` 里，`queueBits` 之后追加：

```javascript
if (typeof data?.crawl_running_count === 'number' && typeof data?.crawl_concurrency === 'number') {
    queueBits.push(`抓取并行 ${data.crawl_running_count}/${data.crawl_concurrency}`);
}
```

如果上面已经单独 push 了 `执行中`，保留它，再 push 这一条。两者表达的数相同，并行上限只出现在后一条。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_ingestion_worker_concurrency.py tests/test_crawl_jobs_api.py tests/test_industry_worker_schedules.py -q --tb=short`

Expected: PASS。`poll_jobs` 不再因为抓取进行中就跳过整次 tick；调度注册测试如果依赖 `_poll_lock` 这个名字，改成断言 `_media_lock` 存在，不要恢复单锁。

- [ ] **Step 5: Commit**

```bash
git add services/ingestion/worker.py static/js/crawl_jobs.js tests/test_ingestion_worker_concurrency.py tests/test_crawl_jobs_api.py tests/test_industry_worker_schedules.py
git commit -m "feat: run a configurable number of crawl jobs at once"
```

---

### Task 4: 归类写入串行，比较仍然并行

**Files:**
- Modify: `services/ingestion/story_cluster.py` 的 `_ensure_orphan_story` 与 `assign_article_to_story`
- Test: `tests/test_ingestion_worker_concurrency.py` 追加一个锁测试；若已有 `tests/test_story_cluster.py`，把锁测试放在那个文件更合适。先 `rg "def assign_article_to_story" tests`，有则改那个文件，没有则放在 `tests/test_ingestion_worker_concurrency.py`。

**Interfaces:**
- Consumes: 现有 `find_best_story_match` 与 `assign_article_to_story` 的参数。`on_progress` 保持可选。
- Produces: 模块级 `_story_write_lock = threading.RLock()`。`find_best_story_match` 里对最多 200 篇的比较不持有这把锁。`_ensure_orphan_story` 整个函数体持锁。`assign_article_to_story` 在 `find_best_story_match` 返回之后、第一次写 `Story` / `StoryArticle` / `expand_story_assets` 之前持锁，直到函数返回。

- [ ] **Step 1: Write the failing test**

```python
import threading

from services.ingestion import story_cluster


def test_story_write_lock_is_reentrant_and_blocks_other_thread():
    order = []
    release = threading.Event()

    def holder():
        with story_cluster._story_write_lock:
            order.append("held")
            release.wait(2)

    thread = threading.Thread(target=holder)
    thread.start()
    deadline_ok = False
    for _ in range(50):
        if order:
            deadline_ok = True
            break
        threading.Event().wait(0.02)
    assert deadline_ok
    acquired = story_cluster._story_write_lock.acquire(blocking=False)
    assert acquired is False
    release.set()
    thread.join(timeout=2)
    assert story_cluster._story_write_lock.acquire(blocking=False) is True
    story_cluster._story_write_lock.release()
```

这个测试在锁不存在时失败。它不覆盖「比较循环不持锁」。实现时人工确认 `for index, other in enumerate(candidates` 循环体里没有 `with _story_write_lock`。

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_ingestion_worker_concurrency.py::test_story_write_lock_is_reentrant_and_blocks_other_thread -q --tb=short`

Expected: FAIL，`_story_write_lock` 不存在。

- [ ] **Step 3: Write minimal implementation**

`story_cluster.py` 顶部 import 区增加 `import threading`，模块级：

```python
_story_write_lock = threading.RLock()
```

`_ensure_orphan_story` 的函数体整体缩进进：

```python
def _ensure_orphan_story(session, article, *, score: float) -> str:
    with _story_write_lock:
        # 原函数体不动
        ...
```

`assign_article_to_story` 保持开头的 `if article.story_id: return ...` 和无锁的 `find_best_story_match(...)`。从 `if match:` 到函数末尾的写库段落放进 `with _story_write_lock:`。同一线程里 `find_best_story_match` 已通过 `_ensure_orphan_story` 拿过这把可重入锁，这里再次进入不会死锁。

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_ingestion_worker_concurrency.py tests/test_story_cluster.py tests/test_ingestion_orchestrator.py::test_crawl_note_writes_task_log -q --tb=short`

如果 `tests/test_story_cluster.py` 不存在，去掉那一项。Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/ingestion/story_cluster.py tests/test_ingestion_worker_concurrency.py
git commit -m "fix: serialize story writes while crawl jobs run together"
```

---

## 手动检查

实现完成后，不要求在本计划里 build。桌面安装包仍是旧的单线程 Worker，要等用户明确说 build 并安装。

源码级检查：

1. 设置页「同时抓取的任务数」保存 3 后再打开，输入框仍是 3，`ingestion.local.yaml` 的 `worker.crawl_concurrency` 为 3。
2. `GET /api/ingestion/health` 含 `crawl_concurrency`。抓取任务页状态行含 `抓取并行`。
3. 把并发改成 1 后，下一次 poll 只补一个槽；已经跑着的任务继续跑完。
4. 两个不同来源的 pending 任务在并发 2 时会同时进入 `_process_next_ingestion_job`。同一个来源的第二条 pending 留在队列里。

## Self-review

- 可配置条数：Task 1 的设置与 `crawl_concurrency_limit`，Task 3 的泵读取它。
- 不同来源并行、同一来源不并行：Task 2。
- 出片不被抓取堵住：Task 3 的 `_media_lock`。
- 归类写冲突：Task 4。比较循环明确不持锁。
- 不做文章内配图并行，也不做同一 `run_source` 内多篇文章并行。
- 签名一致：`crawl_concurrency_limit(cfg)`、`claim_next_ingestion_job(session)`、`_ensure_crawl_pumps`、`_story_write_lock` 在后文没有改名。
