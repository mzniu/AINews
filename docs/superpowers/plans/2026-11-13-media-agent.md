# 自媒体 Agent Implementation Plan

> 停用：2026-11-14 规格已改为 DSH 导演成片。继续执行的计划是 `docs/superpowers/plans/2026-11-14-media-agent-dsh.md`。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在「制作」导航新增自媒体 Agent，让用户把一篇资讯手改成视频稿并点选出片，按一次就走现有出片流水线。

**Architecture:** 作品只保存选择、计划和对话。文案写在资讯的 `video_draft_json`，入选图写在 `selected_images_json`。出片调用现有 `enqueue_media_job`。模型只能走封闭工具表；点选、手改、换打法和出片按钮由页面直接调接口。封面底图通过流水线配置 `cover_image_path` 传入，有值时不再调用 `pick_best_cover_image`。

**Tech Stack:** Python 3.11、pytest、SQLAlchemy、FastAPI、现有 `fact_gate`、`enqueue_media_job`、`generate_video_content`、原生 HTML/JS。

**规格：** `docs/superpowers/specs/2026-11-13-media-agent-design.md`

## Global Constraints

- 第一版只做一篇资讯到一条竖屏口播成片。页面文案是「把一篇资讯做成口播成片」。
- 一篇资讯同时只有一条作品。已绑稿的作品不能改绑到另一篇。
- 手改走现有 `PATCH /api/ingestion/articles/{id}/video-draft`。不另存一份成片稿。
- `image_selection=user` 时出片 `reuse_selected_images=true`；否则 `false`，不复用稿上旧选图。
- 入队 `trigger_reason=media_agent`，`force=true`，`generate_content=false`，`skip_if_done=false`。缺分数时用 `C` 和 `0`。
- 有 `cover_image_path` 时用它做封面底图，不调用 `pick_best_cover_image`。
- 计划模式不出片、不调用工具。按钮按一次入队，不弹确认框。对话里说出片要等用户确认那一行说明。
- 不自动发布，不取消已入队任务，不做指标看板，不开放任意命令或 DSH。
- 模型、抓取、选图在单测里注入假实现，不访问网络。

---

## File map

| Path | Responsibility |
|------|----------------|
| `src/db/models/media_agent.py` | `MediaAgentWork`、`MediaAgentMessage` |
| `tests/media_agent_fakes.py` | 内存库、来源、稿件 |
| `services/media_agent/works.py` | 新建、打开、绑定、状态、系统消息 |
| `services/media_agent/drafts.py` | 手改标记、事实校验、写回视频稿、换打法、恢复 |
| `services/media_agent/images.py` | 入选图最多 5 张、封面路径 |
| `services/media_agent/render.py` | 按钮文案、入队、进行中禁止第二次入队 |
| `services/media_agent/paste.py` | 按链接找稿或抓取写入 `media_agent_paste` |
| `services/media_agent/runner.py` | 计划模式、封闭工具、重试一次、出片确认 |
| `services/ingestion/media_pipeline.py` | 封面底图优先用配置 |
| `services/ingestion/media_pipeline_trigger.py` | 把 `cover_image_path` 留在流水线配置里 |
| `api/routes/media_agent_routes.py` | HTTP |
| `static/media_agent.html`、`static/js/media_agent.js` | 三栏页面 |
| `static/js/shared/app_nav.js`、`static/icons/sprites.svg`、`api/routes/main_routes.py` | 导航、图标、壳层、页面路由 |
| `static/js/ingestion_library.js` | 「用 Agent 做这条」 |

---

### Task 1: 作品表和测试夹具

**Files:**
- Create: `src/db/models/media_agent.py`
- Create: `tests/media_agent_fakes.py`
- Create: `tests/test_media_agent_schema.py`
- Modify: `src/db/models/__init__.py`
- Modify: `src/db/engine.py`（`init_db` 里注册模型）
- Modify: `src/db/schema_parity.py`（`register_orm_models` 里注册模型）

**Interfaces:**
- Produces: `MediaAgentWork`、`MediaAgentMessage`、`memory_session()`、`make_article(session, **kwargs) -> IngestedArticle`

- [ ] **Step 1: Write the failing test**

```python
def test_media_agent_tables_create():
    from sqlalchemy import inspect
    from tests.media_agent_fakes import memory_session

    session = memory_session()
    names = set(inspect(session.get_bind()).get_table_names())
    assert {"media_agent_works", "media_agent_messages"} <= names
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_schema.py::test_media_agent_tables_create -v`

Expected: FAIL，`tests.media_agent_fakes` 或表不存在。

- [ ] **Step 3: Write minimal implementation**

`src/db/models/media_agent.py` 用与 `premium_video.py` 相同的 `Base`、`_uuid`、`datetime.utcnow`。

`MediaAgentWork` 表名 `media_agent_works`。列：`id`、`article_id`（可空，`unique=True`）、`status` 默认 `picking`、`mode` 默认 `execute`、`plan_json` 默认 `[]`、`edited_fields_json` 默认 `[]`、`field_prev_json` 默认 `{}`、`image_selection` 默认 `auto`、`cover_image_path` 默认 `""`、`cover_template_id` 默认 `""`、`playbook_version_id` 默认 `""`、`fact_gate_json` 默认 `{}`、`media_job_id` 可空、`dirty_after_render` 默认 false、`title_edited_before_render` 默认 false、`fact_gate_bypassed` 默认 false、`render_requested_at` 可空、`stop_requested` 默认 false、`created_at`、`updated_at`。

