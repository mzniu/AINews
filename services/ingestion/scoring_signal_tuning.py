"""Data-driven signal list additions (merged into base YAML lists)."""
from __future__ import annotations

from typing import Any

# Curated from data/publish/signal_tune_report.json (8618 scored, 45d window)
# and hot-radar / low event_tension title review — 2026-10-08.
SIGNAL_LIST_ADDITIONS: dict[str, list[str]] = {
    "ai_relevance_keywords": [
        "多模态",
        "推理模型",
        "强化学习",
        "预训练",
        "微调",
        "蒸馏",
        "对齐",
        "端侧",
        "人形机器人",
        "文生视频",
        "图生视频",
        "视频大模型",
        "数字人",
        "脑机接口",
        "HBM",
        "光刻",
        "晶圆",
        "API",
        "Token",
        "模型权重",
        "开源社区",
        "训推一体",
        "具身",
    ],
    "hot_products": [
        "GPT-6",
        "o3",
        "o4",
        "Grok",
        "Qwen",
        "通义",
        "豆包",
        "元宝",
        "Manus",
        "Genspark",
        "Opus",
        "Sonnet",
        "Haiku",
        "Llama",
        "DeepSeek-V3",
        "DeepSeek-R1",
        "R1",
        "可灵",
        "即梦",
        "Vidu",
        "海螺",
        "Devin",
        "Codex",
        "NotebookLM",
        "Figure",
        "宇树",
        "Unitree",
        "Sora2",
    ],
    "tier1_companies": [
        "xAI",
        "宇树科技",
        "宇树",
        "Figure",
        "蚂蚁",
        "Mistral",
        "Perplexity",
        "Meta AI",
    ],
    "tier2_companies": [
        "智元",
        "智元机器人",
        "沐曦",
        "壁仞",
        "云从",
        "云天励飞",
        "Fable",
    ],
    "celebrities": [
        "梁文锋",
        "杨植麟",
        "王小川",
        "冯骥",
        "罗永浩",
        "Trump",
        "特朗普",
        "苏姿丰",
        "库克",
        "Cook",
        "纳德拉",
    ],
    "event_tension_signals": [
        "泄露",
        "代号",
        "涨价",
        "降价",
        "财报",
        "业绩",
        "内网",
        "上线",
        "公测",
        "内测",
        "停服",
        "宕机",
        "中断",
        "约谈",
        "侵权",
        "漏洞",
        "爆雷",
        "获批",
        "中标",
        "牵手",
        "联手",
        "对线",
        "互撕",
        "打假",
        "加盟",
        "出局",
        "回归",
        "分手",
        "和解",
        "上调",
        "下调",
    ],
    "breakthrough_signals": [
        "全球首个",
        "世界首个",
        "刷新纪录",
        "破纪录",
        "首秀",
        "量产",
        "落地",
        "开源权重",
        "开放申请",
        "领跑",
        "独家",
    ],
    "hook_patterns": [
        "独家",
        "刷屏",
        "疯传",
        "史上",
        "全民",
        "杀疯了",
        "爆了",
        "炸了",
        "离谱",
        "全网",
        "深度",
    ],
    "public_issue_signals": [
        "约谈",
        "侵权",
        "漏洞",
        "安全事件",
        "数据泄露",
        "立案",
        "反垄断",
        "抄袭",
        "造谣",
    ],
}


def merge_signal_lists(base: list[str], extra: list[str]) -> list[str]:
    """Append tokens from extra, preserving base order and dropping duplicates."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in list(base) + list(extra):
        token = str(raw).strip()
        if not token or token in seen:
            continue
        seen.add(token)
        out.append(token)
    return out


def apply_signal_list_additions(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of cfg with SIGNAL_LIST_ADDITIONS merged into list keys."""
    merged = dict(cfg)
    for key, additions in SIGNAL_LIST_ADDITIONS.items():
        current = merged.get(key)
        base_list = current if isinstance(current, list) else []
        merged[key] = merge_signal_lists(base_list, additions)
    return merged
