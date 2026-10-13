"""Shared types for spread-eval-v1 image scoring."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Literal

ASPECTS = ("1:1", "4:5", "9:16", "16:9")
READABILITY_DIMS = ("focus", "scale", "safe_zone", "contrast", "narrative", "density")
LEVELS = ("clear", "ok", "weak")
VERDICTS = ("readable", "fixable", "weak_for_spread")
FIX_HINTS = ("tighten_on_subject", "shift_from_safe_zone", "reduce_competing_mass", "none")
IMAGE_ROLES = ("hero", "evidence", "chapter_title", "transition_decor", "logo", "other")
BLOCKED_ROLES = frozenset({"chapter_title", "transition_decor", "logo"})

DEFAULT_SPREAD_WEIGHTS: dict[str, float] = {
    "focus": 0.25,
    "scale": 0.20,
    "safe_zone": 0.20,
    "contrast": 0.15,
    "narrative": 0.12,
    "density": 0.08,
}

DEFAULT_EDITORIAL_WEIGHTS: dict[str, float] = {
    "topic_relevance": 0.55,
    "info_value": 0.30,
    "compliance": 0.15,
}

LEVEL_THRESHOLDS = {"clear": 70, "ok": 40}

SCHEMA = "spread-eval-v1"
SCORER_VERSION = "2.0"


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float
    score: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h, "score": self.score}

    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0

    @property
    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)


@dataclass
class GeometryDigest:
    width: int = 0
    height: int = 0
    primary_box: Box | None = None
    competing_boxes: list[Box] = field(default_factory=list)
    visual_center: tuple[float, float] = (0.5, 0.5)
    palette: list[str] = field(default_factory=list)
    edge_energy: dict[str, float] = field(
        default_factory=lambda: {"top": 0.0, "right": 0.0, "bottom": 0.0, "left": 0.0}
    )
    thumb_visibility: float = 50.0
    contrast_score: float = 50.0
    dual_peak: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "primary_box": self.primary_box.to_dict() if self.primary_box else None,
            "competing_boxes": [box.to_dict() for box in self.competing_boxes],
            "visual_center": list(self.visual_center),
            "palette": list(self.palette),
            "edge_energy": dict(self.edge_energy),
            "thumb_visibility": self.thumb_visibility,
            "contrast_score": self.contrast_score,
            "dual_peak": self.dual_peak,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> GeometryDigest:
        raw = data or {}
        primary = raw.get("primary_box")
        competing = raw.get("competing_boxes") or []
        center = raw.get("visual_center") or [0.5, 0.5]
        return cls(
            width=int(raw.get("width") or 0),
            height=int(raw.get("height") or 0),
            primary_box=Box(**primary) if isinstance(primary, dict) else None,
            competing_boxes=[Box(**item) for item in competing if isinstance(item, dict)],
            visual_center=(float(center[0]), float(center[1])) if len(center) >= 2 else (0.5, 0.5),
            palette=list(raw.get("palette") or []),
            edge_energy=dict(raw.get("edge_energy") or {}),
            thumb_visibility=float(raw.get("thumb_visibility") or 50.0),
            contrast_score=float(raw.get("contrast_score") or 50.0),
            dual_peak=bool(raw.get("dual_peak")),
        )


@dataclass
class FrameEval:
    aspect: str
    slot: str
    verdict: str
    spread_score: int
    levels: dict[str, dict[str, Any]]
    why: str
    fix_hint: str
    composition: dict[str, Any] = field(default_factory=dict)
    edge_risk_if_zoom: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        return payload


def score_to_level(score: float) -> str:
    if score >= LEVEL_THRESHOLDS["clear"]:
        return "clear"
    if score >= LEVEL_THRESHOLDS["ok"]:
        return "ok"
    return "weak"


def level_to_score(level: str) -> int:
    if level == "clear":
        return 80
    if level == "ok":
        return 55
    if level == "weak":
        return 25
    return 50


SlotName = Literal["social", "chronicle"]
