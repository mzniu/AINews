# 精品视频 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 从资讯库对一篇稿手动打开 30–60 秒精品对话，用同题素材和只读图谱相关主题写计划，同意后配音、出镜、用 Remotion 出片。

**Architecture:** 精品任务是独立作业，不改 `media_pipeline`。`services/premium_video/` 负责素材包、计划校验、阶段和对话。DSH 只写 `plan.json`。配音、口型、渲染由代码执行。主播方案存在数字人页。已结束任务从同题稿件行列出，不新开导航。

**Tech Stack:** Python 3.11、pytest、SQLAlchemy、FastAPI、现有 DeepSeek Harness 与路径审计、IndexTTS、新增 `edge-tts`、FunASR 转写、`lip_sync_engine_manager.run_ai`、Remotion、ffmpeg。

**规格：** `docs/superpowers/specs/2026-10-20-premium-video-design.md`

## Global Constraints

- 手动入口。评分不自动创建任务。不进入自动发布，不写 `generated_video_path` 和 `media_pipeline_status`。
- 不改 `ChronicleVideo`、`ClassicOverlayVideo`，不调用 `render_with_remotion`。
- `score_service.py`、`media_pipeline.py`、`story_cluster.py`、`copy_agent/drafts.py` 不引用 `services.knowledge_graph`。
- 精品只读 `active` 节点和 `accepted` 边。图谱 `enabled` 与精品 `related_topics` 都为 true 才搜索。不写图谱表。
- 未结束只看 `status=active`。`ready`、`qa_failed`、`abandoned` 可再开一条。
- 时间轴 = 各句音频时长之和 + 句间 0.2 秒 ×（句数 − 1），含 30 和 60。留白不能把低于 30 秒凑进去。
- 出镜句调用 `run_ai`。`mode=fast` 不用于精品。口型按音频裁切，不要求原始输出等长。
- DSH 启动参数和提示词不出现 `remotion`、`edge-tts` 命令或唇形引擎调用。路径审计不限制子进程。
- 桌面安装包不在本计划发版范围内。

---

## File map

| Path | Responsibility |
|------|----------------|
| `src/db/models/premium_video.py` | `PresenterProfile`、`PremiumVideoJob`、`PremiumVideoMessage` |
| `services/premium_video/profiles.py` | 保存方案、引擎与形象是否匹配、列出 `passed` |
| `services/premium_video/materials.py` | 同题正文和图片、字数预算、打开篇目 |
| `services/knowledge_graph/related.py` | 只读相关同题 |
| `services/premium_video/plan.py` | `plan.json` 校验 |
| `services/premium_video/jobs.py` | 打开或新建、同题历史、同意、作废音频 |
| `services/premium_video/turns.py` | 固定说法改素材包；其余交给注入的 DSH runner |
| `services/premium_video/narration.py` | 按句配音、总时长、克隆音转写核对 |
| `services/premium_video/avatar.py` | 按句 `run_ai`、裁切 |
| `services/premium_video/render_props.py` | `NarratedCut` 参数，不走 `render_with_remotion` |
| `services/premium_video/qa.py` | ffprobe、静音、ebur128 |
| `api/routes/premium_video_routes.py` | 任务与消息 |
| `api/routes/digital_human_routes.py` | 方案列表、保存、试听 |
| `remotion/src/compositions/NarratedCut.tsx`、`Root.tsx` | 新合成 |
| `static/premium_video.html`、`static/js/premium_video.js` | 对话页 |
| `static/js/ingestion_library.js`、`api/routes/main_routes.py` | 稿件行入口；壳层前缀 `/premium-video/` |

测试用内存 SQLite 或现有 `kg_session` 的方式建表。配音、口型、DSH、ffprobe 都注入假实现，单测不启动 GPU 和网络。

---

### Task 1: 三张表

**Files:**
- Create: `src/db/models/premium_video.py`
- Modify: `src/db/models/__init__.py`（导出新模型，保证 `create_all` 能看到）
- Test: `tests/test_premium_video_schema.py`

**Interfaces:**
- Produces: `PresenterProfile`、`PremiumVideoJob`、`PremiumVideoMessage`

- [ ] **Step 1: Write the failing test**

```python
def test_premium_tables_create():
    from sqlalchemy import create_engine, inspect
    from sqlalchemy.orm import sessionmaker
    from src.db.engine import Base
    import src.db.models.premium_video  # noqa: F401

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    names = set(inspect(engine).get_table_names())
    assert {"presenter_profiles", "premium_video_jobs", "premium_video_messages"} <= names
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_video_schema.py::test_premium_tables_create -v`

