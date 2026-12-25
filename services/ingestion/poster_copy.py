"""Copy for the poster_news template: normalization, fallback, and fact check."""
from __future__ import annotations

import hashlib
import os
import unicodedata
import re
from typing import Any, Callable
from urllib.parse import urlsplit

import yaml
from loguru import logger

from services.copy_agent.fact_gate import fact_gate
from src.utils.config import Config
from utils.title_units import han_equiv_len

POSTER_PROMPTS_PATH = Config.ROOT_DIR / "config" / "poster_copy_prompts.yaml"
CompleteFn = Callable[[list[dict[str, str]]], dict[str, Any]]

COPY_PROFILE = "poster_editorial"
LEGACY_COPY_PROFILES = frozenset({"poster_hype"})
POSTER_COPY_VERSION = "editorial-v3"
EDITORIAL_STRATEGIES = frozenset({"editorial-v2", POSTER_COPY_VERSION})
ROLES = ("hook", "subject", "number", "result")
EMPHASIS_ROLES = frozenset({"number", "result"})
MAX_COVER_LINES = 4
MAX_TITLE_LINES = 4
MAX_BODY_LINES = 7
BODY_LINE_MAX_UNITS = 22.0
SOURCE_LABEL_MAX_CHARS = 28
SUMMARY_PREFIXES = ("小牛说：", "小牛说:")
EDITORIAL_ANGLES = frozenset(
    {"technical_result", "product_availability", "person_opinion", "practical_tutorial", "unexpected_event"}
)
_CLAUSE_SPLIT = re.compile(r"(?<=[，。！？；,!?;])")
_TRAILING_COMMA = "，,；;、"


def template_uses_poster_copy(template: dict[str, Any] | None) -> bool:
    profile = str((template or {}).get("copy_profile") or "").strip()
    return profile == COPY_PROFILE or profile in LEGACY_COPY_PROFILES


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def source_fingerprint(title: str, content: str) -> str:
    """Return a stable key for the source material used to make a poster copy."""
    normalized = "\n".join((_clean(title), _clean(content)))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def is_current_poster_copy(
    copy: dict[str, Any] | None,
    title: str,
    content: str,
    *,
    strategy_version: str = POSTER_COPY_VERSION,
) -> bool:
    data = copy if isinstance(copy, dict) else {}
    return (
        bool(data.get("cover_lines"))
        and bool(data.get("title_lines"))
        and bool(data.get("body_lines"))
        and not bool(data.get("fallback"))
        and not bool(data.get("manual_edit"))
        and str(data.get("strategy_version") or "") == strategy_version
        and str(data.get("source_fingerprint") or "") == source_fingerprint(title, content)
    )


def poster_copy_matches_source(
    copy: dict[str, Any] | None,
    title: str,
    content: str,
    *,
    strategy_version: str = POSTER_COPY_VERSION,
) -> bool:
    data = copy if isinstance(copy, dict) else {}
    return (
        str(data.get("strategy_version") or "") == strategy_version
        and str(data.get("source_fingerprint") or "") == source_fingerprint(title, content)
    )


def _strip_summary_prefix(text: str) -> str:
    for prefix in SUMMARY_PREFIXES:
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    return text


def _split_long_line(line: str, max_units: float) -> list[str]:
    if han_equiv_len(line) <= max_units:
        return [line]
    parts = [part for part in _CLAUSE_SPLIT.split(line) if part.strip()]
    out: list[str] = []
    current = ""
    for part in parts:
        if han_equiv_len(part) > max_units:
            if current:
                out.append(current)
                current = ""
            segment = ""
            for char in part:
                if segment and han_equiv_len(segment + char) > max_units:
                    out.append(segment)
                    segment = char
                else:
                    segment += char
            if segment:
                current = segment
            continue
        if current and han_equiv_len(current + part) > max_units:
            out.append(current)
            current = part
        else:
            current += part
    if current:
        out.append(current)
    return out


