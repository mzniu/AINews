# Library Relevance-First Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or subagent-driven-development task-by-task.

**Goal:** Library-tier image retrieval and `/image-assets` semantic browse sort by cosine + topic relevance, not VL total score alone.

**Architecture:** New `library_image_ranking.py` holds sort keys and config helpers; `video_image_selection` uses it only for library pools; wire `min_cosine`; extend API/UI for vector metadata.

**Tech Stack:** Python 3, SQLAlchemy, FastAPI, pgvector KNN (optional), existing `ImageRelevanceEvaluation.breakdown_json`.

## Global Constraints

- **Do not** change `_sort_pool` for own/story tiers.
- **Do not** open C/D grades for video flash selection.
- **Do not** change global `rank_evaluations` in `image_scorer.py`.
- Rollback via `video_selection.library_sort_mode: score_first`.
- `library_min_relevance_score` default **60**; phrase guard stays **on** unless `library_phrase_required: false`.

---

## Task 1: Ranking module + config

**Files:** `services/ingestion/library_image_ranking.py`, `config/image_scoring.yaml`

- [x] `topic_relevance_score(entry)`, `sort_library_pool()`, `library_min_score()`, `max_cosine_distance()`
- [x] YAML keys: `library_sort_mode`, `library_min_relevance_score`, `library_min_cosine`, `library_phrase_required`

**Verify:** `pytest tests/test_library_image_ranking.py -q`

---

## Task 2: Video library tier (Phase 0 trace + Phase 1 sort)

**Files:** `services/ingestion/video_image_selection.py`

- [x] Vector path: apply max cosine distance; sort with `sort_library_pool`; optional `library_trace` in stats
- [x] Keyword path: set `library_phrase_rank`; same sort; stop calling `_sort_pool` on library results
- [x] `select_video_flash_images` → `stats["library_trace"]`

**Verify:** `pytest tests/test_video_image_selection.py -q`

---

## Task 3: Image-assets API (Phase 1)

**Files:** `api/schemas/ingestion_models.py`, `api/routes/ingestion_routes.py`, `services/ingestion/image_search/list_assets.py`

- [x] `cosine_distance` on items; `sort_applied` on list response
- [x] Vector list preserves distance into `ImageAssetOut`

**Verify:** `pytest tests/test_image_asset_library.py -q`

---

## Task 4: UI (Phase 1 minimal)

**Files:** `static/image_asset_library.html`, `static/js/image_asset_library.js`

- [x] Sort option `similarity_desc` labeled「语义相关 ↓」
- [x] When user types search query, default sort to `similarity_desc`
- [x] Bump script `?v=` cache buster

**Verify:** `test_image_asset_library_page_exists` + manual smoke optional

---

## Task 5: Phase 2 — diversity + usage

**Files:** `library_diversity.py`, `library_image_usage.py`, `ImageEvalVideoUsage`, `video_image_selection`, `media_pipeline.py`

- [x] MMR rerank (`library_mmr_*`)
- [x] Usage table + record on successful pipeline selection
- [x] `library_max_per_source_article` in `_take_from_pool`

**Verify:** `pytest tests/test_library_diversity.py -q`

---

## Task 6: Phase 3 — query text

**Files:** `search_text.py`

- [x] `main_line1` from `video_draft_json`

**Verify:** `pytest tests/test_image_search_text.py -q`

---

## Task 7: Phase 4 — settings UI

**Files:** `image_scoring_settings.py`, `settings.html`, `settings_image_scoring.js`, ingestion routes

- [x] `video_selection` GET/PUT block + UI card

**Verify:** `pytest tests/test_image_scoring_settings.py -q`
