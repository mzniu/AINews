# 自媒体 Agent DSH 成片 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 自媒体 Agent 成为唯一做片入口，对话启动 DSH，成片仍走现有精品任务的计划、配音、数字人和 NarratedCut。

**Architecture:** 一条作品就是一条 `PremiumVideoJob`。页面改调 `/api/premium-videos`。配音、口型、渲染、质检函数不动。本计划只加模式和工具闸、持久会话目录、同意文件、计划保存，以及把入口和页面接到这些任务上。短讯 `enqueue_media_job` 留在资讯库出片路径，这一页不调用。

**Tech Stack:** Python 3.11、pytest（`.\venv\Scripts\python.exe -m pytest`）、SQLAlchemy、FastAPI、现有 `services/premium_video/`、DeepSeek Harness、原生 HTML/JS。

**规格：** `docs/superpowers/specs/2026-11-13-media-agent-design.md`

## Global Constraints

- 第一屏写明：把一篇资讯做成成片。导航仍是「制作」第一项 `/media-agent`。
- 一条作品就是一条精品任务。没有入口稿不创建任务。`media_agent_works` 里的旧口播作品不迁移，页面不再读取。
- 输入框发送后走 `handle_text` → `run_director`。未安装 `deepseek_harness` 时回复「未检测到 dsh」，不改 `plan_json`。
- 计划模式只允许 DSH 的 `reply_to_user`、`read_plan`、`update_plan`、`list_material_images`。配音、口型、渲染、工作室、Remotion 增补、装入篇目在计划模式下拒绝。
- `narrate` 只在 `stage=narration` 时执行，`avatar` 只在 `stage=avatar`，`render`、`studio`、`remotion_add` 只在 `stage=render`。没同意就停在 `plan`，这些调用被拒绝。
- 卡片上的「同意」和通过校验的 `drafts/agree.json` 都调用同一个 `agree` 再 `advance_after_agree`。计划模式忽略同意文件。
- 会话目录是 `%APPDATA%/AINews/premium-director/{job_id}`，`session_id` 是 `premium-{job_id}`。
- `/premium-video/{job_id}` 打开 `/media-agent?work={job_id}`。壳层标签写「自媒体 Agent」。
- 资讯库只留「用 Agent 做这条」。没有「做精品视频」「继续精品」「用这篇做精品视频」。
- 成片写在任务的 `video_path`。不改稿上的 `generated_video_path` 和 `media_pipeline_status`。
- 粘贴来源 `media_agent_paste` 保持 `enabled=false` 且 `schedule_cron=""`。抓取失败不创建任务。
- 不自动发布，不改数字人试听规则。数字人页文案改为回到自媒体 Agent。
- 模型、配音、渲染在单测里注入假实现，不访问网络。提交用 `git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com"`，不改 git config。

---

## File map

| Path | Responsibility |
| --- | --- |
| `src/db/models/premium_video.py` | `mode`、`updated_at` |
| `src/db/premium_job_schema.py` | 已有库补这两列 |
| `services/premium_video/jobs.py` | 列表、触碰更新时间、保存计划 |
| `services/premium_video/tool_gate.py` | 计划模式和阶段闸 |
| `services/premium_video/advance.py` | 同意之后的配音、口型、渲染 |
| `services/premium_video/turns.py` | 读 `agree.json`，执行闸，再推进 |
| `services/premium_video/dsh_bridge.py` | HTTP 工具走同一闸 |
| `services/premium_video/dsh_runner.py` | 持久会话目录和 `session_id` |
| `services/media_agent/paste.py` | 粘贴后 `open_or_create` |
| `api/routes/premium_video_routes.py` | 作品列表、改计划、改模式 |
| `api/routes/media_agent_routes.py` | 粘贴返回 `job_id` |
| `api/routes/main_routes.py` | 旧地址 302 |
| `static/js/shared/tab_session.js` | 旧地址收成自媒体 Agent 标签 |
| `static/js/ingestion_library.js` | 只留一个入口按钮 |
| `static/js/media_agent.js` | 页面改读精品任务 |
| `static/media_agent.html` | 第一屏文案 |
| `static/js/digital_human.js` | 文案 |

配音、口型、`NarratedCut`、质检、素材包规则不改文件职责。

---

### Task 1: 任务上的模式和更新时间

**Files:**
- Modify: `src/db/models/premium_video.py`
- Create: `src/db/premium_job_schema.py`
- Modify: `src/db/engine.py`（`init_db` 末尾调用新函数）
- Test: `tests/test_premium_video_schema.py`

**Interfaces:**
- Consumes: 现有 `PremiumVideoJob`
- Produces: `PremiumVideoJob.mode: str` 默认 `"execute"`；`PremiumVideoJob.updated_at: datetime`；`ensure_premium_job_columns(engine) -> None`

- [ ] **Step 1: Write the failing test**

在 `tests/test_premium_video_schema.py` 末尾追加：

```python
def test_premium_job_has_mode_and_updated_at():
    from sqlalchemy import create_engine, inspect

    from src.db.engine import Base, create_app_engine
    from src.db.premium_job_schema import ensure_premium_job_columns
    import src.db.models.premium_video  # noqa: F401

    fresh = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(fresh)
    columns = {row["name"] for row in inspect(fresh).get_columns("premium_video_jobs")}
    assert "mode" in columns
    assert "updated_at" in columns

    legacy = create_app_engine("sqlite://")
    with legacy.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE premium_video_jobs (id VARCHAR(32) PRIMARY KEY, entry_article_id VARCHAR(32))"
        )
    ensure_premium_job_columns(legacy)
    names = {row["name"] for row in inspect(legacy).get_columns("premium_video_jobs")}
    assert {"mode", "updated_at"} <= names
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_video_schema.py::test_premium_job_has_mode_and_updated_at -v`

Expected: FAIL，`premium_job_schema` 无法导入，或列不存在。

- [ ] **Step 3: Write minimal implementation**

