"""Audit all ingestion sources: config nulls, recent jobs, last article."""
from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, text

from services.ingestion.registry import merge_source_config
from services.ingestion.settings import DEFAULT_DEFAULTS, normalize_ingestion_defaults

NULLABLE_INT_KEYS = (
    "max_list_pages",
    "max_new_articles_per_run",
    "request_delay_sec",
    "stop_after_existing",
    "max_images_per_article",
    "max_image_bytes",
)


def main() -> int:
    url = os.environ.get(
        "INGESTION_DATABASE_URL", "postgresql+psycopg://ainews@127.0.0.1:55432/ainews"
    )
    engine = create_engine(url)
    defaults = normalize_ingestion_defaults(DEFAULT_DEFAULTS)
    issues: list[str] = []
    now = datetime.now(timezone.utc)

    with engine.connect() as conn:
        sources = conn.execute(
            text(
                "SELECT id, enabled, schedule_cron, last_run_at, adapter_class, config_json "
                "FROM ingestion_sources ORDER BY id"
            )
        ).fetchall()

        print(f"=== {len(sources)} sources in DB ===\n")

        for row in sources:
            sid, enabled, cron, last_run, adapter, raw_json = row
            cfg_raw = json.loads(raw_json or "{}")
            null_keys = [k for k in NULLABLE_INT_KEYS if k in cfg_raw and cfg_raw[k] is None]
            cfg_fixed = merge_source_config(cfg_raw, defaults)

            broken_int = []
            for k in NULLABLE_INT_KEYS:
                v = cfg_raw.get(k)
                if v is None and k in cfg_raw:
                    try:
                        int(v)  # noqa: SIM212
                    except (TypeError, ValueError):
                        broken_int.append(k)

            last_job = conn.execute(
                text(
                    "SELECT status, created_at, error_message FROM ingestion_jobs "
                    "WHERE source_id = :sid ORDER BY created_at DESC LIMIT 1"
                ),
                {"sid": sid},
            ).fetchone()

            last_ok_run = conn.execute(
                text(
                    "SELECT status, started_at, stats_json, error_message FROM crawl_runs "
                    "WHERE source_id = :sid AND status = 'succeeded' "
                    "ORDER BY started_at DESC LIMIT 1"
                ),
                {"sid": sid},
            ).fetchone()

            art = conn.execute(
                text(
                    "SELECT COUNT(*), MAX(created_at) FROM ingested_articles WHERE source_id = :sid"
                ),
                {"sid": sid},
            ).fetchone()
            n_art, last_art = art[0], art[1]

            fail_24h = conn.execute(
                text(
                    "SELECT COUNT(*) FROM ingestion_jobs WHERE source_id = :sid "
                    "AND status = 'failed' AND created_at > :since"
                ),
                {"sid": sid, "since": now.replace(tzinfo=None) - timedelta(hours=24)},
            ).scalar()

            flag = []
            if not enabled:
                flag.append("DISABLED")
            if null_keys:
                flag.append(f"NULL_CFG:{','.join(null_keys)}")
            if broken_int:
                flag.append("WOULD_CRASH_INT")
            if last_job and last_job[0] == "failed":
                err = (last_job[2] or "")[:80]
                flag.append(f"LAST_JOB_FAIL:{err}")
            if enabled and last_job and last_job[0] == "failed" and "NoneType" in (last_job[2] or ""):
                flag.append("NULL_INT_BUG")
            if enabled and n_art and last_art:
                age = now.replace(tzinfo=None) - last_art
                if age > timedelta(days=3) and fail_24h:
                    flag.append(f"STALE_{age.days}d")

            status = "OK" if not flag else "ISSUE"
            print(f"[{status}] {sid}  enabled={enabled}  adapter={adapter}  articles={n_art}")
            if last_art:
                print(f"         last_article={last_art}")
            if last_run:
                print(f"         last_run_at={last_run}")
            if last_job:
                print(f"         last_job={last_job[0]} @ {last_job[1]}")
            if flag:
                for f in flag:
                    print(f"         ! {f}")
                issues.append(sid)
            if null_keys:
                print(
                    f"         fixed values: "
                    + ", ".join(f"{k}={cfg_fixed.get(k)}" for k in null_keys)
                )
            print()

        # error message histogram (7d)
        print("=== Job error messages (last 7 days, top patterns) ===")
        rows = conn.execute(
            text(
                "SELECT error_message, COUNT(*) AS n FROM ingestion_jobs "
                "WHERE status = 'failed' AND created_at > :since "
                "GROUP BY error_message ORDER BY n DESC LIMIT 15"
            ),
            {"since": now.replace(tzinfo=None) - timedelta(days=7)},
        ).fetchall()
        for err, n in rows:
            print(f"  {n:4d}  {(err or '')[:120]}")

    print(f"\n=== Summary: {len(issues)} source(s) with flags: {', '.join(issues) or 'none'} ===")
    return 1 if issues else 0


if __name__ == "__main__":
    sys.exit(main())
