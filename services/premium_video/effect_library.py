"""Chapter effects for one premium film. One chapter shares one effect."""
from __future__ import annotations

import json

EFFECTS = {
    "image_entrance": {
        "label": "配图入场",
        "when": "普通叙述和事实铺陈。沿用这一句自己的入场动画。",
    },
    "kinetic_title": {
        "label": "节拍大字",
        "when": "观点或金句。headline 写四到六个字，跟着口播出现。",
    },
    "magazine_split": {
        "label": "杂志分栏",
        "when": "一边是短句，一边是配图或截图。headline 写短句。",
    },
    "paper_compare": {
        "label": "纸面对照",
        "when": "两种说法或正反比较。left 和 right 各写一侧的话。",
    },
    "blur_reveal": {
        "label": "模糊揭示",
        "when": "开场或把一张图慢慢看清。画面从模糊收到清楚。",
    },
    "iris_open": {
        "label": "圆窗打开",
        "when": "把视线收到画面中心，再打开整张图。",
    },
    "light_leak": {
        "label": "漏光",
        "when": "情绪抬高或章节交接。配图上扫过一道暖光。",
    },
    "flash_cut": {
        "label": "闪切",
        "when": "转折、爆点。先白闪一下，再落到这一张图。",
    },
    "scanline": {
        "label": "扫描线",
        "when": "记录、监控、旧画面。配图上加细横线。",
    },
    "duotone": {
        "label": "双色",
        "when": "把配图收成蓝和琥珀色，适合回顾或档案。",
    },
    "lower_third": {
        "label": "下三分",
        "when": "人物、机构或一句判断需要贴在画面下方。headline 写这条短标题。",
    },
    "stagger_title": {
        "label": "逐字弹出",
        "when": "短标题要一个字一个字进来。headline 写四到八个字。",
    },
    "wipe_reveal": {
        "label": "横向擦开",
        "when": "配图从左往右擦出来，适合交代一张新图。",
    },
    "clock_wipe": {
        "label": "时钟擦除",
        "when": "像钟面一样转出整张图，适合时间、过程。",
    },
    "zoom_punch": {
        "label": "冲击推进",
        "when": "爆点或结论。画面从更近的位置收回。",
    },
    "flip_in": {
        "label": "翻转入场",
        "when": "换成另一面信息，画面翻过来。",
    },
    "blinds": {
        "label": "百叶窗",
        "when": "分条打开配图，适合列举和流程。",
    },
    "film_burn": {
        "label": "胶片灼烧",
        "when": "回忆或旧资料。边缘有一圈暖色灼痕，随后褪去。",
    },
    "halftone": {
        "label": "网点",
        "when": "印刷、海报感。配图上盖一层网点。",
    },
    "quote_card": {
        "label": "引语卡",
        "when": "引用原话或一句判断。headline 写这句引语。",
    },
}


def _load(raw: str | None) -> dict:
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def effect_id(name: str) -> str:
    text = " ".join(str(name or "").strip().split())
    if text in EFFECTS:
        return text
    for key, spec in EFFECTS.items():
        label = spec["label"]
        if text and (text == label or text in label or label in text):
            return key
    return ""


def _line_ids(plan: dict) -> list[str]:
    rows = []
    for line in plan.get("lines") or []:
        if isinstance(line, dict) and str(line.get("id") or "").strip():
            rows.append(str(line["id"]))
    return rows


def _chapter_copy(raw: dict) -> str:
    from services.premium_video.text_encoding import repair_utf8_mojibake

    return " ".join(repair_utf8_mojibake(str(raw.get("copy") or "")).split())[:400]


def _chapter(raw: dict, index: int, line_ids: list[str], effect: str, reason: str) -> dict:
    return {
        "id": str(raw.get("id") or f"c{index}"),
        "title": str(raw.get("title") or EFFECTS[effect]["label"]),
        "copy": _chapter_copy(raw),
        "line_ids": line_ids,
        "effect": effect,
        "reason": reason,
        "headline": str(raw.get("headline") or "")[:12],
        "left": str(raw.get("left") or "")[:40],
        "right": str(raw.get("right") or "")[:40],
    }


