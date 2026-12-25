"""Read-only export of blind Story-clustering pairs for human annotation."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, text

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.ingestion.story_cluster_blind_export import (
    build_blind_artifacts,
    generate_candidate_pairs,
    require_external_output_path,
    select_candidate_sample,
)


def _set_read_only(session) -> str:
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        session.execute(text("SET TRANSACTION READ ONLY"))
    elif dialect == "sqlite":
        session.execute(text("PRAGMA query_only = ON"))
    else:
        raise ValueError(f"read-only export does not support database dialect {dialect!r}")
    return dialect


def _reset_read_only(session, dialect: str | None) -> None:
    session.rollback()
    if dialect == "sqlite":
        session.execute(text("PRAGMA query_only = OFF"))
        session.rollback()


def _require_audit_database(dialect: str, *, allow_sqlite_preview: bool) -> None:
    if dialect == "postgresql":
        return
    if dialect == "sqlite" and allow_sqlite_preview:
        return
    if dialect == "sqlite":
        raise ValueError(
            "the review export requires the runtime PostgreSQL database; "
            "use --allow-sqlite-preview only for a local preview"
        )
    raise ValueError(f"review export does not support database dialect {dialect!r}")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _write_export(output_root: Path, seed: int, limit: int, artifacts, summary: dict) -> Path:
    stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    destination = output_root / f"story-cluster-review-{stamp}-{seed}"
    destination.mkdir(parents=True, exist_ok=False)
    blind_rows, manifest_rows, annotation_rows = artifacts
    _write_jsonl(destination / "blind-pairs.jsonl", blind_rows)
    _write_jsonl(destination / "private-manifest.jsonl", manifest_rows)
    _write_jsonl(destination / "annotation-template.jsonl", annotation_rows)
    (destination / "summary.json").write_text(
        json.dumps(
            {"seed": seed, "requested_pair_count": limit, **summary},
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path, help="parent directory outside the repository")
    parser.add_argument("--limit", type=int, default=500, help="number of pairs to export (minimum 500)")
    parser.add_argument("--lookback-days", type=int, default=365)
    parser.add_argument("--max-articles", type=int, default=8000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--allow-sqlite-preview",
        action="store_true",
        help="allow a local SQLite preview that must not be reported as the runtime audit sample",
    )
    args = parser.parse_args()
    if args.limit < 500:
        parser.error("--limit must be at least 500 for the planned review set")
    if args.lookback_days < 1 or args.max_articles < 2:
        parser.error("--lookback-days must be positive and --max-articles must be at least 2")
    try:
        output_root = require_external_output_path(args.output_dir, ROOT_DIR)
    except ValueError as exc:
        parser.error(str(exc))

    from src.db.engine import get_session_factory
    from src.db.models.ingestion import IngestedArticle, IngestionSource, StoryArticle

    session = get_session_factory()()
    dialect = None
    try:
        dialect = _set_read_only(session)
        _require_audit_database(
            dialect,
            allow_sqlite_preview=args.allow_sqlite_preview,
        )
        cutoff = datetime.utcnow() - timedelta(days=args.lookback_days)
        articles = (
            session.query(IngestedArticle)
            .filter(func.coalesce(IngestedArticle.published_at, IngestedArticle.created_at) >= cutoff)
            .order_by(func.coalesce(IngestedArticle.published_at, IngestedArticle.created_at).desc())
            .limit(args.max_articles)
            .all()
        )
        article_ids = [article.id for article in articles]
        memberships = (
            session.query(StoryArticle.story_id, StoryArticle.article_id)
            .filter(StoryArticle.article_id.in_(article_ids))
            .all()
            if article_ids
            else []
        )
        source_names = {
            source_id: display_name
            for source_id, display_name in session.query(
                IngestionSource.id, IngestionSource.display_name
            ).all()
        }
        candidate_pairs = generate_candidate_pairs(
            articles,
            memberships,
            source_names=source_names,
            time_window_hours=96,
        )
        selected = select_candidate_sample(candidate_pairs, limit=args.limit, seed=args.seed)
        if len(selected) < args.limit:
            raise ValueError(
                f"only {len(selected)} candidate pairs were found, below the requested {args.limit}; "
                "increase --lookback-days or --max-articles and retry"
            )
        artifacts = build_blind_artifacts(selected, seed=args.seed)
        split_counts = Counter(row["split"] for row in artifacts[1])
        kind_counts = Counter(row["candidate_kind"] for row in artifacts[1])
        candidate_pool_kind_counts = Counter(
            row["candidate_kind"] for row in candidate_pairs
        )
        summary = {
            "database_dialect": dialect,
            "article_count": len(articles),
            "candidate_pool_count": len(candidate_pairs),
            "candidate_pool_limit": 10000,
            "candidate_pool_kind_counts": dict(
                sorted(candidate_pool_kind_counts.items())
            ),
            "exported_pair_count": len(selected),
            "group_count": len({row["group_id"] for row in artifacts[1]}),
            "sample_design": "candidate_kind_stratified_and_group_balanced",
            "split_counts": dict(sorted(split_counts.items())),
            "candidate_kind_counts": dict(sorted(kind_counts.items())),
            "blind_file_contains_predictions": False,
            "private_manifest_contains_heuristic_predictions": True,
        }
    except Exception as exc:
        session.rollback()
        parser.error(str(exc))
    finally:
        _reset_read_only(session, dialect)
        session.close()

    output_root.mkdir(parents=True, exist_ok=True)
    destination = _write_export(output_root, args.seed, args.limit, artifacts, summary)
    print(f"Exported {len(selected)} blind pairs to {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
