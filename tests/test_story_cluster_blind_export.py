from __future__ import annotations

from collections import Counter

import pytest

from services.ingestion.story_cluster_blind_export import (
    assemble_labeled_pairs,
    build_blind_artifacts,
    generate_candidate_pairs,
    require_external_output_path,
    select_candidate_sample,
)


def _pair(pair_id, left_id, right_id, group_key, *, action="needs_review"):
    return {
        "pair_id": pair_id,
        "left": {
            "id": left_id,
            "story_id": f"story-{group_key}",
            "title": f"标题 {left_id}",
            "summary": f"摘要 {left_id}",
            "source": "媒体甲",
            "published_at": "2026-12-19T08:00:00",
        },
        "right": {
            "id": right_id,
            "story_id": f"story-{group_key}",
            "title": f"标题 {right_id}",
            "summary": f"摘要 {right_id}",
            "source": "媒体乙",
            "published_at": "2026-12-19T09:00:00",
        },
        "group_key": group_key,
        "candidate_kind": "same_story",
        "predicted_action": action,
        "hard_negative": False,
    }


def test_blind_export_hides_story_ids_predictions_and_keeps_groups_in_one_split():
    blind, manifest, templates = build_blind_artifacts(
        [
            _pair("pair-1", "article-a", "article-b", "event-a"),
            _pair("pair-2", "article-b", "article-c", "event-a"),
            _pair("pair-3", "article-d", "article-e", "event-b"),
            _pair("pair-4", "article-f", "article-g", "event-c"),
        ],
        seed=7,
    )

    assert len(blind) == len(manifest) == len(templates) == 4
    blind_text = str(blind)
    for hidden_field in ("story_id", "predicted_action", "group_id", "split", "hard_negative"):
        assert hidden_field not in blind_text
    assert all(not row["pair_id"].startswith("candidate-") for row in blind)
    by_group = {}
    for row in manifest:
        previous = by_group.setdefault(row["group_id"], row["split"])
        assert previous == row["split"]
    assert len({row["group_id"] for row in manifest}) == 3
    assert sorted(Counter(row["group_id"] for row in manifest).values()) == [1, 1, 2]
    assert templates[0]["annotations"][0]["label"] == ""


def test_blind_export_keeps_articles_from_the_same_story_in_one_split_even_across_pairs():
    first = _pair("candidate-1", "a1", "a2", "group-1")
    second = _pair("candidate-2", "b1", "b2", "group-2")
    first["left"]["story_id"] = "story-shared"
    second["right"]["story_id"] = "story-shared"

    _blind, manifest, _templates = build_blind_artifacts([first, second], seed=17)

    assert manifest[0]["group_id"] == manifest[1]["group_id"]


def test_blind_export_shuffles_pair_order_and_orientation_without_exposing_source_ids():
    pairs = [_pair(f"candidate-{i}", f"article-{i}", f"article-{i + 100}", f"event-{i}") for i in range(8)]

    blind, manifest, _templates = build_blind_artifacts(pairs, seed=21)
    blind_again, manifest_again, _templates_again = build_blind_artifacts(pairs, seed=21)

    assert blind == blind_again
    assert manifest == manifest_again
    assert [row["pair_id"] for row in blind] != [row["pair_id"] for row in pairs]
    assert all(row["left"]["id"] == "A" and row["right"]["id"] == "B" for row in blind)
    assert all(row["pair_id"].startswith("review-") for row in blind)
    assert all(not row["pair_id"].startswith("candidate-") for row in manifest)
    assert all("hard_negative" not in row for row in manifest)


def test_label_assembly_accepts_only_complete_adjudicated_annotations():
    _, manifest, _ = build_blind_artifacts(
        [
            _pair("pair-1", "article-a", "article-b", "event-a", action="auto_match"),
            _pair("pair-2", "article-c", "article-d", "event-b", action="no_match"),
            _pair("pair-3", "article-e", "article-f", "event-c", action="needs_review"),
        ],
        seed=1,
    )
    annotations = [
        {
            "pair_id": row["pair_id"],
            "annotations": [
                {"annotator_id": "editor-a", "label": "same_event"},
                {"annotator_id": "editor-b", "label": "same_event"},
            ],
            "human_label": "same_event",
            "adjudicated_by": "",
        }
        for row in manifest
    ]

    rows, report = assemble_labeled_pairs(manifest, annotations)

    assert len(rows) == 3
    assert report["pair_count"] == 3
    assert {row["label_source"] for row in rows} == {"human_adjudicated"}
    assert {row["predicted_action"] for row in rows} == {"auto_match", "no_match", "needs_review"}


def test_label_assembly_rejects_missing_annotations():
    pair = _pair("pair-1", "article-a", "article-b", "event-a")
    _, manifest, _ = build_blind_artifacts([pair], seed=1)

    with pytest.raises(ValueError, match="missing annotations"):
        assemble_labeled_pairs(manifest, [])


