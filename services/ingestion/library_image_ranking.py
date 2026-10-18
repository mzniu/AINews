"""Library-tier image ranking: relevance-first (cosine + topic) vs legacy score sort."""
from __future__ import annotations

from typing import Any, Literal

LibrarySortMode = Literal["relevance_first", "score_first"]


def topic_relevance_score(entry: dict[str, Any]) -> float:
    """VL dimension score for topic_relevance from evaluation snapshot or score_breakdown."""
    for container_key in ("evaluation",):
        container = entry.get(container_key)
        if isinstance(container, dict):
            score = _topic_from_breakdown(container.get("breakdown"))
            if score is not None:
                return score
    score = _topic_from_breakdown(entry.get("score_breakdown"))
    if score is not None:
        return score
    raw = entry.get("topic_relevance_score")
    if raw is not None:
        try:
            return float(raw)
        except (TypeError, ValueError):
            pass
    return -1.0


def _topic_from_breakdown(breakdown: Any) -> float | None:
    if not isinstance(breakdown, dict):
        return None
    dims = breakdown.get("dimensions") or {}
    topic = dims.get("topic_relevance") or {}
    if not isinstance(topic, dict):
        return None
    score = topic.get("score")
    if score is None:
        return None
    try:
        return float(score)
    except (TypeError, ValueError):
        return None


def _sort_pool_by_score(images: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key(item: dict[str, Any]) -> tuple:
        score = item.get("relevance_score")
        rank = item.get("relevance_rank")
        return (
            -(float(score) if score is not None else -1.0),
            rank if rank is not None else 9999,
        )

    return sorted(images, key=key)


def library_sort_key(item: dict[str, Any]) -> tuple:
    dist = item.get("library_cosine_distance")
    try:
        cosine_key = float(dist) if dist is not None else 1.0
    except (TypeError, ValueError):
        cosine_key = 1.0
    phrase_rank = item.get("library_phrase_rank")
    try:
        phrase_key = int(phrase_rank) if phrase_rank is not None else 9999
    except (TypeError, ValueError):
        phrase_key = 9999
    total = item.get("relevance_score")
    try:
        total_key = -(float(total) if total is not None else -1.0)
    except (TypeError, ValueError):
        total_key = 1.0
    rank = item.get("relevance_rank")
    rank_key = int(rank) if rank is not None else 9999
    return (cosine_key, -topic_relevance_score(item), phrase_key, total_key, rank_key)


def sort_library_pool(
    images: list[dict[str, Any]],
    *,
    mode: LibrarySortMode = "relevance_first",
) -> list[dict[str, Any]]:
    if mode == "score_first":
        return _sort_pool_by_score(images)
    return sorted(images, key=library_sort_key)


def resolve_library_sort_mode(sel_cfg: dict[str, Any]) -> LibrarySortMode:
    raw = str(sel_cfg.get("library_sort_mode") or "relevance_first").strip().lower()
    if raw == "score_first":
        return "score_first"
    return "relevance_first"


def library_min_relevance_score(sel_cfg: dict[str, Any], *, default: float = 60.0) -> float:
    for key in ("library_min_relevance_score", "library_min_score"):
        val = sel_cfg.get(key)
        if val is not None:
            return float(val)
    return default


def library_admit_by_verdict(sel_cfg: dict[str, Any]) -> bool:
    """Missing key means on. Query functions do not call this; video selection does."""
    if "library_admit_by_verdict" not in sel_cfg:
        return True
    return bool(sel_cfg.get("library_admit_by_verdict"))


def resolve_min_cosine(sel_cfg: dict[str, Any], search_cfg: dict[str, Any]) -> float | None:
    if sel_cfg.get("library_min_cosine") is not None:
        try:
            return float(sel_cfg["library_min_cosine"])
        except (TypeError, ValueError):
            pass
    raw = search_cfg.get("min_cosine")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def max_cosine_distance(min_cosine: float | None) -> float | None:
    """pgvector cosine distance upper bound from minimum similarity in [0,1]."""
    if min_cosine is None:
        return None
    try:
        sim = float(min_cosine)
    except (TypeError, ValueError):
        return None
    if sim <= 0:
        return None
    if sim >= 1:
        return 0.0
    return 1.0 - sim


def library_phrase_required(sel_cfg: dict[str, Any]) -> bool:
    if "library_phrase_required" in sel_cfg:
        return bool(sel_cfg.get("library_phrase_required"))
    return True
