from __future__ import annotations

import pytest

from services.ingestion.story_cluster_evaluation import evaluate_labeled_pairs


def _row(group, gold, action, *, split="holdout", hard_negative=False):
    return {
        "group_id": group,
        "split": split,
        "human_label": gold,
        "label_source": "human_adjudicated",
        "annotations": [
            {"annotator_id": "editor-a", "label": gold},
            {"annotator_id": "editor-b", "label": gold},
        ],
        "predicted_action": action,
        "hard_negative": hard_negative,
        "candidate_kind": "cross_story",
    }


def test_evaluation_reports_auto_merge_precision_recall_and_confusion():
    rows = [
        _row("event-a", "same_event", "auto_match"),
        _row("event-b", "same_event", "needs_review"),
        _row("event-c", "different_event", "auto_match", hard_negative=True),
        _row("event-d", "related_event", "no_match"),
    ]

    result = evaluate_labeled_pairs(rows)
    metrics = result["splits"]["holdout"]

    assert metrics["automatic_merge_precision"]["value"] == 0.5
    assert metrics["auto_match_recall_on_reviewed_candidates"]["value"] == 0.5
    assert metrics["different_event_auto_merges"] == 1
    assert metrics["different_event_count"] == 1
    assert result["candidate_retrieval_recall"]["value"] is None
    assert result["evaluation_scope"] == "retrieved_candidate_pairs_only"
    assert metrics["candidate_kind_metrics"]["cross_story"]["pair_count"] == 4
    assert metrics["confusion"]["different_event"]["auto_match"] == 1
    assert 0 < metrics["automatic_merge_precision"]["ci95_low"] < 0.5


def test_different_event_errors_are_counted_from_human_labels_not_machine_flags():
    rows = [
        _row("event-a", "different_event", "auto_match", hard_negative=False),
        _row("event-b", "same_event", "auto_match", hard_negative=True),
    ]

    metrics = evaluate_labeled_pairs(rows)["splits"]["holdout"]

    assert metrics["different_event_count"] == 1
    assert metrics["different_event_auto_merges"] == 1


def test_evaluation_rejects_article_or_story_leakage_even_with_different_group_ids():
    first = _row("event-a", "same_event", "auto_match", split="train")
    first["pair_id"] = "pair-a"
    first["left_article_id"] = "article-shared"
    second = _row("event-b", "different_event", "no_match", split="holdout")
    second["pair_id"] = "pair-b"
    second["right_article_id"] = "article-shared"

    with pytest.raises(ValueError, match="appears in multiple splits"):
        evaluate_labeled_pairs([first, second])


def test_evaluation_rejects_machine_generated_gold_labels():
    row = _row("event-a", "same_event", "auto_match")
    row["label_source"] = "model"

    with pytest.raises(ValueError, match="human_adjudicated"):
        evaluate_labeled_pairs([row])


def test_evaluation_rejects_event_group_leakage_across_splits():
    rows = [
        _row("event-a", "same_event", "auto_match", split="train"),
        _row("event-a", "same_event", "auto_match", split="holdout"),
    ]

    with pytest.raises(ValueError, match="multiple splits"):
        evaluate_labeled_pairs(rows)


def test_disagreement_requires_an_adjudicating_editor():
    row = _row("event-a", "same_event", "auto_match")
    row["annotations"][1]["label"] = "related_event"

    with pytest.raises(ValueError, match="adjudicated_by"):
        evaluate_labeled_pairs([row])


def test_evaluation_reports_inter_annotator_agreement():
    row = _row("event-a", "same_event", "auto_match")
    row["annotations"][1]["label"] = "related_event"
    row["adjudicated_by"] = "editor-c"

    result = evaluate_labeled_pairs([row])

    assert result["splits"]["holdout"]["annotator_agreement"] == {
        "numerator": 0,
        "denominator": 1,
        "value": 0.0,
        "cohen_kappa": 0.0,
    }


def test_evaluation_cli_starts_from_repository_root():
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "evaluate_story_cluster_labels.py"), "--help"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "JSONL" in result.stdout