Expected: FAIL（模块不存在）

- [ ] **Step 3: Write minimal implementation**

`PresenterProfile` 列：`id`、`name`、`avatar_kind`、`avatar_path`、`voice_kind`、`reference_audio_path`、`preset_voice_id`、`engine`、`mode`、`use_super_resolution`、`use_action_generalization`、`batch_size` 默认 4、`test_status` 默认 `untested`、`resolved_engine`、`sample_audio_path`、`sample_video_path`、`error`、`created_at`。

`PremiumVideoJob` 列与规格任务表一致，外加 `created_at`。`status` 默认 `active`，`stage` 默认 `plan`。

`PremiumVideoMessage`：`id`、`job_id`、`role`、`stage`、`body`、`card_json`、`created_at`。

在 `src/db/models/__init__.py` 导入该模块。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_video_schema.py::test_premium_tables_create -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/db/models/premium_video.py src/db/models/__init__.py tests/test_premium_video_schema.py
git commit -m "feat: add premium video and presenter profile tables"
```

---

### Task 2: 保存主播方案

**Files:**
- Create: `services/premium_video/profiles.py`
- Create: `services/premium_video/__init__.py`
- Test: `tests/test_premium_profiles.py`

**Interfaces:**
- Consumes: `PresenterProfile`
- Produces: `save_profile(session, payload: dict) -> PresenterProfile`；不合法时抛 `ValueError`。`list_selectable_profiles(session) -> list[PresenterProfile]` 只返回 `test_status="passed"`。

- [ ] **Step 1: Write the failing test**

```python
def test_wav2lip_rejects_image(session):
    from services.premium_video.profiles import save_profile
    import pytest
    with pytest.raises(ValueError, match="wav2lip"):
        save_profile(session, {
            "name": "甲",
            "avatar_kind": "image",
            "avatar_path": "/data/a.png",
            "voice_kind": "preset",
            "preset_voice_id": "zh-CN-YunyangNeural",
            "engine": "wav2lip",
        })


def test_clone_and_preset_save_untested(session):
    from services.premium_video.profiles import list_selectable_profiles, save_profile
    save_profile(session, {
        "name": "克隆",
        "avatar_kind": "video",
        "avatar_path": "/data/a.mp4",
        "voice_kind": "clone",
        "reference_audio_path": "/data/ref.wav",
        "engine": "musetalk",
    })
    save_profile(session, {
        "name": "预置",
        "avatar_kind": "image",
        "avatar_path": "/data/a.png",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-XiaoxiaoNeural",
        "engine": "echomimic",
    })
    assert list_selectable_profiles(session) == []
```

`session` 用 Task 1 的内存库夹具。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_profiles.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

规则：`echomimic` 只接受 `image`；`musetalk` 和 `wav2lip` 只接受 `video`。`clone` 必须有 `reference_audio_path`。`preset` 必须是 `zh-CN-YunyangNeural`、`zh-CN-XiaoxiaoNeural`、`zh-CN-YunxiNeural` 之一，缺省第一项。`batch_size` 缺省 4，超出 1–32 抛 `ValueError`。新建行 `test_status="untested"`。`list_selectable_profiles` 过滤 `passed`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_profiles.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/profiles.py services/premium_video/__init__.py tests/test_premium_profiles.py
git commit -m "feat: validate presenter profiles before they can be selected"
```

---

### Task 3: 试听状态

**Files:**
- Modify: `services/premium_video/profiles.py`
- Modify: `api/routes/digital_human_routes.py`
- Test: `tests/test_premium_profiles.py`

**Interfaces:**
- Produces: `mark_test_passed(session, profile_id, *, resolved_engine, sample_audio_path, sample_video_path)`；`mark_test_failed(session, profile_id, error)`。`run_profile_test(session, profile_id, *, synthesize, lipsync)` 调用注入函数，不在此模块 import 唇形引擎。

- [ ] **Step 1: Write the failing test**

