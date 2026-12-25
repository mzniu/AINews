"""Title-generation prompt config: YAML defaults + local overrides."""
from __future__ import annotations

import yaml

from services.content_prompts import (
    get_system_role,
    get_title_prompt_settings,
    get_title_prompts,
    json_main_line1_hint,
    json_main_line2_hint,
    json_short_title_hint,
    json_summary_hint,
    local_title_override_is_stale,
    reset_title_prompts,
    save_title_prompts,
)
from utils.content_methodology import build_methodology_prompt_section


def _patch_paths(tmp_path, monkeypatch, *, base: dict, local: dict | None = None):
    base_path = tmp_path / "content_prompts.yaml"
    local_path = tmp_path / "content_prompts.local.yaml"
    base_path.write_text(yaml.dump(base, allow_unicode=True), encoding="utf-8")
    if local is not None:
        local_path.write_text(yaml.dump(local, allow_unicode=True), encoding="utf-8")
    monkeypatch.setattr("services.content_prompts.PROMPTS_BASE_PATH", base_path)
    monkeypatch.setattr("services.content_prompts.PROMPTS_LOCAL_PATH", local_path)
    return base_path, local_path


def _ignore_local_overrides(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "services.content_prompts.PROMPTS_LOCAL_PATH",
        tmp_path / "content_prompts.local.yaml",
    )


def test_default_title_prompt_forbids_hype_and_requires_facts(tmp_path, monkeypatch):
    _ignore_local_overrides(tmp_path, monkeypatch)
    prompts = get_title_prompts()
    blob = "\n".join(prompts.values())
    assert "宪法" in blob or "汉字当量" in blob
    assert "禁止" in blob and "误导" in blob
    assert "必须以感叹词开头" not in blob
    assert json_main_line1_hint()
    assert "12" in json_main_line1_hint() and "16" in json_main_line1_hint()
    assert "网友：" in json_main_line2_hint()
    assert "外行看" in prompts["content_formula"]
    assert "voiceover_script" in prompts["system_role"]
    assert "标题结构与口吻遵守" not in prompts["stage2_head"]
    assert "人物钩子" in prompts["main_line1_patterns"] or "AI" in prompts["main_line1_patterns"]
    assert json_short_title_hint()
    assert "16" in json_short_title_hint()
    assert prompts["short_title_patterns"]
    assert "小牛说" in prompts["summary_patterns"]
    assert json_summary_hint()
    assert "小牛说" in json_summary_hint()
    assert "事实" in get_system_role() or "素材" in get_system_role()
    assert "打法" in get_system_role()
    assert not prompts["main_line2_patterns"]
    assert not prompts["methodology_core"]


def test_methodology_prompt_uses_constitution_only(tmp_path, monkeypatch):
    _ignore_local_overrides(tmp_path, monkeypatch)
    prompt = build_methodology_prompt_section(
        vmin=70,
        vmax=90,
        json_template='{"summary": "test"}',
    )
    assert "必须以感叹词开头" not in prompt
    assert "100-130 字" in prompt
    assert "网友锐评" not in prompt
    assert "网友：" in prompt
    assert "外行看" in prompt
    assert "标题结构与口吻遵守" not in prompt
    assert "12-16" in prompt or "12～16" in prompt
    assert "小牛说" in prompt
    assert "不要以「小牛说」开头" in prompt or "不要以「小牛说：" in prompt
    assert "点赞关注" in prompt
    assert "禁限词" in prompt
    assert "社交货币" not in prompt


def test_local_override_appears_in_methodology_prompt(tmp_path, monkeypatch):
    _patch_paths(
        tmp_path,
        monkeypatch,
        base={
            "title": {
                "system_role": "默认角色",
                "content_formula": "默认公式",
                "main_line1_patterns": "默认主标题规则",
                "stage2_main_line1": "1. 默认字段",
                "stage2_short_title": "2. 默认短标题",
                "stage2_summary": "6. 默认摘要规则",
                "json_main_line1_hint": "默认hint",
                "json_short_title_hint": "默认短标题hint",
                "json_summary_hint": "默认摘要hint",
            }
        },
        local={"title": {"main_line1_patterns": "本地覆盖：只用数字写标题"}},
    )
    prompt = build_methodology_prompt_section(
        vmin=40,
        vmax=80,
        json_template="{}",
    )
    assert "本地覆盖：只用数字写标题" in prompt
    assert "默认主标题规则" not in prompt
    assert get_title_prompts()["content_formula"] == "默认公式"