def _cover_lines(raw: Any) -> list[dict[str, str]]:
    lines: list[dict[str, str]] = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            text, role = _clean(item.get("text")), _clean(item.get("role"))
        else:
            text, role = _clean(item), ""
        if text:
            if role == "concrete":
                role = "number"
            lines.append({"text": text, "role": role})
    lines = lines[:MAX_COVER_LINES]
    for index, line in enumerate(lines):
        if line["role"] not in ROLES:
            line["role"] = ROLES[index]
    return lines


def _line_text(item: Any) -> str:
    if isinstance(item, dict):
        item = item.get("text")
    return _clean(item) if isinstance(item, str) else ""


def _text_lines(raw: Any, limit: int) -> list[str]:
    items = raw if isinstance(raw, list) else []
    return [text for text in (_line_text(item) for item in items) if text][:limit]


def _body_lines(raw: Any) -> list[str]:
    lines = _text_lines(raw, 100)
    if lines:
        lines[0] = _strip_summary_prefix(lines[0])
    out: list[str] = []
    for line in lines:
        out.extend(_split_long_line(line, BODY_LINE_MAX_UNITS))
    return [line for line in out if line][:MAX_BODY_LINES]


def _emphasis(raw: Any, cover_lines: list[dict[str, str]]) -> str:
    word = _clean(raw)
    if not word:
        return ""
    for line in cover_lines:
        if line["role"] in EMPHASIS_ROLES and word in line["text"]:
            return word
    return ""


def _headline_highlights(raw: Any, lines: list[str]) -> list[str]:
    """A hint can only select characters already present in its own line."""
    hints = raw if isinstance(raw, list) else []
    result = []
    for i, line in enumerate(lines[:2]):
        hint = _clean(hints[i]) if i < len(hints) and isinstance(hints[i], str) else ""
        if not (2 <= len(hint) <= 32 and hint in line and hint != line and han_equiv_len(hint) <= 10):
            hint = ""
        result.append(hint)
    return result


def normalize_poster_copy(
    raw: dict[str, Any] | None, *, strategy_version: str | None = None,
) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    cover = _cover_lines(data.get("cover_lines"))
    titles = _text_lines(data.get("title_lines"), MAX_TITLE_LINES)
    highlights = {}
    if (strategy_version or data.get("strategy_version")) == POSTER_COPY_VERSION:
        highlights = {
            "cover_highlights": _headline_highlights(data.get("cover_highlights"), [row["text"] for row in cover]),
            "title_highlights": _headline_highlights(data.get("title_highlights"), titles),
        }
        # Preserve sentence boundaries through generation, draft persistence and rendering.
        body = _text_lines(data.get("body_lines"), MAX_BODY_LINES)
        if body:
            body[0] = _strip_summary_prefix(body[0])
    else:
        body = _body_lines(data.get("body_lines"))
    editorial_angle = _clean(data.get("editorial_angle") or data.get("editoral_angle"))
    if editorial_angle not in EDITORIAL_ANGLES:
        editorial_angle = ""
    return {
        "editorial_angle": editorial_angle,
        "cover_lines": cover,
        "cover_emphasis": _emphasis(data.get("cover_emphasis"), cover),
        "title_lines": titles,
        **highlights,
        "body_lines": body,
        "publish_caption": _clean(data.get("publish_caption")),
        "source_label": _clean(data.get("source_label"))[:SOURCE_LABEL_MAX_CHARS],
        "fallback": bool(data.get("fallback", False)),
    }


