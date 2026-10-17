"""Closed node types and relations for the industry knowledge graph."""
from __future__ import annotations

NODE_TYPES = (
    "person",
    "organization",
    "product",
    "model",
    "paper",
    "dataset",
    "benchmark",
    "project",
    "framework",
    "chip",
    "compute",
    "method",
    "capability",
    "scene",
    "policy",
    "event",
)

ORG_SUBTYPES = ("company", "lab", "university", "regulator", "fund", "media", "other")
EVENT_SUBTYPES = (
    "release",
    "funding",
    "personnel",
    "acquisition",
    "incident",
    "lawsuit",
    "open_source",
    "policy_action",
    "other",
)

SUBTYPES = {
    "organization": ORG_SUBTYPES,
    "event": EVENT_SUBTYPES,
}

RELATIONS = {
    "employed_by": (("person",), ("organization",)),
    "founded": (("person",), ("organization",)),
    "invested_in": (("person", "organization"), ("organization", "project", "product")),
    "acquired": (("organization",), ("organization", "product", "project")),
    "released": (
        ("organization", "person"),
        ("product", "model", "project", "framework", "chip", "paper", "dataset"),
    ),
    "built_on": (("model", "product", "method"), ("model", "method", "framework")),
    "trained_on": (("model",), ("dataset",)),
    "evaluated_on": (("model",), ("benchmark",)),
    "runs_on": (("model", "product"), ("chip", "compute")),
    "implements": (("product", "framework", "project"), ("method", "capability")),
    "competes_with": (("*",), ("*",)),
    "succeeds": (("product", "model"), ("product", "model")),
    "regulates": (("policy", "organization"), ("*",)),
    "part_of": (("*",), ("*",)),
    "involves": (("event",), ("*",)),
}

RELATION_LABELS = {
    "employed_by": "任职于",
    "founded": "创立",
    "invested_in": "投资",
    "acquired": "收购",
    "released": "发布",
    "built_on": "基于",
    "trained_on": "训练使用",
    "evaluated_on": "评测于",
    "runs_on": "运行于",
    "implements": "实现",
    "competes_with": "竞争",
    "succeeds": "接替",
    "regulates": "约束",
    "part_of": "属于",
    "involves": "涉及",
}