`PremiumVideoJob` 在 `created_at` 后增加：

```python
mode: Mapped[str] = mapped_column(String(16), default="execute")
updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
```

新建 `src/db/premium_job_schema.py`：

```python
"""Add mode and updated_at on premium jobs that already exist."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from src.db.engine import is_sqlite_url


def ensure_premium_job_columns(engine: Engine) -> None:
    with engine.begin() as conn:
        if is_sqlite_url(engine.url):
            rows = conn.execute(text("PRAGMA table_info(premium_video_jobs)")).fetchall()
            names = {row[1] for row in rows}
            if not names:
                return
            if "mode" not in names:
                conn.execute(text("ALTER TABLE premium_video_jobs ADD COLUMN mode VARCHAR(16) DEFAULT 'execute'"))
            if "updated_at" not in names:
                conn.execute(text("ALTER TABLE premium_video_jobs ADD COLUMN updated_at DATETIME"))
            return
        conn.execute(text("ALTER TABLE premium_video_jobs ADD COLUMN IF NOT EXISTS mode VARCHAR(16) DEFAULT 'execute'"))
        conn.execute(text("ALTER TABLE premium_video_jobs ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP"))
```

在 `init_db` 里 `ensure_kg_embedding_table(_engine)` 之后调用 `ensure_premium_job_columns(_engine)`。

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_video_schema.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add src/db/models/premium_video.py src/db/premium_job_schema.py src/db/engine.py tests/test_premium_video_schema.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: store agent mode and update time on premium jobs"
```

---

### Task 2: 作品列表

**Files:**
- Modify: `services/premium_video/jobs.py`
- Modify: `api/routes/premium_video_routes.py`
- Test: `tests/test_premium_jobs.py`

**Interfaces:**
- Consumes: `PremiumVideoJob.mode`、`updated_at`、`open_or_create(session, entry_article_id)`
- Produces: `touch(job) -> None`；`list_agent_works(session) -> list[dict]`，每项含 `id` `title` `status` `status_label` `stage` `stage_label` `mode` `entry_article_id`；`GET /api/premium-videos/works` 返回 `{"works": [...]}`。路由必须写在 `/{job_id}` 之前。

- [ ] **Step 1: Write the failing test**

`tests/test_premium_jobs.py` 的 `session` fixture 在 `Base.metadata.create_all` 之前增加 `import src.db.models.knowledge_graph  # noqa: F401`，否则 `open_or_create` 查询 `KgMention` 会缺表。然后追加：

```python
def test_agent_work_list_uses_entry_title_and_status_label(session):
    from services.premium_video.jobs import list_agent_works, open_or_create

    source = IngestionSource(id="list-src", slug="list-src", display_name="src", adapter_class="test")
    session.add(source)
    session.flush()
    article = IngestedArticle(
        source_id="list-src",
        canonical_url="https://list.example/a",
        title="入口稿标题",
        content_text="正文没有数字",
        generated_video_path="",
        media_pipeline_status="idle",
    )
    session.add(article)
    session.flush()
    job = open_or_create(session, article.id)
    session.commit()
    rows = list_agent_works(session)
    assert rows[0]["id"] == job.id
    assert rows[0]["title"] == "入口稿标题"
    assert rows[0]["status_label"] == "制作中"
    assert rows[0]["stage_label"] == "计划"
    assert rows[0]["mode"] == "execute"
    assert article.generated_video_path == ""
    assert article.media_pipeline_status == "idle"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_jobs.py::test_agent_work_list_uses_entry_title_and_status_label -v`

Expected: FAIL，`list_agent_works` 不存在。

- [ ] **Step 3: Write minimal implementation**

在 `jobs.py` 增加：

```python
from datetime import datetime

STATUS_LABEL = {
    "active": "制作中",
    "ready": "已完成",
    "qa_failed": "质检未过",
    "abandoned": "已放弃",
}
STAGE_LABEL = {
    "plan": "计划",
    "narration": "配音",
    "avatar": "数字人",
    "render": "成片",
}


def touch(job: PremiumVideoJob) -> None:
    job.updated_at = datetime.utcnow()


def list_agent_works(session: Session) -> list[dict]:
    rows = session.query(PremiumVideoJob).all()
    rows.sort(key=lambda job: job.updated_at or job.created_at or datetime.min, reverse=True)
    works = []
    for job in rows:
        article = session.get(IngestedArticle, job.entry_article_id)
        works.append({
            "id": job.id,
            "title": article.title if article is not None and article.title else "未选素材",
            "status": job.status,
            "status_label": STATUS_LABEL.get(job.status, job.status),
            "stage": job.stage,
            "stage_label": STAGE_LABEL.get(job.stage, job.stage),
            "mode": job.mode or "execute",
            "entry_article_id": job.entry_article_id,
        })
    return works
```

`open_or_create` 在 `session.add(job)` 之前设 `job.mode = "execute"` 并调用 `touch(job)`。

`premium_video_routes.py` 的 `list_jobs` 之后、`/{job_id}` 之前：

```python
@router.get("/works")
def get_works(db=Depends(get_db)):
    from services.premium_video.jobs import list_agent_works

    return {"works": list_agent_works(db)}
```