```python
def test_failed_profile_stays_unselectable(session):
    from services.premium_video.profiles import list_selectable_profiles, run_profile_test, save_profile
    profile = save_profile(session, {
        "name": "甲",
        "avatar_kind": "video",
        "avatar_path": "/data/a.mp4",
        "voice_kind": "preset",
        "preset_voice_id": "zh-CN-YunyangNeural",
        "engine": "auto",
    })

    def synthesize(_profile, _text):
        return "/tmp/sample.wav"

    def lipsync(_profile, _audio):
        raise RuntimeError("engine down")

    run_profile_test(session, profile.id, synthesize=synthesize, lipsync=lipsync)
    session.refresh(profile)
    assert profile.test_status == "failed"
    assert list_selectable_profiles(session) == []
    assert profile.resolved_engine == ""
```

再写一条成功用例：`engine="auto"` 且 `avatar_kind="video"` 时，`lipsync` 收到的引擎是 `musetalk`（测试里让 lipsync 记录参数），`test_status=="passed"` 后出现在可选列表。图片 + `auto` 传给 lipsync 的引擎是 `echomimic`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_profiles.py::test_failed_profile_stays_unselectable -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

固定试听句：`今天用一句话，试听这个主播的声音和口型。` `auto`+图片解析为 `echomimic`；`auto`+视频解析为 `musetalk`。本任务不探测本机引擎是否安装；不可用由 `lipsync` 抛错变成 `failed`。成功写入两条 sample 路径和 `resolved_engine`。

路由 `POST /api/digital-human/profiles` 与 `POST /api/digital-human/profiles/{id}/test` 调用上述函数。测试路由时用依赖覆盖替换 `synthesize` 和 `lipsync`。`GET /api/digital-human/profiles?selectable=1` 只返回 passed。现有 `/generate` 不改。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_profiles.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/profiles.py api/routes/digital_human_routes.py tests/test_premium_profiles.py
git commit -m "feat: test a presenter profile before premium videos can use it"
```

---

### Task 4: 同题素材包

**Files:**
- Create: `services/premium_video/materials.py`
- Test: `tests/test_premium_materials.py`

**Interfaces:**
- Consumes: `IngestedArticle`、`Story`、`StoryArticle`、`ArticleImage`
- Produces: `build_story_pack(session, entry_article_id: str) -> dict`，形如 `{story_id, entry_article_id, articles: [{id, title, text, truncated, loaded}], images: [{id, article_id, score, description}], char_count}`。`open_article(pack, article_id) -> dict` 返回新包。

- [ ] **Step 1: Write the failing test**

造三篇稿挂在同一 `story_id`。入口稿 100 字，主稿 100 字，第三篇相似度最高但正文 50000 字。两张图 `content_sha256` 相同，排序靠前的留下。

```python
def test_pack_keeps_entry_and_primary_and_dedupes_images(session):
    pack = build_story_pack(session, entry_id)
    loaded = {row["id"] for row in pack["articles"] if row["loaded"]}
    assert entry_id in loaded and primary_id in loaded
    assert len(pack["images"]) == 1
    assert pack["images"][0]["id"] == first_image_id
```

再测：没有 `story_id` 时包里只有入口稿。两篇都没有 `content_text` 和 `summary` 时 `pack["articles"]` 的 `text` 都是空，`has_body` 为 false。打开未装入篇目时，若卸下全部可选篇仍超过 40000，该篇 `loaded` 仍为 false，并带 `open_error`。

字数用 `len(text)`。单篇截到 8000。图片条件：`download_status=="ok"` 且注入的 `renderable(path)==True`。不调用 `bridge`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_materials.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

排序：入口稿、主稿、其余按 `StoryArticle.similarity_score` 降序。说明取 `ImageRelevanceEvaluation.content_description`，空则 `caption`。评分取 `relevance_score`。去重先 `content_sha256`，否则对 `original_url` 去查询串、去尾斜杠、转小写。同一键留先遇到的（排序靠前）。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_materials.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/materials.py tests/test_premium_materials.py
git commit -m "feat: pack a story's articles and images for a premium job"
```

---

### Task 5: 相关主题只读查询

**Files:**
- Create: `services/knowledge_graph/related.py`
- Modify: `services/premium_video/materials.py`
- Test: `tests/test_premium_related_topics.py`

**Interfaces:**
- Produces: `related_stories(session, *, article_ids: list[str], limit: int = 5) -> list[dict]`。每项 `{story_id, title, reason, shared_node_ids, direct}`。`attach_related(session, pack, *, enabled: bool, related_topics: bool) -> dict` 把 `related` 写入包。

- [ ] **Step 1: Write the failing test**

用 `tests/kg_support.py` 的会话造：本同题稿提及节点 A；另一同题只提及 A（无边）；第三同题通过 `accepted` 边连到 A 的邻居。`proposed` 边的邻居不算。