def poster_copy_to_video_draft(
    copy: dict[str, Any],
    *,
    title: str,
    content: str,
    base_draft: dict[str, Any] | None = None,
    strategy_version: str = POSTER_COPY_VERSION,
) -> dict[str, Any]:
    """Map the poster-specific copy into the fields consumed by editing and publishing."""
    normalized = normalize_poster_copy(copy, strategy_version=strategy_version)
    title_lines = list(normalized.get("title_lines") or [])
    while len(title_lines) < MAX_TITLE_LINES:
        title_lines.append("")
    body_lines = list(normalized.get("body_lines") or [])
    draft = dict(base_draft or {})
    draft["playbook_attribution"] = "regenerated"
    draft["playbook_version_id"] = None
    draft["copy_draft_id"] = None
    draft.update(
        {
            "main_line1": title_lines[0],
            "main_line2": title_lines[1],
            "sub_title": title_lines[2],
            "sub_title2": title_lines[3],
            "short_title": title_lines[0][:16],
            "summary": "".join(body_lines),
            "tags": _extract_hashtags(normalized.get("publish_caption")),
            "highlight_keywords": [normalized["cover_emphasis"]]
            if normalized.get("cover_emphasis")
            else [],
            "poster_copy": {
                **normalized,
                "shot_ids": list(copy.get("shot_ids") or []),
                "fact_gate_violations": list(copy.get("fact_gate_violations") or []),
                "generation_error": str(copy.get("generation_error") or ""),
                "strategy_version": strategy_version,
                "source_fingerprint": source_fingerprint(title, content),
            },
        }
    )
    return draft


def _caption_topics(value: str) -> str:
    matched = re.search(r"(?:相关话题|话题标签|话题)[：:]\s*([^。！？]+)[。]?$", value)
    if not matched:
        return value
    topics = [tag.strip().lstrip("#") for tag in re.split(r"[,，、\s]+", matched[1])]
    if not 1 <= len(topics) <= 3 or any(not re.fullmatch(r"[\w-]{1,24}", tag) for tag in topics):
        return value
    return value[:matched.start()].rstrip() + " " + " ".join("#" + topic for topic in topics)


def _extract_hashtags(value: Any) -> str:
    tags = re.findall(r"#[^\s#，。！？!?]+", str(value or ""))
    return " ".join(tags[:5])


def poster_copy_complete(copy: dict[str, Any]) -> bool:
    return bool(copy.get("cover_lines") and copy.get("title_lines") and copy.get("body_lines"))


def poster_copy_generation_complete(copy: dict[str, Any]) -> bool:
    return bool(
        poster_copy_complete(copy)
        and copy.get("editorial_angle") in EDITORIAL_ANGLES
        and copy.get("publish_caption")
        and copy.get("source_label")
    )


def split_summary_lines(summary: str) -> list[str]:
    text = _strip_summary_prefix(_clean(summary))
    parts = [part.strip().rstrip(_TRAILING_COMMA) for part in _CLAUSE_SPLIT.split(text)]
    return [part for part in parts if part]


def fallback_poster_copy(
    draft: dict[str, Any] | None, *, strategy_version: str | None = None,
) -> dict[str, Any]:
    source = draft or {}
    heads = [_clean(source.get(key)) for key in ("main_line1", "main_line2", "sub_title", "sub_title2")]
    heads = [head for head in heads if head]
    cover = [{"text": text, "role": ROLES[index]} for index, text in enumerate(heads[:MAX_COVER_LINES])]
    emphasis = ""
    for word in source.get("highlight_keywords") or []:
        if _emphasis(word, cover):
            emphasis = _clean(word)
            break
    copy = normalize_poster_copy(
        {
            "cover_lines": cover,
            "cover_emphasis": emphasis,
            "title_lines": heads,
            "body_lines": split_summary_lines(str(source.get("summary") or "")),
        }
    )
    if strategy_version == POSTER_COPY_VERSION:
        stored = source.get("poster_copy")
        prior = stored.get("title_highlights") if isinstance(stored, dict) else None
        hints = _headline_highlights(prior, heads)
        keywords = source.get("highlight_keywords")
        if isinstance(keywords, list):
            for i, line in enumerate(heads[:2]):
                if not hints[i]:
                    hints[i] = next((word for word in keywords if isinstance(word, str) and word and word in line), "")
        copy["title_highlights"] = copy["cover_highlights"] = _headline_highlights(hints, heads)
        # Editor previews and manual drafts carry one paragraph. Keep commas and the final condition.
        summary = _strip_summary_prefix(_clean(source.get("summary")))
        sentences = re.split(r"(?<=[。！？!?])\s*", summary)
        copy["body_lines"] = [sentence for sentence in sentences if sentence]
    copy["fallback"] = True
    return copy


