"""Library-tier relevance-first ranking helpers."""
from __future__ import annotations

from services.ingestion.library_image_ranking import (
    library_sort_key,
    max_cosine_distance,
    sort_library_pool,
    topic_relevance_score,
)


def test_topic_relevance_from_evaluation_breakdown():
    entry = {
        "evaluation": {
            "breakdown": {
                "dimensions": {"topic_relevance": {"score": 92}},
            }
        },
        "relevance_score": 70,
    }
    assert topic_relevance_score(entry) == 92.0


def test_sort_library_pool_prefers_lower_cosine_and_higher_topic():
    high_total = {
        "relevance_score": 95,
        "library_cosine_distance": 0.35,
        "evaluation": {"breakdown": {"dimensions": {"topic_relevance": {"score": 40}}}},
    }
    better_semantic = {
        "relevance_score": 72,
        "library_cosine_distance": 0.12,
        "evaluation": {"breakdown": {"dimensions": {"topic_relevance": {"score": 88}}}},
    }
    ordered = sort_library_pool([high_total, better_semantic])
    assert ordered[0] is better_semantic


def test_sort_library_pool_score_first_matches_total_score():
    a = {"relevance_score": 60, "library_cosine_distance": 0.1}
    b = {"relevance_score": 90, "library_cosine_distance": 0.5}
    ordered = sort_library_pool([a, b], mode="score_first")
    assert ordered[0] is b


def test_max_cosine_distance_from_min_cosine():
    assert max_cosine_distance(0.72) == 0.28
    assert library_sort_key({"library_cosine_distance": 0.1})[0] == 0.1