```python
def test_direct_mention_has_no_relation_label(session):
    rows = related_stories(session, article_ids=[entry_id])
    direct = next(row for row in rows if row["direct"])
    assert "关系" not in direct["reason"]
    assert direct["story_id"] != source_story_id


def test_related_topics_switch_off_skips_query(session, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("should not query")
    monkeypatch.setattr("services.premium_video.materials.related_stories", boom)
    pack = attach_related(session, pack, enabled=True, related_topics=False)
    assert pack["related"] == []
```

`enabled=False` 同样不调用查询。前 3 条装入正文直到 20000 字；额度在一条中间用尽时该条只留主稿截断，后面的条 `loaded=False`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_related_topics.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

种子：已装入稿的 `KgMention` 连到 `status=active` 的节点，按行数取 8 个。一跳只走 `KgEdge.status=="accepted"`。候选同题排除本同题。排序按规格三键。理由：有边时用 `RELATION_LABELS` 和一处 `span`；无边时只写节点名加「直接同提及」。`related.py` 不做 INSERT/UPDATE/DELETE。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_related_topics.py tests/test_knowledge_graph_schema.py::test_existing_pipeline_modules_do_not_import_knowledge_graph -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/knowledge_graph/related.py services/premium_video/materials.py tests/test_premium_related_topics.py
git commit -m "feat: attach read-only related stories to a premium material pack"
```

---

### Task 6: 计划校验

**Files:**
- Create: `services/premium_video/plan.py`
- Test: `tests/test_premium_plan.py`

**Interfaces:**
- Produces: `validate_plan(plan: dict, *, loaded_article_text: dict[str, str], image_ids: set[str], passed_profile_ids: set[str]) -> list[str]`。空列表表示通过。`extract_numbers(text: str) -> list[str]`。

- [ ] **Step 1: Write the failing test**

```python
def test_card_number_must_appear_in_loaded_text():
    errors = validate_plan(
        {"profile_id": "p1", "lines": [{
            "id": "l1", "text": "没有数字", "on_camera": False,
            "source_article_id": "a1",
            "visual": {"type": "card", "text": "订单约500亿美元", "value": "500亿"},
        }]},
        loaded_article_text={"a1": "正文里没有这笔订单"},
        image_ids=set(),
        passed_profile_ids={"p1"},
    )
    assert any("500" in err for err in errors)


def test_on_camera_requires_passed_profile():
    errors = validate_plan(
        {"profile_id": "", "lines": [{
            "id": "l1", "text": "开场", "on_camera": True,
            "source_article_id": "a1", "visual": {"type": "avatar"},
        }]},
        loaded_article_text={"a1": "开场"},
        image_ids=set(),
        passed_profile_ids=set(),
    )
    assert errors
```

另测：排除后的稿不在 `loaded_article_text` 里则拒绝；`image_id` 不在集合里拒绝；计划出现 `local_path` 或盘符路径拒绝。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_plan.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

连续数字用正则 `\d+(?:\.\d+)?`。每一段必须是来源稿已装入文本的子串。`on_camera` true 时 `visual.type=="avatar"`。false 时是 `image` 或 `card`，卡片 `text` 非空。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_plan.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/plan.py tests/test_premium_plan.py
git commit -m "feat: reject premium plans whose numbers are not in the loaded text"
```

---

### Task 7: 阶段、同意、作废

**Files:**
- Create: `services/premium_video/jobs.py`
- Test: `tests/test_premium_jobs.py`

**Interfaces:**
- Produces: `create_job(session, entry_article_id) -> PremiumVideoJob`；`agree(session, job) -> PremiumVideoJob`；`narration_total_sec(durations: list[float]) -> float`；`invalidate_line(job, line_id)`；`invalidate_all_audio(job)`。

- [ ] **Step 1: Write the failing test**

```python
def test_duration_gate_blocks_avatar_stage():
    assert narration_total_sec([10, 10]) == 20.2
    job.stage = "narration"
    job.timeline_json = '{"lines":[{"id":"l1","duration":10},{"id":"l2","duration":10}]}'
    agree(session, job)
    assert job.stage == "narration"


def test_edit_line_drops_only_that_line():
    invalidate_line(job, "l3")
    timeline = json.loads(job.timeline_json)
    assert "l1" in timeline["lines"][0]["audio_path"]
    assert timeline["lines"][2]["audio_path"] == ""
```

