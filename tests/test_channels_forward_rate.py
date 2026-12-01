from services.copy_agent.channels_prior import forward_rate, group_forward_rates


def test_rate_needs_views():
    assert forward_rate(10, 100) == 0.1
    assert forward_rate(10, 0) is None
    assert forward_rate(None, 100) is None


def test_groups_ignore_empty_rates_and_need_no_database():
    rows = [
        {"quadrant": "life_impact", "template": "list3", "forward_rate": 0.2},
        {"quadrant": "life_impact", "template": "list3", "forward_rate": 0.4},
        {"quadrant": "life_impact", "template": "list3", "forward_rate": None},
        {"quadrant": "term_explainer", "template": "news_translate", "forward_rate": 0.1},
    ]
    groups = group_forward_rates(rows)
    listed = next(item for item in groups if item["template"] == "list3")
    assert listed["count"] == 2
    assert listed["mean_rate"] == 0.3