`MediaAgentMessage` 表名 `media_agent_messages`。列：`id`、`work_id` 带索引、`role`、`body` 默认 `""`、`card_json` 默认 `""`、`created_at`。

`tests/media_agent_fakes.py`：

```python
def memory_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.db.engine import Base
    import src.db.models.ingestion  # noqa: F401
    import src.db.models.media_agent  # noqa: F401

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def make_article(session, **kwargs):
    from src.db.models.ingestion import IngestedArticle, IngestionSource

    source = session.get(IngestionSource, "src")
    if source is None:
        source = IngestionSource(
            id="src",
            slug="src",
            display_name="src",
            adapter_class="manual",
            enabled=False,
        )
        session.add(source)
        session.flush()
    article = IngestedArticle(
        source_id="src",
        canonical_url=kwargs.pop("canonical_url", "https://example.com/a"),
        title=kwargs.pop("title", "示例稿"),
        content_text=kwargs.pop("content_text", "正文没有数字"),
        **kwargs,
    )
    session.add(article)
    session.flush()
    return article
```

在 `src/db/models/__init__.py`、`init_db`、`register_orm_models` 三处各加一行 `import src.db.models.media_agent`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_schema.py::test_media_agent_tables_create -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/db/models/media_agent.py src/db/models/__init__.py src/db/engine.py src/db/schema_parity.py tests/media_agent_fakes.py tests/test_media_agent_schema.py
git commit -m "feat: add media agent work tables"
```

---

### Task 2: 打开作品和状态

**Files:**
- Create: `services/media_agent/__init__.py`
- Create: `services/media_agent/works.py`
- Create: `tests/test_media_agent_works.py`

**Interfaces:**
- Consumes: `MediaAgentWork`、`memory_session`、`make_article`
- Produces: `create_work(session) -> MediaAgentWork`、`list_works(session) -> list[MediaAgentWork]`、`open_for_article(session, article_id) -> tuple[MediaAgentWork, bool]`、`refresh_status(session, work) -> str`、`STATUS_LABELS: dict[str, str]`

- [ ] **Step 1: Write the failing test**

```python
def test_one_work_per_article_and_status_ignores_old_video():
    from tests.media_agent_fakes import make_article, memory_session
    from services.media_agent.works import STATUS_LABELS, open_for_article

    session = memory_session()
    article = make_article(session, generated_video_path="old.mp4", video_draft_json='{"main_line1":"标题"}')
    first, created = open_for_article(session, article.id)
    again, created_again = open_for_article(session, article.id)
    assert created is True
    assert created_again is False
    assert again.id == first.id
    assert again.status == "ready"
    assert STATUS_LABELS["ready"] == "待出片"
```

再写 `test_status_follows_job`：作品写入 `media_job_id` 后，任务 `pending` 为 `rendering`，`succeeded` 且稿有 `generated_video_path` 为 `rendered`，`failed` 为 `failed`。没有稿时 `create_work` 的状态是 `picking`，列表按 `updated_at` 新的在前。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_works.py -v`

Expected: FAIL，`services.media_agent.works` 不存在。

- [ ] **Step 3: Write minimal implementation**

`STATUS_LABELS` 固定为：`picking` 待选素材、`drafting` 待改文案、`ready` 待出片、`rendering` 出片中、`rendered` 已出片、`failed` 出片失败。

`refresh_status`：有 `media_job_id` 时读 `MediaGenerationJob`。`pending` 或 `running` 写成 `rendering` 并返回。`succeeded` 且稿的 `generated_video_path` 非空写成 `rendered`。任务存在但不是前两种成功情况写成 `failed`。没有任务时，无 `article_id` 为 `picking`；视频稿 `main_line1` 非空为 `ready`，否则 `drafting`。

`open_for_article` 按 `article_id` 查找。找到就刷新状态并返回 `(work, False)`。否则新建、`flush`、刷新状态、写一条 `role=system` 的消息 `已选定《标题》`，返回 `(work, True)`。稿不存在抛 `ValueError`。

`create_work` 新建 `picking`。`list_works` 按 `updated_at` 降序。每次改作品把 `updated_at` 设为 `datetime.utcnow()`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_works.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/media_agent/__init__.py services/media_agent/works.py tests/test_media_agent_works.py
git commit -m "feat: open one media agent work per article"
```

---

### Task 3: 绑定主素材

**Files:**
- Modify: `services/media_agent/works.py`
- Modify: `tests/test_media_agent_works.py`

**Interfaces:**
- Consumes: `create_work`、`open_for_article`
- Produces: `bind_article(session, work, article_id) -> MediaAgentWork`

- [ ] **Step 1: Write the failing test**

```python
def test_bind_does_not_move_an_already_bound_work():
    from tests.media_agent_fakes import make_article, memory_session
    from services.media_agent.works import bind_article, create_work

    session = memory_session()
    first = make_article(session, canonical_url="https://example.com/1", title="甲")
    second = make_article(session, canonical_url="https://example.com/2", title="乙")
    work = create_work(session)
    bound = bind_article(session, work, first.id)
    other = bind_article(session, bound, second.id)
    assert bound.article_id == first.id
    assert other.id != bound.id
    assert other.article_id == second.id
```

再断言未绑作品点已有作品的稿时，返回那条已有作品，不把当前空作品绑上去。绑定成功时有系统消息 `已选定《甲》`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_works.py::test_bind_does_not_move_an_already_bound_work -v`

