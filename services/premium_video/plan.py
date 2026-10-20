"""Validate a premium plan against loaded materials."""
from __future__ import annotations

import re

_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|/(?:data|static|Users|home)/)")


def extract_numbers(text: str) -> list[str]:
    return _NUMBER.findall(text or "")


def validate_plan(
    plan: dict,
    *,
    loaded_article_text: dict[str, str],
    image_ids: set[str],
    passed_profile_ids: set[str],
) -> list[str]:
    errors: list[str] = []
    if _PATH.search(str(plan)):
        errors.append("计划里不能写本机路径")
    lines = plan.get("lines")
    if not isinstance(lines, list) or not lines:
        errors.append("计划至少要有一句")
        return errors
    profile_id = str(plan.get("profile_id") or "")
    on_camera = any(bool(line.get("on_camera")) for line in lines if isinstance(line, dict))
    if on_camera and profile_id not in passed_profile_ids:
        errors.append("有出镜句时必须选择试听已通过的方案")
    for index, line in enumerate(lines):
        if not isinstance(line, dict):
            errors.append(f"第 {index + 1} 句不是对象")
            continue
        text = str(line.get("text") or "")
        source_id = str(line.get("source_article_id") or "")
        visual = line.get("visual") if isinstance(line.get("visual"), dict) else {}
        if not line.get("id") or not text or not source_id:
            errors.append(f"第 {index + 1} 句缺少编号、口播或来源稿")
        source = loaded_article_text.get(source_id)
        if source is None:
            errors.append(f"第 {index + 1} 句的来源稿不在已装入正文里")
            source = ""
        fields = [text]
        if line.get("on_camera"):
            if visual.get("type") != "avatar":
                errors.append(f"第 {index + 1} 句出镜时画面必须是数字人")
        else:
            kind = visual.get("type")
            if kind == "image":
                if str(visual.get("image_id") or "") not in image_ids:
                    errors.append(f"第 {index + 1} 句的图片不在素材包里")
            elif kind == "card":
                card_text = str(visual.get("text") or "")
                if not card_text:
                    errors.append(f"第 {index + 1} 句的数据卡没有文字")
                fields.extend([card_text, str(visual.get("value") or "")])
            else:
                errors.append(f"第 {index + 1} 句不出镜时画面必须是配图或数据卡")
        for number in extract_numbers(" ".join(fields)):
            if number not in source:
                errors.append(f"第 {index + 1} 句的数字 {number} 不在来源稿正文里")
    return errors
