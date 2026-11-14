"""Refuse director skills that the current mode and stage do not allow."""
from __future__ import annotations

_PLAN_BLOCKED = {
    "describe_images",
    "open_article",
    "open_related",
    "find_related",
    "exclude_related",
    "narrate",
    "avatar",
    "render",
    "studio",
    "remotion_add",
}
_STAGE = {
    "narrate": "narration",
    "avatar": "avatar",
    "render": "render",
    "studio": "render",
    "remotion_add": "render",
}


def block_reason(job, skill: str) -> str:
    name = str(skill or "")
    if (getattr(job, "mode", None) or "execute") == "plan" and name in _PLAN_BLOCKED:
        return "计划模式不执行这一步"
    required = _STAGE.get(name)
    if required and job.stage != required:
        return "这一阶段还没有同意"
    return ""