Expected: FAIL，`bind_article` 未定义。

- [ ] **Step 3: Write minimal implementation**

`bind_article`：当前 `article_id` 已是目标则刷新后返回自己。当前已绑其他稿，或目标稿已有作品，都返回 `open_for_article` 的那条，不改当前 `article_id`。当前未绑且目标无人占用时，写上 `article_id`，追加系统消息，刷新状态。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_works.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/media_agent/works.py tests/test_media_agent_works.py
git commit -m "feat: bind a media agent work without stealing another article"
```

---

### Task 4: 手改标记和事实校验

**Files:**
- Create: `services/media_agent/drafts.py`
- Create: `tests/test_media_agent_drafts.py`

**Interfaces:**
- Consumes: `MediaAgentWork`、`fact_gate`
- Produces: `DRAFT_FIELDS`、`mark_edited(session, work, field)`、`refresh_fact_gate(session, work) -> dict`、`note_user_edit(work)`

- [ ] **Step 1: Write the failing test**

```python
def test_fact_gate_names_the_field_and_edit_does_not_clear_on_invalid():
    import json
    from tests.media_agent_fakes import make_article, memory_session
    from services.media_agent.drafts import mark_edited, refresh_fact_gate
    from services.media_agent.works import open_for_article

    session = memory_session()
    article = make_article(session, content_text="增长两成", video_draft_json=json.dumps({
        "main_line1": "增长 10 倍",
        "summary": "口播",
    }, ensure_ascii=False))
    work, _ = open_for_article(session, article.id)
    gate = refresh_fact_gate(session, work)
    assert gate["passed"] is False
    assert any(item["field"] == "main_line1" for item in gate["violations"])
    mark_edited(session, work, "summary")
    assert "summary" in json.loads(work.edited_fields_json)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_drafts.py::test_fact_gate_names_the_field_and_edit_does_not_clear_on_invalid -v`

Expected: FAIL，模块不存在。

- [ ] **Step 3: Write minimal implementation**

`DRAFT_FIELDS` 为 `main_line1`、`main_line2`、`short_title`、`sub_title`、`sub_title2`、`summary`、`tags`、`first_comment`。

`refresh_fact_gate` 读取 `video_draft_json`。校验文本按顺序拼接非空的 `main_line1`、`main_line2`、`sub_title`、`sub_title2`、`summary`。对照 `content_text`，正文空则对照稿的 `summary` 字段以外的来源：用 `article.summary`，再空则用空字符串。调用 `fact_gate`。每个 violation 标到第一个包含该字符串的字段。结果写入 `fact_gate_json`。

`mark_edited` 只接受 `DRAFT_FIELDS`。把字段名放进 `edited_fields_json`，并调用 `note_user_edit`。`note_user_edit` 在 `render_requested_at` 非空时把 `dirty_after_render` 设为 true，并更新 `updated_at`。不在这里改视频稿；稿仍由现有 PATCH 写入。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_drafts.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/media_agent/drafts.py tests/test_media_agent_drafts.py
git commit -m "feat: track hand edits and field-level fact gate"
```

---

### Task 5: 写回视频稿、重写一段、换打法和恢复

**Files:**
- Modify: `services/media_agent/drafts.py`
- Modify: `tests/test_media_agent_drafts.py`

**Interfaces:**
- Consumes: `DRAFT_FIELDS`、`mark_edited`、`refresh_fact_gate`
- Produces: `apply_generated_draft(session, work, generated, *, replace_fields) -> dict`、`restore_field(session, work, field) -> str`、`switch_playbook(session, work, generated, *, keep_fields, playbook_version_id) -> str`、`rewrite_unedited_violations(session, work, generated) -> str`

- [ ] **Step 1: Write the failing test**

```python
def test_switch_playbook_keeps_checked_fields():
    import json
    from tests.media_agent_fakes import make_article, memory_session
    from services.media_agent.drafts import mark_edited, switch_playbook
    from services.media_agent.works import open_for_article

    session = memory_session()
    article = make_article(session, video_draft_json=json.dumps({
        "main_line1": "手改标题",
        "summary": "旧口播",
    }, ensure_ascii=False))
    work, _ = open_for_article(session, article.id)
    mark_edited(session, work, "main_line1")
    note = switch_playbook(session, work, {"main_line1": "新标题", "summary": "新口播"}, keep_fields=["main_line1"], playbook_version_id="pb1")
    saved = json.loads(article.video_draft_json)
    assert saved["main_line1"] == "手改标题"
    assert saved["summary"] == "新口播"
    assert "main_line1" in json.loads(work.edited_fields_json)
    assert "summary" not in json.loads(work.edited_fields_json)
    assert "主标题第一行" in note
```