`_job_payload` 增加 `"mode": job.mode or "execute"`。

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_jobs.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add services/premium_video/jobs.py api/routes/premium_video_routes.py tests/test_premium_jobs.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: list premium jobs as media agent works"
```

---

### Task 3: 内容包直接保存计划

**Files:**
- Modify: `services/premium_video/jobs.py`
- Modify: `api/routes/premium_video_routes.py`
- Test: `tests/test_premium_jobs.py`

**Interfaces:**
- Consumes: `validate_plan(plan, loaded_article_text, image_ids, passed_profile_ids, voice_only_profile_ids)`、`touch`
- Produces: `save_plan(session, job, lines, profile_id: str) -> list[str]`。校验失败时返回错误列表且 `job.plan_json` 不变。成功时整份替换 `lines` 和 `profile_id` 并 `touch`。`PUT /api/premium-videos/{job_id}/plan` 请求体 `{"profile_id": "", "lines": [...]}`，失败 400，`detail` 为错误用「；」连接。

- [ ] **Step 1: Write the failing test**

```python
def test_save_plan_rejects_a_number_missing_from_the_article(session):
    from services.premium_video.jobs import open_or_create, save_plan

    source = IngestionSource(id="plan-src", slug="plan-src", display_name="src", adapter_class="test")
    session.add(source)
    session.flush()
    article = IngestedArticle(
        source_id="plan-src",
        canonical_url="https://plan.example/a",
        title="计划稿",
        content_text="订单储备约500亿美元",
    )
    session.add(article)
    session.flush()
    job = open_or_create(session, article.id)
    original = job.plan_json
    errors = save_plan(session, job, [{
        "id": "l1",
        "text": "订单储备约900亿美元",
        "on_camera": False,
        "source_article_id": article.id,
        "visual": {"type": "card", "text": "订单约900亿美元", "value": "900亿"},
    }], "")
    assert errors
    assert job.plan_json == original

    saved = save_plan(session, job, [{
        "id": "l1",
        "text": "订单储备约500亿美元",
        "on_camera": False,
        "source_article_id": article.id,
        "visual": {"type": "card", "text": "订单约500亿美元", "value": "500亿"},
    }], "")
    assert saved == []
    assert "500亿" in job.plan_json
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_jobs.py::test_save_plan_rejects_a_number_missing_from_the_article -v`

Expected: FAIL，`save_plan` 不存在。

- [ ] **Step 3: Write minimal implementation**

```python
def save_plan(session: Session, job: PremiumVideoJob, lines: list, profile_id: str) -> list[str]:
    from services.premium_video.profiles import split_passed_profiles

    materials = _load_json(job.materials_json)
    plan = {"profile_id": profile_id or None, "lines": lines}
    avatar_ids, voice_ids = split_passed_profiles(session)
    errors = validate_plan(
        plan,
        loaded_article_text=_loaded_text(materials),
        image_ids={row["id"] for row in materials.get("images") or [] if isinstance(row, dict) and row.get("id")},
        passed_profile_ids=avatar_ids,
        voice_only_profile_ids=voice_ids,
    )
    if errors:
        return errors
    job.plan_json = json.dumps(plan, ensure_ascii=False)
    job.profile_id = profile_id or None
    job.error = ""
    touch(job)
    return []
```

路由：

```python
class PlanBody(BaseModel):
    profile_id: str = ""
    lines: list[dict]