def resolve_poster_copy(
    draft: dict[str, Any] | None, *, strategy_version: str | None = None,
) -> dict[str, Any]:
    stored = (draft or {}).get("poster_copy")
    if isinstance(stored, dict):
        strategy_version = strategy_version or stored.get("strategy_version")
        if stored.get("manual_edit"):
            copy = fallback_poster_copy(draft, strategy_version=strategy_version)
            copy["source_label"] = _clean(stored.get("source_label"))[:SOURCE_LABEL_MAX_CHARS]
            return copy
        copy = normalize_poster_copy(stored, strategy_version=strategy_version)
        if poster_copy_complete(copy):
            return copy
    return fallback_poster_copy(draft, strategy_version=strategy_version)


def poster_copy_text(copy: dict[str, Any]) -> str:
    parts = [line["text"] for line in copy.get("cover_lines") or []]
    parts += list(copy.get("title_lines") or [])
    parts += list(copy.get("body_lines") or [])
    parts += [str(copy.get(key) or "") for key in ("publish_caption", "source_label")]
    return "\n".join(part for part in parts if part)


# Check complete quantities. A bare substring can turn 1500 dollars into 1500 ten-thousands.
_QUANTITY = re.compile(
    r"(?P<number>\d+(?:,\d{3})*(?:\.\d+)?)"
    r"\s*(?P<unit>(?:(?:万亿|千万|百万|十万|亿|万|千|百)\s*)?"
    r"(?:个百分点|美元|美金|人民币|欧元|港元|日元|元|刀|%|倍|毫秒|秒钟?|分钟|小时|天|年|个月|月|日|周|"
    r"万亿|千万|百万|十万|亿|万|千|百|[kMG]?Hz|[KMGT]B|[kMGT]?bps|[mkμ]s|[km]W|英寸|像素))?",
    re.IGNORECASE,
)


def _quantities(text: str) -> set[tuple[str, str]]:
    text = unicodedata.normalize("NFKC", text)
    return {
        (match["number"].replace(",", ""), re.sub(r"\s+", "", match["unit"] or "").lower())
        for match in _QUANTITY.finditer(text)
    }


def _restore_approximations(copy: dict[str, Any], source: str) -> None:
    """Keep 约 for a quantity that the article only reports as approximate."""
    approx, precise = set(), set()
    for match in _QUANTITY.finditer(source):
        if not match["unit"]:
            continue
        prefix = source[max(0, match.start() - 6):match.start()].rstrip()
        (approx if prefix.endswith("约") else precise).add((match["number"], match["unit"]))
    approx -= precise
    if not approx:
        return

    def restore(value: str) -> str:
        def replace(m: re.Match) -> str:
            if (m["number"], m["unit"]) in approx and not value[:m.start()].rstrip().endswith(("约", "近", "大概")):
                return "约" + m[0]
            return m[0]
        return _QUANTITY.sub(replace, value)

    for row in copy["cover_lines"]:
        row["text"] = restore(row["text"])
    for field in ("title_lines", "body_lines"):
        copy[field] = [restore(line) for line in copy[field]]
    copy["publish_caption"] = restore(copy["publish_caption"])


def source_label_for_url(url: str) -> str:
    try:
        host = (urlsplit(str(url or "")).hostname or "").removeprefix("www.")
    except ValueError:
        host = ""
    if host and len(host) > SOURCE_LABEL_MAX_CHARS - 9:
        host = ".".join(host.split(".")[-2:])
    if not host or len(host) > SOURCE_LABEL_MAX_CHARS - 9:
        return "SOURCE · 原文"
    return f"SOURCE · {host}"