def assign_chapters(plan: dict, chapters, name: str = "") -> tuple[dict, list[str]]:
    """Return a new plan with one effect per chapter. Unknown names are not guessed."""
    source = dict(plan)
    forced = effect_id(name) if str(name or "").strip() else ""
    if str(name or "").strip() and not forced:
        return source, [f"技能没有完成：没有这个特效：{str(name).strip()}"]
    known = _line_ids(source)
    incoming = chapters if isinstance(chapters, list) else []
    notes: list[str] = []
    if not incoming:
        if not known:
            return source, ["还没有口播句子。先写口播计划，再为每一章选择特效。"]
        effect = forced or "image_entrance"
        incoming = [{
            "title": "全片",
            "line_ids": known,
            "effect": effect,
            "reason": "用户指定" if forced else "没有指定章节，用配图入场。",
        }]
    cleaned = []
    used: set[str] = set()
    for index, raw in enumerate(incoming, start=1):
        if not isinstance(raw, dict):
            continue
        requested = str(raw.get("effect") or "").strip()
        effect = forced or effect_id(requested) or "image_entrance"
        if not forced and requested and not effect_id(requested):
            notes.append(f"没有特效 {requested}，这一章用配图入场。")
            effect = "image_entrance"
        chosen = []
        for item in raw.get("line_ids") or []:
            line_id = str(item)
            if line_id in known and line_id not in used:
                chosen.append(line_id)
                used.add(line_id)
        if not chosen:
            continue
        reason = "用户指定" if forced else str(raw.get("reason") or "")
        chapter = _chapter(raw, index, chosen, effect, reason)
        cleaned.append(chapter)
        if not chapter["copy"]:
            notes.append(f"{chapter['title']}还没有章节文案。先按文章写这一章在讲什么，再按这段文案选特效和画面。")
    leftover = [line_id for line_id in known if line_id not in used]
    if leftover:
        rest = _chapter(
            {"title": "其余", "reason": "没有指定特效，用配图入场。"},
            len(cleaned) + 1,
            leftover,
            forced or "image_entrance",
            "用户指定" if forced else "没有指定特效，用配图入场。",
        )
        cleaned.append(rest)
        if not rest["copy"]:
            notes.append("其余还没有章节文案。先按文章写这一章在讲什么，再按这段文案选特效和画面。")
    if not cleaned:
        return source, ["还没有口播句子。先写口播计划，再为每一章选择特效。"]
    source["chapters"] = cleaned
    summary = "、".join(f"{row['title']}用{EFFECTS[row['effect']]['label']}" for row in cleaned)
    notes.insert(0, f"特效已选：{summary}。")
    return source, notes


def retain_chapters(plan: dict, previous: dict) -> dict:
    """Keep chapter effects when a later plan edit omits them."""
    if isinstance(plan.get("chapters"), list) and plan.get("chapters"):
        return plan
    incoming = previous.get("chapters") if isinstance(previous.get("chapters"), list) else []
    if not incoming:
        return plan
    known = set(_line_ids(plan))
    kept = []
    for chapter in incoming:
        if not isinstance(chapter, dict):
            continue
        line_ids = [str(item) for item in chapter.get("line_ids") or [] if str(item) in known]
        if not line_ids:
            continue
        row = dict(chapter)
        row["line_ids"] = line_ids
        kept.append(row)
    if not kept:
        return plan
    updated = dict(plan)
    updated["chapters"] = kept
    return updated


def chapters_by_line(plan: dict) -> dict[str, dict]:
    found = {}
    for chapter in plan.get("chapters") or []:
        if not isinstance(chapter, dict):
            continue
        for line_id in chapter.get("line_ids") or []:
            found[str(line_id)] = chapter
    return found


def select_effects(job, params: dict | None = None) -> dict:
    params = params or {}
    plan = _load(job.plan_json)
    updated, notes = assign_chapters(plan, params.get("chapters"), name=str(params.get("name") or ""))
    note = "\n".join(notes) if notes else "特效没有写入。"
    if not note.startswith("特效已选"):
        return {"ok": False, "note": note, "chapters": []}
    from services.premium_video.jobs import update_plan

    update_plan(job, updated)
    return {"ok": True, "note": note, "chapters": updated.get("chapters") or []}