同文件再放三个测试。`test_apply_skips_fields_outside_replace_set`：已改的 `main_line1` 在 `replace_fields={"summary"}` 时保持原文。`test_restore_field_marks_edited`：覆盖口播后 `restore_field(session, work, "summary")` 回到旧口播，且 `summary` 重新出现在 `edited_fields_json`。`test_rewrite_unedited_violations_leaves_hand_edits`：`main_line1` 已改且含违规词，`summary` 未改且含违规词；`rewrite_unedited_violations` 只替换 `summary`。两个字段都已改时不写稿，返回文本包含 `仍要出片`。没有已改字段时 `switch_playbook` 的说明是 `已按新打法重写全文`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_drafts.py::test_switch_playbook_keeps_checked_fields -v`

Expected: FAIL，`switch_playbook` 未定义。

- [ ] **Step 3: Write minimal implementation**

`apply_generated_draft` 读取现有视频稿。对 `replace_fields` 里的每个字段，先把旧值放进 `field_prev_json`，再写新值，并从 `edited_fields_json` 去掉该字段。不在 `replace_fields` 里的字段保持原字。用 `json.dumps(..., ensure_ascii=False)` 写回 `video_draft_json`。然后 `refresh_fact_gate` 和 `refresh_status`。返回写回后的稿。

`restore_field` 从 `field_prev_json` 取回该字段。没有旧值抛 `ValueError("没有上一版")`。写回稿，把字段放进 `edited_fields`，刷新校验和状态。

`switch_playbook` 把 `playbook_version_id` 记到作品上。`keep_fields` 以外的 `DRAFT_FIELDS` 进入 `replace_fields`。调用 `apply_generated_draft`。没有需要保留的已改字段时，追加系统消息 `已按新打法重写全文`。否则消息写明保留了哪些中文名：`main_line1` 主标题第一行、`main_line2` 主标题第二行、`short_title` 短标题、`sub_title` 副标题、`sub_title2` 副标题第二行、`summary` 口播、`tags` 标签、`first_comment` 首评。返回这条消息。

`rewrite_unedited_violations` 用当前 `fact_gate_json` 找出违规字段，去掉其中属于 `edited_fields` 的字段。剩下的字段从 `generated` 写入。一个都不剩时不写稿，返回 `这些字段是手改的，仍要出片或重写这一段`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_drafts.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/media_agent/drafts.py tests/test_media_agent_drafts.py
git commit -m "feat: rewrite a media agent draft while keeping checked edits"
```

---

### Task 6: 入选图

**Files:**
- Create: `services/media_agent/images.py`
- Create: `tests/test_media_agent_images.py`

**Interfaces:**
- Consumes: `filter_renderable_image_dicts`、`note_user_edit`
- Produces: `set_selected_images(session, work, images) -> list[dict]`、`MAX_SELECTED_IMAGES = 5`

- [ ] **Step 1: Write the failing test**

```python
def test_sixth_image_is_rejected_and_user_selection_is_stored(tmp_path, monkeypatch):
    import json
    from PIL import Image
    from tests.media_agent_fakes import make_article, memory_session
    from services.media_agent.images import set_selected_images
    from services.media_agent.works import open_for_article

    session = memory_session()
    article = make_article(session)
    work, _ = open_for_article(session, article.id)
    images = []
    for index in range(6):
        path = tmp_path / f"{index}.png"
        Image.new("RGB", (120, 120), (index, 0, 0)).save(path)
        images.append({"local_path": str(path), "source_type": "article_image", "source_id": str(index)})
    try:
        set_selected_images(session, work, images)
    except ValueError as exc:
        assert "已满" in str(exc)
    else:
        raise AssertionError("expected full selection to fail")
    saved = set_selected_images(session, work, images[:2])
    assert len(saved) == 2
    assert work.image_selection == "user"
    assert len(json.loads(article.selected_images_json)) == 2
```

再写一张 10×10 的图被 `filter_renderable_image_dicts` 丢掉后，若一张不剩，作品仍是 `image_selection=auto`，并抛 `ValueError`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_images.py -v`

Expected: FAIL，模块不存在。

- [ ] **Step 3: Write minimal implementation**

超过 5 张抛 `ValueError("入选已满，最多 5 张")`。先 `filter_renderable_image_dicts`。结果为空抛 `ValueError("没有可渲染的图")`，不改 `image_selection`。否则把结果写入 `selected_images_json`，`image_selection=user`，调用 `note_user_edit`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_images.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/media_agent/images.py tests/test_media_agent_images.py
git commit -m "feat: store up to five user-picked render images"
```

---

### Task 7: 封面底图进入出片配置

**Files:**
- Modify: `services/ingestion/media_pipeline_trigger.py`
- Modify: `services/ingestion/media_pipeline.py`（封面来源那一段）
- Create: `services/media_agent/images.py` 中的 `set_cover`
- Create: `tests/test_media_agent_cover.py`

**Interfaces:**
- Consumes: `load_media_pipeline_config`、`pick_best_cover_image`
- Produces: `resolve_cover_source(session, article_id, cfg) -> dict | None`、`set_cover(session, work, local_path, template_id="") -> None`

- [ ] **Step 1: Write the failing test**

```python
def test_cover_path_is_kept_and_skips_picker(monkeypatch):
    from services.ingestion.media_pipeline import resolve_cover_source
    from services.ingestion.media_pipeline_trigger import load_media_pipeline_config

    monkeypatch.setattr(
        "services.ingestion.media_pipeline.pick_best_cover_image",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("picker called")),
    )
    cfg = load_media_pipeline_config({"cover_image_path": "covers/picked.png", "generate_content": False})
    assert cfg["cover_image_path"] == "covers/picked.png"
    assert cfg["generate_content"] is False
    assert resolve_cover_source(None, "article", cfg) == {"local_path": "covers/picked.png"}
```

