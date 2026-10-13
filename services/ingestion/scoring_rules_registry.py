"""Editable article scoring rule keys and UI metadata (P0: signal lists)."""
from __future__ import annotations

from typing import Any

# Top-level YAML keys whose value is a list[str] and fully replaces on local save.
SIGNAL_LIST_KEYS: list[dict[str, str]] = [
    {
        "key": "breakthrough_signals",
        "label": "突破性信号",
        "hint": "命中任一词可抬高「突破性」维度分（配合关键数字更高）",
        "dimension": "breakthrough",
    },
    {
        "key": "ai_relevance_keywords",
        "label": "AI 话题相关",
        "hint": "命中越多，「话题相关」越高；过低可能触发非 AI 选题扣分",
        "dimension": "relevance",
    },
    {
        "key": "event_tension_signals",
        "label": "事件张力",
        "hint": "离职、并购、融资等可传播事件词",
        "dimension": "event_tension",
    },
    {
        "key": "tier1_companies",
        "label": "一线公司/机构",
        "hint": "显著性维度：名企出现在文中",
        "dimension": "prominence",
    },
    {
        "key": "tier2_companies",
        "label": "二线公司/媒体",
        "hint": "显著性维度：二线机构",
        "dimension": "prominence",
    },
    {
        "key": "celebrities",
        "label": "名人/高管",
        "hint": "显著性维度",
        "dimension": "prominence",
    },
    {
        "key": "hot_products",
        "label": "产品热度",
        "hint": "ChatGPT、大模型等产品/热词",
        "dimension": "product_heat",
    },
    {
        "key": "public_issue_signals",
        "label": "公共议题",
        "hint": "监管、禁令等；可影响公共议题动机与部分扣分豁免",
        "dimension": "public_issue",
    },
    {
        "key": "marketing_signals",
        "label": "营销稿特征",
        "hint": "命中多条可能触发营销稿扣分",
        "dimension": "penalty",
    },
    {
        "key": "hook_patterns",
        "label": "标题钩子",
        "hint": "传播评分标题钩子门禁",
        "dimension": "viral_hook",
    },
]

EDITABLE_TOP_LEVEL_KEYS: frozenset[str] = frozenset(item["key"] for item in SIGNAL_LIST_KEYS)

MAX_SIGNAL_LIST_ITEMS = 500
MAX_SIGNAL_TOKEN_LEN = 120


def signal_list_catalog() -> list[dict[str, str]]:
    return [dict(row) for row in SIGNAL_LIST_KEYS]


def is_editable_top_level_key(key: str) -> bool:
    return key in EDITABLE_TOP_LEVEL_KEYS