`narration_total_sec([30]) == 30` 且 `agree` 在有出镜句时把 `stage` 改为 `avatar`。无出镜句且时长合格时改为 `render`。未同意时 `stage` 保持 `plan`。换方案调用 `invalidate_all_audio` 后每句 `audio_path` 为空、口型路径为空。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_jobs.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

`agree` 只在 `validate_plan` 通过时推进。从 `plan` 进入 `narration` 不检查时长。从 `narration` 离开时检查总时长。时长不合格不改阶段。`invalidate_line` 清该句 `audio_path`、`words`、`avatar_path`。成片阶段点名改一句：`stage="plan"`，只清该句和 `video_path`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_jobs.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/jobs.py tests/test_premium_jobs.py
git commit -m "feat: advance a premium job only after an explicit agree"
```

---

### Task 8: 同题只保留一条未结束任务

**Files:**
- Modify: `services/premium_video/jobs.py`
- Test: `tests/test_premium_jobs.py`

**Interfaces:**
- Produces: `open_or_create(session, entry_article_id: str) -> PremiumVideoJob`；`list_finished(session, story_id: str, limit: int = 8) -> list[PremiumVideoJob]`。

- [ ] **Step 1: Write the failing test**

```python
def test_second_click_returns_active_job(session):
    first = open_or_create(session, article_id)
    second = open_or_create(session, article_id)
    assert first.id == second.id


def test_ready_job_does_not_block_a_new_one(session):
    job = open_or_create(session, article_id)
    job.status = "ready"
    session.flush()
    nxt = open_or_create(session, article_id)
    assert nxt.id != job.id
    assert [row.id for row in list_finished(session, story_id)] == [job.id]
```

另测：调用前后文章的 `media_pipeline_status` 不变。无 `story_id` 时按 `entry_article_id` 判重。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_jobs.py::test_second_click_returns_active_job -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

`open_or_create` 先查 `status=="active"`。有 `story_id` 按同题查，否则按 `entry_article_id`。`list_finished` 排除 `active`，按 `created_at` 降序，最多 8 条。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_jobs.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/jobs.py tests/test_premium_jobs.py
git commit -m "feat: keep one active premium job per story"
```

---

### Task 9: 一轮对话

**Files:**
- Create: `services/premium_video/turns.py`
- Test: `tests/test_premium_turns.py`

**Interfaces:**
- Consumes: `validate_plan`、`open_article`、`attach_related`、`audit_tool_paths`
- Produces: `handle_text(session, job, text: str, *, runner) -> PremiumVideoMessage`。`runner(workspace: Path) -> None` 由测试注入。固定说法不调用 runner。

- [ ] **Step 1: Write the failing test**

```python
def test_open_article_phrase_does_not_call_runner(session):
    called = []
    handle_text(session, job, "打开文章 art-9", runner=lambda _ws: called.append(1))
    assert called == []
    assert "art-9" in job.materials_json


def test_path_escape_discards_plan(session, tmp_path, monkeypatch):
    def runner(workspace: Path):
        (workspace / "drafts" / "plan.json").write_text(OUTSIDE_PLAN, encoding="utf-8")
        (workspace / "session.jsonl").write_text(ESCAPE_JSONL, encoding="utf-8")
    handle_text(session, job, "把第二句改短", runner=runner)
    assert json.loads(job.plan_json)["lines"][1]["text"] == original_line_2
```

`ESCAPE_JSONL` 里一条 `tool/call`，参数含工作区外的绝对路径。`不要用相关主题` 之后，只存在于相关稿的数字被 `validate_plan` 拒绝。`同意` 三字不调用 runner，改为调用 `agree`。按钮走的是 `agree`，本测试直接调用 `agree`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_turns.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

识别的整句（去掉首尾空白后全等）：

- `打开文章 {id}`
- `打开第 {n} 个相关主题`（n 从 1 计）
- `不要用相关主题`
- `再找和节点 {id} 有关的`
- `同意`