@router.put("/{job_id}/plan")
def put_plan(job_id: str, payload: PlanBody, db=Depends(get_db)):
    from services.premium_video.jobs import save_plan

    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    errors = save_plan(db, job, payload.lines, payload.profile_id)
    if errors:
        raise HTTPException(status_code=400, detail="；".join(errors))
    return {"plan_json": job.plan_json, "agree_enabled": agree_enabled(db, job)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_jobs.py::test_save_plan_rejects_a_number_missing_from_the_article -v`

Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add services/premium_video/jobs.py api/routes/premium_video_routes.py tests/test_premium_jobs.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: save a premium plan from the content package"
```

---

### Task 4: 计划模式和阶段闸

**Files:**
- Create: `services/premium_video/tool_gate.py`
- Modify: `services/premium_video/dsh_bridge.py`（`invoke_skill_action` 开头）
- Modify: `services/premium_video/turns.py`（生产动作循环里，调用 `produce` 之前）
- Modify: `api/routes/premium_video_routes.py`（`agree_enabled` 与 `POST /{job_id}/mode`）
- Test: `tests/test_premium_tool_gate.py`

**Interfaces:**
- Consumes: `job.mode`、`job.stage`
- Produces: `block_reason(job, skill: str) -> str`。空字符串表示放行。`POST /api/premium-videos/{job_id}/mode` 请求体 `{"mode": "plan"|"execute"}`，其它值 400，`detail` 为「模式只能是计划或执行」。`agree_enabled` 在 `mode=="plan"` 时返回 `False`。

闸的规则：

| `skill` | `mode=plan` | `mode=execute` |
| --- | --- | --- |
| `describe_images` `open_article` `open_related` `find_related` `exclude_related` | 拒绝，原因「计划模式不执行这一步」 | 放行 |
| `narrate` | 同上 | 仅 `stage=="narration"`，否则「这一阶段还没有同意」 |
| `avatar` | 同上 | 仅 `stage=="avatar"` |
| `render` `studio` `remotion_add` | 同上 | 仅 `stage=="render"` |

- [ ] **Step 1: Write the failing test**

```python
def test_plan_mode_blocks_narration_and_execute_waits_for_the_stage():
    from services.premium_video.tool_gate import block_reason
    from src.db.models.premium_video import PremiumVideoJob

    job = PremiumVideoJob(stage="plan", mode="plan", status="active", entry_article_id="a")
    assert block_reason(job, "narrate") == "计划模式不执行这一步"
    assert block_reason(job, "open_article") == "计划模式不执行这一步"
    job.mode = "execute"
    assert block_reason(job, "narrate") == "这一阶段还没有同意"
    job.stage = "narration"
    assert block_reason(job, "narrate") == ""
    assert block_reason(job, "render") == "这一阶段还没有同意"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_tool_gate.py -v`

Expected: FAIL，模块不存在。

- [ ] **Step 3: Write minimal implementation**

`services/premium_video/tool_gate.py`：

```python
"""Refuse director skills that the current mode and stage do not allow."""
from __future__ import annotations

_PLAN_BLOCKED = {
    "describe_images",
    "open_article",
    "open_related",
    "find_related",
    "exclude_related",
    "narrate",
    "avatar",
    "render",
    "studio",
    "remotion_add",
}
_STAGE = {
    "narrate": "narration",
    "avatar": "avatar",
    "render": "render",
    "studio": "render",
    "remotion_add": "render",
}


def block_reason(job, skill: str) -> str:
    name = str(skill or "")
    if (getattr(job, "mode", None) or "execute") == "plan" and name in _PLAN_BLOCKED:
        return "计划模式不执行这一步"
    required = _STAGE.get(name)
    if required and job.stage != required:
        return "这一阶段还没有同意"
    return ""
```

`invoke_skill_action` 在读素材包之前：

```python
from services.premium_video.tool_gate import block_reason

reason = block_reason(job, skill)
if reason:
    return {"ok": False, "error": reason}
```

`turns.py` 里 `elif skill in _PRODUCTION and skill != "describe_images" and produce is not None:` 改为先取 `block_reason(job, skill)`。有原因时 `detail = reason`，不调用 `produce`。`describe_images` 分支同样先看 `block_reason`。

`agree_enabled` 第一行：

```python
if (job.mode or "execute") == "plan":
    return False
```

```python
class ModeBody(BaseModel):
    mode: str


@router.post("/{job_id}/mode")
def post_mode(job_id: str, payload: ModeBody, db=Depends(get_db)):
    from services.premium_video.jobs import touch

    job = db.get(PremiumVideoJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    if payload.mode not in {"plan", "execute"}:
        raise HTTPException(status_code=400, detail="模式只能是计划或执行")
    job.mode = payload.mode
    touch(job)
    return {"mode": job.mode, "agree_enabled": agree_enabled(db, job)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_tool_gate.py tests/test_premium_dsh_bridge.py tests/test_premium_turns.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add services/premium_video/tool_gate.py services/premium_video/dsh_bridge.py services/premium_video/turns.py api/routes/premium_video_routes.py tests/test_premium_tool_gate.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: block premium skills until the stage is agreed"
```

---

### Task 5: 文字同意和按钮走同一条推进

**Files:**
- Create: `services/premium_video/advance.py`
- Modify: `api/routes/premium_video_routes.py`（`post_agree` 改为调用它）
- Modify: `services/premium_video/turns.py`
- Test: `tests/test_premium_turns.py`

**Interfaces:**
- Consumes: `agree(session, job)`、现有 `_after_agree` 的配音/口型/渲染调用
- Produces: `advance_after_agree(session, job, previous: str) -> str`。把 `premium_video_routes._after_agree`、`_narration_notice`、`_remember`、`_has_audio`、`_timeline_lines`、`_load_optional` 原样移入这个模块。路由不再保留这些私有函数。

同一轮若 `drafts/agree.json` 为 `{"agree": true}`：计划模式不推进，并在回复里留下「计划模式不能同意」。执行模式且当前 `plan_json` 能通过 `validate_plan` 时，调用 `agree` 再 `advance_after_agree`。校验失败时留下「这一轮还不能同意」，阶段不变。这一轮已经推进之后，跳过动作列表里的 `narrate`、`avatar`、`render`、`studio`、`remotion_add`，避免配音跑两遍。素材类动作仍在同意之前执行。

- [ ] **Step 1: Write the failing test**

在 `tests/test_premium_turns.py` 追加。该文件已有 `_job` 和 `_line`。已有的 `test_agree_word_is_not_a_fixed_command` 必须继续通过：用户只说「同意」、runner 不写 `agree.json` 时，阶段仍是 `plan`。

```python
def test_agree_file_advances_out_of_plan(session, monkeypatch):
    from services.premium_video.turns import handle_text

    text = "开场白足够做一句"
    job = _job(session, plan={"profile_id": "", "lines": [_line(text)]}, materials={
        "articles": [{"id": "a1", "loaded": True, "text": text}],
        "images": [],
    })
    job.mode = "execute"
    monkeypatch.setattr("services.premium_video.advance.advance_after_agree", lambda db, current, previous: "已进入配音")

    def runner(workspace):
        (workspace / "drafts" / "agree.json").write_text('{"agree": true}', encoding="utf-8")

    message = handle_text(session, job, "同意这一版", runner=runner, produce=lambda *args: ["不应配音两次"])
    assert job.stage == "narration"
    assert "不应配音两次" not in (message.body or "")
    assert "已进入配音" in message.body


def test_plan_mode_ignores_agree_file(session):
    from services.premium_video.turns import handle_text

    text = "开场白足够做一句"
    job = _job(session, plan={"profile_id": "", "lines": [_line(text)]}, materials={
        "articles": [{"id": "a1", "loaded": True, "text": text}],
        "images": [],
    })
    job.mode = "plan"

    def runner(workspace):
        (workspace / "drafts" / "agree.json").write_text('{"agree": true}', encoding="utf-8")

    message = handle_text(session, job, "同意这一版", runner=runner)
    assert job.stage == "plan"
    assert "计划模式不能同意" in message.body
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_turns.py::test_agree_file_advances_out_of_plan tests/test_premium_turns.py::test_plan_mode_ignores_agree_file -v`

Expected: FAIL，阶段仍是 `plan`。

- [ ] **Step 3: Write minimal implementation**

把路由里的 `_after_agree` 及其只被它使用的辅助函数移到 `services/premium_video/advance.py`，函数名改为 `advance_after_agree`。`post_agree` 改为：

```python
from services.premium_video.advance import advance_after_agree

previous = job.stage
with busy(job.id):
    agree(db, job)
    notice = advance_after_agree(db, job, previous)
```

`turns.py` 在 `_accept_plan` 之后、动作循环之前读取同意文件。循环里若本轮已经调用过 `advance_after_agree`，遇到 `narrate`、`avatar`、`render`、`studio`、`remotion_add` 就 `continue`。

```python
def _agree_requested(workspace: Path) -> bool:
    path = workspace / "drafts" / "agree.json"
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    return isinstance(data, dict) and data.get("agree") is True
```

推进时用 `_accept_plan` 已经在用的 `validate_plan` 参数（装入正文、图片编号、通过试听的方案）。失败则 `notes.append("这一轮还不能同意")`。

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_turns.py tests/test_premium_video_api.py -v`

Expected: PASS。原有按钮同意测试仍通过。

- [ ] **Step 5: Commit**

```powershell
git add services/premium_video/advance.py services/premium_video/turns.py api/routes/premium_video_routes.py tests/test_premium_turns.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: advance a premium job from the agree file"
```

---

### Task 6: 按任务记住 DSH 会话

**Files:**
- Modify: `services/premium_video/dsh_runner.py`
- Test: `tests/test_premium_dsh_session.py`

**Interfaces:**
- Consumes: `drafts/job.json` 里的 `job_id`（`write_bridge_meta` 已写入）、环境变量 `APPDATA`
- Produces: `director_session_dir(job_id: str) -> Path`，目录 `%APPDATA%/AINews/premium-director/{job_id}`。`run_director` 把 `dsh_home` 设为这个目录，`DeepSeekHarness.run(..., session_id="premium-{job_id}")`。没有 `job.json` 时仍用 `workspace/session`，`session_id` 仍为 `"premium"`。

- [ ] **Step 1: Write the failing test**

```python
import sys
import types
from pathlib import Path

from contextlib import contextmanager


def test_director_reuses_one_session_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr("services.premium_video.dsh_runner.dsh_sdk_installed", lambda: True)
    monkeypatch.setattr("services.premium_video.dsh_runner.materialize_premium_profile", lambda path: None)
    monkeypatch.setattr("services.premium_video.dsh_runner.resolve_director_profile", lambda: "ainews-premium")
    monkeypatch.setattr("services.premium_video.dsh_runner.director_patches", lambda: [])
    monkeypatch.setattr("services.premium_video.dsh_runner.harness_env", lambda env: dict(env))
    monkeypatch.setattr("services.premium_video.dsh_runner._publish_session_log", lambda *args: None)

    @contextmanager
    def _noop_env(_env):
        yield

    monkeypatch.setattr("services.premium_video.dsh_runner._forced_subprocess_env", _noop_env)
    captured = {}

    class FakeHarness:
        def __init__(self, **kwargs):
            captured["dsh_home"] = kwargs["dsh_home"]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def run(self, prompt, session_id):
            captured["session_id"] = session_id

    monkeypatch.setitem(sys.modules, "deepseek_harness", types.SimpleNamespace(DeepSeekHarness=FakeHarness))
    workspace = tmp_path / "ws"
    (workspace / "drafts").mkdir(parents=True)
    (workspace / "turn.txt").write_text("你好", encoding="utf-8")
    (workspace / "drafts" / "job.json").write_text('{"job_id": "job123"}', encoding="utf-8")
    from services.premium_video.dsh_runner import run_director

    run_director(workspace)
    assert captured["session_id"] == "premium-job123"
    assert Path(captured["dsh_home"]) == tmp_path / "AINews" / "premium-director" / "job123"
```

在 `tests/test_premium_turns.py` 追加缺 dsh 的测试。该文件已有 `_job`：

```python
def test_missing_dsh_leaves_the_plan(session):
    from services.premium_video.dsh_runner import DshUnavailable
    from services.premium_video.turns import handle_text

    job = _job(session, plan={"lines": []})

    def runner(_workspace):
        raise DshUnavailable()

    message = handle_text(session, job, "写一版", runner=runner)
    assert message.body == "未检测到 dsh"
    assert job.plan_json == '{"lines": []}'
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_dsh_session.py -v`

Expected: FAIL，`dsh_home` 仍在临时 `workspace/session`，或 `session_id` 仍是 `premium`。

- [ ] **Step 3: Write minimal implementation**

```python
def director_session_dir(job_id: str) -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / ".local" / "share")
    path = Path(appdata) / "AINews" / "premium-director" / str(job_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _session_for(workspace: Path) -> tuple[Path, str]:
    meta = workspace / "drafts" / "job.json"
    if meta.is_file():
        try:
            job_id = str(json.loads(meta.read_text(encoding="utf-8")).get("job_id") or "")
        except json.JSONDecodeError:
            job_id = ""
        if job_id:
            return director_session_dir(job_id), f"premium-{job_id}"
    session_root = workspace / "session"
    session_root.mkdir(parents=True, exist_ok=True)
    return session_root, "premium"
```

`run_director` 用 `_session_for(workspace)` 的结果代替 `workspace / "session"`，并把 `harness.run` 的 `session_id` 换成返回的第二个值。`import json` 加到文件头。

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_premium_dsh_session.py tests/test_premium_turns.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add services/premium_video/dsh_runner.py tests/test_premium_dsh_session.py tests/test_premium_turns.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: keep one DSH session per premium job"
```

---

### Task 7: 旧精品地址收进自媒体 Agent

**Files:**
- Modify: `api/routes/main_routes.py`
- Modify: `static/js/shared/tab_session.js`
- Modify: `tests/js/tab_session.test.js`
- Modify: `tests/test_media_agent_page.py`（302 测试）

**Interfaces:**
- Consumes: `premiumJobId`、`openHref`、`restoreSession`、`labelFor`
- Produces: `GET /premium-video/{job_id}` 返回 302，`Location` 为 `/media-agent?work={job_id}`。`openHref("/premium-video/{id}")` 的标签页 `path` 是 `/media-agent`，`target.search` 是 `?work={id}`，`target.label` 是「自媒体 Agent」。`restoreSession` 里旧的 `/premium-video/{id}` 收成一条 `/media-agent`。`labelFor` 对旧地址也返回「自媒体 Agent」。`isShellPath` 对旧地址仍为 true，这样壳层会拦住整页跳转。

- [ ] **Step 1: Write the failing test**

把 `tests/js/tab_session.test.js` 里精品那几行改成：

```javascript
assert(s.isShellPath("/premium-video/f9e8abedca1644be8cf1847037ccd219") === true, "old premium url stays in the shell");
assert(s.labelFor("/premium-video/f9e8abedca1644be8cf1847037ccd219") === "自媒体 Agent", "old premium url uses the agent label");
const premium = s.openHref(library, "/premium-video/f9e8abedca1644be8cf1847037ccd219", 2);
assert(premium.action === "load", "old premium url opens the agent");
assert(premium.target.path === "/media-agent", "tab path is the agent");
assert(premium.target.search === "?work=f9e8abedca1644be8cf1847037ccd219", "work id is kept");
assert(premium.target.label === "自媒体 Agent", "tab label");
const restored = s.restoreSession(JSON.stringify({
  active: "/premium-video/f9e8abedca1644be8cf1847037ccd219",
  tabs: [{ path: "/premium-video/f9e8abedca1644be8cf1847037ccd219", hash: "", activatedAt: 1 }],
}));
assert(restored.tabs.length === 1 && restored.tabs[0].path === "/media-agent", "stored premium tab becomes the agent");
assert(restored.active === "/media-agent", "active path rewritten");
```

删掉原测试里「premium opens its own tab」「premium tab survives a restart」以及 `labelFor === "精品视频"` 的断言。

HTTP 测试放在 `tests/test_media_agent_page.py`。`tests/test_premium_video_api.py` 的客户端只挂了 `/api/premium-videos`，打不到页面路由。按 `tests/test_ui_p0_redesign.py` 的 `_main_routes_client` 同样方式加载 `api/routes/main_routes.py`：

```python
def test_old_premium_page_redirects_to_the_agent():
    import importlib.util
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    path = Path(__file__).resolve().parents[1] / "api" / "routes" / "main_routes.py"
    spec = importlib.util.spec_from_file_location("main_routes_redirect", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    app = FastAPI()
    app.include_router(module.router)
    response = TestClient(app).get("/premium-video/abc123xyz", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/media-agent?work=abc123xyz"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node tests/js/tab_session.test.js`

Expected: FAIL，标签仍是「精品视频」。

Run: `.\venv\Scripts\python.exe -m pytest tests/test_media_agent_page.py::test_old_premium_page_redirects_to_the_agent -v`

Expected: FAIL，返回的是 HTML 200。

- [ ] **Step 3: Write minimal implementation**

`main_routes.py`：

```python
from fastapi.responses import RedirectResponse

@router.get("/premium-video/{job_id}")
async def premium_video_page(job_id: str):
    return RedirectResponse(url=f"/media-agent?work={job_id}", status_code=302)
```

`tab_session.js` 的 `openHref` 在 `parseHref` 之后：

```javascript
const legacyId = premiumJobId(parsed.path);
if (legacyId) {
  parsed.path = "/media-agent";
  parsed.search = "?work=" + encodeURIComponent(legacyId);
  parsed.hash = "";
}
```

`parseHref` 返回的对象要能改写；若现在是常量字段，改成普通对象。

`labelFor`：

```javascript
if (premiumJobId(path)) return "自媒体 Agent";
```

`restoreSession` 在 `normalizePath` 之后、`isShellPath` 之前：若 `premiumJobId(path)` 非空，把 `path` 改成 `/media-agent`。同一会话里多条旧地址只留一条 `/media-agent`。

- [ ] **Step 4: Run test to verify it passes**

Run: `node tests/js/tab_session.test.js`

Run: `.\venv\Scripts\python.exe -m pytest tests/test_media_agent_page.py::test_old_premium_page_redirects_to_the_agent -v`

Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add api/routes/main_routes.py static/js/shared/tab_session.js tests/js/tab_session.test.js tests/test_media_agent_page.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: open legacy premium links in the media agent"
```

---

### Task 8: 资讯库按钮和粘贴都打开精品任务

**Files:**
- Modify: `services/media_agent/paste.py`
- Modify: `api/routes/media_agent_routes.py`（`post_paste`）
- Modify: `tests/media_agent_fakes.py`（`memory_session` 注册 `premium_video` 和 `knowledge_graph` 模型）
- Modify: `tests/test_media_agent_paste.py`
- Modify: `static/js/ingestion_library.js`
- Modify: `tests/test_media_agent_page.py`
- Modify: `tests/test_premium_video_api.py` 的 `test_shell_and_library_row_expose_premium_entry`

**Interfaces:**
- Consumes: `open_or_create(session, entry_article_id)`、`POST /api/premium-videos` 已返回 `{"job_id", "created"}`
- Produces: `paste_url(session, url, *, fetch) -> dict`，键为 `article_id` `job_id` `created_article` `error`。不再接收 `work`。抓取失败时 `error` 非空，且没有新的 `PremiumVideoJob`。`POST /api/media-agent/paste` 成功体为 `{"job_id", "article_id", "created_article"}`。资讯库「用 Agent 做这条」请求 `POST /api/premium-videos`，再 `openInShell("/media-agent?work=" + job_id)`。

- [ ] **Step 1: Write the failing test**

把 `tests/test_media_agent_paste.py` 的第一个测试改成：

```python
def test_paste_opens_the_premium_job_for_an_existing_article():
    from services.media_agent.paste import PASTE_SOURCE_ID, paste_url
    from services.premium_video.jobs import open_or_create
    from src.db.models.premium_video import PremiumVideoJob

    session = memory_session()
    article = make_article(session, canonical_url="https://example.com/news")
    existing = open_or_create(session, article.id)
    found = paste_url(
        session,
        "https://example.com/news?utm_source=1",
        fetch=lambda url: (_ for _ in ()).throw(AssertionError("fetched")),
    )
    assert found["job_id"] == existing.id
    assert found["created_article"] is False
    assert session.query(PremiumVideoJob).count() == 1
```

`test_paste_fetch_error_does_not_create_work` 改为断言 `PremiumVideoJob` 数量为 0，并删掉 `work=None`。`test_paste_uses_newest_duplicate` 仍断言 `article_id` 是较新的那篇。

`tests/test_media_agent_page.py` 增加：

```python
assert "做精品视频" not in library
assert "继续精品" not in library
assert "premium-video-btn" not in library
assert "/api/premium-videos" in library
```

保留「用 Agent 做这条」。

把 `tests/test_premium_video_api.py` 的 `test_shell_and_library_row_expose_premium_entry` 改成：

```python
def test_shell_keeps_legacy_premium_urls_inside_the_shell():
    shell = Path("api/routes/main_routes.py").read_text(encoding="utf-8")
    assert 'path === "/premium-video"' in shell
    assert 'path.indexOf("/premium-video/") === 0' in shell
    library = Path("static/js/ingestion_library.js").read_text(encoding="utf-8")
    assert "用 Agent 做这条" in library
    assert "做精品视频" not in library
    assert "继续精品" not in library
    runner = Path("services/premium_video/dsh_runner.py").read_text(encoding="utf-8")
    for word in ("remotion", "edge-tts", "wav2lip", "musetalk", "echomimic"):
        assert word not in runner
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_media_agent_paste.py tests/test_media_agent_page.py -v`

Expected: FAIL，`paste_url` 仍要求 `work`，或页面脚本仍含「做精品视频」。

- [ ] **Step 3: Write minimal implementation**

`paste_url` 在找到或插入稿件之后：

```python
from services.premium_video.jobs import open_or_create

job = open_or_create(session, existing.id)
return {
    "article_id": existing.id,
    "job_id": job.id,
    "created_article": created_article,
    "error": "",
}
```

删除 `work` 参数和对 `bind_article`、`open_for_article` 的调用。`memory_session` 增加：

```python
import src.db.models.premium_video  # noqa: F401
import src.db.models.knowledge_graph  # noqa: F401
```

`post_paste`：

```python
result = paste_url(db, body.url, fetch=fetch_page)
if result.get("error"):
    raise HTTPException(status_code=400, detail=result["error"])
return {
    "job_id": result["job_id"],
    "article_id": result["article_id"],
    "created_article": result["created_article"],
}
```

`ingestion_library.js`：删掉 `premium-video-btn`、`premiumActionLabel`、历史 `/premium-video/` 链接，以及只为这些按钮存在的请求。`openMediaAgent` 改为：

```javascript
async function openMediaAgent(articleId) {
    const res = await api('/api/premium-videos', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ article_id: articleId }),
    });
    openInShell('/media-agent?work=' + encodeURIComponent(res.job_id));
}
```

按钮文案保持「用 Agent 做这条」。

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_media_agent_paste.py tests/test_media_agent_page.py tests/test_premium_video_api.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add services/media_agent/paste.py api/routes/media_agent_routes.py tests/media_agent_fakes.py tests/test_media_agent_paste.py static/js/ingestion_library.js tests/test_media_agent_page.py tests/test_premium_video_api.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: open one premium job from the library and pasted links"
```

