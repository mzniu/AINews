"""Rule-of-thirds and golden-section teaching guides. Not used in spread score."""
from __future__ import annotations

from typing import Any

PHI = 1.6180339887
GOLDEN = 1.0 / PHI  # ~0.382
GOLDEN_COMP = 1.0 - GOLDEN  # ~0.618


def composition_guides(aspect: str) -> dict[str, Any]:
    thirds = [(1 / 3, 1 / 3), (2 / 3, 1 / 3), (1 / 3, 2 / 3), (2 / 3, 2 / 3)]
    names = ("top-left", "top-right", "bottom-left", "bottom-right")
    golden = [(GOLDEN, GOLDEN), (GOLDEN_COMP, GOLDEN), (GOLDEN, GOLDEN_COMP), (GOLDEN_COMP, GOLDEN_COMP)]
    return {
        "aspect": aspect,
        "thirds": [{"name": name, "x": x, "y": y} for name, (x, y) in zip(names, thirds)],
        "golden": [{"name": name, "x": x, "y": y} for name, (x, y) in zip(names, golden)],
        "thirds_lines": {"x": [1 / 3, 2 / 3], "y": [1 / 3, 2 / 3]},
        "golden_lines": {"x": [GOLDEN, GOLDEN_COMP], "y": [GOLDEN, GOLDEN_COMP]},
    }


def _band(distance: float) -> str:
    if distance < 0.08:
        return "near"
    if distance < 0.18:
        return "mid"
    return "far"


def nearest_guide(point: tuple[float, float], aspect: str) -> dict[str, Any]:
    px, py = float(point[0]), float(point[1])
    guides = composition_guides(aspect)
    best: dict[str, Any] | None = None
    for kind in ("thirds", "golden"):
        for item in guides[kind]:
            dist = ((item["x"] - px) ** 2 + (item["y"] - py) ** 2) ** 0.5
            candidate = {
                "guide": kind,
                "name": item["name"],
                "distance": round(dist, 4),
                "band": _band(dist),
                "point": [item["x"], item["y"]],
            }
            if best is None or dist < float(best["distance"]):
                best = candidate
    assert best is not None
    return best


def composition_payload(point: tuple[float, float], aspect: str) -> dict[str, Any]:
    thirds_best = None
    golden_best = None
    guides = composition_guides(aspect)
    px, py = float(point[0]), float(point[1])
    for item in guides["thirds"]:
        dist = ((item["x"] - px) ** 2 + (item["y"] - py) ** 2) ** 0.5
        row = {"name": item["name"], "distance": round(dist, 4), "band": _band(dist)}
        if thirds_best is None or dist < thirds_best["distance"]:
            thirds_best = row
    for item in guides["golden"]:
        dist = ((item["x"] - px) ** 2 + (item["y"] - py) ** 2) ** 0.5
        row = {"name": item["name"], "distance": round(dist, 4), "band": _band(dist)}
        if golden_best is None or dist < golden_best["distance"]:
            golden_best = row
    return {
        "point": [round(px, 4), round(py, 4)],
        "nearest": nearest_guide(point, aspect),
        "thirds": thirds_best,
        "golden": golden_best,
        "guides": guides,
    }
