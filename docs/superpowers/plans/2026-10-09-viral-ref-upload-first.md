# Viral Ref Upload-First Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish upload-first 爆款参考: lean job files + Dashboard, article link/replace, generate-draft without enqueue, and a separate render-media button.

**Architecture:** File jobs under `data/viral_ref/jobs/{id}` (analysis only). SQLite `viral_ref_article_link` is the current binding. `video_draft_json.viral_ref` is the render snapshot and is inert unless aligned (live link ∧ job_id ∧ blueprint_revision). Remix never enqueues `media_generation_jobs`; one-click render is a new ingestion endpoint.

**Tech Stack:** Python 3, FastAPI, SQLAlchemy/SQLite, ffmpeg/ffprobe, existing `media_pipeline` / `enqueue_media_job`, static HTML/JS.

## Global Constraints

- No platform auto-download.
- One current ref per article (`UNIQUE(ingestion_article_id)`); replace allowed; one job may bind many articles.
- Generate-draft must create **zero** `media_generation_jobs` rows; `auto_render_on_draft: false`.
- One-click render is **not** `POST .../media-pipeline/retry`.
- `jobs.py` must not query SQLite or know articles.
- `resolve_ingested_clip_durations(count, template)` stays table lookup; viral durations via a separate adapter.
- Do not commit unless the user asks.
- Prefer TDD: failing test, then implementation.

## File map

| Path | Role |
|------|------|
| `config/viral_ref.yaml` | Defaults |
| `services/viral_ref/settings.py` | Load yaml |
| `services/viral_ref/jobs.py` | Files, lean list, revision, delete, analyzing lock |
| `services/viral_ref/analyze.py` | Blueprint + optional keyframes |
| `services/viral_ref/links.py` | Upsert/unbind, alignment predicate |
| `services/viral_ref/remix.py` | Collapse segments, durations, draft dict |
| `services/viral_ref/durations.py` | Aligned snapshot vs table lookup |
| `src/db/models/ingestion.py` | `ViralRefArticleLink` |
| `api/routes/viral_ref_routes.py` | Jobs + article link + generate-draft |
| `api/routes/ingestion_routes.py` | `POST .../render-media` |
| `services/ingestion/media_pipeline.py` | Skip re-select when viral aligned; use duration adapter |
| `static/dashboard.html` + `dashboard.js` | Recent jobs card |
| `static/viral_ref.*` | Delete, `?job=`, keyframe strip |
| `static/js/ingestion_library.js` | Bind / generate-draft / 一键渲染 |

---

### Task 1: Config + lean jobs + revision + file delete (Phase 1 backend)

**Files:**
- Create: `config/viral_ref.yaml`, `services/viral_ref/settings.py`
- Modify: `services/viral_ref/jobs.py`, `services/viral_ref/analyze.py`, `api/routes/viral_ref_routes.py`
- Test: `tests/test_viral_ref_api.py`, `tests/test_viral_ref_analyze.py`

**Produces:**
- `load_viral_ref_settings() -> dict`
- `list_jobs(limit, *, include_blueprint=False)`
- `get_job(job_id, *, include_blueprint=True)`
- `analyze_job` writes `analyzing` first; 409 if already analyzing; bumps `blueprint_revision`; writes `blueprint.json` only (not full segments in `job.json`)
- `delete_job(job_id) -> None` (files only)
- `PATCH` title/platform/segment roles

- [x] Tests: list payload has `duration_sec`, `segment_count`, `blueprint_revision` and **no** `blueprint` key; GET detail includes blueprint from file; second concurrent analyze raises; delete removes directory.

- [x] Implement settings + jobs + routes DELETE/PATCH.

- [x] `pytest tests/test_viral_ref_api.py tests/test_viral_ref_analyze.py -q`

---

### Task 2: Dashboard recent jobs + viral-ref UX (Phase 1 UI)

**Files:** `static/dashboard.html`, `static/js/dashboard.js`, `static/viral_ref.html`, `static/js/viral_ref.js`, `static/css/viral_ref.css`, `static/css/dashboard.css` if needed

