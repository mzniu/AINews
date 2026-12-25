"""Metrics for event-cluster review sets with leakage and provenance checks."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

GOLD_LABELS = {"same_event", "related_event", "different_event", "uncertain"}
PREDICTED_ACTIONS = {"auto_match", "needs_review", "no_match"}


def _wilson(successes: int, trials: int) -> dict[str, float | int | None]:
    if trials <= 0:
        return {"numerator": successes, "denominator": trials, "value": None, "ci95_low": None, "ci95_high": None}
    z = 1.96
    rate = successes / trials
    scale = 1 + z * z / trials
    center = (rate + z * z / (2 * trials)) / scale
    half_width = z * ((rate * (1 - rate) / trials + z * z / (4 * trials * trials)) ** 0.5) / scale
    return {
        "numerator": successes,
        "denominator": trials,
        "value": round(rate, 6),
        "ci95_low": round(max(0.0, center - half_width), 6),
        "ci95_high": round(min(1.0, center + half_width), 6),
    }


def _action_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    auto_merged = [row for row in rows if row["predicted_action"] == "auto_match"]
    true_same_event = [row for row in rows if row["human_label"] == "same_event"]
    different_events = [
        row for row in rows if row["human_label"] == "different_event"
    ]
    return {
        "pair_count": len(rows),
        "auto_merge_count": len(auto_merged),
        "automatic_merge_precision": _wilson(
            sum(row["human_label"] == "same_event" for row in auto_merged),
            len(auto_merged),
        ),
        "auto_match_recall_on_reviewed_candidates": _wilson(
            sum(row["predicted_action"] == "auto_match" for row in true_same_event),
            len(true_same_event),
        ),
        "different_event_count": len(different_events),
        "different_event_auto_merges": sum(
            row["predicted_action"] == "auto_match" for row in different_events
        ),
    }


def evaluate_labeled_pairs(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate pair decisions, accepting only adjudicated human gold labels."""
    materialized = list(rows)
    if not materialized:
        raise ValueError("labeled pair dataset is empty")

    group_splits: dict[str, str] = {}
    entity_splits: dict[str, str] = {}
    split_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_pair_ids: set[str] = set()
    prediction_sources: set[str] = set()
    for index, row in enumerate(materialized):
        prefix = f"row {index + 1}"
        group_id = str(row.get("group_id") or "").strip()
        split = str(row.get("split") or "").strip()
        gold = str(row.get("human_label") or "").strip()
        action = str(row.get("predicted_action") or "").strip()
        prediction_source = str(row.get("prediction_source") or "unspecified").strip()
        if not group_id or not split:
            raise ValueError(f"{prefix} requires group_id and split")
        if row.get("label_source") != "human_adjudicated":
            raise ValueError(f"{prefix} label_source must be human_adjudicated")
        if gold not in GOLD_LABELS:
            raise ValueError(f"{prefix} has unsupported human_label {gold!r}")
        if action not in PREDICTED_ACTIONS:
            raise ValueError(f"{prefix} has unsupported predicted_action {action!r}")
        if not prediction_source:
            raise ValueError(f"{prefix} requires prediction_source")
        prediction_sources.add(prediction_source)
        annotations = row.get("annotations")
        if not isinstance(annotations, list) or len(annotations) != 2:
            raise ValueError(f"{prefix} requires two independent human annotations")
        annotator_ids = [str(item.get("annotator_id") or "").strip() for item in annotations]
        annotation_labels = [str(item.get("label") or "").strip() for item in annotations]
        if not all(annotator_ids) or annotator_ids[0] == annotator_ids[1]:
            raise ValueError(f"{prefix} requires two distinct annotator_id values")
        if any(label not in GOLD_LABELS for label in annotation_labels):
            raise ValueError(f"{prefix} contains an unsupported annotator label")
        if annotation_labels[0] == annotation_labels[1]:
            if gold != annotation_labels[0]:
                raise ValueError(f"{prefix} human_label must match the agreeing annotations")
        else:
            adjudicator = str(row.get("adjudicated_by") or "").strip()
            if not adjudicator:
                raise ValueError(f"{prefix} disagreement requires adjudicated_by")
            if adjudicator in annotator_ids:
                raise ValueError(f"{prefix} adjudicator must be independent of the two annotators")
        previous_split = group_splits.setdefault(group_id, split)
        if previous_split != split:
            raise ValueError(f"event group {group_id!r} appears in multiple splits")
        entity_ids = {
            str(row.get(key) or "").strip()
            for key in ("left_article_id", "right_article_id")
            if str(row.get(key) or "").strip()
        }
        for key in ("left_story_ids", "right_story_ids"):
            values = row.get(key) or []
            if not isinstance(values, list):
                raise ValueError(f"{prefix} {key} must be a list")
            entity_ids.update(
                f"story:{value}"
                for value in values
                if str(value).strip()
            )
        for entity_id in entity_ids:
            previous_entity_split = entity_splits.setdefault(entity_id, split)
            if previous_entity_split != split:
                raise ValueError(
                    f"article or Story {entity_id!r} appears in multiple splits"
                )
        pair_id = str(row.get("pair_id") or "").strip()
        if pair_id:
            if pair_id in seen_pair_ids:
                raise ValueError(f"duplicate pair_id {pair_id!r}")
            seen_pair_ids.add(pair_id)
        split_rows[split].append(row)

    output: dict[str, Any] = {
        "pair_count": len(materialized),
        "prediction_sources": sorted(prediction_sources),
        "evaluation_scope": "retrieved_candidate_pairs_only",
        "sample_design": "candidate_kind_stratified_and_group_balanced",
        "candidate_retrieval_recall": {
            "value": None,
            "reason": "non-candidate article pairs are not present in this dataset",
        },
        "splits": {},
    }
    if len(prediction_sources) > 1:
        raise ValueError("dataset mixes prediction_source versions")
    for split, subset in sorted(split_rows.items()):
        confusion = {
            gold: {action: 0 for action in sorted(PREDICTED_ACTIONS)}
            for gold in sorted(GOLD_LABELS)
        }
        for row in subset:
            confusion[row["human_label"]][row["predicted_action"]] += 1
        auto_merged = [row for row in subset if row["predicted_action"] == "auto_match"]
        true_same_event = [row for row in subset if row["human_label"] == "same_event"]
        correct_auto = sum(row["human_label"] == "same_event" for row in auto_merged)
        correct_same_event_auto = sum(row["predicted_action"] == "auto_match" for row in true_same_event)
        different_event_auto_merges = sum(
            row["human_label"] == "different_event"
            and row["predicted_action"] == "auto_match"
            for row in subset
        )
        different_event_count = sum(
            row["human_label"] == "different_event"
            for row in subset
        )
        agreement_count = 0
        first_counts: dict[str, int] = defaultdict(int)
        second_counts: dict[str, int] = defaultdict(int)
        for row in subset:
            first_label, second_label = (entry["label"] for entry in row["annotations"])
            agreement_count += first_label == second_label
            first_counts[first_label] += 1
            second_counts[second_label] += 1
        expected_agreement = sum(
            first_counts[label] * second_counts[label]
            for label in GOLD_LABELS
        ) / (len(subset) * len(subset))
        observed_agreement = agreement_count / len(subset)
        kappa = (
            None
            if expected_agreement == 1.0
            else round((observed_agreement - expected_agreement) / (1 - expected_agreement), 6)
        )
        output["splits"][split] = {
            "pair_count": len(subset),
            "auto_merge_count": len(auto_merged),
            "automatic_merge_precision": _wilson(correct_auto, len(auto_merged)),
            "auto_match_recall_on_reviewed_candidates": _wilson(
                correct_same_event_auto, len(true_same_event)
            ),
            "candidate_retrieval_recall": {
                "value": None,
                "reason": "non-candidate article pairs are not present in this split",
            },
            "different_event_count": different_event_count,
            "different_event_auto_merges": different_event_auto_merges,
            "candidate_kind_metrics": {
                kind: _action_metrics(
                    [row for row in subset if str(row.get("candidate_kind") or "unspecified") == kind]
                )
                for kind in sorted(
                    {str(row.get("candidate_kind") or "unspecified") for row in subset}
                )
            },
            "annotator_agreement": {
                "numerator": agreement_count,
                "denominator": len(subset),
                "value": round(observed_agreement, 6),
                "cohen_kappa": kappa,
            },
            "confusion": confusion,
        }
    return output