def test_candidate_generation_includes_story_pairs_and_near_cross_story_pairs():
    from datetime import datetime
    from types import SimpleNamespace

    articles = [
        SimpleNamespace(
            id="article-a",
            story_id="story-a",
            title="OpenAI发布GPT-5模型",
            summary="OpenAI发布新模型",
            source_id="source-a",
            industry_id=None,
            content_text="",
            published_at=datetime(2026, 12, 19, 8),
            created_at=None,
        ),
        SimpleNamespace(
            id="article-b",
            story_id="story-a",
            title="OpenAI 发布 GPT-5 模型",
            summary="OpenAI发布新模型",
            source_id="source-b",
            industry_id=None,
            content_text="",
            published_at=datetime(2026, 12, 19, 9),
            created_at=None,
        ),
        SimpleNamespace(
            id="article-c",
            story_id="story-c",
            title="OpenAI发布GPT-5模型！",
            summary="OpenAI发布新模型",
            source_id="source-c",
            industry_id=None,
            content_text="",
            published_at=datetime(2026, 12, 19, 10),
            created_at=None,
        ),
    ]

    candidates = generate_candidate_pairs(
        articles,
        [("story-a", "article-a"), ("story-a", "article-b"), ("story-c", "article-c")],
        source_names={"source-a": "媒体甲", "source-b": "媒体乙", "source-c": "媒体丙"},
    )

    assert any(
        {row["left"]["id"], row["right"]["id"]} == {"article-a", "article-b"}
        and row["candidate_kind"] == "same_story"
        for row in candidates
    )
    assert any(
        {row["left"]["id"], row["right"]["id"]} == {"article-a", "article-c"}
        and row["candidate_kind"] == "cross_story"
        for row in candidates
    )


def test_candidate_cap_reserves_capacity_for_cross_story_pairs():
    from datetime import datetime
    from types import SimpleNamespace

    articles = [
        SimpleNamespace(
            id=f"article-{index}",
            story_id=f"story-{index // 3}",
            title="OpenAI发布GPT-5模型",
            summary="OpenAI发布GPT-5模型",
            source_id=f"source-{index}",
            industry_id=None,
            content_text="OpenAI发布GPT-5模型",
            published_at=datetime(2026, 12, 19, 8 + index),
            created_at=None,
        )
        for index in range(6)
    ]
    memberships = [
        (f"story-{index // 3}", f"article-{index}")
        for index in range(6)
    ]

    candidates = generate_candidate_pairs(
        articles,
        memberships,
        candidate_cap=4,
    )

    assert len(candidates) == 4
    assert {row["candidate_kind"] for row in candidates} == {"same_story", "cross_story"}


def test_candidate_sample_balances_categories_and_export_stays_outside_repo(tmp_path):
    pairs = [
        _pair("negative-1", "a", "b", "g1", action="no_match")
        | {"hard_negative": True, "candidate_kind": "cross_story"},
        _pair("same-1", "c", "d", "g2")
        | {"candidate_kind": "same_story"},
        _pair("cross-1", "e", "f", "g3")
        | {"candidate_kind": "cross_story"},
    ]

    sample = select_candidate_sample(pairs, limit=3, seed=4)
    assert {row["pair_id"] for row in sample} == {"negative-1", "same-1", "cross-1"}
    assert require_external_output_path(tmp_path / "review", tmp_path / "repo").name == "review"
    with pytest.raises(ValueError, match="outside the project"):
        require_external_output_path(tmp_path / "repo" / "labels.jsonl", tmp_path / "repo")


def test_candidate_sample_stratifies_pair_types_without_using_prediction_or_gold_flags():
    pairs = [
        _pair(f"same-{index}", f"s{index}a", f"s{index}b", f"same-{index}")
        | {"candidate_kind": "same_story"}
        for index in range(40)
    ] + [
        _pair(f"cross-{index}", f"c{index}a", f"c{index}b", f"cross-{index}")
        | {"candidate_kind": "cross_story"}
        for index in range(40)
    ]

    sample = select_candidate_sample(pairs, limit=20, seed=29)
    kind_counts = Counter(row["candidate_kind"] for row in sample)

    assert kind_counts == {"same_story": 10, "cross_story": 10}


def test_candidate_sampling_is_not_stratified_by_machine_hard_negative_prediction():
    positives = [
        _pair(f"positive-{index}", f"p{index}", f"q{index}", f"event-{index}", action="auto_match")
        | {"hard_negative": False, "candidate_kind": "cross_story"}
        for index in range(50)
    ]
    predicted_negatives = [
        _pair(f"negative-{index}", f"n{index}", f"m{index}", f"other-{index}", action="no_match")
        | {"hard_negative": True, "candidate_kind": "cross_story"}
        for index in range(2)
    ]

    candidates = positives + predicted_negatives
    baseline = select_candidate_sample(candidates, limit=2, seed=3)
    for row in candidates:
        row["hard_negative"] = not row["hard_negative"]
    changed_flags = select_candidate_sample(candidates, limit=2, seed=3)

    assert {row["pair_id"] for row in baseline} == {row["pair_id"] for row in changed_flags}


def test_sqlite_export_session_is_read_only_and_restored_after_use():
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import OperationalError
    from sqlalchemy.orm import sessionmaker

    from scripts.export_story_cluster_blind_candidates import (
        _require_audit_database,
        _reset_read_only,
        _set_read_only,
    )

    engine = create_engine("sqlite:///:memory:")
    session = sessionmaker(bind=engine, autoflush=False)()
    session.execute(text("CREATE TABLE sample (value INTEGER)"))
    session.commit()

    dialect = _set_read_only(session)
    with pytest.raises(ValueError, match="runtime PostgreSQL"):
        _require_audit_database(dialect, allow_sqlite_preview=False)
    _require_audit_database(dialect, allow_sqlite_preview=True)
    with pytest.raises(OperationalError):
        session.execute(text("INSERT INTO sample(value) VALUES (1)"))
    _reset_read_only(session, dialect)
    session.execute(text("INSERT INTO sample(value) VALUES (2)"))
    session.commit()

    assert session.execute(text("SELECT value FROM sample")).scalar_one() == 2
    session.close()
    engine.dispose()
