"""Merge data-driven signal additions into config/article_scoring.yaml."""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.ingestion.scoring_signal_tuning import apply_signal_list_additions

CFG = ROOT / "config" / "article_scoring.yaml"


def main() -> None:
    raw = yaml.safe_load(CFG.read_text(encoding="utf-8")) or {}
    tuned = apply_signal_list_additions(raw)
    CFG.write_text(
        yaml.dump(tuned, allow_unicode=True, sort_keys=False, width=120),
        encoding="utf-8",
    )
    print("updated", CFG)


if __name__ == "__main__":
    main()