再写没有 `cover_image_path` 时，`resolve_cover_source` 调用 `pick_best_cover_image`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_cover.py -v`

Expected: FAIL，配置里没有 `cover_image_path` 或函数不存在。

- [ ] **Step 3: Write minimal implementation**

`load_media_pipeline_config` 在套用 `_FLAT_OVERRIDE_KEYS` 之后，若传入配置含 `cover_image_path`，把它放进返回字典。

`resolve_cover_source`：`str(cfg.get("cover_image_path") or "").strip()` 非空时返回 `{"local_path": path}`。否则返回 `pick_best_cover_image(session, article_id)`。

`run_media_pipeline` 里原来调用 `pick_best_cover_image` 的地方改为 `resolve_cover_source(session, article.id, cfg)`。

`set_cover` 把路径和模板 id 写到作品上。路径空则清空 `cover_image_path`。调用 `note_user_edit`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_cover.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/ingestion/media_pipeline.py services/ingestion/media_pipeline_trigger.py services/media_agent/images.py tests/test_media_agent_cover.py
git commit -m "feat: pass a chosen cover image into the media pipeline"
```

---

### Task 8: 同意并出片

**Files:**
- Create: `services/media_agent/render.py`
- Create: `tests/test_media_agent_render.py`

**Interfaces:**
- Consumes: `enqueue_media_job`、`refresh_status`、`refresh_fact_gate`
- Produces: `render_action(session, work) -> dict`、`enqueue_work_render(session, work) -> dict`

- [ ] **Step 1: Write the failing test**

```python
def test_render_enqueues_once_and_records_bypass():
    import json
    from tests.media_agent_fakes import make_article, memory_session
    from services.media_agent.render import enqueue_work_render, render_action
    from services.media_agent.works import open_for_article
    from src.db.models.ingestion import MediaGenerationJob

    session = memory_session()
    article = make_article(session, video_draft_json=json.dumps({"main_line1": "增长 10 倍", "summary": "口播"}, ensure_ascii=False), content_text="没有这个数字")
    work, _ = open_for_article(session, article.id)
    action = render_action(session, work)
    assert action["label"] == "仍要出片（自动选图）"
    assert "开始后会新增一条出片任务" in action["summary"]
    assert action["confirm"] is False
    first = enqueue_work_render(session, work)
    assert first["enqueued"] is True
    job = session.get(MediaGenerationJob, first["job_id"])
    assert job.trigger_reason == "media_agent"
    payload = json.loads(job.payload_json)
    config = payload["pipeline_config"]
    assert config["generate_content"] is False
    assert config["reuse_selected_images"] is False
    assert config["skip_if_done"] is False
    assert work.fact_gate_bypassed is True
    stored = json.loads(job.payload_json)
    second = enqueue_work_render(session, work)
    assert second["enqueued"] is False
    assert json.loads(session.get(MediaGenerationJob, first["job_id"]).payload_json) == stored
```

再写：`image_selection=user` 且校验通过时，按钮是 `同意并出片`，配置 `reuse_selected_images=true`，并带上 `cover_image_path`。`mode=plan` 时 `enabled` 为 false，说明是 `切换到执行后才能出片`。入队后改稿使 `dirty_after_render` 为 true 时，任务仍在跑则 `用新稿再出一条` 不可用，说明含 `当前成片完成后可再用新稿出一条`。任务 `succeeded` 且有成片路径时，`publish_href` 为 `/publish-queue`；此前 `publish_href` 为空。缺 `score_grade` 时入队分数是 `C` 和 `0`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_render.py -v`

Expected: FAIL，模块不存在。

- [ ] **Step 3: Write minimal implementation**

`render_action` 先调用 `refresh_fact_gate`。返回 `enabled`、`label`、`summary`、`reason`、`confirm`、`publish_href`。`confirm` 恒为 false。`summary` 包含 `main_line1`、入选张数或 `自动选图`、`事实校验通过` 或 `事实校验未通过`，以及 `开始后会新增一条出片任务`。

没有主标题时 `enabled=false`。`mode=plan` 时 `enabled=false`，`reason` 为 `切换到执行后才能出片`。状态 `rendering` 时 `enabled=false`，`label` 为 `出片中`；若 `dirty_after_render`，`reason` 为 `当前成片完成后可再用新稿出一条`。状态 `failed` 或已出片后又改过时，`label` 为 `再出一条` 或 `用新稿再出一条`，`enabled=true`。其余按规格的四个按钮文案。`publish_href` 只在状态 `rendered` 时为 `/publish-queue`。

`enqueue_work_render` 在 `enabled` 为 false 时返回 `{"enqueued": False, "reason": action["reason"]}`，不建任务。否则调用 `enqueue_media_job`，`trigger_reason="media_agent"`，`force=True`，分数用稿上的值，缺省 `C` 和 `0.0`。配置键按 Global Constraints，另加 `prepare_video=true`、`render_video=true`、`render_cover=true`。用户选了封面才放 `cover_image_path` 和已有的 `render_template_id`。返回的任务为 None 时不覆盖已有 `payload_json`。成功则写 `media_job_id`、`status=rendering`、`dirty_after_render=false`、`title_edited_before_render`（`main_line1` 或 `main_line2` 在已改列表里）、`fact_gate_bypassed`（当前校验未通过）、`render_requested_at`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_render.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/media_agent/render.py tests/test_media_agent_render.py
git commit -m "feat: enqueue a media agent cut without a second confirm"
```

---

### Task 9: 粘贴链接

**Files:**
- Create: `services/media_agent/paste.py`
- Create: `tests/test_media_agent_paste.py`

**Interfaces:**
- Consumes: `canonicalize_url`、`bind_article`、`create_work`
- Produces: `PASTE_SOURCE_ID = "media_agent_paste"`、`paste_url(session, url, *, work, fetch) -> dict`

