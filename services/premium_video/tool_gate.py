"""Director skills are gated so broken plans do not narrate or render."""
from __future__ import annotations

import json

from services.premium_video.plan_readiness import narrate_block_reason, render_block_reason


def _load_plan(job) -> dict:
    try:
        data = json.loads(getattr(job, "plan_json", None) or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def block_reason(job, skill: str) -> str:
    plan = _load_plan(job)
    if skill == "narrate":
        return narrate_block_reason(plan)
    if skill == "render":
        return render_block_reason(job, plan)
    return ""