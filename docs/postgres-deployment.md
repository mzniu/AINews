# PostgreSQL deployment (7×24, multi-worker)

AINews defaults to **SQLite** under `AINEWS_DATA_DIR/ainews.db`. For long-running servers with concurrent writers, use **PostgreSQL** via `INGESTION_DATABASE_URL`.

## Prerequisites

- PostgreSQL 14+ (local Docker or managed instance)
- Python driver: `psycopg[binary]` (included in `requirements.txt` / desktop bundle)
- **Media and browser sessions stay on disk** — set `AINEWS_DATA_DIR` to the folder that contains `videos/`, `publish/sessions/`, etc.

## Configure

Create `{AINEWS_DATA_DIR}/.env` (desktop Roaming folder or dev `data/.env`):

```env
INGESTION_DATABASE_URL=postgresql+psycopg://ainews:YOUR_PASSWORD@127.0.0.1:5432/ainews

# API workers: only safe with PostgreSQL + separate worker processes
UVICORN_WORKERS=2
INGESTION_WORKER_MODE=separate
PUBLISH_WORKER_MODE=separate

# Optional pool tuning
DATABASE_POOL_SIZE=5
DATABASE_MAX_OVERFLOW=10
```

Initialize schema (empty database):

```powershell
$env:INGESTION_DATABASE_URL = "postgresql+psycopg://ainews:...@127.0.0.1:5432/ainews"
python -c "from src.db.engine import init_db; init_db()"
```

Migrate existing SQLite data (optional):

```bash
pgloader sqlite:///C:/path/to/ainews.db postgresql://ainews:PASSWORD@127.0.0.1/ainews
```

Verify driver + engine (dev):

```powershell
pytest tests/test_db_engine_dialect.py -q
```

Optional live PG smoke (requires running Postgres):

```powershell
$env:INGESTION_DATABASE_URL = "postgresql+psycopg://..."
pytest tests/test_postgres_init_db_smoke.py tests/test_schema_parity.py -q
```

## P1 — Schema parity gate

Before trusting PostgreSQL in production, ensure the live database matches SQLAlchemy models:

```powershell
python scripts/check_postgres_schema_parity.py
# or against SQLite (dev):
python scripts/check_postgres_schema_parity.py --database-url sqlite:///data/ainews.db
```

CI/dev: `pytest tests/test_schema_parity.py -q` (fresh `init_db` on SQLite must report zero issues).

## P2 — Bootstrap empty PG or migrate from SQLite

**Empty database:**

```powershell
$env:INGESTION_DATABASE_URL = "postgresql+psycopg://ainews:...@127.0.0.1:5432/ainews"
python scripts/bootstrap_postgres.py
```

**Copy existing SQLite (requires [pgloader](https://pgloader.io/) on PATH):**

```powershell
.\scripts\migrate_sqlite_to_postgres.ps1 `
  -SqlitePath "$env:APPDATA\AINews\ainews.db" `
  -PostgresUrl "postgresql+psycopg://ainews:PASSWORD@127.0.0.1:5432/ainews"
```

Use `-DryRun` to print the pgloader command without executing. Media files under `AINEWS_DATA_DIR` are unchanged.

## Deployment topology

```text
One host (recommended first):
  AINEWS_DATA_DIR  → videos, publish/sessions, config/.env
  PostgreSQL       → metadata + job queues
  web_server       → UVICORN_WORKERS≥1 when workers are separate processes
  optional         → python -m services.ingestion.worker
                  → python -m services.publishing.worker
```

Do not share one `AINEWS_DATA_DIR` across machines without shared storage; paths in the DB point at local `data/videos/...`.

## Process layout (recommended)

| Component | Mode |
|-----------|------|
| `web_server` | `UVICORN_WORKERS>1` OK with PostgreSQL |
| Ingestion | `INGESTION_WORKER_MODE=separate` → `python -m services.ingestion.worker` |
| Publish | `PUBLISH_WORKER_MODE=separate` → `python -m services.publishing.worker` |

Do **not** use `UVICORN_WORKERS>1` with embedded ingestion/publish workers.

## Desktop app

**Built-in portable PostgreSQL** (optional): stage binaries with `desktop/scripts/stage-embedded-postgres.ps1`, rebuild the installer — the shell starts/stops PG automatically. See [embedded-postgres.md](desktop/embedded-postgres.md).

Otherwise the installer defaults to SQLite. To use an external PostgreSQL instance, put `INGESTION_DATABASE_URL` in `%AppData%\Roaming\AINews\.env` and restart AINews. Videos and Playwright profiles remain under the same `AINEWS_DATA_DIR`.

## Schema governance

PostgreSQL relies on SQLAlchemy models + `init_db()` (`create_all`). Legacy SQLite installs also apply `_ensure_sqlite_columns` (SQLite only). For production PostgreSQL, plan **Alembic** migrations before relying on in-place upgrades (P3 in architecture review).