- [ ] **Step 1: Write the failing test**

```python
def test_paste_opens_existing_article_and_disabled_source_is_not_scheduled():
    from tests.media_agent_fakes import make_article, memory_session
    from services.media_agent.paste import PASTE_SOURCE_ID, paste_url
    from services.media_agent.works import create_work, open_for_article
    from src.db.models.ingestion import IngestionSource

    session = memory_session()
    article = make_article(session, canonical_url="https://example.com/news")
    existing, _ = open_for_article(session, article.id)
    blank = create_work(session)
    found = paste_url(session, "https://example.com/news?utm=1", work=blank, fetch=lambda url: (_ for _ in ()).throw(AssertionError("fetched")))
    assert found["work_id"] == existing.id
    assert found["created_article"] is False

    def fetch(_url):
        return {"title": "新稿", "content_text": "正文", "images": []}

    created = paste_url(session, "https://example.com/new", work=None, fetch=fetch)
    source = session.get(IngestionSource, PASTE_SOURCE_ID)
    assert source.enabled is False
    assert created["created_article"] is True
    assert source.schedule_cron == ""
```

抓取函数抛错时返回 `{"error": "..."}`，不新建作品。同一 `canonical_url` 多条稿时取 `created_at` 最新的一条。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_paste.py -v`

Expected: FAIL，模块不存在。

- [ ] **Step 3: Write minimal implementation**

`paste_url` 用 `canonicalize_url`。按 `canonical_url` 查询，`created_at` 降序取第一条。命中则 `bind_article` 或 `open_for_article`，不调用 `fetch`。未命中时调用 `fetch`。异常转成 `{"error": str(exc)}`。成功则确保来源 `media_agent_paste` 存在：`enabled=False`，`schedule_cron=""`，`adapter_class="manual"`，`display_name="粘贴链接"`。插入 `IngestedArticle`，正文写入 `content_text`。`images` 里每一项写成 `ArticleImage`，`original_url` 必填，`local_path`、`sort_order`、`download_status` 按抓取结果填写，缺省 `download_status="stored"`。`work` 为空时 `open_for_article`；否则 `bind_article`。返回 `article_id`、`work_id`、`created_article`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_paste.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/media_agent/paste.py tests/test_media_agent_paste.py
git commit -m "feat: paste a url into the media agent library"
```

---

### Task 10: 封闭工具循环

**Files:**
- Create: `services/media_agent/runner.py`
- Create: `tests/test_media_agent_runner.py`

**Interfaces:**
- Consumes: `apply_generated_draft`、`enqueue_work_render`、`bind_article`、`render_action`
- Produces: `TOOL_NAMES`、`run_turn(session, work, text, *, complete, tools) -> list[dict]`

`complete(messages) -> str` 返回 JSON：`{"say": str, "plan": list[str], "tool": {"name": str, "arguments": dict} | null}`。`tools` 是名字到函数的字典，测试注入。

- [ ] **Step 1: Write the failing test**

```python
def test_plan_mode_stores_plan_and_ignores_tools():
    import json
    from tests.media_agent_fakes import memory_session
    from services.media_agent.runner import run_turn
    from services.media_agent.works import create_work

    session = memory_session()
    work = create_work(session)
    work.mode = "plan"

    def complete(_messages):
        return json.dumps({"say": "先看计划", "plan": ["找稿", "写文案", "出片"], "tool": {"name": "search_articles", "arguments": {"q": "x"}}})

    called = {}
    run_turn(session, work, "做一条", complete=complete, tools={"search_articles": lambda **kwargs: called.setdefault("hit", True)})
    assert json.loads(work.plan_json) == ["找稿", "写文案", "出片"]
    assert called == {}
```

同文件再放 `test_tool_retries_once_then_stops`。工具函数前两次抛 `RuntimeError("暂时失败")`，第三次若被调用则把 `called["extra"]` 设为 true。`complete` 始终返回 `search_articles`。断言消息里有一张 `state=error` 的卡片，且 `called.get("extra")` 不为 true。

再放 `test_start_video_waits_for_confirm`。执行模式下第一条用户消息让 `complete` 返回 `start_video`。断言没有 `MediaGenerationJob`，最后一条 Agent 消息的 `card_json` 含 `awaiting_render_confirm`，正文含 `开始后会新增一条出片任务`。下一次 `run_turn(..., "确认")` 后存在 `trigger_reason=media_agent` 的任务。`complete` 在第二次不应再被要求出片：若用户文本是 `确认`、`同意` 或 `出片`，`run_turn` 在调用 `complete` 之前就入队。

再放 `test_unknown_tool_does_not_run`。`complete` 返回 `{"say":"","plan":[],"tool":{"name":"shell","arguments":{}}}`。断言工具字典未被调用，Agent 正文以 `我只能做这几件事` 开头。