其它文本：建工作区，写入素材和 `schema.md`，调用 runner，读 `drafts/plan.json`。先 `audit_tool_paths`，越界则不替换 `plan_json`。校验失败同样不替换，消息正文写错误。通过则写入 `plan_json`，若含 `profile_id` 同步到任务。工作区根和 session 目录传给 `audit_tool_paths`。提示词常量放在 `turns.py`，字符串里不写 `remotion`、`edge-tts`、`wav2lip`、`musetalk`、`echomimic`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_turns.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/turns.py tests/test_premium_turns.py
git commit -m "feat: let a premium turn edit the plan inside the workspace"
```

---

### Task 10: HTTP 与稿件行

**Files:**
- Create: `api/routes/premium_video_routes.py`
- Modify: `api/routes/main_routes.py`（`ALLOW` 增加判断：路径为 `/premium-video` 或以 `/premium-video/` 开头）
- Modify: `static/js/ingestion_library.js`（稿件行按钮和最多 8 条历史）
- Test: `tests/test_premium_video_api.py`

**Interfaces:**
- `POST /api/premium-videos` body `{article_id}` → `{job_id, created}`
- `GET /api/premium-videos?story_id=` → 已结束列表
- `GET /api/premium-videos/{id}` 返回任务、`agree_enabled` 和消息
- `POST /api/premium-videos/{id}/messages` body `{text}`
- `POST /api/premium-videos/{id}/agree`
- `POST /api/premium-videos/{id}/abandon` 把 `active` 改为 `abandoned`

同一任务已有进行中的 `handle_text`、配音、口型或渲染时，消息接口返回 409，客户端保留输入并在完成后重试。

- [ ] **Step 1: Write the failing test**

用 FastAPI `TestClient`。第一次 POST 返回 `created: true`。第二次同一稿 `created: false` 且 `job_id` 相同。`GET` 在 `status=ready` 后返回该条。页面脚本断言 `ingestion_library.js` 含「继续精品」和「做精品视频」。`main_routes.py` 的壳脚本对 `/premium-video/abc` 返回允许。测试可以抽一个纯函数 `shell_allows(path: str) -> bool` 放在 `api/routes/shell_allow.py`，由 `main_routes.py` 的内联脚本改为调用同一份前缀规则的注释副本；更简单的做法是测 `shell_allows`，并在 `main_routes.py` 的 `ALLOW` 对象旁加：

```javascript
function allowed(path) {
  if (path === "/premium-video" || path.indexOf("/premium-video/") === 0) return true;
  return !!ALLOW[path];
}
```

把原来的 `ALLOW[norm(...)]` 换成 `allowed(norm(...))`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_video_api.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

路由注册到现有 FastAPI app。消息接口调用 `handle_text`，runner 先用会写一份最小合法 `plan.json` 的测试替身；生产 runner 放到 Task 11 之前的 `services/premium_video/dsh_runner.py`，只在 `deepseek_harness` 已安装时调用 `DeepSeekHarness`，参数与 `start_dsh` 相同（`sdk-minimal`、白名单环境、`cwd` 为工作区）。未安装时消息正文为「未检测到 dsh」，`plan_json` 不变。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_video_api.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add api/routes/premium_video_routes.py api/routes/main_routes.py services/premium_video/dsh_runner.py static/js/ingestion_library.js tests/test_premium_video_api.py
git commit -m "feat: open a premium job from the story row"
```

---

### Task 11: 配音与时长

**Files:**
- Create: `services/premium_video/narration.py`
- Modify: `requirements.txt`（加入 `edge-tts`，版本与文档 `docs/06-技术栈.md` 里的 `edge-tts==6.1.9` 对齐；若该行已存在则不改）
- Test: `tests/test_premium_narration.py`

**Interfaces:**
- Produces: `synthesize_lines(lines, profile, *, preset_tts, clone_tts, transcribe) -> list[dict]`。每项 `{id, audio_path, duration, words, error}`。

- [ ] **Step 1: Write the failing test**

```python
def test_clone_mismatch_fails_the_line():
    rows = synthesize_lines(
        [{"id": "l1", "text": "订单储备约500亿美元"}],
        {"voice_kind": "clone", "reference_audio_path": "/ref.wav"},
        preset_tts=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("preset")),
        clone_tts=lambda text, ref: {"audio_path": "/l1.wav", "duration": 3.0},
        transcribe=lambda _path: "完全不同的句子",
    )
    assert rows[0]["error"]
    assert rows[0]["audio_path"] == ""


def test_preset_keeps_word_boundaries():
    rows = synthesize_lines(
        [{"id": "l1", "text": "你好"}],
        {"voice_kind": "preset", "preset_voice_id": "zh-CN-YunyangNeural"},
        preset_tts=lambda text, voice: {
            "audio_path": "/l1.wav", "duration": 1.2,
            "words": [{"text": "你好", "start": 0.0, "end": 1.0}],
        },
        clone_tts=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("clone")),
        transcribe=lambda _path: "",
    )
    assert rows[0]["words"][0]["text"] == "你好"
```

