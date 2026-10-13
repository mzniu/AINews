"""MMR and usage deprioritization for library-tier pools."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from services.ingestion.image_dedupe import descriptions_similar, resolve_content_description
from services.ingestion.library_image_ranking import topic_relevance_score
from services.ingestion.library_image_usage import recent_library_eval_ids


def _library_relevance_value(item: dict[str, Any]) -> float:
    dist = item.get("library_cosine_distance")
    if dist is not None:
        try:
            return max(0.0, min(1.0, 1.0 - float(dist)))
        except (TypeError, ValueError):
            pass
    topic = topic_relevance_score(item)
    if topic >= 0:
        return max(0.0, min(1.0, topic / 100.0))
    score = item.get("relevance_score")
    try:
        return max(0.0, min(1.0, float(score or 0) / 100.0))
    except (TypeError, ValueError):
        return 0.0


def _pair_similarity(left: dict[str, Any], right: dict[str, Any], *, threshold: float) -> float:
    if descriptions_similar(
        resolve_content_description(left),
        resolve_content_description(right),
        threshold=threshold,
    ):
        return 1.0
    return 0.0


def mmr_rerank_library_pool(
    pool: list[dict[str, Any]],
    *,
    sel_cfg: dict[str, Any],
    dedupe_threshold: float = 0.82,
) -> list[dict[str, Any]]:
    if not pool or not bool(sel_cfg.get("library_mmr_enabled", True)):
        return pool
    try:
        lambda_mmr = float(sel_cfg.get("library_mmr_lambda", 0.72))
    except (TypeError, ValueError):
        lambda_mmr = 0.72
    lambda_mmr = max(0.05, min(0.95, lambda_mmr))
    try:
        window = int(sel_cfg.get("library_mmr_window", 48))
    except (TypeError, ValueError):
        window = 48
    window = max(1, window)
    head = pool[:window]
    tail = pool[window:]
    remaining = list(head)
    selected: list[dict[str, Any]] = []
    while remaining:
        best_idx = 0
        best_score = -1e9
        for idx, cand in enumerate(remaining):
            rel = _library_relevance_value(cand)
            if not selected:
                mmr_score = rel
            else:
                max_sim = max(
                    _pair_similarity(cand, picked, threshold=dedupe_threshold)
                    for picked in selected
                )
                mmr_score = lambda_mmr * rel - (1.0 - lambda_mmr) * max_sim
            if mmr_score > best_score:
                best_score = mmr_score
                best_idx = idx
        selected.append(remaining.pop(best_idx))
    return selected + tail


def deprioritize_recent_library_usage(
    session: Session,
    pool: list[dict[str, Any]],
    *,
    sel_cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    try:
        cooldown_days = int(sel_cfg.get("library_usage_cooldown_days", 7))
    except (TypeError, ValueError):
        cooldown_days = 7
    if cooldown_days <= 0:
        return pool
    hard = bool(sel_cfg.get("library_usage_hard_exclude", False))
    recent = recent_library_eval_ids(session, cooldown_days=cooldown_days)
    if not recent:
        return pool
    fresh: list[dict[str, Any]] = []
    stale: list[dict[str, Any]] = []
    for item in pool:
        eval_id = item.get("evaluation_id")
        if eval_id and str(eval_id) in recent:
            if hard:
                continue
            stale.append(item)
        else:
            fresh.append(item)
    return fresh + stale


def apply_library_diversity(
    session: Session | None,
    pool: list[dict[str, Any]],
    *,
    sel_cfg: dict[str, Any],
    dedupe_threshold: float = 0.82,
) -> list[dict[str, Any]]:
    if not pool:
        return pool
    ordered = mmr_rerank_library_pool(pool, sel_cfg=sel_cfg, dedupe_threshold=dedupe_threshold)
    if session is not None:
        ordered = deprioritize_recent_library_usage(session, ordered, sel_cfg=sel_cfg)
    return ordered
