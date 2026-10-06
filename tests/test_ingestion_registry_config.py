from services.ingestion.registry import get_source_config, merge_source_config
from src.db.models.ingestion import IngestionSource


def test_merge_source_config_fills_null_numeric_defaults():
    merged = merge_source_config(
        {"id": "aitnt_travel", "max_list_pages": None, "stop_after_existing": None},
        {"max_list_pages": 2, "stop_after_existing": 5, "request_delay_sec": 2},
    )
    assert merged["max_list_pages"] == 2
    assert merged["stop_after_existing"] == 5
    assert merged["request_delay_sec"] == 2


def test_get_source_config_coalesces_null_from_db_json():
    source = IngestionSource(
        id="aitnt_travel",
        slug="aitnt_travel",
        display_name="AITNT",
        adapter_class="aitnt_news",
        config_json='{"id":"aitnt_travel","max_list_pages":null,"max_new_articles_per_run":null,"request_delay_sec":null}',
    )
    cfg = get_source_config(source)
    assert cfg["max_list_pages"] == 2
    assert cfg["max_new_articles_per_run"] == 30
    assert cfg["request_delay_sec"] == 2
