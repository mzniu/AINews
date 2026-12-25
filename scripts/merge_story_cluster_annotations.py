"""Merge two independent blind reviews and editor adjudications."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.ingestion.story_cluster_blind_export import (
    merge_independent_annotations,
    require_external_output_path,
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
    parser.add_argument("first_annotator", type=Path, help="first annotator's exported JSONL")
    parser.add_argument("second_annotator", type=Path, help="second annotator's exported JSONL")
    parser.add_argument("third_reviewer", type=Path, help="independent third editor's export for disputed pairs, or - when there are none")
    parser.add_argument("output", type=Path, help="merged annotation JSONL outside the repository")
    args = parser.parse_args()
    try:
        output = require_external_output_path(args.output, ROOT_DIR)
        rows = merge_independent_annotations(
            _read_jsonl(args.first_annotator),
            _read_jsonl(args.second_annotator),
            [] if str(args.third_reviewer) == "-" else _read_jsonl(args.third_reviewer),
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if output.exists():
        parser.error("output already exists; choose a new path")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    print(f"Merged {len(rows)} pairs. Output saved to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
