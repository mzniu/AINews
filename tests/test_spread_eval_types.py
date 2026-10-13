from services.ingestion.image_scoring_presets import (
    DEFAULT_EDITORIAL_WEIGHTS,
    DEFAULT_SPREAD_WEIGHTS,
    merge_editorial_from_config,
    merge_spread_from_config,
)
from services.ingestion.image_scorer import load_image_scoring_config
from services.ingestion.spread_eval.types import (
    ASPECTS,
    READABILITY_DIMS,
    SCHEMA,
    SCORER_VERSION,
)


def test_spread_constants():
    assert ASPECTS == ("1:1", "4:5", "9:16", "16:9")
    assert READABILITY_DIMS == ("focus", "scale", "safe_zone", "contrast", "narrative", "density")
    assert SCHEMA == "spread-eval-v1"
    assert SCORER_VERSION == "2.0"
    assert abs(sum(DEFAULT_EDITORIAL_WEIGHTS.values()) - 1.0) < 1e-6
    assert abs(sum(DEFAULT_SPREAD_WEIGHTS.values()) - 1.0) < 1e-6


def test_yaml_scorer_20_weights_sum_to_one():
    cfg = load_image_scoring_config()
    assert cfg["scorer_version"] == "2.0"
    editorial = merge_editorial_from_config(cfg)
    spread = merge_spread_from_config(cfg)
    assert abs(sum(editorial.values()) - 1.0) < 0.02
    assert abs(sum(spread.values()) - 1.0) < 0.02
    assert cfg["primary_frame"]["aspect"] == "9:16"
    assert cfg["primary_frame"]["slot"] == "chronicle"
    assert float((cfg.get("bonuses") or {}).get("landscape") or 0) == 0
    assert float((cfg.get("penalties") or {}).get("portrait") or 0) == 0
