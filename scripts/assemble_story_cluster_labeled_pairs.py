"""Join human annotations to a private manifest and run the offline evaluator."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.ingestion.story_cluster_blind_export import (
    assemble_labeled_pairs,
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
    parser.add_argument("manifest", type=Path, help="private-manifest.jsonl from the exporter")
    parser.add_argument("annotations", type=Path, help="completed annotation-template JSONL")
    parser.add_argument("output", type=Path, help="output JSONL path outside the repository")
    args = parser.parse_args()
    try:
        output = require_external_output_path(args.output, ROOT_DIR)
        rows, report = assemble_labeled_pairs(
            _read_jsonl(args.manifest),
            _read_jsonl(args.annotations),
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    report_path = output.with_suffix(".metrics.json")
    if output.exists() or report_path.exists():
        parser.error("output or report already exists; choose a new output path")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Validated {len(rows)} adjudicated pairs. Metrics saved to {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
