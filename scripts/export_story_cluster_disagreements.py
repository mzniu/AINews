"""Create a blind article packet containing only pairs with label disagreement."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.ingestion.story_cluster_blind_export import (
    build_disagreement_review_pairs,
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blind_pairs", type=Path, help="the exact blind-pairs.jsonl used by both annotators")
    parser.add_argument("first_annotator", type=Path)
    parser.add_argument("second_annotator", type=Path)
    parser.add_argument("output_directory", type=Path, help="new external directory for the third reviewer")
    args = parser.parse_args()
    try:
        blind_path = require_external_output_path(args.blind_pairs, ROOT_DIR)
        output = require_external_output_path(args.output_directory, ROOT_DIR)
        review_pairs = build_disagreement_review_pairs(
            _read_jsonl(blind_path),
            _read_jsonl(args.first_annotator),
            _read_jsonl(args.second_annotator),
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if output.exists():
        parser.error("output directory already exists; choose a new path")
    output.mkdir(parents=True)
    with (output / "blind-pairs.jsonl").open("x", encoding="utf-8", newline="\n") as handle:
        for row in review_pairs:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    (output / "summary.json").write_text(
        json.dumps({"pair_count": len(review_pairs)}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    if review_pairs:
        write_story_cluster_reviewer_packet(output / "reviewer-packet", review_pairs)
    print(f"Created a blind third-review packet with {len(review_pairs)} pair(s) at {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