_SCREEN_LINK = re.compile(
    r"(?i)https?://|www\.|(?<![a-z0-9_.-])(?:[a-z0-9-]+\.)+(?:com|net|org|cn|ai|io|co|dev|app|news|tech|me|xyz)(?![a-z0-9])"
)
_DATELINE = re.compile(
    r"(?:\d{4}\s*[-./年]\s*)?\d{1,2}\s*月\s*\d{1,2}\s*[日号]|"
    r"\d{4}\s*[-./]\s*\d{1,2}\s*[-./]\s*\d{1,2}|(?:发布日期|发布时间|日期|来源|网址)[：:]"
)


def _editorial_issues(
    copy: dict[str, Any], title: str, strategy_version: str = POSTER_COPY_VERSION,
) -> list[str]:
    cover = [line["text"] for line in copy["cover_lines"]]
    titles, body = copy["title_lines"], copy["body_lines"]
    issues = []
    portrait = strategy_version == POSTER_COPY_VERSION
    for label, lines, maximum in (("封面", cover, 14 if portrait else 13), ("片内标题", titles, 14), ("正文", body, 27 if portrait else 22)):
        if any(han_equiv_len(line) > maximum for line in lines):
            issues.append(f"{label}单行请缩到{maximum}字以内")
        keys = [re.sub(r"[\W_]", "", line).casefold() for line in lines]
        if len(keys) != len(set(keys)):
            issues.append(f"{label}中有重复的句子")
    if portrait:
        if len(cover) != 3 or len(titles) != 3 or not 4 <= len(body) <= 6:
            issues.append("封面、片内标题各固定三行，正文用4–6个完整短句")
        if any(line.endswith(("，", "、", ",", "：", ":")) for line in body):
            issues.append("正文每句要写完整，不能在逗号处分行")
        if sum(map(han_equiv_len, body)) > 108:
            issues.append("正文卡片请缩到约90字")
        visible = "\n".join(cover + titles + body + [copy["publish_caption"]])
        if _SCREEN_LINK.search(visible) or _DATELINE.search(visible):
            issues.append("删除网址、来源角标和发布日期，保留必要的统计期或时长")
        if re.search(r"王座|头把交椅", visible):
            issues.append("用具体排名或数据代替夸张比喻")
        if re.search(r"试听|听一听|打开声音|原声播放|网友说", visible):
            issues.append("不能暗示配图含原声或引用虚构评论")
    elif not (2 <= len(cover) <= 3 and len(titles) == 2 and 2 <= len(body) <= 4):
        issues.append("请输出2–3行封面、2行片内标题、2–4句正文")
    if re.sub(r"[\W_]", "", "".join(cover)) == re.sub(r"[\W_]", "", "".join(titles)):
        issues.append("片内标题需要补充封面未交代的事实")
    if re.search(r"网友[：:]|重磅炸弹|离大谱|点击试听|调大音量|https?://", poster_copy_text(copy)):
        issues.append("删除夸张套话、虚构评论、试听提示和链接")
    if any(re.search(r"(?:反超|超越|领先|落后)[^，。；！？]{0,16}\d+(?:\.\d+)?%", line) for line in cover + titles + body):
        issues.append("请分开写双方各自占比，不能把对方份额写成领先幅度")
    if re.search(r"有望|预计|或将|预测|据传|传闻|被曝|料将|料首", title):
        sections = [("封面", cover), ("片内标题", titles), ("发布文案", [copy["publish_caption"]])]
        if portrait:
            sections.append(("正文", body))
        for label, lines in sections:
            if not re.search(r"有望|预[计测期]|估计|可能|或|拟|据[传称报]|传闻|曝|料|传出|[?？]", "".join(lines)):
                issues.append(f"{label}须保留原文中的不确定性")
    return issues


def check_poster_facts(copy: dict[str, Any], source_text: str) -> dict[str, Any]:
    text = poster_copy_text(copy)
    result = fact_gate(text, source_text)
    source = _quantities(source_text)
    numbers = {number for number, _ in source}
    violations = result["violations"]
    for number, unit in sorted(_quantities(text)):
        missing = number not in numbers
        if missing or (unit and (number, unit) not in source):
            item = number if missing else number + unit
            if item not in violations:
                violations.append(item)
    return {"passed": not violations, "violations": violations}