---

### Task 9: 页面改读精品任务

**Files:**
- Modify: `static/media_agent.html`
- Modify: `static/js/media_agent.js`
- Modify: `tests/test_media_agent_page.py`
- Modify: `api/routes/main_routes.py`（`/media-agent` 的文档字符串）

**Interfaces:**
- Consumes: `GET /api/premium-videos/works`、`GET /api/premium-videos/{id}`、`POST /api/premium-videos`、`POST /api/premium-videos/{id}/messages`、`POST /api/premium-videos/{id}/mode`、`POST /api/premium-videos/{id}/agree`、`PUT /api/premium-videos/{id}/plan`、`POST /api/premium-videos/{id}/profile`、`POST /api/premium-videos/{id}/abandon`、`POST /api/media-agent/paste`
- Produces: 页面不再请求 `/api/media-agent/works`。脚本缓存参数改为 `?v=20261114a`。

页面行为：

- 标题下的句子是「把一篇资讯做成成片」。三个起步保留：「从资讯库选一篇」「从热榜选一条」「粘贴链接」。
- 作品列表渲染 `works[].title`、`status_label`，`status=active` 时再显示 `stage_label`。
- 打开作品用 `?work=`。没有查询参数时读 `sessionStorage["ainews-media-agent-work"]`。打开后写回这个键。壳层切走再切回时 iframe 不带查询串，靠这个键恢复。
- 发送：先 `POST /mode`，再 `POST /messages`。回复正文来自返回的 `message.body`。
- 「同意」按钮在 `agree_enabled` 为 false 时禁用。点击 `POST /agree`。计划模式下拉把模式设为 `plan` 或 `execute`。
- 内容包列出 `plan_json.lines`。改一句后 `PUT /plan`，400 时把 `detail` 显示在该句下面，不把输入清掉。
- 成片用返回的 `video_url` 预览。不出现「去发布队列」，脚本不含 `publish_href`。
- 不含「用这篇做精品视频」。放弃调用 `POST /abandon`。
- 粘贴 `http` 开头的输入调用 `POST /api/media-agent/paste`，然后打开返回的 `job_id`。
- 「从资讯库选一篇」仍请求 `GET /api/media-agent/articles`，「从热榜选一条」仍请求 `GET /api/media-agent/hot`。点一张卡片只 `POST /api/premium-videos`，请求体 `{"article_id": id}`，再 `openWork(job_id)`。不调用 `/bind`。已打开的作品不被改绑。

