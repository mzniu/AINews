"""Hot-radar board identity: TopHub hashid vs custom providers."""
from __future__ import annotations

from typing import Any


def board_provider(board: dict[str, Any]) -> str:
    return str(board.get("provider") or "tophub").strip().lower() or "tophub"


def board_snapshot_key(board: dict[str, Any]) -> tuple[str, str]:
    """Return (HotRadarSnapshot.source, HotRadarSnapshot.board)."""
    if board_provider(board) == "aiera":
        return ("aiera", str(board.get("id") or "").strip())
    hashid = str(board.get("hashid") or "").strip()
    return ("tophub", hashid)


def board_is_enabled(board: dict[str, Any]) -> bool:
    if not board.get("enabled", True):
        return False
    source, key = board_snapshot_key(board)
    return bool(source and key)


def source_for_board_key(board_key: str, config: dict[str, Any] | None = None) -> str:
    from services.ingestion.hot_radar_settings import enabled_boards

    key = str(board_key or "").strip()
    for board in enabled_boards(config):
        source, snapshot_key = board_snapshot_key(board)
        if snapshot_key == key:
            return source
    return "tophub"


def fetch_board_items(board: dict[str, Any], config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    if board_provider(board) == "aiera":
        from services.ingestion.aiera_baodian import fetch_aiera_baodian_items

        list_url = str(board.get("list_url") or "").strip() or None
        return fetch_aiera_baodian_items(list_url=list_url, config=config)
    from services.ingestion.hot_radar_service import fetch_tophub_board_items

    return fetch_tophub_board_items(hashid=str(board.get("hashid") or "").strip(), config=config)
