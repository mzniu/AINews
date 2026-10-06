#!/usr/bin/env python3
"""Backfill article_images width/height and simulate intake rejects (no delete by default)."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.ingestion.image_intake import (
    apply_intake_to_article_image_row,
    load_image_intake_config,
    probe_local_image,
    screen_image_intake,
)
from services.ingestion.image_scorer import load_image_scoring_config
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import ArticleImage, ImageRelevanceEvaluation
from src.utils.paths import get_data_dir, resolve_local_asset_path

_SAFE_REASON = re.compile(r"[^a-zA-Z0-9._-]+")


def backfill_dimensions(session, *, batch: int, limit: int | None) -> dict:
    q = session.query(ArticleImage).filter(ArticleImage.download_status == "ok")
    if limit:
        q = q.limit(limit)
    rows = q.all()
    updated = 0
    missing_file = 0
    unreadable = 0
    for i, row in enumerate(rows, start=1):
        path = resolve_local_asset_path(row.local_path)
        w, h, nbytes = probe_local_image(path)
        if path is None or not path.is_file():
            missing_file += 1
        elif w <= 0 or h <= 0:
            unreadable += 1
        if (
            row.width != w
            or row.height != h
            or row.byte_size != nbytes
            or (w > 0 and row.width is None)
        ):
            row.width = w if w > 0 else None
            row.height = h if h > 0 else None
            row.byte_size = nbytes if nbytes > 0 else None
            updated += 1
        if batch > 0 and i % batch == 0:
            session.commit()
    session.commit()
    return {
        "scanned": len(rows),
        "updated": updated,
        "missing_file": missing_file,
        "unreadable": unreadable,
    }


def simulate_intake(session, *, limit: int | None, sample_failures: int) -> dict:
    cfg = load_image_scoring_config()
    rules = load_image_intake_config(cfg)
    q = session.query(ArticleImage)
    if limit:
        q = q.limit(limit)
    rows = q.all()

    by_reason: Counter[str] = Counter()
    hard_by_reason: Counter[str] = Counter()
    pass_count = 0
    soft_reject = 0
    hard_reject = 0
    samples: list[dict] = []

    for row in rows:
        result = screen_image_intake(
            original_url=row.original_url,
            local_path=row.local_path,
            width=row.width,
            height=row.height,
            byte_size=row.byte_size,
            download_status=row.download_status,
            config=cfg,
        )
        if result.passed:
            pass_count += 1
            continue
        reason = result.reason or "unknown"
        by_reason[reason] += 1
        if result.hard_reject:
            hard_reject += 1
            hard_by_reason[reason] += 1
        else:
            soft_reject += 1
        if len(samples) < sample_failures and result.hard_reject:
            samples.append(
                {
                    "id": row.id,
                    "article_id": row.article_id,
                    "url": row.original_url[:120],
                    "local_path": row.local_path,
                    "width": row.width,
                    "height": row.height,
                    "byte_size": row.byte_size,
                    "reason": reason,
                    "detail": result.detail,
                }
            )

    short_edge_buckets = Counter()
    ok_with_dims = 0
    for row in rows:
        if row.download_status != "ok" or not row.width or not row.height:
            continue
        ok_with_dims += 1
        se = min(int(row.width), int(row.height))
        if se < 360:
            short_edge_buckets["<360"] += 1
        elif se < 480:
            short_edge_buckets["360-479"] += 1
        elif se < 720:
            short_edge_buckets["480-719"] += 1
        else:
            short_edge_buckets["720+"] += 1

    return {
        "rules": rules,
        "total_rows": len(rows),
        "pass": pass_count,
        "reject_total": len(rows) - pass_count,
        "hard_reject": hard_reject,
        "soft_reject": soft_reject,
        "by_reason": dict(by_reason),
        "hard_by_reason": dict(hard_by_reason),
        "ok_with_dimensions": ok_with_dims,
        "short_edge_distribution_ok": dict(short_edge_buckets),
        "sample_hard_rejects": samples,
    }


def export_rejects(
    session,
    dest: Path,
    *,
    limit: int | None,
    hard_only: bool,
) -> dict:
    """Copy intake-failed images into dest/<reason>/ for manual review (no DB changes)."""
    cfg = load_image_scoring_config()
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    manifest_path = dest / "manifest.jsonl"

    q = session.query(ArticleImage)
    if limit:
        q = q.limit(limit)
    rows = q.all()

    copied = 0
    skipped_no_file = 0
    skipped_soft = 0
    errors = 0
    by_reason: Counter[str] = Counter()

    with manifest_path.open("w", encoding="utf-8") as manifest:
        for row in rows:
            result = screen_image_intake(
                original_url=row.original_url,
                local_path=row.local_path,
                width=row.width,
                height=row.height,
                byte_size=row.byte_size,
                download_status=row.download_status,
                config=cfg,
            )
            if result.passed:
                continue
            if hard_only and not result.hard_reject:
                skipped_soft += 1
                continue
            reason = result.reason or "unknown"
            path = resolve_local_asset_path(row.local_path)
            if path is None or not path.is_file():
                skipped_no_file += 1
                manifest.write(
                    json.dumps(
                        {
                            "id": row.id,
                            "article_id": row.article_id,
                            "reason": reason,
                            "detail": result.detail,
                            "local_path": row.local_path,
                            "copied": False,
                            "skip": "no_file",
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                continue
            safe_reason = _SAFE_REASON.sub("_", reason).strip("_") or "unknown"
            sub = dest / safe_reason
            sub.mkdir(parents=True, exist_ok=True)
            ext = path.suffix.lower() if path.suffix else ".bin"
            name = f"a{row.article_id}_i{row.id}{ext}"
            target = sub / name
            if target.exists():
                name = f"a{row.article_id}_i{row.id}_{path.stat().st_size}{ext}"
                target = sub / name
            try:
                shutil.copy2(path, target)
                copied += 1
                by_reason[reason] += 1
                manifest.write(
                    json.dumps(
                        {
                            "id": row.id,
                            "article_id": row.article_id,
                            "reason": reason,
                            "hard_reject": result.hard_reject,
                            "detail": result.detail,
                            "url": row.original_url,
                            "width": row.width,
                            "height": row.height,
                            "byte_size": row.byte_size,
                            "source": str(path),
                            "copy": str(target.relative_to(dest)),
                            "copied": True,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
            except OSError:
                errors += 1

    return {
        "dest": str(dest),
        "manifest": str(manifest_path),
        "scanned": len(rows),
        "copied": copied,
        "skipped_no_file": skipped_no_file,
        "skipped_soft": skipped_soft,
        "errors": errors,
        "copied_by_reason": dict(by_reason),
    }


def apply_intake_cleanup(session, *, batch: int, limit: int | None) -> dict:
    """Screen all ok downloads, delete hard rejects, update DB (irreversible)."""
    cfg = load_image_scoring_config()
    q = session.query(ArticleImage).filter(ArticleImage.download_status == "ok")
    if limit:
        q = q.limit(limit)
    rows = q.all()

    passed = 0
    soft = 0
    rejected = 0
    evals_removed = 0
    by_reason: Counter[str] = Counter()

    for i, row in enumerate(rows, start=1):
        result = apply_intake_to_article_image_row(row, config=cfg)
        if result is None:
            continue
        if result.passed:
            passed += 1
        elif result.hard_reject:
            rejected += 1
            by_reason[result.reason or "unknown"] += 1
            removed = (
                session.query(ImageRelevanceEvaluation)
                .filter_by(
                    article_id=row.article_id,
                    source_type="article_image",
                    source_id=row.id,
                )
                .delete(synchronize_session=False)
            )
            evals_removed += int(removed or 0)
        else:
            soft += 1
        if batch > 0 and i % batch == 0:
            session.commit()
    session.commit()
    return {
        "scanned": len(rows),
        "passed": passed,
        "soft_reject": soft,
        "hard_reject": rejected,
        "evals_removed": evals_removed,
        "hard_by_reason": dict(by_reason),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Backfill image dimensions and simulate intake.")
    parser.add_argument("--backfill", action="store_true", help="Write width/height/byte_size to DB")
    parser.add_argument("--simulate", action="store_true", help="Print reject simulation (no DB status changes)")
    parser.add_argument(
        "--export-rejects",
        nargs="?",
        const="",
        default=None,
        metavar="DIR",
        help="Copy hard-rejected images to DIR (default: <data>/image_intake_review)",
    )
    parser.add_argument(
        "--include-soft-rejects",
        action="store_true",
        help="With --export-rejects, also copy soft rejects",
    )
    parser.add_argument(
        "--apply-intake",
        action="store_true",
        help="Apply intake to DB: mark screen_status, delete hard-rejected files",
    )
    parser.add_argument("--batch", type=int, default=500, help="Commit every N rows during backfill")
    parser.add_argument("--limit", type=int, default=0, help="Limit rows (0 = all)")
    parser.add_argument("--sample", type=int, default=15, help="Sample hard rejects in JSON output")
    args = parser.parse_args()
    if (
        not args.backfill
        and not args.simulate
        and args.export_rejects is None
        and not args.apply_intake
    ):
        args.backfill = True
        args.simulate = True

    init_db()
    session = get_session_factory()()
    limit = args.limit if args.limit > 0 else None
    out: dict = {}
    try:
        if args.backfill:
            out["backfill"] = backfill_dimensions(session, batch=args.batch, limit=limit)
        if args.simulate:
            out["simulation"] = simulate_intake(session, limit=limit, sample_failures=args.sample)
        if args.export_rejects is not None:
            export_dir = (
                get_data_dir() / "image_intake_review"
                if args.export_rejects == ""
                else Path(args.export_rejects)
            )
            out["export"] = export_rejects(
                session,
                export_dir,
                limit=limit,
                hard_only=not args.include_soft_rejects,
            )
        if args.apply_intake:
            out["apply"] = apply_intake_cleanup(session, batch=args.batch, limit=limit)
    finally:
        session.close()

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