- [ ] **Step 1: Write the failing test**

`tests/test_media_agent_page.py` 改为断言：

```python
assert "把一篇资讯做成成片" in html
assert "从资讯库选一篇" in html and "从热榜选一条" in html and "粘贴链接" in html
assert "用这篇做精品视频" not in script
assert "publish_href" not in script
assert "/api/media-agent/works" not in script
assert "/api/premium-videos" in script
assert "/agree" in script
assert "ainews-media-agent-work" in script
assert "window.confirm" not in script
```

删掉对「把一篇资讯做成口播成片」、`action.label`、`action.summary`、`publish_href` 必须存在的断言。

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_media_agent_page.py -v`

Expected: FAIL，HTML 仍是「把一篇资讯做成口播成片」。

- [ ] **Step 3: Write minimal implementation**

`media_agent.html` 的那句说明改为「把一篇资讯做成成片」。脚本地址改为 `/static/js/media_agent.js?v=20261114a`。同意按钮使用已有的主按钮样式，`id="agree"`。模式 `select` 的两个选项值是 `execute` 和 `plan`，文案是「执行」「计划」。

`media_agent.js` 的数据函数换成：

```javascript
const WORK_KEY = 'ainews-media-agent-work';

function remember(id) {
  if (id) sessionStorage.setItem(WORK_KEY, id);
}

