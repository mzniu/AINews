#!/usr/bin/env python
"""Backfill search embeddings for A/B image relevance evaluations."""
from __future__ import annotations

import argparse

from services.ingestion.image_search.bootstrap import initialize_image_search
from services.ingestion.image_search.embed_queue import process_pending_embeddings
from src.db.engine import get_session_factory, init_db


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill image search embeddings")
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--max-batches", type=int, default=0, help="0 = until drained")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    init_db()
    initialize_image_search()

    batches = 0
    total = 0
    while True:
        if args.max_batches and batches >= args.max_batches:
            break
        with get_session_factory()() as session:
            if args.dry_run:
                from src.db.models.ingestion import ImageRelevanceEvaluation

                pending = (
                    session.query(ImageRelevanceEvaluation)
                    .filter(ImageRelevanceEvaluation.embedded_at.is_(None))
                    .count()
                )
                print(f"dry-run pending={pending}")
                return 0
            n = process_pending_embeddings(session, limit=args.batch_size)
            session.commit()
        if n <= 0:
            break
        total += n
        batches += 1
        print(f"batch {batches}: embedded {n} (total {total})")

    if total > 0:
        from services.ingestion.image_search.index_job import ensure_hnsw_index
        from src.db.engine import get_engine

        status = ensure_hnsw_index(get_engine())
        print(f"hnsw_index: {status}")

    print(f"done total={total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
