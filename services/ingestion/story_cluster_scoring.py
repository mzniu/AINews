"""Enhanced pair scoring: rules + embedding + optional LLM gray-zone."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from services.ingestion.story_cluster_embedding import embedding_similarity
from services.ingestion.story_cluster_llm import adjudicate_same_story
from services.ingestion.story_cluster_config import load_story_cluster_config
from src.db.models.ingestion import IngestedArticle


@dataclass
class PairMatchResult:
    should_match: bool
    final_score: float
    rule_score: float
    embedding_score: float
    blended_score: float
    cluster_method: str
    llm: dict[str, Any] | None = None


def score_pair_rule(article: IngestedArticle, other: IngestedArticle) -> float:
    from services.ingestion.story_cluster import score_pair

    return score_pair(article, other)


def _blend_rule_embedding(
    rule_score: float,
    embed_score: float,
    embed_cfg: dict[str, Any],
    *,
    weights_key: str = "default",
) -> tuple[float, str]:
    if not embed_cfg.get("enabled", True):
        return rule_score, "rule"
    if weights_key == "refine":
        refine = embed_cfg.get("refine") or {}
        rule_weight = float(refine.get("rule_weight", 0.42))
        embed_weight = float(refine.get("embedding_weight", 0.58))
    else:
        rule_weight = float(embed_cfg.get("rule_weight", 0.55))
        embed_weight = float(embed_cfg.get("embedding_weight", 0.45))
    blended = rule_score * rule_weight + embed_score * embed_weight
    return blended, "rule+embedding"


def _maybe_refine_embedding(
    article: IngestedArticle,
    other: IngestedArticle,
    *,
    rule_score: float,
    blended: float,
    embed_score: float,
    cluster_method: str,
    cfg: dict[str, Any],
    threshold: float,
    gray_low: float,
) -> tuple[float, float, str]:
    embed_cfg = cfg.get("embedding") or {}
    refine = embed_cfg.get("refine") or {}
    if not refine.get("enabled", True):
        return blended, embed_score, cluster_method

    refine_low = float(refine.get("blended_low", gray_low - 0.03))
    refine_high = float(refine.get("blended_high", threshold + 0.08))
    in_band = refine_low <= blended <= refine_high
    below_threshold = gray_low <= blended < threshold
    if not (in_band or below_threshold):
        return blended, embed_score, cluster_method

    method = str(refine.get("method", "local")).lower()
    refined_embed = embedding_similarity(article, other, config=cfg, method=method)
    if refined_embed <= 0:
        return blended, embed_score, cluster_method

    refined_blended, _ = _blend_rule_embedding(
        rule_score,
        refined_embed,
        embed_cfg,
        weights_key="refine",
    )
    if refined_blended >= blended:
        suffix = "local" if method == "local" else method
        return refined_blended, refined_embed, f"rule+embedding+{suffix}"
    return blended, embed_score, cluster_method


def evaluate_pair_match(
    article: IngestedArticle,
    other: IngestedArticle,
    *,
    config: dict[str, Any] | None = None,
) -> PairMatchResult:
    cfg = config or load_story_cluster_config()
    threshold = float(cfg.get("title_threshold", 0.72))
    gray_low = float(cfg.get("gray_low", 0.55))

    rule_score = score_pair_rule(article, other)
    embed_score = embedding_similarity(article, other, config=cfg)

    embed_cfg = cfg.get("embedding") or {}
    blended, cluster_method = _blend_rule_embedding(rule_score, embed_score, embed_cfg)
    blended, embed_score, cluster_method = _maybe_refine_embedding(
        article,
        other,
        rule_score=rule_score,
        blended=blended,
        embed_score=embed_score,
        cluster_method=cluster_method,
        cfg=cfg,
        threshold=threshold,
        gray_low=gray_low,
    )

    if blended >= threshold:
        return PairMatchResult(
            should_match=True,
            final_score=blended,
            rule_score=rule_score,
            embedding_score=embed_score,
            blended_score=blended,
            cluster_method=cluster_method,
        )

    if blended < gray_low:
        return PairMatchResult(
            should_match=False,
            final_score=blended,
            rule_score=rule_score,
            embedding_score=embed_score,
            blended_score=blended,
            cluster_method=cluster_method,
        )

    llm_cfg = cfg.get("llm") or {}
    if not llm_cfg.get("enabled", True):
        return PairMatchResult(
            should_match=False,
            final_score=blended,
            rule_score=rule_score,
            embedding_score=embed_score,
            blended_score=blended,
            cluster_method=cluster_method,
        )

    llm_result = adjudicate_same_story(
        article,
        other,
        rule_score=rule_score,
        blended_score=blended,
    )
    if llm_result is None:
        return PairMatchResult(
            should_match=False,
            final_score=blended,
            rule_score=rule_score,
            embedding_score=embed_score,
            blended_score=blended,
            cluster_method=cluster_method,
        )

    min_conf = float(llm_cfg.get("min_confidence", 0.7))
    same_story = bool(llm_result.get("same_story"))
    confidence = float(llm_result.get("confidence") or 0)
    if confidence >= min_conf:
        return PairMatchResult(
            should_match=same_story,
            final_score=blended,
            rule_score=rule_score,
            embedding_score=embed_score,
            blended_score=blended,
            cluster_method="rule+embedding+llm",
            llm=llm_result,
        )

    return PairMatchResult(
        should_match=False,
        final_score=blended,
        rule_score=rule_score,
        embedding_score=embed_score,
        blended_score=blended,
        cluster_method=cluster_method,
        llm=llm_result,
    )