再放 `test_draft_copy_asks_before_overwriting_edits`。稿的 `main_line1` 已在 `edited_fields_json`。工具返回 `draft_copy`，参数 `fields` 为 `["main_line1"]` 且没有 `overwrite`。断言视频稿原文仍在，Agent 正文含 `是否覆盖`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_runner.py -v`

Expected: FAIL，模块不存在。

- [ ] **Step 3: Write minimal implementation**

`TOOL_NAMES` 为 `search_articles`、`open_article`、`search_hot`、`rank_playbook`、`draft_copy`、`fact_check`、`pick_images`、`render_cover`、`start_video`、`ask_user`。

计划模式只保存 3 到 7 条的 `plan`。条数不对则消息说明计划需要 3 到 7 步，不写 `plan_json`。忽略 `tool`。

执行模式每次只执行一个工具。未知名字写成 Agent 消息 `我只能做这几件事：` 加上名单。`draft_copy` 在目标字段与 `edited_fields` 相交且 `overwrite` 不为 true 时，不调用工具，询问是否覆盖。`start_video` 先写说明；只有上一条 Agent 卡片 `awaiting_render_confirm=true` 且本条用户文本是 `确认`、`同意` 或 `出片` 时才入队。

工具异常时用同一参数再调用一次。第二次仍异常则写失败卡片并结束本轮。`stop_requested` 在工具返回后检查，为 true 则清回 false 并停止。卡片写入 `card_json`：`name`、`state`（`done` 或 `error`）、`detail` 一行。不把整篇口播放进 `body`。

`services/media_agent/tool_impl.py` 提供 `build_tools(session, work) -> dict`。键就是 `TOOL_NAMES` 里除 `ask_user` 外的名字。`ask_user` 不注册，runner 看到这个名字时只把 `arguments["question"]` 写成 Agent 消息。

- `search_articles` 调用资讯列表查询，返回 `{items:[{id,title}]}`。`len(items)==1` 时 runner 再调用 `bind_article`。
- `search_hot` 返回热榜条目标题。参数 `title` 有值时按标题在资讯库查找：一篇则 `bind_article`，多篇则把候选放进卡片，零篇则 `detail` 为 `没有对应资讯`。
- `draft_copy` 调用 `generate_video_content`，`replace_fields` 是 `arguments["fields"]` 减去已改字段；`overwrite` 为 true 时不减。
- `pick_images` 调用 `select_video_flash_images`，把 `images` 放进卡片。`image_selection` 已是 `user` 时不写 `selected_images_json`。
- `render_cover` 用作品的 `cover_image_path` 或 `pick_best_cover_image` 的路径调用 `render_article_cover`。
- `start_video` 由 runner 直接调用 `enqueue_work_render`，不放进 `build_tools`。
- `fact_check` 调用 `refresh_fact_gate`。`rank_playbook` 把选中的 `playbook_version_id` 写到作品上。`open_article` 只返回标题、正文和图片，不绑定。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_runner.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/media_agent/runner.py services/media_agent/tool_impl.py tests/test_media_agent_runner.py
git commit -m "feat: run media agent turns through a closed tool list"
```

---

### Task 11: HTTP 接口

**Files:**
- Create: `api/routes/media_agent_routes.py`
- Create: `tests/test_media_agent_api.py`
- Modify: `web_server.py`（注册路由）

**Interfaces:**
- Consumes: Task 2 到 Task 10 的函数
- Produces: 前缀 `/api/media-agent`

- [ ] **Step 1: Write the failing test**

用 FastAPI `TestClient`，按 `tests/test_premium_video_api.py` 的方式覆盖 `get_db`。断言：

- `POST /api/media-agent/works` 不带稿时状态文案是 `待选素材`。
- `POST /api/media-agent/works/open` 同一 `article_id` 两次返回同一个 `id`。
- `POST /api/media-agent/works/{id}/edited-fields` 在稿已经由测试直接写好后，把字段记入响应的 `edited_fields`。
- `POST /api/media-agent/works/{id}/render` 返回 `enqueued=true`，响应里没有 `confirm` 弹窗字段为 true。
- `POST /api/media-agent/works/{id}/messages` 在计划模式返回的 `plan` 有内容，且注入的工具没被调用。测试通过参数 `complete` 不可行时，把路由里的 `complete` 换成可 monkeypatch 的 `services.media_agent.runner.default_complete`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_api.py -v`

Expected: FAIL，路由未注册。

- [ ] **Step 3: Write minimal implementation**

路由与函数对应：

| 方法与路径 | 调用 |
| --- | --- |
| `POST /works` | `create_work` |
| `GET /works` | `list_works`，每条带 `STATUS_LABELS` |
| `GET /works/{id}` | 作品、消息、`render_action`、稿和入选图 |
| `POST /works/open` | `open_for_article` |
| `POST /works/{id}/bind` | `bind_article` |
| `POST /works/{id}/mode` | 只接受 `plan` 或 `execute` |
| `POST /works/{id}/edited-fields` | `mark_edited`，字段不在名单里返回 400 |
| `POST /works/{id}/restore` | `restore_field` |
| `POST /works/{id}/rewrite-field` | `generate_video_content` 后只替换该字段 |
| `POST /works/{id}/switch-playbook` | `switch_playbook` |
| `POST /works/{id}/images` | `set_selected_images` |
| `POST /works/{id}/cover` | `set_cover` |
| `POST /works/{id}/render` | `enqueue_work_render` |
| `POST /paste` | `paste_url`，`fetch` 用 `CrawlerService.get_page_content` 和 `extract_content` |
| `GET /articles?q=` | 现有资讯查询，返回卡片字段：`id`、`title`、`source`、`published_at`、一行摘要 |
| `GET /hot` | 现有热榜快照的条目标题 |
| `POST /works/{id}/messages` | `run_turn` |
| `POST /works/{id}/stop` | 把 `stop_requested` 设为 true |
| `POST /works/{id}/playbook` | 只写 `playbook_version_id`，不重写稿 |
| `POST /works/{id}/fix-facts` | `rewrite_unedited_violations` |
| `GET /works/{id}` 的 `can_draft` | 稿的 `content_text` 或 `summary` 去空白后非空则为 true |

作品不存在返回 404。页面保存文案仍走现有 PATCH，成功后再调 `edited-fields`。

在 `web_server.py` 导入并 `include_router`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_api.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add api/routes/media_agent_routes.py web_server.py tests/test_media_agent_api.py
git commit -m "feat: expose the media agent over HTTP"
```

