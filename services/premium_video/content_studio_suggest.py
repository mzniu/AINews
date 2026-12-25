"""Read-only studio suggest handler for DSH / API."""
from __future__ import annotations

import json

from services.premium_video.content_studio_brief import suggest_content_studio_actions


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def run_studio_suggest(job, *, user_phrase: str = "") -> dict:
    plan = _load(getattr(job, "plan_json", None))
    stage = str(getattr(job, "stage", "") or "")
    payload = suggest_content_studio_actions(plan, stage=stage, user_phrase=user_phrase)
    return {"ok": True, "studio_suggest": payload}