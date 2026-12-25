from __future__ import annotations

import json

import pytest

from services.ingestion.story_cluster_blind_export import (
    build_blind_pilot_artifacts,
    build_disagreement_review_pairs,
    merge_independent_annotations,
    write_story_cluster_reviewer_packet,
)


def _row(pair_id: str, annotator_id: str, label: str) -> dict:
    return {"pair_id": pair_id, "annotator_id": annotator_id, "label": label}


def test_merge_accepts_consensus_and_produces_evaluator_rows():
    merged = merge_independent_annotations(
        [_row("pair-b", "editor-a", "same_event"), _row("pair-a", "editor-a", "related_event")],
        [_row("pair-a", "editor-b", "related_event"), _row("pair-b", "editor-b", "same_event")],
        [],
    )

    assert [row["pair_id"] for row in merged] == ["pair-a", "pair-b"]
    assert merged[0] == {
        "pair_id": "pair-a",
        "annotations": [
            {"annotator_id": "editor-a", "label": "related_event"},
            {"annotator_id": "editor-b", "label": "related_event"},
        ],
        "human_label": "related_event",
        "adjudicated_by": "",
    }


def test_merge_requires_an_independent_editor_to_resolve_disagreement():
    with pytest.raises(ValueError, match="unresolved disagreements"):
        merge_independent_annotations(
            [_row("pair-a", "editor-a", "same_event")],
            [_row("pair-a", "editor-b", "related_event")],
            [],
        )

    merged = merge_independent_annotations(
        [_row("pair-a", "editor-a", "same_event")],
        [_row("pair-a", "editor-b", "related_event")],
        [_row("pair-a", "editor-c", "related_event")],
    )

    assert merged[0]["human_label"] == "related_event"
    assert merged[0]["adjudicated_by"] == "editor-c"


@pytest.mark.parametrize(
    ("first", "second", "adjudications", "message"),
    [
        ([_row("pair-a", "editor-a", "same_event")], [_row("pair-b", "editor-b", "same_event")], [], "pair coverage differs"),
        ([_row("pair-a", "editor-a", "same_event")], [_row("pair-a", "editor-a", "same_event")], [], "distinct annotators"),
        ([_row("pair-a", "editor-a", "invalid")], [_row("pair-a", "editor-b", "invalid")], [], "unsupported label"),
        ([_row("pair-a", "editor-a", "same_event")], [_row("pair-a", "editor-b", "different_event")], [_row("pair-a", "editor-a", "different_event")], "independent editor"),
        ([_row("pair-a", "editor-a", "same_event")], [_row("pair-a", "editor-b", "same_event")], [_row("pair-a", "editor-c", "same_event")], "adjudication provided for consensus"),
    ],
)
def test_merge_rejects_invalid_inputs(first, second, adjudications, message):
    with pytest.raises(ValueError, match=message):
        merge_independent_annotations(first, second, adjudications)


def test_merge_rejects_duplicate_pair_rows():
    with pytest.raises(ValueError, match="duplicate pair_id"):
        merge_independent_annotations(
            [_row("pair-a", "editor-a", "same_event"), _row("pair-a", "editor-a", "same_event")],
            [_row("pair-a", "editor-b", "same_event")],
            [],
        )


def test_pilot_export_uses_train_groups_and_keeps_blind_rows_free_of_predictions():
    blind = [
        {"pair_id": f"pair-{index}", "left": {"id": "A", "title": "A"}, "right": {"id": "B", "title": "B"}}
        for index in range(8)
    ]
    manifest = [
        {
            "pair_id": f"pair-{index}",
            "group_id": f"group-{index // 2}",
            "split": "train" if index < 6 else "test",
            "candidate_kind": "same_story" if index % 2 == 0 else "cross_story",
            "predicted_action": "auto_match",
        }
        for index in range(8)
    ]

    pilot_blind, pilot_manifest = build_blind_pilot_artifacts(blind, manifest, limit=4, seed=3)

    assert len(pilot_blind) == len(pilot_manifest) == 4
    assert all(row["split"] == "train" for row in pilot_manifest)
    assert {row["pair_id"] for row in pilot_blind} == {row["pair_id"] for row in pilot_manifest}
    assert all("predicted_action" not in row and "group_id" not in row for row in pilot_blind)
    assert len({row["group_id"] for row in pilot_manifest}) == 2


def test_disagreement_export_contains_only_unresolved_blind_pairs():
    blind = [
        {"pair_id": f"pair-{index}", "left": {"id": "A", "title": "A"}, "right": {"id": "B", "title": "B"}}
        for index in range(3)
    ]
    first = [_row("pair-0", "editor-a", "same_event"), _row("pair-1", "editor-a", "related_event"), _row("pair-2", "editor-a", "uncertain")]
    second = [_row("pair-0", "editor-b", "same_event"), _row("pair-1", "editor-b", "different_event"), _row("pair-2", "editor-b", "uncertain")]

    review = build_disagreement_review_pairs(blind, first, second)

    assert [row["pair_id"] for row in review] == ["pair-1"]
    assert all("label" not in row and "predicted_action" not in row for row in review)


def test_disagreement_export_rejects_mismatched_pair_coverage():
    blind = [{"pair_id": "pair-0", "left": {"id": "A"}, "right": {"id": "B"}}]
    with pytest.raises(ValueError, match="pair coverage differs"):
        build_disagreement_review_pairs(
            blind,
            [_row("pair-0", "editor-a", "same_event")],
            [_row("other-pair", "editor-b", "same_event")],
        )


def test_reviewer_packet_contains_only_public_pairs_and_offline_annotation_files(tmp_path):
    pair = {
        "pair_id": "review-1",
        "left": {"id": "A", "title": "Title A", "summary": "Summary A"},
        "right": {"id": "B", "title": "Title B", "summary": "Summary B"},
    }

    packet = write_story_cluster_reviewer_packet(tmp_path / "reviewer-packet", [pair])

    assert (packet / "blind-pairs.jsonl").read_text(encoding="utf-8").strip() == json.dumps(pair, ensure_ascii=False, sort_keys=True)
    assert (packet / "story_cluster_annotator.html").is_file()
    assert (packet / "js" / "story_cluster_annotator.js").is_file()
    assert (packet / "README.txt").is_file()
    assert not (packet / "private-manifest.jsonl").exists()


def test_reviewer_packet_rejects_prediction_metadata(tmp_path):
    pair = {
        "pair_id": "review-1",
        "predicted_action": "auto_match",
        "left": {"id": "A", "title": "Title A"},
        "right": {"id": "B", "title": "Title B"},
    }

    with pytest.raises(ValueError, match="hidden field"):
        write_story_cluster_reviewer_packet(tmp_path / "reviewer-packet", [pair])