空白去掉后再比转写。`clone_tts` 不得被换成 `render_voiceover_for_video`；测试检索 `narration.py` 源码不含该函数名。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_narration.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

生产接线单独函数 `production_backends()`：`preset_tts` 调用 `edge_tts.Communicate` 并收集 `WordBoundary`；`clone_tts` 调用 `github_voiceover_service._synthesize_indextts_segments_blocking` 合成单段；`transcribe` 调用 `funasr_local.infer.run_local_transcribe`。单测不调用 `production_backends`。转写通过后，词级高亮用转写块的起止；没有字界时 `words` 为整句一条。

`agree` 进入配音后由路由调用 `synthesize_lines`，把结果写入 `timeline_json`。某一句 `error` 非空时阶段留在 `narration`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_narration.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/narration.py requirements.txt tests/test_premium_narration.py
git commit -m "feat: synthesize premium lines and reject a mismatched clone transcript"
```

---

### Task 12: 出镜句

**Files:**
- Create: `services/premium_video/avatar.py`
- Test: `tests/test_premium_avatar.py`

**Interfaces:**
- Produces: `render_avatar_lines(lines, timeline, profile, *, run_ai, probe_duration, trim) -> list[dict]`。

- [ ] **Step 1: Write the failing test**

```python
def test_trims_to_line_audio_and_fails_when_still_short():
    calls = []

    def run_ai(**kwargs):
        calls.append(kwargs["engine"])
        return "/raw.mp4"

    def probe(_path):
        return 2.5

    rows = render_avatar_lines(
        [{"id": "l1", "on_camera": True, "text": "甲"}, {"id": "l2", "on_camera": False, "text": "乙"}],
        {"lines": [{"id": "l1", "audio_path": "/l1.wav", "duration": 4.0}, {"id": "l2", "audio_path": "/l2.wav", "duration": 4.0}]},
        {"avatar_path": "/a.mp4", "resolved_engine": "musetalk", "batch_size": 4},
        run_ai=run_ai,
        probe_duration=probe,
        trim=lambda src, sec: "/short.mp4",
    )
    assert calls == ["musetalk"]
    assert rows[0]["error"]
    assert rows[0]["avatar_path"] == ""
```

再测裁切后时长等于音频时 `avatar_path` 有值。断言 `run_ai` 一次只被调用一句：两句出镜时，用一个计数器在第一次调用里若看到并发则失败；实现就是普通 for 循环。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_avatar.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

只处理 `on_camera` 的句子。`run_ai` 的生产实现调用 `lip_sync_engine_manager.run_ai`，传入 `avatar`、`audio`、`engine=resolved_engine`、`batch_size`。`trim` 用 ffmpeg `-t` 裁到该句时长。裁完再 `probe_duration`，小于音频时长则失败。不把 `use_super_resolution` 当作通过条件。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_avatar.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/avatar.py tests/test_premium_avatar.py
git commit -m "feat: render on-camera lines one at a time and trim them to the narration"
```

---

### Task 13: NarratedCut 与质检

**Files:**
- Create: `services/premium_video/render_props.py`
- Create: `services/premium_video/qa.py`
- Create: `remotion/src/compositions/NarratedCut.tsx`
- Modify: `remotion/src/Root.tsx`
- Test: `tests/test_premium_render_props.py`、`tests/test_premium_qa.py`

**Interfaces:**
- Produces: `build_narrated_cut_props(job) -> dict`；`render_narrated_cut(props, output_path) -> None`（生产才调 Remotion CLI）；`assess(path, *, probe, silence, loudness) -> dict`，形如 `{ok, errors, warnings}`。

- [ ] **Step 1: Write the failing test**

```python
def test_card_only_plan_still_builds_props():
    props = build_narrated_cut_props(job_with_only_cards)
    assert props["composition"] == "NarratedCut"
    assert props["width"] == 1080 and props["height"] == 1920 and props["fps"] == 24
    assert props["clips"][0]["visual"]["type"] == "card"
    assert "render_with_remotion" not in Path("services/premium_video/render_props.py").read_text(encoding="utf-8")


def test_silence_marks_qa_failed_and_keeps_path():
    result = assess("/clip.mp4", probe=lambda _p: {"width": 1080, "height": 1920, "fps": 24, "duration": 40},
                    silence=lambda _p: True, loudness=lambda _p: -16)
    assert result["ok"] is False
    assert "静音" in result["errors"][0]
```

