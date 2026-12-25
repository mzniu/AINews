"""Evaluate a JSONL pair set whose gold labels were human adjudicated."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.ingestion.story_cluster_evaluation import evaluate_labeled_pairs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path, help="UTF-8 JSONL file of adjudicated article pairs")
    args = parser.parse_args()
    rows = []
    with args.dataset.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                parser.error(f"invalid JSON on line {line_number}: {exc}")
            if not isinstance(row, dict):
                parser.error(f"line {line_number} must contain a JSON object")
            rows.append(row)
    try:
        result = evaluate_labeled_pairs(rows)
    except ValueError as exc:
        parser.error(str(exc))
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