---

### Task 12: 页面、导航和资讯库入口

**Files:**
- Create: `static/media_agent.html`
- Create: `static/js/media_agent.js`
- Modify: `static/js/shared/app_nav.js`（「制作」分组第一项）
- Modify: `static/icons/sprites.svg`
- Modify: `api/routes/main_routes.py`（`/media-agent` 与壳层 `ALLOW`）
- Modify: `static/js/ingestion_library.js`
- Create: `tests/test_media_agent_page.py`

**Interfaces:**
- Consumes: `/api/media-agent`、`/premium-video` 的现有打开方式、`PATCH /api/ingestion/articles/{id}/video-draft`

- [ ] **Step 1: Write the failing test**

```python
def test_media_agent_page_is_in_the_make_group():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    nav = (root / "static/js/shared/app_nav.js").read_text(encoding="utf-8")
    html = (root / "static/media_agent.html").read_text(encoding="utf-8")
    library = (root / "static/js/ingestion_library.js").read_text(encoding="utf-8")
    shell = (root / "api/routes/main_routes.py").read_text(encoding="utf-8")
    sprites = (root / "static/icons/sprites.svg").read_text(encoding="utf-8")
    make = nav.split("label: '制作'", 1)[1].split("label: '发布中心'", 1)[0]
    assert make.index("自媒体 Agent") < make.index("打法学习")
    assert 'href: \'/media-agent\'' in make
    assert "把一篇资讯做成口播成片" in html
    assert "从资讯库选一篇" in html and "从热榜选一条" in html and "粘贴链接" in html
    assert "用 Agent 做这条" in library
    assert '"/media-agent":1' in shell
    assert 'id="icon-agent"' in sprites
```

再断言页面脚本没有 `window.confirm`，出片按钮读取接口返回的 `label` 和 `summary`，发布链接只在 `publish_href` 非空时渲染。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_media_agent_page.py -v`

Expected: FAIL，页面或导航不存在。

- [ ] **Step 3: Write minimal implementation**

`app_nav.js` 的「制作」数组第一项：`href: '/media-agent'`，`label: '自媒体 Agent'`，`icon: 'agent'`。

`sprites.svg` 增加 `icon-agent`：24×24，一个圆角方框加一条斜线，风格与 `icon-playbook` 相同。

`main_routes.py` 的 `ALLOW` 加入 `"/media-agent":1`。新增 `GET /media-agent`，返回 `static/media_agent.html`。

页面三栏：`#work-list`、`#thread`、`#package`。第一屏标题下写「把一篇资讯做成口播成片」。没有作品时 `#package` 只有三个按钮 `#start-library`、`#start-hot`、`#start-paste`，不渲染文案输入框。

`media_agent.js`：

- 列表用 `GET /api/media-agent/works`，显示标题或「未选素材」和 `status_label`。
- 查询参数 `work` 打开对应作品。
- 文案输入框失焦时调用现有 PATCH。成功后再 `POST .../edited-fields`。PATCH 4xx 时保留输入框文字，把 `detail` 显示在字段下，不调用 `edited-fields`。
- 字数提醒用与资讯库相同的当量：主标题第一行 20、第二行 12、短标题 16 个字符、副标题每行 15。只显示提醒。
- 出片按钮的文字、禁用和旁边一行都来自 `render_action`。不调用 `window.confirm`。
- `publish_href` 为空时不渲染发布链接。有值时链接文字是「去发布队列」。
- 底部「用这篇做精品视频」调用现有 `POST /api/premium-videos`，再打开 `/premium-video/{job_id}`。
- `@` 只提供资讯和打法。选择打法时 `POST` 一个只保存 `playbook_version_id` 的请求；该请求在路由里设置作品字段，不重写稿。
- 资讯库稿件行在精品按钮旁增加 `用 Agent 做这条`。点击 `POST /api/media-agent/works/open`，再进入 `/media-agent?work=` 加返回的 id。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_media_agent_page.py tests/test_media_agent_api.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add static/media_agent.html static/js/media_agent.js static/js/shared/app_nav.js static/icons/sprites.svg api/routes/main_routes.py static/js/ingestion_library.js tests/test_media_agent_page.py
git commit -m "feat: add the media agent page to the make section"
```

---

## Spec coverage

| 规格要求 | 任务 |
| --- | --- |
| 表、状态、一篇一条 | Task 1、2 |
| 点另一篇不改绑 | Task 3 |
| 手改、事实校验、按字段指出违规 | Task 4 |
| 重写一段、换打法保留、恢复上一版、按原文改 | Task 5 |
| 最多 5 张可渲染图 | Task 6 |
| 封面底图不走自动挑选 | Task 7 |
| 按钮文案、一次入队、进行中不第二次入队、发布链接 | Task 8 |
| 粘贴链接和禁用的来源 | Task 9 |
| 计划模式、工具名单、重试、出片确认、停止 | Task 10 |
| 三个起步、导航、资讯库入口、无确认框 | Task 11、12 |

不在本计划里做：小红书、多平台、自动发布、打法库浏览、数字人方案、指标看板、取消出片任务。