function bootWorkId() {
  const fromUrl = new URLSearchParams(location.search).get('work');
  if (fromUrl) {
    remember(fromUrl);
    return fromUrl;
  }
  return sessionStorage.getItem(WORK_KEY) || '';
}

async function loadList() {
  const data = await api('/api/premium-videos/works');
  // 每个 work 一个 button.work-link，文本是 title，旁边是 status_label，active 时再加 stage_label
}

async function openWork(id) {
  remember(id);
  const data = await api('/api/premium-videos/' + encodeURIComponent(id));
  // 线程用 data.messages；内容包用 JSON.parse(data.job.plan_json).lines
  // document.getElementById('agree').disabled = !data.agree_enabled
}

async function send(text) {
  const mode = document.querySelector('#composer select').value;
  await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/mode', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode: mode }),
  });
  const data = await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/messages', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: text }),
  });
  // 追加 data.message.body 后再 openWork(current.id)
}

async function agree() {
  const button = document.getElementById('agree');
  button.setAttribute('aria-busy', 'true');
  await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/agree', { method: 'POST' });
  button.removeAttribute('aria-busy');
  await openWork(current.id);
}
```

以 `http://` 或 `https://` 开头的发送改为 `POST /api/media-agent/paste`，正文 `{"url": text}`，然后 `openWork(data.job_id)`。