def _remove_unverified_caption_sentences(copy: dict[str, Any], source_text: str) -> dict[str, Any]:
    """Last attempt only. Remove entire unsupported caption sentences, never invent a unit."""
    caption, marker, tags = copy["publish_caption"].partition("#")
    sentences = re.split(r"(?<=[。！？])", caption)
    kept = [
        line.strip() for line in sentences
        if line.strip() and check_poster_facts({"publish_caption": line}, source_text)["passed"]
    ]
    if not kept or not caption.strip().startswith(kept[0]) or len("".join(kept)) < 60:
        return copy
    value = "".join(kept) + (" " + marker + tags if marker else "")
    return {**copy, "publish_caption": value}


def load_poster_prompts(strategy_version: str = POSTER_COPY_VERSION) -> dict[str, str]:
    with open(POSTER_PROMPTS_PATH, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    key = {"editorial-v2": "instructions_v2", POSTER_COPY_VERSION: "instructions_v3"}.get(strategy_version, "instructions")
    return {
        "system_role": str(data.get("system_role") or "").strip(),
        "instructions": str(data.get(key) or data.get("instructions") or "").strip(),
    }


def build_poster_messages(
    *,
    title: str,
    content: str,
    draft: dict[str, Any] | None,
    content_max_chars: int = 5000,
    visuals: list[dict[str, str]] | None = None,
    strategy_version: str = POSTER_COPY_VERSION,
) -> list[dict[str, str]]:
    prompts = load_poster_prompts(strategy_version)
    source = draft or {}
    existing = "\n".join(
        f"{key}：{_clean(source.get(key))}"
        for key in ("main_line1", "main_line2", "sub_title", "sub_title2")
        if _clean(source.get(key))
    )
    user = (
        f"{prompts['instructions']}\n\n【输入】\n原标题：{title}\n\n"
        f"已生成的基础标题（只用来核对事实，不要沿用语气）：\n{existing or '无'}\n\n"
        f"正文：\n{(content or '')[:content_max_chars]}"
    )
    if strategy_version == POSTER_COPY_VERSION and "营收份额" in (content or ""):
        user += (
            "\n\n【营收份额报道】只讲同一个市场、同一统计期的两家厂商。"
            "封面和片内每行控制在11字左右，各写三行。正文写四到五句，每句最多20字。"
            "正文第一句为机构、统计期和营收份额口径，第二句为甲预计占多少，第三句为乙预计占多少。"
            "如原文有差距，另起一句用预计相差多少个百分点。不要用“对”连接两方百分数，"
            "不要比较其他业务、货币金额或把去年的数字拼入今年的预测。"
        )
    if strategy_version in EDITORIAL_STRATEGIES:
        notes = "\n".join(f"{index}. {_clean(item.get('caption'))[:110]}" for index, item in enumerate(visuals or [], 1))
        user += f"\n\n【原文配图说明，仅用于选图】\n{notes or '无'}"
    return [
        {"role": "system", "content": prompts["system_role"]},
        {"role": "user", "content": user},
    ]


def _default_complete(messages: list[dict[str, str]]) -> dict[str, Any]:
    from services.content_generation_service import _build_openai_client
    from utils.content_compliance import invoke_json_llm_with_compliance

    client, model, _base_url, profile = _build_openai_client()
    result, _compliance = invoke_json_llm_with_compliance(
        client=client,
        model=model,
        messages=messages,
        temperature=0.5,
        max_tokens=int(os.getenv("DEEPSEEK_MAX_TOKENS", "8192")),
        response_format={"type": "json_object"},
        profile=profile,
        task="content_gen",
    )
    return result


def generate_poster_copy(
    *,
    title: str,
    content: str,
    draft: dict[str, Any] | None,
    complete: CompleteFn | None = None,
    attempts: int = 2,
    strategy_version: str = POSTER_COPY_VERSION,
    source_url: str = "",
    visuals: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    run = complete or _default_complete
    editorial = strategy_version in EDITORIAL_STRATEGIES
    visuals = (visuals or [])[:16]
    messages = build_poster_messages(
        title=title, content=content, draft=draft, visuals=visuals, strategy_version=strategy_version,
    )
    source_text = f"{title}\n{content}"
    violations: list[str] = []
    generation_error = ""
    for attempt in range(max(1, attempts)):
        try:
            raw = run(messages)
        except Exception as exc:
            generation_error = f"文案服务调用失败 ({type(exc).__name__})"
            logger.warning("Poster copy attempt {} failed: {}", attempt + 1, type(exc).__name__)
            break
        if not isinstance(raw, dict):
            raw = {}
        copy = normalize_poster_copy(raw, strategy_version=strategy_version)
        if strategy_version == POSTER_COPY_VERSION:
            _restore_approximations(copy, source_text)
        if editorial:
            copy["publish_caption"] = _caption_topics(copy["publish_caption"])
            copy["source_label"] = source_label_for_url(source_url)
        if not poster_copy_generation_complete(copy):
            logger.warning(f"poster copy incomplete (attempt {attempt + 1})")
            violations = []
            generation_error = "模型未返回完整的封面、正文和发布文案"
            messages[-1]["content"] += (
                "\n\n上一轮缺少必需的封面、片内标题、正文行、editorial_angle、"
                "发布文案。请重新检查要求并返回完整 JSON。"
            )
            continue
        # The internal source label comes from article metadata, not generated claims.
        gate = check_poster_facts({**copy, "source_label": ""} if editorial else copy, source_text)
        if editorial and not gate["passed"] and attempt + 1 >= max(1, attempts):
            copy = _remove_unverified_caption_sentences(copy, source_text)
            gate = check_poster_facts({**copy, "source_label": ""}, source_text)
        violations = list(gate["violations"])
        generation_error = ""
        if gate["passed"]:
            if editorial:
                issues = _editorial_issues(copy, title, strategy_version)
                if strategy_version == POSTER_COPY_VERSION and "营收份额" in source_text:
                    card = "".join(copy["body_lines"])
                    if re.search(r"份额|占比", card) and not re.search(r"营收|收入", card):
                        issues.append("正文明确写出营收份额，保留机构及统计期")
                if issues:
                    generation_error = "、".join(issues)
                    messages[-1]["content"] += (
                        f"\n\n上一轮需要修改的地方为{generation_error}。"
                        f"上轮封面为{[item['text'] for item in copy['cover_lines']]}，片内标题为{copy['title_lines']}。"
                        f"上轮正文为{copy['body_lines']}。请对照原文修改，重新输出完整 JSON。"
                    )
                    continue
                order = raw.get("shot_order")
                copy["shot_ids"] = list(dict.fromkeys(
                    visuals[i - 1]["source_id"] for i in (order if isinstance(order, list) else [])
                    if type(i) is int and 1 <= i <= len(visuals) and visuals[i - 1].get("source_id")
                ))[:4]
            copy["fallback"] = False
            copy["strategy_version"] = strategy_version
            return copy
        logger.warning(f"poster copy failed fact gate (attempt {attempt + 1}): {violations}")
        messages[-1]["content"] += (
            "\n\n上一轮事实核对未通过。以下数字或比较词在原文中找不到："
            f"{', '.join(violations)}。请删除这些表述或改为原文明确支持的说法，重新检查后输出完整 JSON。"
        )
    fallback = fallback_poster_copy(draft, strategy_version=strategy_version)
    fallback["fact_gate_violations"] = violations
    fallback["generation_error"] = generation_error
    fallback["strategy_version"] = strategy_version
    if editorial:
        fallback["source_label"] = source_label_for_url(source_url)
    fallback["source_fingerprint"] = source_fingerprint(title, content)
    return fallback