def test_summary_prompt_override_appears_in_methodology_prompt(tmp_path, monkeypatch):
    _patch_paths(
        tmp_path,
        monkeypatch,
        base={
            "title": {
                "system_role": "默认角色",
                "content_formula": "默认公式",
                "main_line1_patterns": "默认主标题规则",
                "stage2_main_line1": "1. 默认字段",
                "stage2_short_title": "2. 默认短标题",
                "stage2_summary": "6. 默认摘要规则",
                "json_main_line1_hint": "默认hint",
                "json_short_title_hint": "默认短标题hint",
                "json_summary_hint": "默认摘要hint",
            }
        },
        local={"title": {"summary_patterns": "本地覆盖：摘要必须更短更狠"}},
    )
    prompt = build_methodology_prompt_section(
        vmin=40,
        vmax=80,
        json_template="{}",
    )
    assert "本地覆盖：摘要必须更短更狠" in prompt
    assert get_title_prompts()["stage2_summary"] == "6. 默认摘要规则"


def test_save_and_reset_title_prompts(tmp_path, monkeypatch):
    _base, local_path = _patch_paths(
        tmp_path,
        monkeypatch,
        base={
            "title": {
                "system_role": "默认角色",
                "content_formula": "默认公式",
                "main_line1_patterns": "默认主标题规则",
                "stage2_main_line1": "1. 默认字段",
                "stage2_short_title": "2. 默认短标题",
                "stage2_summary": "6. 默认摘要规则",
                "json_main_line1_hint": "默认hint",
                "json_short_title_hint": "默认短标题hint",
                "json_summary_hint": "默认摘要hint",
            }
        },
    )
    saved = save_title_prompts({"main_line1_patterns": "  新规则  "})
    assert saved["main_line1_patterns"] == "新规则"
    assert local_path.exists()
    reset = reset_title_prompts()
    assert reset["main_line1_patterns"] == "默认主标题规则"


def test_json_summary_hint_syncs_with_stage2_length(tmp_path, monkeypatch):
    _patch_paths(
        tmp_path,
        monkeypatch,
        base={
            "title": {
                "system_role": "默认角色",
                "content_formula": "默认公式",
                "main_line1_patterns": "默认主标题规则",
                "stage2_main_line1": "1. 默认字段",
                "stage2_short_title": "2. 默认短标题",
                "stage2_summary": "6. summary（摘要）：55-65 字。",
                "json_main_line1_hint": "默认hint",
                "json_short_title_hint": "默认短标题hint",
                "json_summary_hint": "生成的摘要（55-65字，以「小牛说：」开头）",
            }
        },
    )
    save_title_prompts(
        {
            "stage2_summary": "6. summary（摘要）：100-130 字。以「小牛说：」开头。",
            "summary_patterns": "- 100-130 字，必须以「小牛说：」开头",
        }
    )
    assert "100-130字" in json_summary_hint()


def test_default_yaml_exposes_constitution_keys(tmp_path, monkeypatch):
    _ignore_local_overrides(tmp_path, monkeypatch)
    prompts = get_title_prompts()
    assert not prompts["methodology_core"]
    assert not prompts["main_line2_patterns"]
    assert not prompts["subtitle_patterns"]
    assert "{vmin}" in prompts["stage2_after_summary"]
    assert "{vmax}" in prompts["stage2_after_summary"]
    assert prompts["comment_reply_patterns"]
    assert "小牛" in prompts["comment_reply_patterns"]


