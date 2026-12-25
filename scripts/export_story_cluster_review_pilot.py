"""Create a small blind, training-only pilot packet from a completed review export."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.ingestion.story_cluster_blind_export import (
    build_blind_pilot_artifacts,
    require_external_output_path,
    write_story_cluster_reviewer_packet,
)


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name} line {line_number} is invalid JSON: {exc}") from exc
            if not isinstance(value, dict):
                raise ValueError(f"{path.name} line {line_number} must be a JSON object")
            rows.append(value)
    return rows


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review_directory", type=Path, help="source directory containing blind-pairs.jsonl and private-manifest.jsonl")
    parser.add_argument("output_directory", type=Path, help="new output directory outside the repository")
    parser.add_argument("--limit", type=int, default=40, help="number of training pairs in the pilot (default: 40)")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    try:
        source = require_external_output_path(args.review_directory, ROOT_DIR)
        output = require_external_output_path(args.output_directory, ROOT_DIR)
        blind, manifest = build_blind_pilot_artifacts(
            _read_jsonl(source / "blind-pairs.jsonl"),
            _read_jsonl(source / "private-manifest.jsonl"),
            limit=args.limit,
            seed=args.seed,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if output.exists():
        parser.error("output directory already exists; choose a new path")
    output.mkdir(parents=True)
    _write_jsonl(output / "blind-pairs.jsonl", blind)
    _write_jsonl(output / "private-manifest.jsonl", manifest)
    summary = {
        "pair_count": len(blind),
        "split": "train",
        "group_count": len({row["group_id"] for row in manifest}),
        "candidate_kind_counts": dict(Counter(str(row.get("candidate_kind") or "candidate") for row in manifest)),
        "seed": args.seed,
    }
    (output / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    write_story_cluster_reviewer_packet(output / "reviewer-packet", blind)
    print(f"Created a {len(blind)}-pair training pilot with {summary['group_count']} event groups at {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
