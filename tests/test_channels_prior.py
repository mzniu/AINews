from services.copy_agent.channels_prior import prior_for
from services.copy_agent.pattern_ranking import choose_playbook_from_ranking


def _groups(count, mean):
    return [{"quadrant": "life_impact", "template": "list3", "count": count, "mean_rate": mean}]


def test_prior_stays_zero_under_five_samples():
    assert prior_for(_groups(4, 0.9), quadrant="life_impact", template="list3") == 0.0


def test_prior_is_clamped():
    groups = _groups(5, 0.5) + [
        {"quadrant": "term_explainer", "template": "news_translate", "count": 5, "mean_rate": 0.1}
    ]
    value = prior_for(groups, quadrant="life_impact", template="list3")
    assert value == 0.05


def test_high_confidence_ignores_priors():
    parsed = {
        "chosen_cluster_key": "a",
        "confidence": "high",
        "ranked": [
            {"cluster_key": "a", "score": 0.4},
            {"cluster_key": "b", "score": 0.9},
        ],
    }
    candidates = [
        {"cluster_key": "a", "representative_version_id": "ver-a"},
        {"cluster_key": "b", "representative_version_id": "ver-b"},
    ]
    chosen, fallback, _recommended = choose_playbook_from_ranking(
        parsed, candidates, current_version_id="ver-current", priors={"b": 0.05}
    )
    assert chosen == "ver-a"
    assert fallback is False