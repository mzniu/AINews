# Desktop pgvector Image Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement task-by-task.

**Goal:** Semantic image search for asset library and video library tier via API embeddings stored in desktop embedded PostgreSQL + pgvector.

**Architecture:** `EmbeddingService` (API) + `ImageSearchIndex` (pgvector KNN); PG-only `vector(1536)` column; SQLite/keyword fallback; `stage-pgvector` in NSIS bundle.

**Tech Stack:** PostgreSQL 16.6 (embedded), pgvector, `pgvector` Python package, SQLAlchemy 2, FastAPI, existing OpenAI-compatible embed client.

## Global Constraints

- Deploy target: **desktop embedded PG only** (no external PG ops).
- Embedding model default: **`text-embedding-3-small`**, **1536** dimensions.
- V1 vectors only for **`relevance_grade` A/B** eval rows with renderable `local_path`.
- HNSW index **deferred** until backfill ≥80% (async job); not in M1.
- `build-release-fast.ps1 -IncludeEmbeddedPostgres`: **`stage-embedded-postgres` → `stage-pgvector`** (hard order).

---

## Task 1: Packaging — `stage-pgvector.ps1` + build hook

**Files:** `desktop/scripts/stage-pgvector.ps1`, `desktop/scripts/build-release-fast.ps1`, `docs/desktop/embedded-postgres.md`

- [x] Script copies `vector.dll` + extension SQL from pinned zip under `desktop/scripts/tools/`
- [x] Fail if `pgsql/bin/pg_ctl.exe` missing
- [x] `build-release-fast` calls stage-pgvector after embedded postgres when `-IncludeEmbeddedPostgres`
- [x] Document manual zip placement + SHA256 pin

**Verify:** `Test-Path bundle-resources/pgsql/share/extension/vector.control`

---

## Task 2: DB migration columns (PG + SQLite text cols)

**Files:** `src/db/engine.py`, `src/db/models/ingestion.py`, `src/db/schema_parity.py`

- [x] ORM: `search_text`, `embedding_model`, `embedded_at`, `embedding_last_error` on `ImageRelevanceEvaluation`
- [x] `_ensure_postgres_image_search_columns`: ADD `search_embedding vector(1536)` (PG only)
- [x] SQLite ALTER for text columns only
- [ ] `expected_columns(engine)` excludes `search_embedding` on SQLite (N/A: vector not in ORM)

**Verify:** `pytest tests/test_schema_parity.py -q`

---

## Task 3: `ensure_pgvector` + capability cache

**Files:** `src/db/postgres_extensions.py`, `services/ingestion/image_search/capability.py`, `services/ingestion/image_search/__init__.py`

- [x] `CREATE EXTENSION IF NOT EXISTS vector` (non-fatal on failure)
- [x] `refresh_image_search_capability(engine)` sets `pgvector` | `degraded` | `disabled`
- [x] `web_server.on_startup` after `init_db`: migrate columns → ensure extension → refresh cache

**Verify:** unit test with sqlite → `disabled`; mock PG optional

---

## Task 4: Health + config

**Files:** `config/image_search.yaml`, `api/routes/health_routes.py`, `services/ingestion/image_search/stats.py`

- [x] Load `image_search.yaml` embedding section
- [x] `/api/health`: `pgvector_enabled`, `image_search_capability`, `image_embeddings` counts

**Verify:** `pytest tests/test_image_search_health.py` (new)

---

## Task 5: `EmbeddingService` + `build_search_text`

**Files:** `services/ingestion/image_search/search_text.py`, `services/ingestion/embedding_service.py`

- [x] `build_search_text(eval, article_title)`
- [x] `build_video_query_text(article)`
- [x] Batch embed via API (reuse language client)

**Verify:** `tests/test_image_search_text.py`

---

## Task 6: `ImageSearchIndex.knn` + upsert

**Files:** `services/ingestion/image_search/index.py`

- [x] Raw SQL `<=>` with industry join + grade filter
- [x] `upsert_embedding(session, eval_id, vector, ...)`

**Verify:** `@pytest.mark.pgvector` optional; mock SQL unit test

---

## Task 7: Embed queue worker + backfill script

**Files:** `services/ingestion/image_search/embed_queue.py`, `scripts/backfill_image_search_embeddings.py`, hook after image score write

- [x] Mark eligible rows; worker drains `embedded_at IS NULL`
- [x] CLI backfill `--batch-size`, `--dry-run`
- [x] Hook after VL persist (`image_score_service`)

---

## Task 8: Integrate `video_image_selection` + image-assets API

**Files:** `video_image_selection.py`, `ingestion_routes.py`

- [x] Per-grade KNN + phrase filter + `library_min_score` (成片 library tier)
- [x] API `search_mode`, vector sort (`/image-assets`)

---

## Task 9: HNSW index job + docs

**Files:** `services/ingestion/image_search/index_job.py`, spec errata in embedded-postgres.md

- [x] Create index when embedded/eligible ≥ 0.8 (verified on throwaway PG cluster)

---

## Task 10: Release smoke (optional script)

**Files:** `desktop/scripts/smoke-pgvector.ps1`

- [x] Local psql: extension + dummy vector query (`smoke-pgvector.ps1`)
