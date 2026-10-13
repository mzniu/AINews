"""Write merged signal lists into runtime article_scoring.local.yaml (keeps other local keys)."""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.ingestion.scoring_rules_registry import EDITABLE_TOP_LEVEL_KEYS
from services.ingestion.scoring_settings import SCORING_BASE_PATH, SCORING_LOCAL_PATH, _load_yaml
from services.ingestion.scoring_signal_tuning import apply_signal_list_additions


def main() -> None:
    base = _load_yaml(SCORING_BASE_PATH)
    tuned = apply_signal_list_additions(base)
    local = _load_yaml(SCORING_LOCAL_PATH)
    for key in EDITABLE_TOP_LEVEL_KEYS:
        if key in tuned:
            local[key] = tuned[key]
    SCORING_LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(SCORING_LOCAL_PATH, "w", encoding="utf-8") as handle:
        yaml.dump(local, handle, allow_unicode=True, sort_keys=False)
    print("updated", SCORING_LOCAL_PATH)


if __name__ == "__main__":
    main()