响度 −20 时 `ok` 仍为 true，`warnings` 非空。去水印：props 里的图片路径在 `cleaned` 时用 `cleaned_path`，`failed` 时用原路径，并把原因放进返回的 `clean_notes`。

`NarratedCut.tsx` 按 `clips[].start` 切换主画面。字幕每页最多 8 个字。没有图片数组也可以根据 `durationInFrames` 出片。`Root.tsx` 注册 `id="NarratedCut"`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_render_props.py tests/test_premium_qa.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

`assess` 的生产探测用 ffprobe 读宽、高、帧率、时长；静音用 ffmpeg `silencedetect`；响度用 `ebur128`，偏离 −16 LUFS 超过 3 只进 warnings。props 含 `duck`：有人声的区间背景音乐 −20 dB，淡变 0.2 秒。渲染函数新写，输出路径参数由调用方传入，不写 `data/videos` 的文章名规则，调用后只把路径存进 `job.video_path`。通过则 `status=ready`，否则 `qa_failed`。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_render_props.py tests/test_premium_qa.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/premium_video/render_props.py services/premium_video/qa.py remotion/src/compositions/NarratedCut.tsx remotion/src/Root.tsx tests/test_premium_render_props.py tests/test_premium_qa.py
git commit -m "feat: render a narrated cut and keep failed QA videos previewable"
```

---

### Task 14: 对话页

**Files:**
- Create: `static/premium_video.html`
- Create: `static/js/premium_video.js`
- Modify: `api/routes/main_routes.py`（注册 `GET /premium-video/{job_id}` 返回该页）
- Test: `tests/test_premium_video_page.py`

**Interfaces:**
- Consumes: Task 10 的消息与同意接口

- [ ] **Step 1: Write the failing test**

```python
def test_page_has_stages_and_agree():
    text = Path("static/premium_video.html").read_text(encoding="utf-8")
    assert "计划" in text and "配音" in text and "数字人" in text and "成片" in text
    script = Path("static/js/premium_video.js").read_text(encoding="utf-8")
    assert "/agree" in script
    assert "打开文章 " in script or "text" in script
```

页面走查不在单测里点浏览器。单测只锁阶段条、同意请求和消息列表容器 `#thread`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_premium_video_page.py -v`

Expected: FAIL

- [ ] **Step 3: Write minimal implementation**

页面用现有 `app_nav.js` 和 `app_shell.css`。脚本加载任务消息，把 `card_json` 画成卡片。同意按钮 POST `.../agree`。输入框把原文 POST 到 `.../messages`。缺 `passed` 方案且计划含出镜句时，按钮 `disabled`。这条禁用逻辑用任务 JSON 里的 `agree_enabled` 字段，由 `agree` 前的同一校验函数计算，接口 `GET /api/premium-videos/{id}` 返回它。

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_premium_video_page.py tests/test_premium_video_api.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add static/premium_video.html static/js/premium_video.js api/routes/main_routes.py tests/test_premium_video_page.py
git commit -m "feat: show a premium job as a staged conversation"
```

---

## 规格覆盖

| 规格 | 任务 |
|------|------|
| 主播方案字段、引擎与形象、试听通过才可选 | 2、3 |
| 同题全文、8000/40000、图片去重、打开篇目 | 4 |
| 相关主题、开关、一跳、无边理由、20000 字 | 5 |
| 计划数字、出镜、路径拒绝 | 6 |
| 同意、时长门、改一句、换方案、从成片退回、放弃 | 7、10 |
| 一条 active、已结束可再开、不改短讯状态 | 8 |
| 固定说法、DSH 只改计划、路径越界丢弃 | 9 |
| 资讯库入口、历史 8 条、壳层前缀 | 10 |
| IndexTTS 按段、FunASR 核对、edge-tts 词界 | 11 |
| 出镜句顺序执行、裁切 | 12 |
| NarratedCut、去水印路径、质检仍可预览 | 13 |
| 对话页 | 14 |

不在这些任务里调用真实 DSH、GPU 或 Remotion 出片。生产接线留在各任务的 `production_backends`，由人手跑一条样片验收。

## 自检

- 任务 5 之后再跑 `test_existing_pipeline_modules_do_not_import_knowledge_graph`，四个旧文件仍不引用图谱。
- `services/premium_video/dsh_runner.py` 与 `turns.py` 的提示词不含渲染和配音命令名。任务 9 的测试读源码断言。
- 没有「待定」步骤。配音和口型的外部程序都从参数注入。
