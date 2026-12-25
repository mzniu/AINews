from __future__ import annotations

from services.viral_ref.motion_cuts import cut_times_from_frame_diffs, rising_edge_cut_frames


def test_rising_edge_respects_debounce() -> None:
    diffs = [0.0, 0.0, 8.0, 9.0, 0.0, 20.0, 0.0]
    assert rising_edge_cut_frames(diffs, thresh=5.0, debounce_frames=2) == [2, 5]


def test_cut_times_convert_to_seconds() -> None:
    diffs = [0.0, 0.0, 10.0, 0.0, 0.0, 0.0, 15.0, 0.0]
    cuts = cut_times_from_frame_diffs(
        diffs,
        fps=30.0,
        thresh=5.0,
        debounce_frames=2,
        duration=10.0,
    )
    assert cuts == [0.067, 0.2]


def test_cut_times_exclude_first_and_last_50_ms() -> None:
    diffs = [0.0] * 12
    for frame in (1, 6, 11):
        diffs[frame] = 10.0
    cuts = cut_times_from_frame_diffs(
        diffs, fps=30.0, thresh=5.0, debounce_frames=2, duration=0.4,
    )
    assert cuts == [0.2]
