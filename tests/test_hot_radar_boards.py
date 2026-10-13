"""Board identity helpers for TopHub vs custom aiera boards."""
from __future__ import annotations

from services.ingestion.hot_radar_boards import (
    board_is_enabled,
    board_provider,
    board_snapshot_key,
)
from services.ingestion.hot_radar_settings import enabled_boards


def test_aiera_snapshot_key_uses_id_not_hashid():
    board = {"id": "aiera_baodian", "provider": "aiera", "enabled": True}
    assert board_provider(board) == "aiera"
    assert board_snapshot_key(board) == ("aiera", "aiera_baodian")
    assert board_is_enabled(board) is True


def test_tophub_snapshot_key_uses_hashid():
    board = {"id": "sina_ai", "hashid": "MZd77QpdrO", "enabled": True}
    assert board_provider(board) == "tophub"
    assert board_snapshot_key(board) == ("tophub", "MZd77QpdrO")
    assert board_is_enabled(board) is True


def test_empty_hashid_without_aiera_provider_is_disabled():
    board = {"id": "orphan", "enabled": True}
    assert board_is_enabled(board) is False


def test_disabled_aiera_board_is_not_enabled():
    board = {"id": "aiera_baodian", "provider": "aiera", "enabled": False}
    assert board_is_enabled(board) is False


def test_enabled_boards_includes_aiera_without_hashid():
    cfg = {
        "boards": [
            {"id": "aiera_baodian", "provider": "aiera", "enabled": True, "name": "新智元"},
            {"id": "orphan", "enabled": True},
            {"id": "sina_ai", "hashid": "MZd77QpdrO", "enabled": True},
        ]
    }
    ids = {b["id"] for b in enabled_boards(cfg)}
    assert ids == {"aiera_baodian", "sina_ai"}
