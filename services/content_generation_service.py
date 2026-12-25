"""Shared LLM content generation for video titles, summaries, and voiceover scripts."""
from __future__ import annotations

import json
import os
from typing import Any

from loguru import logger
from openai import OpenAI

from utils.content_compliance import invoke_json_llm_with_compliance
from services.content_prompts import (
    get_system_role,
    json_first_comment_hint,
    json_main_line1_hint,
    json_main_line2_hint,
    json_short_title_hint,
    json_sub_title2_hint,
    json_sub_title_hint,
    json_summary_hint,
    json_voiceover_hint,
)
from utils.title_units import resolve_short_title
from utils.content_methodology import build_methodology_prompt_section
from services.copy_agent.compose import compose_copy_messages
from utils.summary_highlights import normalize_highlight_keywords_from_llm
from utils.tags_normalizer import normalize_structured_tags


def _build_openai_client() -> tuple[OpenAI, str, str, dict]:
    from services.model_config.registry import get_language_client
    from services.model_config.token_usage import env_language_profile

    client, profile = get_language_client()
    if client is not None and profile:
        return client, str(profile.get("model") or ""), str(profile.get("base_url") or ""), profile

    api_key = os.getenv("DEEPSEEK_API_KEY", "")
    if not api_key or api_key == "your_deepseek_api_key_here":
        raise RuntimeError("请在.env文件中配置DEEPSEEK_API_KEY")
    base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    return OpenAI(api_key=api_key, base_url=base_url), model, base_url, env_language_profile(model)


def build_video_content_messages(
    *,
    title: str,
    content: str,
    voiceover_min_chars: int,
    voiceover_max_chars: int,
    content_max_chars: int = 3000,
    playbook_body: str | None = None,
) -> list[dict]:
    vmin = max(20, int(voiceover_min_chars))
    vmax = max(vmin, int(voiceover_max_chars))
    json_template = f"""
【输出 JSON 格式】（严格遵守，不要返回其他内容）
{{
  "target_audience": "推断的目标受众（≤12个汉字）",
  "praise_tags": ["夸赞标签，可选0到3个，禁止识货有前瞻性套话"],
  "traffic_hook": "sub_title2 所用钩子类型中文名；sub_title2 为空则空字符串，不要默认观众想看看真假",
  "main_line1": "{json_main_line1_hint()}",
  "short_title": "{json_short_title_hint()}",
  "main_line2": "{json_main_line2_hint()}",
  "sub_title": "{json_sub_title_hint()}",
  "sub_title2": "{json_sub_title2_hint()}",
  "summary": "{json_summary_hint()}",
  "tags": "#赛道标签 #垂直标签 #精准标签 #热点标签 #小牛说 #其他标签1 #其他标签2 #其他标签3 #其他标签4 #其他标签5",
  "voiceover_script": "{json_voiceover_hint(vmin, vmax)}",
  "first_comment": "{json_first_comment_hint()}",
  "highlight_keywords": ["摘要中连续子串1", "子串2", "子串3"]
}}

【输入】
原标题：{title}

正文：
{(content or "")[:content_max_chars]}
"""
    prompt = build_methodology_prompt_section(vmin=vmin, vmax=vmax, json_template=json_template)
    return compose_copy_messages(
        methodology_user=prompt,
        playbook_body=playbook_body,
        system_role=get_system_role(),
    )


def generate_video_content(
    *,
    title: str,
    content: str,
    voiceover_min_chars: int = 70,
    voiceover_max_chars: int = 90,
    content_max_chars: int = 3000,
    playbook_body: str | None = None,
) -> dict[str, Any]:
    """Generate homepage-compatible video copy (sync). Returns success payload or raises."""
    client, model, _base_url, profile = _build_openai_client()
    messages = build_video_content_messages(
        title=title,
        content=content,
        voiceover_min_chars=voiceover_min_chars,
        voiceover_max_chars=voiceover_max_chars,
        content_max_chars=content_max_chars,
        playbook_body=playbook_body,
    )
    result, compliance = invoke_json_llm_with_compliance(
        client=client,
        model=model,
        messages=messages,
        temperature=0.85,
        max_tokens=int(os.getenv("DEEPSEEK_MAX_TOKENS", "8192")),
        response_format={"type": "json_object"},
        profile=profile,
        task="content_gen",
    )

    tags = normalize_structured_tags(result.get("tags", ""))
    main_line1 = ((result.get("main_line1") or result.get("main_title") or result.get("title", "")) or "").strip()
    short_title = resolve_short_title(result.get("short_title") or "", main_line1)
    main_line2 = (result.get("main_line2") or "").strip()
    sub_title = (result.get("sub_title") or "").strip()
    sub_title2 = (result.get("sub_title2") or "").strip()
    traffic_hook = (result.get("traffic_hook") or "").strip()
    combined_title = "|".join([x for x in [main_line1, main_line2, sub_title, sub_title2] if x])
    summary_text = result.get("summary") or ""
    voiceover_script = (result.get("voiceover_script") or "").strip()
    first_comment = (result.get("first_comment") or "").strip()
    highlight_keywords = normalize_highlight_keywords_from_llm(
        result.get("highlight_keywords"), summary_text
    )
    target_audience = (result.get("target_audience") or "").strip()
    raw_praise_tags = result.get("praise_tags") or []
    if isinstance(raw_praise_tags, str):
        raw_praise_tags = [t.strip() for t in raw_praise_tags.replace("，", ",").split(",") if t.strip()]
    praise_tags = [str(t).strip() for t in raw_praise_tags if str(t).strip()][:5]

    logger.success(
        f"视频文案生成成功 - 受众:{target_audience}, L1:{main_line1}, 摘要:{len(summary_text)}字, 口播:{len(voiceover_script)}字"
    )
    return {
        "success": True,
        "title": combined_title,
        "main_line1": main_line1,
        "short_title": short_title,
        "main_line2": main_line2,
        "main_title": main_line1,
        "sub_title": sub_title,
        "sub_title2": sub_title2,
        "summary": summary_text,
        "voiceover_script": voiceover_script,
        "first_comment": first_comment,
        "tags": tags,
        "highlight_keywords": highlight_keywords,
        "target_audience": target_audience,
        "praise_tags": praise_tags,
        "traffic_hook": traffic_hook,
        "tokens_used": compliance.tokens_used,
        "model": model,
        "compliance": compliance.to_dict(),
    }