- [x] Dashboard: quick action 爆款参考; card `#viralRefRecentList` loading `GET /api/viral-ref/jobs?limit=5`.
- [x] `/viral-ref?job=` selects job; delete button; show keyframe imgs if present.
- [x] Tests: `tests/test_viral_ref_ui.py` asserting dashboard HTML contains the card and `/viral-ref`.

---

### Task 3: Link table + alignment (Phase 2)

**Files:**
- Create: `services/viral_ref/links.py`
- Modify: `src/db/models/ingestion.py` add `ViralRefArticleLink`; `init_db` already imports ingestion models (`create_all`)
- Modify: `viral_ref_routes.py` PUT/GET/DELETE `/articles/{article_id}/link`
- Test: `tests/test_viral_ref_links.py`

**Produces:**
```python
def upsert_link(session, *, article_id: str, job_id: str) -> dict
def unbind_article(session, *, article_id: str) -> None
def get_link(session, *, article_id: str) -> dict | None
def snapshot_is_aligned(*, link: dict | None, snapshot: dict | None, job: dict | None) -> bool
```

Rules: job must be `analyzed`; upsert sets `replaced_from_job_id` immediately; `ingestion_article_id` String(32) UNIQUE; no `industry_id`; delete job calls `unbind_job(session, job_id)` **from the route**, not from `jobs.py`.

- [x] Tests: upsert replace; aligned false after revision bump; unbind → aligned false even if snapshot remains; FK cascade or explicit unlink.

---

### Task 4: generate-draft (Phase 3a)

**Files:** `services/viral_ref/remix.py`, `viral_ref_routes.py`, `tests/test_viral_ref_remix.py`, `tests/test_viral_ref_api.py`

**Produces:**
```python
def collapse_segments(segments: list[dict], max_slots: int) -> list[dict]
def target_clip_durations(segments: list[dict], *, max_total_sec: float, scale_cap: float) -> list[float]
def generate_article_draft(session, *, article_id: str, confirm_overwrite: bool) -> dict
```

CAS: capture link job_id+revision; after LLM persist only if still match. Attach `video_draft_json.viral_ref`. Call `select_video_flash_images` with `max_count=M`. Never `enqueue_media_job`.

- [x] Tests: collapse keeps hook/cta; durations length = M; generate-draft does not create MediaGenerationJob; stale CAS 409; confirm_overwrite required when draft exists.

---

### Task 5: Duration adapter + skip re-select + render-media (Phase 3b)

**Files:** `services/viral_ref/durations.py`, `services/ingestion/media_pipeline.py`, `api/routes/ingestion_routes.py`, `static/js/ingestion_library.js`, tests

**Produces:**
```python
def clip_durations_for_render(*, image_count: int, template: dict | None, draft: dict | None, aligned: bool) -> list[float]
```

Pipeline: if aligned and `selected_images_json` count matches durations, skip `select_video_flash_images`. `POST /api/ingestion/articles/{id}/render-media`: 409 if not aligned; `enqueue_media_job(..., force=True, trigger_reason="viral_ref_render")`; `generate_content: false`; `prepare_video` may stay true for metadata but must not re-select when images already bound — implement skip inside pipeline keyed by `pipeline_config["reuse_selected_images"]=True`.

Leave `/media-pipeline/retry` unchanged.

- [x] Tests: adapter inert when unbound; render-media 409 stale; render-media enqueues; generate-draft still no enqueue; retry test still passes.

---

### Task 6: Ingestion library bind UI (Phase 2+3)

**Files:** `static/js/ingestion_library.js`, `static/ingestion_library.html` if needed, `tests/test_viral_ref_ui.py`

Article detail: bind select (analyzed jobs), 更换, 解绑, 生成草稿, 一键渲染 (disabled when `aligned===false`).

---

## Spec coverage

| Spec | Task |
|------|------|
| P2 Dashboard | 2 |
| Lean job.json / revision / delete files | 1 |
| Link upsert / replace / alignment | 3 |
| generate-draft no media job | 4 |
| render-media / durations / no re-select | 5 |
| Library UI | 6 |
| Phase 4 ASR | out of scope |