删除出片入队、发布链接、精品视频跳转、视频稿字段保存。手改一句调用：

```javascript
await api('/api/premium-videos/' + encodeURIComponent(current.id) + '/plan', {
  method: 'PUT',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ profile_id: currentProfileId, lines: lines }),
});
```

失败时把错误写进该句的 `role="alert"`，保留文本框里的字。

`main_routes.py` 里 `/media-agent` 的文档字符串改为「自媒体 Agent：把一篇资讯做成成片。」

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_media_agent_page.py -v`

Expected: PASS

再用浏览器打开 `http://127.0.0.1:8088/media-agent?embed=1`：空状态有三个起步；从列表打开一条作品能看见阶段和同意按钮；计划模式下同意按钮不可用。这一步要等桌面服务在跑。服务没开就记明没做浏览器走查，不要假装走过。

- [ ] **Step 5: Commit**

```powershell
git add static/media_agent.html static/js/media_agent.js tests/test_media_agent_page.py api/routes/main_routes.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: drive the media agent page from premium jobs"
```

---

### Task 10: 数字人页文案

**Files:**
- Modify: `static/js/digital_human.js`
- Test: `tests/test_premium_profiles.py` 或新建只读字符串测试 `tests/test_digital_human_copy.py`

**Interfaces:**
- Consumes: 无
- Produces: 页面不再出现「精品视频」。三句分别是「保存并试听通过后，自媒体 Agent 里可以选用。」「配音试听已通过。自媒体 Agent 不出镜时可以选择这份方案」「试听已通过，回到自媒体 Agent 可以选择这份方案」。

- [ ] **Step 1: Write the failing test**

```python
def test_digital_human_copy_points_at_the_media_agent():
    from pathlib import Path

    script = Path("static/js/digital_human.js").read_text(encoding="utf-8")
    assert "精品视频" not in script
    assert "自媒体 Agent" in script
    assert "回到自媒体 Agent 可以选择这份方案" in script
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_digital_human_copy.py -v`

Expected: FAIL，脚本仍含「精品视频」。

- [ ] **Step 3: Write minimal implementation**

只改 `static/js/digital_human.js` 里这三句用户可见的文案，不改试听请求。

- [ ] **Step 4: Run test to verify it passes**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_digital_human_copy.py tests/test_premium_profiles.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```powershell
git add static/js/digital_human.js tests/test_digital_human_copy.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: point presenter profiles at the media agent"
```

---

## 规格覆盖

| 规格要求 | 任务 |
| --- | --- |
| 第一屏、三个起步、制作导航 | Task 9，导航已在上一版 |
| 作品即精品任务，列表四种状态加阶段 | Task 2、Task 9 |
| 旧口播作品不出现 | Task 9 不再请求 `/api/media-agent/works` |
| 发送后走 DSH，缺 dsh 不改计划 | 现有 `handle_text`，Task 6 补会话和缺 dsh 测试 |
| 计划模式不执行工具、不能同意 | Task 4、Task 5、Task 9 |
| 未同意不配音 | Task 4 |
| 同意文件和按钮同一条推进 | Task 5 |
| 内容包改计划并显示校验错误 | Task 3、Task 9 |
| 30–60 秒、质检、`video_path` | 现有配音和质检测试，本计划不改那些函数 |
| 旧地址、壳层标签 | Task 7 |
| 资讯库一个按钮、粘贴来源不进定时抓取 | Task 8 |
| 数字人页文案 | Task 10 |
| 不自动发布、不改短讯流水线 | 本计划不改那些文件 |

## 不做

- 不删除 `media_agent_works` 表和旧的出片接口。页面停止使用即可。
- 不重写 `narration.py`、`avatar.py`、`qa.py`、`materials.py`。
- 不在本计划里打安装包。
