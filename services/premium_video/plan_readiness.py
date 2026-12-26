"""Gate narrate/render until the plan can actually produce audio."""
from __future__ import annotations


def narration_line_count(plan: dict) -> int:
    return sum(
        1
        for row in plan.get("lines") or []
        if isinstance(row, dict) and str(row.get("text") or "").strip()
    )


def plan_has_narration(plan: dict) -> bool:
    return narration_line_count(plan) > 0


def narrate_block_reason(plan: dict) -> str:
    if not plan_has_narration(plan):
        return "还没有口播句子。先写 plan 里的 lines，再配音。"
    return ""


def render_block_reason(job, plan: dict | None = None) -> str:
    plan = plan if isinstance(plan, dict) else {}
    if not plan_has_narration(plan):
        return "还没有口播句子，不能出片。请先写好计划并配音。"
    from services.premium_video.cutaways import render_issue
    from services.premium_video.jobs import narration_matches_plan, narration_total_sec
    import json

    raw = getattr(job, "timeline_json", None) or "{}"
    try:
        timeline = json.loads(raw)
    except json.JSONDecodeError:
        timeline = {}
    if not narration_matches_plan(job):
        return "配音还没按当前计划生成，不能出片。先 narrate。"
    lines = timeline.get("lines") or []
    total = narration_total_sec(
        [float(row.get("duration") or 0) for row in lines if isinstance(row, dict)]
    )
    if total <= 0:
        return "配音时长为 0 秒，不能出片。请检查口播句子与配音。"
    if str(plan.get("production_mode") or "narrated_cut") == "digital_human_news":
        if not 35 <= total <= 55:
            return f"数字人口播时长要在 35 到 55 秒之间，当前配音约 {round(total)} 秒。"
    return render_issue(job)