def test_save_allows_empty_playbook_owned_blocks(tmp_path, monkeypatch):
    _patch_paths(
        tmp_path,
        monkeypatch,
        base={
            "version": 3,
            "title": {
                "system_role": "默认角色",
                "content_formula": "默认公式",
                "main_line1_patterns": "默认主标题规则",
                "stage2_main_line1": "1. 默认字段",
                "methodology_core": "",
                "six_techniques_note": "",
                "main_line2_patterns": "",
                "subtitle_patterns": "",
            }
        },
    )
    saved = save_title_prompts(
        {
            "system_role": "改过的角色",
            "methodology_core": "",
            "six_techniques_note": "   ",
            "main_line2_patterns": "",
            "subtitle_patterns": "",
            "traffic_hook_patterns": "",
            "praise_tag_candidates": "",
            "netizen_comment_examples": "",
        }
    )
    assert saved["system_role"] == "改过的角色"
    assert saved["methodology_core"] == ""


def test_save_new_methodology_key_appears_in_prompt(tmp_path, monkeypatch):
    _patch_paths(
        tmp_path,
        monkeypatch,
        base={
            "title": {
                "system_role": "默认角色",
                "content_formula": "默认公式",
                "main_line1_patterns": "默认主标题规则",
                "stage2_main_line1": "1. 默认字段",
                "stage2_short_title": "2. 默认短标题",
                "stage2_summary": "6. 默认摘要规则",
                "json_main_line1_hint": "默认hint",
                "json_short_title_hint": "默认短标题hint",
                "json_summary_hint": "默认摘要hint",
                "methodology_core": "默认方法论",
            }
        },
    )
    save_title_prompts({"methodology_core": "本地覆盖：方法论改写"})
    prompt = build_methodology_prompt_section(vmin=40, vmax=80, json_template="{}")
    assert "本地覆盖：方法论改写" in prompt
    assert "默认方法论" not in prompt
    reset_title_prompts()
    assert get_title_prompts()["methodology_core"] == "默认方法论"


def test_missing_keys_fall_back_to_builtin_constitution(tmp_path, monkeypatch):
    _patch_paths(
        tmp_path,
        monkeypatch,
        base={
            "title": {
                "system_role": "默认角色",
                "content_formula": "默认公式",
                "main_line1_patterns": "默认主标题规则",
                "stage2_main_line1": "1. 默认字段",
                "stage2_short_title": "2. 默认短标题",
                "stage2_summary": "6. 默认摘要规则",
                "json_main_line1_hint": "默认hint",
                "json_short_title_hint": "默认短标题hint",
                "json_summary_hint": "默认摘要hint",
            }
        },
    )
    prompt = build_methodology_prompt_section(vmin=70, vmax=90, json_template="{}")
    assert "网友锐评" not in prompt
    assert "70" in prompt and "90" in prompt


def test_stale_local_title_override_ignored_when_bundle_version_newer(tmp_path, monkeypatch):
    _patch_paths(
        tmp_path,
        monkeypatch,
        base={
            "version": 2,
            "title": {
                "system_role": "宪法v2角色",
                "content_formula": "宪法v2公式",
                "main_line1_patterns": "宪法主标题",
                "stage2_main_line1": "1. 宪法",
                "stage2_short_title": "2. 短标题",
                "stage2_summary": "6. 摘要",
                "json_main_line1_hint": "hint",
                "json_short_title_hint": "短hint",
                "json_summary_hint": "摘要hint",
            },
        },
        local={
            "title": {
                "system_role": "旧版本地角色",
                "content_formula": "旧公式",
            }
        },
    )
    assert local_title_override_is_stale() is True
    assert get_title_prompts()["system_role"] == "宪法v2角色"
    settings = get_title_prompt_settings()
    assert settings["stale_local_title_override"] is True
    assert settings["has_local_override"] is False


def test_preview_route_returns_assembled_prompt(tmp_path, monkeypatch):
    _ignore_local_overrides(tmp_path, monkeypatch)
    from api.routes.crawler_routes import preview_content_prompts_route

    data = preview_content_prompts_route()
    assert data["success"] is True
    assert data["vmin"] == 70
    assert data["vmax"] == 90
    assert "宪法" in data["prompt"] or "汉字当量" in data["prompt"]
    assert "【默认打法】" in data["prompt"]
    assert "70" in data["prompt"] and "90" in data["prompt"]
