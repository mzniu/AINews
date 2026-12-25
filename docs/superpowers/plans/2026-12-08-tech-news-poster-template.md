# 海报快讯模板（tech_news_poster）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增 3:4 渲染模板 `tech_news_poster`（版式类型 `poster_news`）：高端科技风海报封面闪 3 帧，正文为「上标题 / 中媒体窗口 / 下居中正文」，只放 BGM，并为该模板生成专属的爆款标题与正文。

**Architecture:** 文案走独立模块 `services/ingestion/poster_copy.py`：基础文案生成后，模板声明 `copy_profile: poster_hype` 时追加一次 LLM 改写，结果存入草稿 `poster_copy`，失败时由基础文案回退。画面走 `services/ingestion/poster_render.py`：PIL 画封面、正文静帧（预览与 Python 兜底渲染），并为 Remotion 合成 `PosterNewsVideo` 生成 props。现有的封面、视频、Remotion 分派点各加一个 `poster_news` 分支；封面片头沿用流水线已有的 `prepend_cover_intro_to_video`。

**Tech Stack:** Python 3（PIL、moviepy、PyYAML、pytest）、Remotion 4 + React 18 + TypeScript、现有 LLM 客户端（`services/content_generation_service._build_openai_client`）。

**Spec:** `docs/superpowers/specs/2026-12-08-tech-news-poster-template-design.md`

## Global Constraints

- **不要提交 git。** 工作区约有 350 个未提交改动，其中包括本计划要改的 `media_pipeline.py`、`render_templates.py`、`video_render_service.py`、`remotion/src/Root.tsx`、`config/render_template_schema.yaml`；按文件 `git add` 会把用户的无关改动一起带进提交。另外本机未配置 git 身份。每个任务以测试通过收尾，提交由用户自己做。
- 直接在 `D:\git\AINews` 工作区实现，不要新建 worktree（worktree 拿不到上述未提交改动，也拿不到已下载的字体）。
- 运行 Python：`.\venv\Scripts\python.exe -m pytest ...`（PowerShell，工作目录 `D:\git\AINews`）。
- 画布 1080×1440，30fps；封面片头 `cover_intro_frames: 3`（0.1 秒）。
- 不做口播、不做字幕（摄取流水线本来就没有 TTS 步骤，无需改动）。
- 字体：`poster_display` = `static/fonts/media/AlimamaShuHeiTi-Bold.ttf`；`space_grotesk` = `static/fonts/media/SpaceGrotesk-Variable.ttf`。两者已在 `config/media_fonts.yaml` 注册，不要重复注册。
- 色板（逐字使用）：ink `#060912`、blue_a `#1E40FF`、blue_b `#2E8CFF`、ice `#5CE1FF`、violet `#7C5CFF`、gold_a `#FFDE80`、gold_b `#EEB040`、title_gold `#FFD166`、text `#F0F4FA`、body_text `#DEE6F2`、muted `#8A98B0`。
- 全局标题宪法 `config/content_prompts.yaml` 不改；海报文案提示词放在新文件 `config/poster_copy_prompts.yaml`。
- 海报文案中出现的每个数字必须能在原文中找到（复用 `services/copy_agent/fact_gate.fact_gate`）。
- 与 spec 的有意偏差（Task 8 回写 spec）：正文版式背景由 React 绘制，不产出 `bg.png`；封面期号显示为 `TECH BRIEF / MM.DD`；素材排序只做「视频放最后」；`publish_caption` 只存入草稿，不接入发布流程。

## File Map

| 文件 | 职责 |
|---|---|
| `config/render_templates.yaml` | 新增内置模板 `tech_news_poster` |
| `config/render_template_schema.yaml` | 新模板所有键的编辑器字段 |
| `services/ingestion/render_templates.py` | `KNOWN_LAYOUT_KINDS` 加 `poster_news` |
| `config/poster_copy_prompts.yaml`（新） | 海报改写提示词 |
| `services/ingestion/poster_copy.py`（新） | 归一化、回退、事实校验、LLM 改写 |
| `services/ingestion/media_pipeline.py` | 基础文案后追加海报改写 |
| `services/ingestion/poster_render.py`（新） | 色板与绘图工具、封面、正文静帧、Python 兜底视频、Remotion props |
| `services/ingestion/cover_render_service.py` | `poster_news` 封面分派 |
| `services/ingestion/video_render_service.py` | `poster_news` Python 视频分派 |
| `services/ingestion/media_fonts.py` | 收集 `cover_font_id` / `label_font_id` 以便 Remotion 注入字体 |
| `services/ingestion/remotion_render_service.py` | `PosterNewsVideo` 合成与 props |
| `remotion/src/lib/types.ts` | 海报 props 类型 |
| `remotion/src/compositions/PosterNewsVideo.tsx`（新） | 正文版式合成 |
| `remotion/src/Root.tsx` | 注册合成 |
| `tests/test_poster_template.py`（新）、`tests/test_poster_copy.py`（新）、`tests/test_poster_pipeline.py`（新）、`tests/test_poster_render.py`（新） | 测试 |
| `tests/test_remotion_render_service.py`、`tests/test_media_fonts*.py` | 追加用例 |

---

### Task 1: 注册模板与编辑器字段

**Files:**
- Modify: `config/render_templates.yaml`（文件末尾追加）
- Modify: `services/ingestion/render_templates.py:15`
- Modify: `config/render_template_schema.yaml`
- Test: `tests/test_poster_template.py`（新）

**Interfaces:**
- Produces: `get_render_template("tech_news_poster")` 返回 `layout_kind == "poster_news"`、`copy_profile == "poster_hype"` 的模板；后续任务用 `palette`、`layout`、`typography`、`chrome`、`video` 下列出的键。

- [ ] **Step 1: 写失败测试**

`tests/test_poster_template.py`：

```python
"""tech_news_poster builtin template."""
from __future__ import annotations

from services.ingestion.media_pipeline_trigger import resolve_cover_intro_duration_sec
from services.ingestion.render_template_schema import schema_for_layout
from services.ingestion.render_templates import KNOWN_LAYOUT_KINDS, get_render_template


def test_poster_news_is_a_known_layout_kind():
    assert "poster_news" in KNOWN_LAYOUT_KINDS


def test_tech_news_poster_is_builtin_3x4():
    spec = get_render_template("tech_news_poster")
    assert spec["builtin"] is True
    assert spec["layout_kind"] == "poster_news"
    assert spec["copy_profile"] == "poster_hype"
    assert spec["canvas"] == {"width": 1080, "height": 1440, "fps": 30}
    assert spec["cover"] == {"enabled": True, "width": 1080, "height": 1440}
    assert spec["typography"]["cover_font_id"] == "poster_display"
    assert spec["typography"]["title_font_id"] == "poster_display"
    assert spec["typography"]["label_font_id"] == "space_grotesk"
    assert spec["palette"]["ice"] == "#5CE1FF"
    assert spec["palette"]["gold_a"] == "#FFDE80"
    assert spec["chrome"] == {"badge": "AI NEWS", "issue_label": "TECH BRIEF"}
    assert spec["layout"]["card_top_percent"] == 33
    assert spec["video"]["min_duration_sec"] == 8
    assert spec["video"]["clip_durations_by_count"][4] == [3.0, 3.0, 3.0, 3.0]


def test_cover_intro_is_three_frames():
    spec = get_render_template("tech_news_poster")
    seconds = resolve_cover_intro_duration_sec(spec["video"], spec["canvas"])
    assert abs(seconds - 0.1) < 1e-9


def test_editor_schema_exposes_poster_fields():
    paths = {item["path"] for item in schema_for_layout("poster_news")["fields"]}
    for path in (
        "copy_profile",
        "palette.ink",
        "palette.ice",
        "palette.text",
        "chrome.badge",
        "typography.cover_font_id",
        "typography.label_font_id",
        "layout.card_top_percent",
        "layout.body_top_percent",
        "video.long_image_scroll_ratio",
    ):
        assert path in paths, path
    assert "chrome.brand" not in paths
```

- [ ] **Step 2: 运行确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_template.py -v`
Expected: FAIL（`poster_news` 不在 `KNOWN_LAYOUT_KINDS`，`unknown_render_template: tech_news_poster`）。

- [ ] **Step 3: 加版式类型**

`services/ingestion/render_templates.py` 第 15 行改为：

```python
KNOWN_LAYOUT_KINDS = frozenset({"classic_overlay", "chronicle_frame", "poster_news"})
```

- [ ] **Step 4: 追加模板**

在 `config/render_templates.yaml` 的 `templates:` 列表末尾追加（缩进与现有条目一致）：

```yaml
  - id: tech_news_poster
    label: 海报快讯（3:4 科技）
    builtin: true
    layout_kind: poster_news
    copy_profile: poster_hype
    canvas:
      width: 1080
      height: 1440
      fps: 30
    palette:
      ink: "#060912"
      blue_a: "#1E40FF"
      blue_b: "#2E8CFF"
      ice: "#5CE1FF"
      violet: "#7C5CFF"
      gold_a: "#FFDE80"
      gold_b: "#EEB040"
      title_gold: "#FFD166"
      text: "#F0F4FA"
      body_text: "#DEE6F2"
      muted: "#8A98B0"
    chrome:
      badge: AI NEWS
      issue_label: TECH BRIEF
    typography:
      cover_font_id: poster_display
      title_font_id: poster_display
      label_font_id: space_grotesk
      summary_font_id: noto_sans_sc
      title_font_size: 50
      title_font_min_size: 40
      summary_font_size: 30
    layout:
      title_top_percent: 8
      card_top_percent: 33
      card_bottom_percent: 70.5
      card_left_percent: 4
      card_right_percent: 96
      body_top_percent: 72.5
      text_width_percent: 90
    video:
      max_selected_images: 6
      min_selected_images: 2
      random_bgm: true
      bgm_dir: static/music
      prepend_cover_intro: true
      cover_intro_frames: 3
      min_duration_sec: 8
      long_image_scroll_ratio: 1.6
      clip_durations_by_count:
        1: [6.0]
        2: [3.5, 3.5]
        3: [3.0, 3.0, 3.0]
        4: [3.0, 3.0, 3.0, 3.0]
        5: [3.0, 3.0, 3.0, 3.0, 3.0]
      clip_sec_when_at_least:
        count: 6
        sec: 2.5
      fallback_clip_sec: 2.5
    cover:
      enabled: true
      width: 1080
      height: 1440
```

- [ ] **Step 5: 编辑器字段**

在 `config/render_template_schema.yaml` 中：

(a) 把以下 6 个已有字段的 `layout_kinds: [chronicle_frame]` 改为 `layout_kinds: [chronicle_frame, poster_news]`：`palette.text`、`layout.title_top_percent`、`layout.card_top_percent`、`layout.card_bottom_percent`、`layout.card_left_percent`、`layout.card_right_percent`。同时把 `layout.title_top_percent` 的 `min: 20` 改为 `min: 0`（海报标题在 8%）。

(b) 在 `fields:` 列表末尾追加：

```yaml
  - path: copy_profile
    group: identity
    label: 文案风格
    help: poster_hype 表示出片前追加一次海报改写（封面行、片内标题、正文行）
    widget: text
    layout_kinds: [poster_news]
    affects: [cover, video]
  - path: palette.ink
    group: palette
    label: 底色
    help: 海报快讯背景底色
    widget: color
    layout_kinds: [poster_news]
    affects: [cover, video]
  - path: palette.blue_a
    group: palette
    label: 电光蓝（起）
    help: 蓝色标题条、光带与光晕的起始色
    widget: color
    layout_kinds: [poster_news]
    affects: [cover, video]
  - path: palette.blue_b
    group: palette
    label: 电光蓝（止）
    help: 蓝色标题条渐变终点与卡片外发光
    widget: color
    layout_kinds: [poster_news]
    affects: [cover, video]
  - path: palette.ice
    group: palette
    label: 冰蓝
    help: 光带终点、窗口角标、正文数字高亮、来源标签
    widget: color
    layout_kinds: [poster_news]
    affects: [cover, video]
  - path: palette.violet
    group: palette
    label: 紫罗兰
    help: 封面强调词渐变终点、卡片描边终点、左上光晕
    widget: color
    layout_kinds: [poster_news]
    affects: [cover, video]
  - path: palette.gold_a
    group: palette
    label: 香槟金（起）
    help: 金色标题条起点；封面数字与尾词颜色
    widget: color
    layout_kinds: [poster_news]
    affects: [cover]
  - path: palette.gold_b
    group: palette
    label: 香槟金（止）
    help: 金色标题条渐变终点
    widget: color
    layout_kinds: [poster_news]
    affects: [cover]
  - path: palette.title_gold
    group: palette
    label: 标题金
    help: 正文版式标题的金色行与正文转折词
    widget: color
    layout_kinds: [poster_news]
    affects: [video]
  - path: palette.body_text
    group: palette
    label: 正文色
    help: 正文版式下方正文颜色
    widget: color
    layout_kinds: [poster_news]
    affects: [video]
  - path: palette.muted
    group: palette
    label: 弱化色
    help: 日期、期号、来源标签
    widget: color
    layout_kinds: [poster_news]
    affects: [cover, video]
  - path: chrome.badge
    group: chrome
    label: 顶部标签
    help: 画面顶部居中的英文标签，后面自动接日期；留空则不显示
    widget: text
    layout_kinds: [poster_news]
    affects: [cover, video]
  - path: chrome.issue_label
    group: chrome
    label: 封面期号前缀
    help: 封面左下角文字，后面自动接「/ 月.日」；留空则不显示
    widget: text
    layout_kinds: [poster_news]
    affects: [cover]
  - path: typography.cover_font_id
    group: typography
    label: 封面大字字体
    help: 海报封面 3–4 行大字
    widget: font_id
    layout_kinds: [poster_news]
    affects: [cover]
  - path: typography.label_font_id
    group: typography
    label: 标签字体
    help: AI NEWS、日期、期号、来源标签等英文数字小字
    widget: font_id
    layout_kinds: [poster_news]
    affects: [cover, video]
  - path: typography.title_font_min_size
    group: typography
    label: 片内标题最小字号
    help: 片内标题按行宽从主标题字号向下缩，最小到此值
    widget: number
    min: 20
    max: 120
    layout_kinds: [poster_news]
    affects: [video]
  - path: layout.body_top_percent
    group: layout
    label: 正文顶边
    help: 下方居中正文上沿距画布顶部的百分比
    widget: percent
    min: 0
    max: 95
    layout_kinds: [poster_news]
    affects: [video]
  - path: layout.text_width_percent
    group: layout
    label: 文字区宽度
    help: 标题与正文可用宽度占画布宽度的百分比
    widget: percent
    min: 40
    max: 100
    layout_kinds: [poster_news]
    affects: [video]
  - path: video.long_image_scroll_ratio
    group: video
    label: 长图滚动阈值
    help: 图片高宽比不小于该值时，在媒体窗口内自上而下滚动
    widget: number
    min: 1
    max: 6
    layout_kinds: [poster_news]
    affects: [video]
```

- [ ] **Step 6: 运行测试**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_template.py tests/test_render_templates.py tests/test_render_template_schema.py -v`
Expected: 全部 PASS。若 `test_schema_covers_builtin_leaf_keys` 报 `schema missing paths`，按报出的路径补字段，不要删模板键。

---

### Task 2: 海报文案的归一化、回退与事实校验

**Files:**
- Create: `services/ingestion/poster_copy.py`
- Test: `tests/test_poster_copy.py`（新）

**Interfaces:**
- Produces（后续任务使用）：
  - `COPY_PROFILE = "poster_hype"`、`ROLES = ("hook", "subject", "number", "result")`、`EMPHASIS_ROLES = frozenset({"number", "result"})`
  - `template_uses_poster_copy(template: dict | None) -> bool`
  - `normalize_poster_copy(raw: dict | None) -> dict`，返回键：`cover_lines: list[{"text","role"}]`、`cover_emphasis: str`、`title_lines: list[str]`、`body_lines: list[str]`、`publish_caption: str`、`source_label: str`、`fallback: bool`
  - `poster_copy_complete(copy: dict) -> bool`
  - `fallback_poster_copy(draft: dict | None) -> dict`（`fallback=True`）
  - `resolve_poster_copy(draft: dict | None) -> dict`（渲染端唯一入口）
  - `check_poster_facts(copy: dict, source_text: str) -> {"passed": bool, "violations": list[str]}`

- [ ] **Step 1: 写失败测试**

`tests/test_poster_copy.py`：

```python
"""poster_copy: normalization, fallback, fact check."""
from __future__ import annotations

from services.ingestion.poster_copy import (
    check_poster_facts,
    fallback_poster_copy,
    normalize_poster_copy,
    poster_copy_complete,
    resolve_poster_copy,
    template_uses_poster_copy,
)

MODEL_COPY = {
    "cover_lines": [
        {"text": "国产AI扔出重磅炸弹！", "role": "hook"},
        {"text": "MiniMax祭出", "role": "subject"},
        {"text": "2.74万亿参数开源巨兽M4！", "role": "number"},
        {"text": "多项评测登顶开源第一！", "role": "result"},
    ],
    "cover_emphasis": "M4！",
    "title_lines": ["国产AI扔出重磅炸弹！", "MiniMax祭出2.74万亿参数开源巨兽M4！", "多项评测登顶开源第一"],
    "body_lines": ["国产AI再迎重大突破！", "拥有2.74万亿总参数"],
    "publish_caption": "开源大模型排行榜又刷新了！ #MiniMax",
    "source_label": "OFFICIAL · MiniMax",
}

BASE_DRAFT = {
    "main_line1": "MiniMax 发布 M4",
    "main_line2": "参数到了2.74万亿",
    "sub_title": "开源榜单再刷新",
    "sub_title2": "",
    "summary": "小牛说：MiniMax 发布开源模型 M4，总参数 2.74 万亿。多项评测领先，已适配国产芯片。",
    "highlight_keywords": ["2.74万亿", "国产芯片"],
}


def test_template_uses_poster_copy():
    assert template_uses_poster_copy({"copy_profile": "poster_hype"}) is True
    assert template_uses_poster_copy({"copy_profile": ""}) is False
    assert template_uses_poster_copy(None) is False


def test_normalize_keeps_model_copy():
    copy = normalize_poster_copy(MODEL_COPY)
    assert [line["role"] for line in copy["cover_lines"]] == ["hook", "subject", "number", "result"]
    assert copy["cover_emphasis"] == "M4！"
    assert copy["source_label"] == "OFFICIAL · MiniMax"
    assert copy["fallback"] is False
    assert poster_copy_complete(copy) is True


def test_normalize_fills_missing_roles_and_caps_lines():
    copy = normalize_poster_copy(
        {"cover_lines": ["一", {"text": "二", "role": "bogus"}, "三", "四", "五"], "title_lines": ["a"] * 6}
    )
    assert [line["role"] for line in copy["cover_lines"]] == ["hook", "subject", "number", "result"]
    assert len(copy["title_lines"]) == 4


def test_emphasis_must_sit_in_a_number_or_result_line():
    raw = dict(MODEL_COPY, cover_emphasis="MiniMax")
    assert normalize_poster_copy(raw)["cover_emphasis"] == ""


def test_body_lines_drop_prefix_and_split_long_lines():
    long_line = "MiniMax正式发布开源旗舰M4，拥有2.74万亿总参数，支持百万Token上下文及原生多模态能力"
    copy = normalize_poster_copy({"body_lines": ["小牛说：国产AI再迎重大突破！", long_line]})
    assert copy["body_lines"][0] == "国产AI再迎重大突破！"
    assert len(copy["body_lines"]) >= 3
    assert "".join(copy["body_lines"][1:]) == long_line


def test_fallback_builds_from_base_draft():
    copy = fallback_poster_copy(BASE_DRAFT)
    assert copy["fallback"] is True
    assert copy["title_lines"] == ["MiniMax 发布 M4", "参数到了2.74万亿", "开源榜单再刷新"]
    assert [line["role"] for line in copy["cover_lines"]] == ["hook", "subject", "number"]
    assert copy["body_lines"][0].startswith("MiniMax 发布开源模型 M4")
    assert not any(line.startswith("小牛说") for line in copy["body_lines"])
    assert copy["cover_emphasis"] == ""


def test_resolve_prefers_stored_complete_copy():
    draft = dict(BASE_DRAFT, poster_copy=MODEL_COPY)
    assert resolve_poster_copy(draft)["cover_emphasis"] == "M4！"
    draft_without = dict(BASE_DRAFT, poster_copy={"cover_lines": []})
    assert resolve_poster_copy(draft_without)["fallback"] is True


def test_fact_check_flags_numbers_missing_from_source():
    copy = normalize_poster_copy(MODEL_COPY)
    ok = check_poster_facts(copy, "MiniMax 发布 M4，总参数 2.74万亿。")
    assert ok["passed"] is True
    bad = check_poster_facts(copy, "MiniMax 发布 M4。")
    assert bad["passed"] is False
    assert "2.74" in bad["violations"]
```

- [ ] **Step 2: 运行确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_copy.py -v`
Expected: FAIL（`ModuleNotFoundError: services.ingestion.poster_copy`）。

- [ ] **Step 3: 实现**

`services/ingestion/poster_copy.py`：

```python
"""Copy for the poster_news template: normalization, fallback, and fact check."""
from __future__ import annotations

import re
from typing import Any

from services.copy_agent.fact_gate import fact_gate
from utils.title_units import han_equiv_len

COPY_PROFILE = "poster_hype"
ROLES = ("hook", "subject", "number", "result")
EMPHASIS_ROLES = frozenset({"number", "result"})
MAX_COVER_LINES = 4
MAX_TITLE_LINES = 4
MAX_BODY_LINES = 8
BODY_LINE_MAX_UNITS = 22.0
SOURCE_LABEL_MAX_CHARS = 28
SUMMARY_PREFIXES = ("小牛说：", "小牛说:")
_CLAUSE_SPLIT = re.compile(r"(?<=[，。！？；,!?;])")
_TRAILING_COMMA = "，,；;、"


def template_uses_poster_copy(template: dict[str, Any] | None) -> bool:
    return str((template or {}).get("copy_profile") or "").strip() == COPY_PROFILE


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _strip_summary_prefix(text: str) -> str:
    for prefix in SUMMARY_PREFIXES:
        if text.startswith(prefix):
            return text[len(prefix):].strip()
    return text


def _split_long_line(line: str, max_units: float) -> list[str]:
    if han_equiv_len(line) <= max_units:
        return [line]
    parts = [part.strip() for part in _CLAUSE_SPLIT.split(line) if part.strip()]
    if len(parts) <= 1:
        return [line]
    out: list[str] = []
    current = ""
    for part in parts:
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
            lines.append({"text": text, "role": role})
    lines = lines[:MAX_COVER_LINES]
    for index, line in enumerate(lines):
        if line["role"] not in ROLES:
            line["role"] = ROLES[index]
    return lines


def _text_lines(raw: Any, limit: int) -> list[str]:
    items = raw if isinstance(raw, list) else []
    return [text for text in (_clean(item) for item in items) if text][:limit]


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


def normalize_poster_copy(raw: dict[str, Any] | None) -> dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    cover = _cover_lines(data.get("cover_lines"))
    return {
        "cover_lines": cover,
        "cover_emphasis": _emphasis(data.get("cover_emphasis"), cover),
        "title_lines": _text_lines(data.get("title_lines"), MAX_TITLE_LINES),
        "body_lines": _body_lines(data.get("body_lines")),
        "publish_caption": _clean(data.get("publish_caption")),
        "source_label": _clean(data.get("source_label"))[:SOURCE_LABEL_MAX_CHARS],
        "fallback": bool(data.get("fallback", False)),
    }


def poster_copy_complete(copy: dict[str, Any]) -> bool:
    return bool(copy.get("cover_lines") and copy.get("title_lines") and copy.get("body_lines"))


def split_summary_lines(summary: str) -> list[str]:
    text = _strip_summary_prefix(_clean(summary))
    parts = [part.strip().rstrip(_TRAILING_COMMA) for part in _CLAUSE_SPLIT.split(text)]
    return [part for part in parts if part]


def fallback_poster_copy(draft: dict[str, Any] | None) -> dict[str, Any]:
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
    copy["fallback"] = True
    return copy


def resolve_poster_copy(draft: dict[str, Any] | None) -> dict[str, Any]:
    stored = (draft or {}).get("poster_copy")
    if isinstance(stored, dict):
        copy = normalize_poster_copy(stored)
        if poster_copy_complete(copy):
            return copy
    return fallback_poster_copy(draft)


def poster_copy_text(copy: dict[str, Any]) -> str:
    parts = [line["text"] for line in copy.get("cover_lines") or []]
    parts += list(copy.get("title_lines") or [])
    parts += list(copy.get("body_lines") or [])
    return "\n".join(parts)


def check_poster_facts(copy: dict[str, Any], source_text: str) -> dict[str, Any]:
    return fact_gate(poster_copy_text(copy), source_text)
```

- [ ] **Step 4: 运行测试**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_copy.py -v`
Expected: 全部 PASS。

---

### Task 3: 海报改写提示词与 LLM 调用

**Files:**
- Create: `config/poster_copy_prompts.yaml`
- Modify: `services/ingestion/poster_copy.py`（追加）
- Test: `tests/test_poster_copy.py`（追加）

**Interfaces:**
- Consumes: Task 2 的 `normalize_poster_copy`、`poster_copy_complete`、`check_poster_facts`、`fallback_poster_copy`。
- Produces: `generate_poster_copy(*, title: str, content: str, draft: dict, complete: Callable[[list[dict]], dict] | None = None, attempts: int = 2) -> dict`。成功时 `fallback=False`；失败时为 `fallback_poster_copy(draft)` 加 `fact_gate_violations: list[str]`。

- [ ] **Step 1: 写失败测试**

追加到 `tests/test_poster_copy.py`：

```python
from services.ingestion.poster_copy import build_poster_messages, generate_poster_copy

SOURCE_TITLE = "MiniMax 发布开源模型 M4"
SOURCE_BODY = "MiniMax 今日发布开源模型 M4，总参数 2.74万亿，多项评测开源第一。"


def test_build_messages_carries_rules_and_source():
    messages = build_poster_messages(title=SOURCE_TITLE, content=SOURCE_BODY, draft=BASE_DRAFT)
    assert messages[0]["role"] == "system"
    assert "cover_lines" in messages[1]["content"]
    assert SOURCE_BODY in messages[1]["content"]
    assert "MiniMax 发布 M4" in messages[1]["content"]


def test_generate_returns_model_copy_when_facts_pass():
    calls = []

    def complete(messages):
        calls.append(messages)
        return MODEL_COPY

    copy = generate_poster_copy(title=SOURCE_TITLE, content=SOURCE_BODY, draft=BASE_DRAFT, complete=complete)
    assert len(calls) == 1
    assert copy["fallback"] is False
    assert copy["cover_emphasis"] == "M4！"


def test_generate_retries_then_falls_back_on_fact_violation():
    invented = dict(MODEL_COPY, body_lines=["参数暴涨到99万亿"])
    calls = []

    def complete(messages):
        calls.append(1)
        return invented

    copy = generate_poster_copy(title=SOURCE_TITLE, content=SOURCE_BODY, draft=BASE_DRAFT, complete=complete)
    assert len(calls) == 2
    assert copy["fallback"] is True
    assert "99" in copy["fact_gate_violations"]


def test_generate_falls_back_when_call_raises():
    def complete(messages):
        raise RuntimeError("no key")

    copy = generate_poster_copy(title=SOURCE_TITLE, content=SOURCE_BODY, draft=BASE_DRAFT, complete=complete)
    assert copy["fallback"] is True
    assert copy["title_lines"][0] == "MiniMax 发布 M4"
```

- [ ] **Step 2: 运行确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_copy.py -v`
Expected: FAIL（`ImportError: cannot import name 'build_poster_messages'`）。

- [ ] **Step 3: 写提示词文件**

`config/poster_copy_prompts.yaml`：

```yaml
system_role: |
  你是 AI 科技快讯的海报文案编辑。你的文字会被做成一张高信息密度的竖版海报和一条 10 秒左右的快讯视频。
  你只输出 JSON，不输出任何解释。
instructions: |
  【任务】把下面的新闻改写成海报快讯文案。语气要有冲击力，但每个事实都必须出自原文。

  【封面 cover_lines】3–4 行，每行不超过 11 个汉字当量（英文字母和数字算半个），每行带 role：
  1. hook：定调钩子，情绪判断或新闻由头。例：「国产AI扔出重磅炸弹！」「干翻剪映！」「阿里新模型HappyWan上线！」
  2. subject：主体 + 强动词，句末不加标点，让人必须读下一行。例：「MiniMax祭出」「火山引擎被曝要求」
  3. number：具体数字 + 升格名词。例：「2.74万亿参数开源巨兽M4！」「20多家平台二选一！」
  4. result（可选）：结果、排名或价值。例：「多项评测登顶开源第一！」「零基础全自动出片！」
  cover_emphasis：从 number 或 result 行里挑一个最该被看见的词（2–5 个字，可带结尾的「！」），必须是那一行的原文片段。

  【片内标题 title_lines】3–4 行，每行不超过 18 个汉字当量。与封面是同一句话，但合并成长行，最后可加一句升华。
  例：["国产AI扔出重磅炸弹！", "MiniMax祭出2.74万亿参数开源巨兽M4！", "多项评测登顶开源第一", "国产算力再破天花板"]

  【正文 body_lines】7–8 行，每行 10–22 个汉字当量，不要以「小牛说：」开头。结构：
  开场判断句（带！）→ 谁发布了什么 → 两条关键数据或功能 → 转折词（「更重磅的是」「甚至」）单独成行或开头 → 意义升华，或用「网友：……？」收尾。

  【发布文案 publish_caption】60–140 字：趋势钩子！+ 主体与事件！+ 事实细节（数字、功能列举）+ 价值句！+ 3 个 #话题。

  【来源标签 source_label】不超过 28 个字符，英文大写前缀 + 来源，例：「OFFICIAL · MiniMax」「SOURCE · X」「SOURCE · 36Kr」。

  【写法】
  - 强动词：扔出、祭出、掀起、干翻、登顶、狙击、再破、炸场、被曝。
  - 名词升格：模型→巨兽/旗舰，发布→重磅炸弹，竞争→二选一/对线，门槛低→零基础。
  - 三选一叙事框架：国产崛起 / 巨头对线 / 零门槛人人可用。
  - 至少一个具体数字。

  【硬性约束】
  - 出现的每一个数字都必须能在原文里找到，不得换算、不得估算、不得编造。
  - 原文是传闻、爆料或未证实消息时，subject 或 number 行必须带「被曝」「网传」「曝」之一。
  - 「第一」「登顶」「最」只在原文有对应排名或评测依据时使用。
  - 不用 emoji，不放链接。

  【输出 JSON】
  {
    "cover_lines": [{"text": "...", "role": "hook"}, {"text": "...", "role": "subject"}, {"text": "...", "role": "number"}, {"text": "...", "role": "result"}],
    "cover_emphasis": "...",
    "title_lines": ["...", "...", "..."],
    "body_lines": ["...", "...", "...", "...", "...", "...", "..."],
    "publish_caption": "...",
    "source_label": "..."
  }
```

- [ ] **Step 4: 实现 LLM 调用**

在 `services/ingestion/poster_copy.py` 顶部 import 区改为：

```python
import os
import re
from typing import Any, Callable

import yaml
from loguru import logger

from services.copy_agent.fact_gate import fact_gate
from src.utils.config import Config
from utils.title_units import han_equiv_len

POSTER_PROMPTS_PATH = Config.ROOT_DIR / "config" / "poster_copy_prompts.yaml"
CompleteFn = Callable[[list[dict[str, str]]], dict[str, Any]]
```

在文件末尾追加：

```python
def load_poster_prompts() -> dict[str, str]:
    with open(POSTER_PROMPTS_PATH, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    return {
        "system_role": str(data.get("system_role") or "").strip(),
        "instructions": str(data.get("instructions") or "").strip(),
    }


def build_poster_messages(
    *,
    title: str,
    content: str,
    draft: dict[str, Any] | None,
    content_max_chars: int = 3000,
) -> list[dict[str, str]]:
    prompts = load_poster_prompts()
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
        temperature=0.9,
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
) -> dict[str, Any]:
    run = complete or _default_complete
    messages = build_poster_messages(title=title, content=content, draft=draft)
    source_text = f"{title}\n{content}"
    violations: list[str] = []
    for attempt in range(max(1, attempts)):
        try:
            raw = run(messages)
        except Exception as exc:
            logger.warning(f"poster copy call failed (attempt {attempt + 1}): {exc}")
            break
        copy = normalize_poster_copy(raw)
        if not poster_copy_complete(copy):
            logger.warning(f"poster copy incomplete (attempt {attempt + 1})")
            continue
        gate = check_poster_facts(copy, source_text)
        if gate["passed"]:
            copy["fallback"] = False
            return copy
        violations = list(gate["violations"])
        logger.warning(f"poster copy failed fact gate (attempt {attempt + 1}): {violations}")
    fallback = fallback_poster_copy(draft)
    fallback["fact_gate_violations"] = violations
    return fallback
```

- [ ] **Step 5: 运行测试**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_copy.py -v`
Expected: 全部 PASS。

---

### Task 4: 流水线追加海报改写

**Files:**
- Modify: `services/ingestion/media_pipeline.py`（import 区；新增 `_attach_poster_copy`；`run_media_pipeline` 中 `generate_content` 块之后）
- Test: `tests/test_poster_pipeline.py`（新）

**Interfaces:**
- Consumes: `generate_poster_copy`、`template_uses_poster_copy`（Task 2/3）。
- Produces: 使用 `tech_news_poster` 时，`article.video_draft_json` 含 `poster_copy`；`steps["poster_copy"]` 为 `{"fallback": bool, "violations": list}` 或 `{"skipped": True, "reused": True}` 或 `{"error": str}`。

- [ ] **Step 1: 写失败测试**

`tests/test_poster_pipeline.py`：

```python
"""media_pipeline attaches poster copy for poster templates."""
from __future__ import annotations

import json
from types import SimpleNamespace

from services.ingestion import media_pipeline


def _article():
    return SimpleNamespace(
        title="MiniMax 发布 M4",
        content_text="MiniMax 发布 M4，总参数 2.74万亿。",
        summary="",
        video_draft_json="{}",
    )


def test_attach_generates_and_persists(monkeypatch):
    seen = {}

    def fake_generate(*, title, content, draft):
        seen["title"] = title
        return {"cover_lines": [{"text": "x", "role": "hook"}], "fallback": False, "fact_gate_violations": []}

    monkeypatch.setattr(media_pipeline, "generate_poster_copy", fake_generate)
    article = _article()
    draft = {"main_line1": "MiniMax 发布 M4"}
    step = media_pipeline._attach_poster_copy(article, draft)
    assert seen["title"] == "MiniMax 发布 M4"
    assert step == {"fallback": False, "violations": []}
    assert json.loads(article.video_draft_json)["poster_copy"]["cover_lines"][0]["text"] == "x"


def test_attach_reuses_existing_model_copy(monkeypatch):
    def boom(**_):
        raise AssertionError("should not regenerate")

    monkeypatch.setattr(media_pipeline, "generate_poster_copy", boom)
    draft = {"poster_copy": {"cover_lines": [{"text": "x", "role": "hook"}], "fallback": False}}
    assert media_pipeline._attach_poster_copy(_article(), draft) == {"skipped": True, "reused": True}


def test_attach_regenerates_previous_fallback(monkeypatch):
    calls = []
    monkeypatch.setattr(
        media_pipeline,
        "generate_poster_copy",
        lambda **_: calls.append(1) or {"cover_lines": [], "fallback": True, "fact_gate_violations": ["9"]},
    )
    draft = {"poster_copy": {"cover_lines": [{"text": "x", "role": "hook"}], "fallback": True}}
    step = media_pipeline._attach_poster_copy(_article(), draft)
    assert calls == [1]
    assert step == {"fallback": True, "violations": ["9"]}
```

- [ ] **Step 2: 运行确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_pipeline.py -v`
Expected: FAIL（`AttributeError: module ... has no attribute 'generate_poster_copy'`）。

- [ ] **Step 3: 实现**

在 `services/ingestion/media_pipeline.py` import 区（`from services.ingestion.media_pipeline_trigger import load_media_pipeline_config` 之后）加：

```python
from services.ingestion.poster_copy import generate_poster_copy, template_uses_poster_copy
```

在 `resolve_cover_source` 函数定义之前加：

```python
def _attach_poster_copy(article: IngestedArticle, draft: dict[str, Any]) -> dict[str, Any]:
    existing = draft.get("poster_copy")
    if isinstance(existing, dict) and existing.get("cover_lines") and not existing.get("fallback"):
        return {"skipped": True, "reused": True}
    content_text = article.content_text or article.summary or ""
    poster = generate_poster_copy(title=article.title or "", content=content_text, draft=draft)
    draft["poster_copy"] = poster
    article.video_draft_json = json.dumps(draft, ensure_ascii=False)
    return {
        "fallback": bool(poster.get("fallback")),
        "violations": list(poster.get("fact_gate_violations") or []),
    }
```

在 `run_media_pipeline` 中，`generate_content` 的 `if cfg.get("generate_content", True): ... else: ...` 整块之后、`image_selection_ok = True` 之前插入：

```python
    if draft and template_uses_poster_copy(cfg.get("render_template")):
        try:
            steps["poster_copy"] = _attach_poster_copy(article, draft)
        except Exception as exc:
            logger.warning(f"media_pipeline poster_copy failed: {exc}")
            errors.append(f"poster_copy: {exc}")
            steps["poster_copy"] = {"error": str(exc)}
        else:
            _checkpoint(session)
```

- [ ] **Step 4: 运行测试**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_pipeline.py tests/test_media_pipeline.py tests/test_media_pipeline_playbook.py -v`
Expected: 全部 PASS（现有流水线测试使用默认模板，不触发海报改写）。

---

### Task 5: 海报封面（PIL）与封面分派

**Files:**
- Create: `services/ingestion/poster_render.py`
- Modify: `services/ingestion/cover_render_service.py:69`（chronicle 分支之前）
- Test: `tests/test_poster_render.py`（新）

**Interfaces:**
- Consumes: `resolve_poster_copy`、`EMPHASIS_ROLES`（Task 2）；`get_render_template("tech_news_poster")`（Task 1）。
- Produces（Task 6/7 使用）：
  - `CANVAS_W = 1080`、`CANVAS_H = 1440`、`NUMBER_RUN: re.Pattern`
  - `poster_palette(template) -> dict[str, tuple[int,int,int]]`
  - `poster_layout(template) -> dict[str, float]`
  - `canvas_size(template) -> tuple[int, int]`
  - `load_poster_font(font_id: str | None, role: str, size: int, *, legacy: str = "msyhbd") -> ImageFont.FreeTypeFont`
  - `text_width(font, text) -> int`
  - `fit_font(font_id, role, text, max_w, lo, hi, *, legacy="msyhbd") -> ImageFont.FreeTypeFont`
  - `render_poster_background(width, height, palette, *, strength=1.0) -> Image.Image`（RGBA）
  - `draw_badge(img, palette, typography, label, date_text) -> None`
  - `draw_runs(img, y, runs, font, center_x, *, shadow=False) -> tuple[int, int]`
  - `cover_line_runs(text, role, emphasis, palette) -> list[tuple[str, color | ("grad", c1, c2)]]`
  - `render_poster_cover_image(draft, image, template, *, date_text=None) -> Image.Image`（RGB）
  - `render_poster_cover(*, article_id, draft, image_path, template, output_dir=None) -> dict`（`layout_kind: "poster_news"`）

- [ ] **Step 1: 写失败测试**

`tests/test_poster_render.py`：

```python
"""poster_news PIL rendering."""
from __future__ import annotations

import pytest
from PIL import Image

from services.ingestion.poster_render import (
    NUMBER_RUN,
    cover_line_runs,
    poster_palette,
    render_poster_cover,
    render_poster_cover_image,
)
from services.ingestion.render_templates import get_render_template

POSTER_COPY = {
    "cover_lines": [
        {"text": "国产AI扔出重磅炸弹！", "role": "hook"},
        {"text": "MiniMax祭出", "role": "subject"},
        {"text": "2.74万亿参数开源巨兽M4！", "role": "number"},
        {"text": "多项评测登顶开源第一！", "role": "result"},
    ],
    "cover_emphasis": "M4！",
    "title_lines": ["国产AI扔出重磅炸弹！", "MiniMax祭出2.74万亿参数开源巨兽M4！", "多项评测登顶开源第一", "国产算力再破天花板"],
    "body_lines": ["国产AI再迎重大突破！", "拥有2.74万亿总参数、660亿激活参数", "更重磅的是", "M4已适配华为昇腾950DT"],
    "source_label": "OFFICIAL · MiniMax",
}
DRAFT = {"main_line1": "MiniMax 发布 M4", "summary": "小牛说：总参数 2.74 万亿。", "poster_copy": POSTER_COPY}


@pytest.fixture
def template():
    return get_render_template("tech_news_poster")


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    from src.utils.paths import get_data_dir

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path / "data"))
    get_data_dir.cache_clear()
    yield tmp_path / "data"
    get_data_dir.cache_clear()


@pytest.fixture
def hero(tmp_path):
    path = tmp_path / "hero.png"
    Image.new("RGB", (960, 540), (200, 60, 160)).save(path)
    return path


def test_palette_merges_template_over_defaults():
    palette = poster_palette({"palette": {"ice": "#000000"}})
    assert palette["ice"] == (0, 0, 0)
    assert palette["gold_a"] == (255, 222, 128)


def test_number_regex_skips_model_names():
    assert [m.group(0) for m in NUMBER_RUN.finditer("2.74万亿参数，M4，950DT，660亿，20多家")] == [
        "2.74万亿",
        "660亿",
        "20",
    ]


def test_cover_number_line_colors_digits_and_emphasis(template):
    palette = poster_palette(template)
    runs = cover_line_runs("2.74万亿参数开源巨兽M4！", "number", "M4！", palette)
    assert runs[0] == ("2.74万亿", palette["gold_a"])
    assert runs[1] == ("参数开源巨兽", palette["text"])
    assert runs[2] == ("M4！", ("grad", palette["ice"], palette["violet"]))


def test_cover_result_line_emphasis_is_gold(template):
    palette = poster_palette(template)
    runs = cover_line_runs("多项评测登顶开源第一！", "result", "开源第一！", palette)
    assert runs == [("多项评测登顶", palette["text"]), ("开源第一！", palette["gold_a"])]


def test_cover_subject_line_uses_dark_text(template):
    palette = poster_palette(template)
    assert cover_line_runs("MiniMax祭出", "subject", "", palette) == [("MiniMax祭出", (14, 16, 26))]


def test_cover_image_is_canvas_sized(template, hero):
    with Image.open(hero) as src:
        cover = render_poster_cover_image(DRAFT, src, template, date_text="2026.12.08")
    assert cover.size == (1080, 1440)
    assert cover.mode == "RGB"


def test_cover_without_poster_copy_uses_fallback(template, hero):
    draft = {"main_line1": "MiniMax 发布 M4", "main_line2": "参数2.74万亿", "summary": "小牛说：测试。"}
    with Image.open(hero) as src:
        assert render_poster_cover_image(draft, src, template).size == (1080, 1440)


def test_render_poster_cover_writes_jpeg(template, hero, data_dir):
    result = render_poster_cover(article_id="art1", draft=DRAFT, image_path=str(hero), template=template)
    assert result["success"] is True
    assert result["layout_kind"] == "poster_news"
    written = data_dir / "publish" / "covers" / "art1_cover.jpg"
    with Image.open(written) as img:
        assert img.size == (1080, 1440)


def test_render_poster_cover_missing_source(template, data_dir):
    result = render_poster_cover(article_id="a", draft=DRAFT, image_path="nope.png", template=template)
    assert result["success"] is False
    assert result["error"].startswith("cover_source_missing")


def test_cover_dispatch_routes_poster_news(template, hero, data_dir):
    from services.ingestion.cover_render_service import render_article_cover

    result = render_article_cover(article_id="art2", draft=DRAFT, image_path=str(hero), template=template)
    assert result["success"] is True
    assert result["layout_kind"] == "poster_news"
```

- [ ] **Step 2: 运行确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_render.py -v`
Expected: FAIL（`ModuleNotFoundError: services.ingestion.poster_render`）。

- [ ] **Step 3: 实现 `poster_render.py`（封面部分）**

`services/ingestion/poster_render.py`：

```python
"""poster_news template: PIL cover, body still, Remotion props, and Python video fallback."""
from __future__ import annotations

import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Union

from loguru import logger
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from services.ingestion.media_fonts import resolve_python_font_path
from services.ingestion.poster_copy import EMPHASIS_ROLES, resolve_poster_copy
from src.utils.paths import get_data_dir, path_relative_to_data, resolve_local_asset_path

CANVAS_W = 1080
CANVAS_H = 1440
DEFAULT_PALETTE: dict[str, str] = {
    "ink": "#060912",
    "blue_a": "#1E40FF",
    "blue_b": "#2E8CFF",
    "ice": "#5CE1FF",
    "violet": "#7C5CFF",
    "gold_a": "#FFDE80",
    "gold_b": "#EEB040",
    "title_gold": "#FFD166",
    "text": "#F0F4FA",
    "body_text": "#DEE6F2",
    "muted": "#8A98B0",
}
DEFAULT_LAYOUT: dict[str, float] = {
    "title_top_percent": 8.0,
    "card_top_percent": 33.0,
    "card_bottom_percent": 70.5,
    "card_left_percent": 4.0,
    "card_right_percent": 96.0,
    "body_top_percent": 72.5,
    "text_width_percent": 90.0,
}
DARK_TEXT = (14, 16, 26)
COVER_TITLE_TOP = 0.083
COVER_CARD_BOX = (0.05, 0.485, 0.95, 0.86)
GRID_STEP = 54
NUMBER_RUN = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?(?:万亿|亿|万|千|百|[TBMKG%倍])?(?![A-Za-z\d.])")

Color = tuple[int, int, int]
RunColor = Union[Color, tuple[str, Color, Color]]


def _rgb(value: Any, fallback: Color = (255, 255, 255)) -> Color:
    text = str(value or "").strip().lstrip("#")
    if len(text) != 6:
        return fallback
    try:
        return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
    except ValueError:
        return fallback


def poster_palette(template: dict[str, Any] | None) -> dict[str, Color]:
    merged = {**DEFAULT_PALETTE, **((template or {}).get("palette") or {})}
    return {key: _rgb(value, _rgb(DEFAULT_PALETTE.get(key))) for key, value in merged.items()}


def poster_layout(template: dict[str, Any] | None) -> dict[str, float]:
    raw = (template or {}).get("layout") or {}
    out = dict(DEFAULT_LAYOUT)
    for key in DEFAULT_LAYOUT:
        try:
            if raw.get(key) is not None:
                out[key] = float(raw[key])
        except (TypeError, ValueError):
            continue
    return out


def canvas_size(template: dict[str, Any] | None) -> tuple[int, int]:
    canvas = (template or {}).get("canvas") or {}
    return int(canvas.get("width") or CANVAS_W), int(canvas.get("height") or CANVAS_H)


def load_poster_font(
    font_id: str | None, role: str, size: int, *, legacy: str = "msyhbd"
) -> ImageFont.FreeTypeFont:
    from utils.video_utils import _load_title_font_truetype

    path = resolve_python_font_path(font_id, role=role) if font_id else None
    if path:
        try:
            font = ImageFont.truetype(path, size)
        except OSError:
            font = None
        if font is not None:
            try:
                font.set_variation_by_name("Bold")
            except Exception:
                pass
            return font
    return _load_title_font_truetype(legacy, size)


def text_width(font: ImageFont.ImageFont, text: str) -> int:
    left, _, right, _ = font.getbbox(text)
    return right - left


def fit_font(
    font_id: str | None, role: str, text: str, max_w: int, lo: int, hi: int, *, legacy: str = "msyhbd"
) -> ImageFont.FreeTypeFont:
    size = hi
    while size > lo:
        font = load_poster_font(font_id, role, size, legacy=legacy)
        if text_width(font, text) <= max_w:
            return font
        size -= 2
    return load_poster_font(font_id, role, lo, legacy=legacy)


def hgrad(size: tuple[int, int], c1: Color, c2: Color) -> Image.Image:
    width, height = max(1, size[0]), max(1, size[1])
    row = Image.new("RGB", (width, 1))
    pixels = row.load()
    for x in range(width):
        t = x / max(1, width - 1)
        pixels[x, 0] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    return row.resize((width, height))


def _glow_blob(canvas: Image.Image, center: tuple[int, int], radius: int, color: Color, alpha: int) -> None:
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    cx, cy = center
    ImageDraw.Draw(layer).ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(*color, alpha))
    canvas.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius * 0.55)))


def _light_sweeps(img: Image.Image, palette: dict[str, Color], s: float) -> None:
    width, height = img.size
    shapes = (
        (
            [(0, 150 * s), (230 * s, 0), (290 * s, 0), (0, 205 * s)],
            [(0, 232 * s), (330 * s, 0)],
        ),
        (
            [(width, height - 205 * s), (width - 290 * s, height), (width - 230 * s, height), (width, height - 150 * s)],
            [(width, height - 232 * s), (width - 330 * s, height)],
        ),
    )
    fill = hgrad((width, height), palette["blue_a"], palette["ice"]).convert("RGBA")
    for polygon, hair in shapes:
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).polygon(polygon, fill=255)
        band = Image.new("RGBA", img.size, (0, 0, 0, 0))
        band.paste(fill, (0, 0), mask)
        img.alpha_composite(band.filter(ImageFilter.GaussianBlur(28 * s)))
        img.alpha_composite(band)
        ImageDraw.Draw(img).line(hair, fill=(220, 240, 255, 170), width=max(1, int(2 * s)))


@lru_cache(maxsize=8)
def _background(width: int, height: int, palette_items: tuple, strength: float) -> Image.Image:
    palette = dict(palette_items)
    s = width / CANVAS_W
    img = Image.new("RGBA", (width, height), (*palette["ink"], 255))
    _glow_blob(img, (int(width * 0.85), int(height * 0.88)), int(420 * s), palette["blue_a"], int(120 * strength))
    _glow_blob(img, (int(width * 0.08), int(height * 0.05)), int(360 * s), palette["violet"], int(70 * strength))
    grid = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(grid)
    step = max(8, int(GRID_STEP * s))
    for x in range(0, width, step):
        draw.line((x, 0, x, height), fill=(120, 160, 255, 14))
    for y in range(0, height, step):
        draw.line((0, y, width, y), fill=(120, 160, 255, 14))
    dot = 1.5 * s
    for x in range(0, width, step):
        for y in range(0, height, step):
            draw.ellipse((x - dot, y - dot, x + dot, y + dot), fill=(150, 190, 255, 40))
    img.alpha_composite(grid)
    _light_sweeps(img, palette, s)
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).ellipse((-width * 0.25, -height * 0.15, width * 1.25, height * 1.15), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(160 * s))
    shade = Image.new("RGBA", (width, height), (0, 0, 0, 150))
    shade.putalpha(ImageChops.invert(mask).point(lambda v: int(v * 0.6)))
    img.alpha_composite(shade)
    return img


def render_poster_background(
    width: int, height: int, palette: dict[str, Color], *, strength: float = 1.0
) -> Image.Image:
    return _background(width, height, tuple(sorted(palette.items())), float(strength)).copy()


def draw_badge(
    img: Image.Image, palette: dict[str, Color], typography: dict[str, Any], label: str, date_text: str
) -> None:
    s = img.width / CANVAS_W
    font = load_poster_font(typography.get("label_font_id"), "subtitle", int(30 * s))
    small = load_poster_font(typography.get("label_font_id"), "subtitle", int(22 * s))
    draw = ImageDraw.Draw(img)
    square, inner, gap = int(12 * s), int(12 * s), int(18 * s)
    label_w, date_w = text_width(font, label), text_width(small, date_text)
    total = square + inner + label_w + gap * 2 + int(2 * s) + date_w
    x, y = (img.width - total) // 2, int(44 * s)
    draw.rectangle((x, y + int(8 * s), x + square, y + int(8 * s) + square), fill=palette["ice"])
    x += square + inner
    draw.text((x, y), label, font=font, fill=palette["text"])
    x += label_w + gap
    draw.line((x, y + int(6 * s), x, y + int(30 * s)), fill=palette["muted"], width=max(1, int(2 * s)))
    x += gap
    draw.text((x, y + int(5 * s)), date_text, font=small, fill=palette["muted"])


def _gradient_text(img: Image.Image, xy: tuple[int, int], text: str, font, c1: Color, c2: Color) -> None:
    left, top, right, bottom = font.getbbox(text)
    width, height = right - left + 4, bottom - top + 4
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).text((-left + 2, -top + 2), text, font=font, fill=255)
    fill = hgrad((width, height), c1, c2).convert("RGBA")
    fill.putalpha(mask)
    x, y = xy
    origin = (int(x + left - 2), int(y + top - 2))
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    glow.paste(fill, origin, fill)
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(14)))
    img.alpha_composite(fill, origin)


def _parallelogram(img: Image.Image, box: tuple[int, int, int, int], c1: Color, c2: Color, slant: int) -> None:
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).polygon([(slant, 0), (width, 0), (width - slant, height), (0, height)], fill=255)
    fill = hgrad((width, height), c1, c2).convert("RGBA")
    ImageDraw.Draw(fill).line((slant, 1, width, 1), fill=(255, 255, 255, 150), width=2)
    fill.putalpha(mask)
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    shadow.paste((*c2, 120), (x0, y0 + 8), mask)
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))
    img.alpha_composite(fill, (x0, y0))


def draw_runs(
    img: Image.Image,
    y: int,
    runs: list[tuple[str, RunColor]],
    font,
    center_x: int,
    *,
    shadow: bool = False,
) -> tuple[int, int]:
    total = sum(text_width(font, text) for text, _ in runs)
    x0 = center_x - total // 2
    x = x0
    draw = ImageDraw.Draw(img)
    for text, color in runs:
        if isinstance(color, tuple) and color and color[0] == "grad":
            _gradient_text(img, (x, y), text, font, color[1], color[2])
        else:
            if shadow:
                layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
                ImageDraw.Draw(layer).text((x, y + 6), text, font=font, fill=(0, 0, 0, 200))
                img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(10)))
            draw.text((x, y), text, font=font, fill=color)
        x += text_width(font, text)
    return x0, total


def _split_numbers(text: str, base: Color, highlight: Color) -> list[tuple[str, RunColor]]:
    runs: list[tuple[str, RunColor]] = []
    pos = 0
    for match in NUMBER_RUN.finditer(text):
        if match.start() > pos:
            runs.append((text[pos:match.start()], base))
        runs.append((match.group(0), highlight))
        pos = match.end()
    if pos < len(text):
        runs.append((text[pos:], base))
    return runs


def cover_line_runs(
    text: str, role: str, emphasis: str, palette: dict[str, Color]
) -> list[tuple[str, RunColor]]:
    base = DARK_TEXT if role == "subject" else palette["text"]
    segments: list[tuple[str, bool]] = [(text, False)]
    if emphasis and role in EMPHASIS_ROLES and emphasis in text:
        head, tail = text.split(emphasis, 1)
        segments = [(head, False), (emphasis, True), (tail, False)]
    runs: list[tuple[str, RunColor]] = []
    for segment, is_emphasis in segments:
        if not segment:
            continue
        if is_emphasis:
            color: RunColor = (
                ("grad", palette["ice"], palette["violet"]) if role == "number" else palette["gold_a"]
            )
            runs.append((segment, color))
        elif role == "number":
            runs.extend(_split_numbers(segment, base, palette["gold_a"]))
        else:
            runs.append((segment, base))
    return runs


def _emphasis_underline(
    img: Image.Image, font, text: str, emphasis: str, x0: int, y: int, palette: dict[str, Color]
) -> None:
    s = img.width / CANVAS_W
    word = emphasis.rstrip("！!")
    if not word:
        return
    start = x0 + text_width(font, text[: text.index(emphasis)]) + int(4 * s)
    width = max(1, text_width(font, word))
    bar = hgrad((width, max(2, int(6 * s))), palette["ice"], palette["violet"]).convert("RGBA")
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    glow.alpha_composite(bar, (start, y))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(8)))
    img.alpha_composite(bar, (start, y))


def _draw_card(
    img: Image.Image,
    box: tuple[int, int, int, int],
    content: Image.Image,
    palette: dict[str, Color],
    label: str,
    label_font,
) -> None:
    s = img.width / CANVAS_W
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    radius = int(26 * s)
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle(box, radius, outline=(*palette["blue_b"], 220), width=max(2, int(10 * s)))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(22 * s)))
    panel = Image.new("RGBA", (width, height), (10, 16, 32, 255))
    source = content.convert("RGBA")
    inset = int(24 * s)
    scale = min((width - inset) / source.width, (height - inset) / source.height)
    fitted = source.resize(
        (max(1, int(source.width * scale)), max(1, int(source.height * scale))), Image.Resampling.LANCZOS
    )
    panel.alpha_composite(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius, fill=255)
    panel.putalpha(mask)
    img.alpha_composite(panel, (x0, y0))
    ring = Image.new("L", (width, height), 0)
    ImageDraw.Draw(ring).rounded_rectangle(
        (0, 0, width - 1, height - 1), radius, outline=255, width=max(1, int(3 * s))
    )
    border = hgrad((width, height), palette["ice"], palette["violet"]).convert("RGBA")
    border.putalpha(ring)
    img.alpha_composite(border, (x0, y0))
    if not label:
        return
    label_w = text_width(label_font, label)
    chip = (x0 + int(22 * s), y0 - int(16 * s), x0 + int(22 * s) + label_w + int(28 * s), y0 + int(18 * s))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(chip, int(17 * s), fill=(8, 12, 24, 255), outline=(*palette["ice"], 255), width=max(1, int(2 * s)))
    draw.text((chip[0] + int(14 * s), chip[1] + int(5 * s)), label, font=label_font, fill=palette["ice"])


def _today() -> str:
    return datetime.now().strftime("%Y.%m.%d")


def render_poster_cover_image(
    draft: dict[str, Any] | None,
    image: Image.Image,
    template: dict[str, Any],
    *,
    date_text: str | None = None,
) -> Image.Image:
    width, height = canvas_size(template)
    s = width / CANVAS_W
    palette = poster_palette(template)
    typography = template.get("typography") or {}
    chrome = template.get("chrome") or {}
    copy = resolve_poster_copy(draft)
    date_text = date_text or _today()
    img = render_poster_background(width, height, palette, strength=1.0)
    if chrome.get("badge"):
        draw_badge(img, palette, typography, str(chrome["badge"]), date_text)

    center_x = width // 2
    max_w = int(width * 0.88)
    cover_font_id = typography.get("cover_font_id")
    emphasis = copy["cover_emphasis"]
    y = int(height * COVER_TITLE_TOP)
    for line in copy["cover_lines"]:
        role, text = line["role"], line["text"]
        hi = int((84 if role == "result" else 112) * s)
        limit = int(max_w * (0.86 if role == "result" else 1.0))
        font = fit_font(cover_font_id, "title", text, limit, int(64 * s), hi)
        line_h = font.size
        runs = cover_line_runs(text, role, emphasis, palette)
        if role in ("subject", "result"):
            colors = (palette["gold_a"], palette["gold_b"]) if role == "subject" else (palette["blue_a"], palette["blue_b"])
            text_w, pad = text_width(font, text), int(46 * s)
            box = (center_x - text_w // 2 - pad, y - int(8 * s), center_x + text_w // 2 + pad, y + line_h + int(14 * s))
            _parallelogram(img, box, colors[0], colors[1], slant=int(22 * s))
            draw_runs(img, y - int(6 * s), runs, font, center_x)
            y += line_h + int(44 * s)
            continue
        x0, _ = draw_runs(img, y, runs, font, center_x, shadow=True)
        if role == "number" and emphasis and emphasis in text:
            _emphasis_underline(img, font, text, emphasis, x0, y + line_h + int(18 * s), palette)
        y += line_h + int(34 * s)

    label_font = load_poster_font(typography.get("label_font_id"), "subtitle", int(22 * s))
    card = tuple(int(value * total) for value, total in zip(COVER_CARD_BOX, (width, height, width, height)))
    _draw_card(img, card, image, palette, copy["source_label"] or "SOURCE", label_font)
    issue = str(chrome.get("issue_label") or "").strip()
    if issue:
        small = load_poster_font(typography.get("label_font_id"), "subtitle", int(20 * s))
        ImageDraw.Draw(img).text(
            (int(60 * s), height - int(56 * s)), f"{issue}  /  {date_text[5:]}", font=small, fill=palette["muted"]
        )
    return img.convert("RGB")


def _data_rel(path: Path) -> str:
    return path_relative_to_data(path)


def render_poster_cover(
    *,
    article_id: str,
    draft: dict[str, Any] | None,
    image_path: str,
    template: dict[str, Any],
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    asset = resolve_local_asset_path(image_path)
    if asset is None or not asset.is_file():
        return {"success": False, "error": f"cover_source_missing: {image_path}"}
    with Image.open(asset) as source:
        cover = render_poster_cover_image(draft, source.convert("RGB"), template)
    out_dir = Path(output_dir) if output_dir else get_data_dir() / "publish" / "covers"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{article_id}_cover.jpg"
    cover.save(out_path, format="JPEG", quality=92)
    rel = _data_rel(out_path)
    logger.info(f"Poster cover rendered for {article_id}: {rel}")
    return {
        "success": True,
        "cover_path": rel,
        "source_image": image_path,
        "width": cover.width,
        "height": cover.height,
        "layout_kind": "poster_news",
    }
```

- [ ] **Step 4: 封面分派**

`services/ingestion/cover_render_service.py` 中，在 `if (template or {}).get("layout_kind") == "chronicle_frame":` 之前插入：

```python
    if (template or {}).get("layout_kind") == "poster_news":
        from services.ingestion.poster_render import render_poster_cover

        return render_poster_cover(
            article_id=article_id,
            draft=draft,
            image_path=image_path,
            template=template or {},
        )
```

- [ ] **Step 5: 运行测试**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_render.py -v`
Expected: 全部 PASS。

- [ ] **Step 6: 目视检查**

Run:

```powershell
.\venv\Scripts\python.exe -c "from PIL import Image; from services.ingestion.render_templates import get_render_template as g; from services.ingestion.poster_render import render_poster_cover_image as r; import tests.test_poster_render as t; r(t.DRAFT, Image.open('docs/superpowers/specs/assets/2026-12-08-tech-news-poster/ref-minimax-cover.png').crop((62,640,1020,1150)), g('tech_news_poster'), date_text='2026.12.08').save('agent-tools/poster_mock/task5-cover.png')"
```

Expected: `agent-tools/poster_mock/task5-cover.png` 与 `docs/superpowers/specs/assets/2026-12-08-tech-news-poster/mock-cover.png` 版式一致（4 行标题、金条、蓝条、M4 渐变加下划线、玻璃卡片、顶部 AI NEWS 标签、左下期号 `TECH BRIEF  /  12.08`）。

---

### Task 6: 正文静帧、Remotion props 与 Python 兜底视频

**Files:**
- Modify: `services/ingestion/poster_render.py`（追加）
- Modify: `services/ingestion/video_render_service.py`（chronicle 的 Python 分支之前）
- Test: `tests/test_poster_render.py`（追加）

**Interfaces:**
- Consumes: Task 5 的全部工具函数。
- Produces（Task 7 使用）：
  - `title_line_specs(copy: dict, template: dict) -> list[{"text": str, "tone": "gold"|"plain", "fontSize": int}]`（`fontSize` 已是画布实际像素，Python 与 TSX 都直接使用，不再乘缩放）
  - `body_line_runs(line: str) -> list[{"text": str, "tone": "plain"|"number"|"turn"}]`
  - `order_poster_clips(paths: list[str], durations: list[float]) -> tuple[list[str], list[float]]`（视频放最后，其余保持顺序）
  - `render_poster_body_frame(draft, image, template, *, date_text=None, scroll=0.0) -> Image.Image`
  - `build_poster_video_props(*, article_id, draft, image_paths, durations, bgm_path, template, stage: Callable[[str, int], str], date_text=None) -> dict`，键：`articleId`、`titleLines`、`bodyLines`、`sourceLabel`、`dateText`、`images[{path, duration, aspect, isVideo}]`、`audioPath`、`longImageRatio`、`template`
  - `render_poster_video(*, article_id, draft, image_paths, bgm_path, template, durations) -> dict`（`video_path` 形如 `/data/videos/<id>_poster.mp4`）

- [ ] **Step 1: 写失败测试**

追加到 `tests/test_poster_render.py`：

```python
from services.ingestion.poster_render import (
    body_line_runs,
    build_poster_video_props,
    order_poster_clips,
    render_poster_body_frame,
    render_poster_video,
    title_line_specs,
)
from services.ingestion.poster_copy import resolve_poster_copy


def test_title_specs_color_first_lines_gold(template):
    four = title_line_specs(resolve_poster_copy(DRAFT), template)
    assert [spec["tone"] for spec in four] == ["gold", "gold", "plain", "plain"]
    assert all(40 <= spec["fontSize"] <= 50 for spec in four)
    three = dict(POSTER_COPY, title_lines=POSTER_COPY["title_lines"][:3])
    tones = [spec["tone"] for spec in title_line_specs(resolve_poster_copy({"poster_copy": three}), template)]
    assert tones == ["gold", "plain", "plain"]


def test_body_runs_mark_numbers_and_turn_lines():
    assert body_line_runs("更重磅的是") == [{"text": "更重磅的是", "tone": "turn"}]
    assert body_line_runs("拥有2.74万亿总参数") == [
        {"text": "拥有", "tone": "plain"},
        {"text": "2.74万亿", "tone": "number"},
        {"text": "总参数", "tone": "plain"},
    ]


def test_order_puts_videos_last():
    paths, durations = order_poster_clips(["a.mp4", "b.png", "c.jpg", "d.webm"], [1.0, 2.0, 3.0, 4.0])
    assert paths == ["b.png", "c.jpg", "a.mp4", "d.webm"]
    assert durations == [2.0, 3.0, 1.0, 4.0]


def test_body_frame_is_canvas_sized(template, hero):
    with Image.open(hero) as src:
        frame = render_poster_body_frame(DRAFT, src, template, date_text="2026.12.08")
    assert frame.size == (1080, 1440)


def test_long_image_scrolls(template, tmp_path):
    tall = Image.new("RGB", (600, 2400), (0, 0, 0))
    tall.paste((255, 0, 0), (0, 0, 600, 300))
    tall.paste((0, 0, 255), (0, 2100, 600, 2400))
    top = render_poster_body_frame(DRAFT, tall, template, scroll=0.0)
    bottom = render_poster_body_frame(DRAFT, tall, template, scroll=1.0)
    probe = (540, int(1440 * 0.34))
    assert top.getpixel(probe)[0] > 200
    assert bottom.getpixel(probe)[0] < 50


def test_build_props_shapes(template, hero):
    props = build_poster_video_props(
        article_id="a1",
        draft=DRAFT,
        image_paths=["clip.mp4", str(hero)],
        durations=[2.0, 3.0],
        bgm_path="static/music/x.mp3",
        template=template,
        stage=lambda path, index: f"staged/{index}",
        date_text="2026.12.08",
    )
    assert [img["isVideo"] for img in props["images"]] == [False, True]
    assert props["images"][0] == {"path": "staged/0", "duration": 3.0, "aspect": 0.5625, "isVideo": False}
    assert props["audioPath"] == "staged/99"
    assert props["titleLines"][0]["tone"] == "gold"
    assert props["bodyLines"][2] == [{"text": "更重磅的是", "tone": "turn"}]
    assert props["sourceLabel"] == "OFFICIAL · MiniMax"
    assert props["longImageRatio"] == 1.6
    assert props["template"]["layout_kind"] == "poster_news"


def test_python_fallback_writes_video(template, hero, data_dir):
    result = render_poster_video(
        article_id="vid1",
        draft=DRAFT,
        image_paths=[str(hero), str(hero)],
        bgm_path="",
        template=template,
        durations=[0.5, 0.5],
    )
    assert result["success"] is True
    assert result["video_path"].endswith("vid1_poster.mp4")
    assert (data_dir / "videos" / "vid1_poster.mp4").is_file()


def test_video_dispatch_routes_poster_news(template, hero, data_dir, monkeypatch):
    from services.ingestion import video_render_service

    captured = {}

    def fake(**kwargs):
        captured.update(kwargs)
        return {"success": True, "video_path": "/data/videos/x_poster.mp4", "duration": 8.0}

    monkeypatch.setattr("services.ingestion.poster_render.render_poster_video", fake)
    result = video_render_service.render_ingested_video(
        article_id="x",
        draft=DRAFT,
        image_paths=[str(hero)],
        bgm_path="",
        template=template,
        renderer="python",
    )
    assert result["success"] is True
    assert result["renderer"] == "python"
    assert captured["durations"] == [8.0]
```

- [ ] **Step 2: 运行确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_render.py -v`
Expected: FAIL（`ImportError: cannot import name 'body_line_runs'`）。

- [ ] **Step 3: 实现（追加到 `poster_render.py` 末尾）**

文件顶部 import 区补一行：

```python
from typing import Any, Callable, Union
```

（替换原来的 `from typing import Any, Union`），并补：

```python
from utils.title_units import han_equiv_len
```

追加：

```python
TITLE_LINE_STEP = 74
BODY_LINE_STEP = 46
LONG_IMAGE_RATIO = 1.6
TURN_PREFIXES = ("更重磅的是", "更关键的是", "更重要的是", "甚至", "但", "不过", "网友：")
WINDOW_FILL = (8, 12, 22)
WINDOW_BORDER = (60, 90, 150)
VIDEO_SUFFIXES = (".mp4", ".webm", ".mov")


def _is_video(path: str) -> bool:
    return str(path or "").lower().endswith(VIDEO_SUFFIXES)


def order_poster_clips(paths: list[str], durations: list[float]) -> tuple[list[str], list[float]]:
    pairs = sorted(zip(paths, durations), key=lambda pair: 1 if _is_video(pair[0]) else 0)
    return [path for path, _ in pairs], [float(duration) for _, duration in pairs]


def title_line_specs(copy: dict[str, Any], template: dict[str, Any]) -> list[dict[str, Any]]:
    width, _ = canvas_size(template)
    typography = template.get("typography") or {}
    lines = list(copy.get("title_lines") or [])
    gold_count = 2 if len(lines) >= 4 else 1
    hi = int(typography.get("title_font_size") or 50)
    lo = int(typography.get("title_font_min_size") or 40)
    max_w = int(width * poster_layout(template)["text_width_percent"] / 100)
    specs = []
    for index, text in enumerate(lines):
        font = fit_font(typography.get("title_font_id"), "title", text, max_w, lo, hi)
        specs.append({"text": text, "tone": "gold" if index < gold_count else "plain", "fontSize": int(font.size)})
    return specs


def body_line_runs(line: str) -> list[dict[str, str]]:
    if han_equiv_len(line) <= 8 and line.startswith(TURN_PREFIXES):
        return [{"text": line, "tone": "turn"}]
    runs: list[dict[str, str]] = []
    pos = 0
    for match in NUMBER_RUN.finditer(line):
        if match.start() > pos:
            runs.append({"text": line[pos:match.start()], "tone": "plain"})
        runs.append({"text": match.group(0), "tone": "number"})
        pos = match.end()
    if pos < len(line):
        runs.append({"text": line[pos:], "tone": "plain"})
    return runs


def _tone_color(tone: str, palette: dict[str, Color], *, title: bool) -> Color:
    if tone in ("gold", "turn"):
        return palette["title_gold"]
    if tone == "number":
        return palette["ice"]
    return palette["text"] if title else palette["body_text"]


def _window_box(template: dict[str, Any]) -> tuple[int, int, int, int]:
    width, height = canvas_size(template)
    layout = poster_layout(template)
    return (
        int(width * layout["card_left_percent"] / 100),
        int(height * layout["card_top_percent"] / 100),
        int(width * layout["card_right_percent"] / 100),
        int(height * layout["card_bottom_percent"] / 100),
    )


def _long_ratio(template: dict[str, Any]) -> float:
    try:
        return float(((template.get("video") or {}).get("long_image_scroll_ratio")) or LONG_IMAGE_RATIO)
    except (TypeError, ValueError):
        return LONG_IMAGE_RATIO


def _draw_window(
    img: Image.Image,
    box: tuple[int, int, int, int],
    content: Image.Image,
    palette: dict[str, Color],
    *,
    scroll: float,
    long_ratio: float,
) -> None:
    s = img.width / CANVAS_W
    x0, y0, x1, y1 = box
    width, height = x1 - x0, y1 - y0
    panel = Image.new("RGBA", (width, height), (*WINDOW_FILL, 255))
    source = content.convert("RGBA")
    if source.height / max(1, source.width) >= long_ratio:
        tall_h = max(height, int(source.height * width / source.width))
        tall = source.resize((width, tall_h), Image.Resampling.LANCZOS)
        top = int((tall_h - height) * min(1.0, max(0.0, scroll)))
        panel.alpha_composite(tall.crop((0, top, width, top + height)))
    else:
        scale = min(width / source.width, height / source.height)
        fitted = source.resize(
            (max(1, int(source.width * scale)), max(1, int(source.height * scale))), Image.Resampling.LANCZOS
        )
        panel.alpha_composite(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
    img.alpha_composite(panel, (x0, y0))
    draw = ImageDraw.Draw(img)
    draw.rectangle(box, outline=(*WINDOW_BORDER, 255), width=1)
    length, thick = int(36 * s), max(1, int(4 * s))
    for px, py, dx, dy in ((x0, y0, 1, 1), (x1, y1, -1, -1)):
        draw.line((px, py, px + length * dx, py), fill=palette["ice"], width=thick)
        draw.line((px, py, px, py + length * dy), fill=palette["ice"], width=thick)


def render_poster_body_frame(
    draft: dict[str, Any] | None,
    image: Image.Image,
    template: dict[str, Any],
    *,
    date_text: str | None = None,
    scroll: float = 0.0,
) -> Image.Image:
    width, height = canvas_size(template)
    s = width / CANVAS_W
    palette = poster_palette(template)
    layout = poster_layout(template)
    typography = template.get("typography") or {}
    chrome = template.get("chrome") or {}
    copy = resolve_poster_copy(draft)
    img = render_poster_background(width, height, palette, strength=0.5)
    if chrome.get("badge"):
        draw_badge(img, palette, typography, str(chrome["badge"]), date_text or _today())

    center_x = width // 2
    y = int(height * layout["title_top_percent"] / 100)
    for spec in title_line_specs(copy, template):
        font = load_poster_font(typography.get("title_font_id"), "title", int(spec["fontSize"]))
        draw_runs(img, y, [(spec["text"], _tone_color(spec["tone"], palette, title=True))], font, center_x)
        y += int(TITLE_LINE_STEP * s)

    box = _window_box(template)
    _draw_window(img, box, image, palette, scroll=scroll, long_ratio=_long_ratio(template))
    label = copy["source_label"]
    if label:
        label_font = load_poster_font(typography.get("label_font_id"), "subtitle", int(20 * s))
        ImageDraw.Draw(img).text(
            (box[2] - text_width(label_font, label) - int(6 * s), box[1] - int(30 * s)),
            label,
            font=label_font,
            fill=palette["muted"],
        )

    body_font = load_poster_font(
        typography.get("summary_font_id"), "summary", int(int(typography.get("summary_font_size") or 30) * s), legacy="msyh"
    )
    y = int(height * layout["body_top_percent"] / 100)
    for line in copy["body_lines"]:
        runs = [(run["text"], _tone_color(run["tone"], palette, title=False)) for run in body_line_runs(line)]
        draw_runs(img, y, runs, body_font, center_x)
        y += int(BODY_LINE_STEP * s)
    return img.convert("RGB")


def _image_aspect(path: str) -> float:
    if _is_video(path):
        return 0.0
    asset = resolve_local_asset_path(path)
    if asset is None or not asset.is_file():
        return 0.0
    try:
        with Image.open(asset) as img:
            return round(img.height / max(1, img.width), 4)
    except OSError:
        return 0.0


def build_poster_video_props(
    *,
    article_id: str,
    draft: dict[str, Any] | None,
    image_paths: list[str],
    durations: list[float],
    bgm_path: str,
    template: dict[str, Any],
    stage: Callable[[str, int], str],
    date_text: str | None = None,
) -> dict[str, Any]:
    copy = resolve_poster_copy(draft)
    paths, ordered = order_poster_clips(list(image_paths), list(durations))
    images = [
        {"path": stage(path, index), "duration": duration, "aspect": _image_aspect(path), "isVideo": _is_video(path)}
        for index, (path, duration) in enumerate(zip(paths, ordered))
    ]
    return {
        "articleId": article_id,
        "titleLines": title_line_specs(copy, template),
        "bodyLines": [body_line_runs(line) for line in copy["body_lines"]],
        "sourceLabel": copy["source_label"],
        "dateText": date_text or _today(),
        "images": images,
        "audioPath": stage(bgm_path, 99) if bgm_path else "",
        "longImageRatio": _long_ratio(template),
        "template": template,
    }


def render_poster_video(
    *,
    article_id: str,
    draft: dict[str, Any] | None,
    image_paths: list[str],
    bgm_path: str,
    template: dict[str, Any],
    durations: list[float],
) -> dict[str, Any]:
    import numpy as np
    from moviepy import AudioFileClip, ImageClip, concatenate_videoclips

    from services.ingestion.cover_video_utils import fit_audio_clip_to_duration
    from src.utils.paths import to_data_url_path, use_writable_workdir

    fps = int((template.get("canvas") or {}).get("fps") or 30)
    date_text = _today()
    paths, ordered = order_poster_clips(list(image_paths), list(durations))
    clips = []
    for path, duration in zip(paths, ordered):
        if _is_video(path):
            continue
        asset = resolve_local_asset_path(path)
        if asset is None or not asset.is_file():
            continue
        with Image.open(asset) as source:
            frame = render_poster_body_frame(draft, source.convert("RGB"), template, date_text=date_text)
        clips.append(ImageClip(np.asarray(frame)).with_duration(float(duration)))
    if not clips:
        return {"success": False, "error": "insufficient_images"}
    video = concatenate_videoclips(clips, method="compose").with_fps(fps)
    audio_file = resolve_local_asset_path(bgm_path) if bgm_path else None
    if audio_file is not None and audio_file.is_file():
        audio = AudioFileClip(str(audio_file))
        video = video.with_audio(fit_audio_clip_to_duration(audio, float(video.duration)))
    out_dir = get_data_dir() / "videos"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{article_id}_poster.mp4"
    with use_writable_workdir("videos"):
        video.write_videofile(str(out_path), fps=fps, codec="libx264", audio_codec="aac", logger=None)
    duration = float(video.duration)
    try:
        video.close()
    except Exception:
        pass
    return {"success": True, "video_path": to_data_url_path(_data_rel(out_path)), "duration": duration}
```

- [ ] **Step 4: Python 视频分派**

`services/ingestion/video_render_service.py` 中，在 `if (template or {}).get("layout_kind") == "chronicle_frame":`（Python 分支那一处）之前插入：

```python
    if (template or {}).get("layout_kind") == "poster_news":
        from services.ingestion import poster_render

        result = poster_render.render_poster_video(
            article_id=article_id,
            draft=draft,
            image_paths=image_paths,
            bgm_path=bgm_path,
            template=template or {},
            durations=durations,
        )
        return _attach_renderer_meta(result, renderer="python", fallback_from=fallback_from)
```

（用模块属性调用 `poster_render.render_poster_video`，测试里的 monkeypatch 才能生效。）

- [ ] **Step 5: 运行测试**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_render.py tests/test_render_template_preview.py -v`
Expected: 全部 PASS。`test_video_dispatch_routes_poster_news` 中 `durations == [8.0]` 来自 `min_duration_sec: 8` 对单图 6 秒的拉伸。

- [ ] **Step 6: 目视检查**

Run:

```powershell
.\venv\Scripts\python.exe -c "from PIL import Image; from services.ingestion.render_templates import get_render_template as g; from services.ingestion.poster_render import render_poster_body_frame as r; import tests.test_poster_render as t; r(t.DRAFT, Image.open('docs/superpowers/specs/assets/2026-12-08-tech-news-poster/ref-minimax-body.png').crop((47,461,1032,1018)), g('tech_news_poster'), date_text='2026.12.08').save('agent-tools/poster_mock/task6-body.png')"
```

Expected: 与 `mock-body.png` 版式一致：顶部 AI NEWS 标签、2 行金色 + 2 行白色标题、带冰蓝 L 角标的窗口、右上来源标签、居中正文中数字为冰蓝、「更重磅的是」为金色，且最后一行不出画面。

---

### Task 7: Remotion 合成 `PosterNewsVideo`

**Files:**
- Modify: `services/ingestion/media_fonts.py`（`collect_typography_font_ids`）
- Modify: `services/ingestion/remotion_render_service.py`（`_composition_for_layout`、`render_with_remotion`）
- Modify: `remotion/src/lib/types.ts`（追加）
- Create: `remotion/src/compositions/PosterNewsVideo.tsx`
- Modify: `remotion/src/Root.tsx`
- Test: `tests/test_remotion_render_service.py`（追加并修改 `test_composition_for_layout`）、`tests/test_poster_template.py`（追加）

**Interfaces:**
- Consumes: `build_poster_video_props`（Task 6）。
- Produces: Remotion 合成 id `PosterNewsVideo`；`render_with_remotion` 对 `poster_news` 输出 `data/videos/<id>_poster_remotion.mp4`。

- [ ] **Step 1: 写失败测试**

在 `tests/test_remotion_render_service.py` 中把 `test_composition_for_layout` 改为：

```python
def test_composition_for_layout():
    assert _composition_for_layout("chronicle_frame") == "ChronicleVideo"
    assert _composition_for_layout("classic_overlay") == "ClassicOverlayVideo"
    assert _composition_for_layout("poster_news") == "PosterNewsVideo"
```

并在文件末尾追加：

```python
@patch("services.ingestion.remotion_render_service.remotion_available", return_value=True)
@patch("services.ingestion.remotion_render_service.subprocess.run")
def test_render_with_remotion_poster_writes_poster_props(mock_run, mock_avail, tmp_path, monkeypatch):
    from services.ingestion.render_templates import get_render_template

    remotion_dir = tmp_path / "remotion"
    (remotion_dir / "node_modules").mkdir(parents=True)
    (remotion_dir / "package.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr("services.ingestion.remotion_render_service.Config.ROOT_DIR", tmp_path)
    monkeypatch.setenv("REMOTION_PROJECT_DIR", str(remotion_dir))

    def _fake_run(cmd, **kwargs):
        Path(cmd[4]).write_bytes(b"mp4")
        return MagicMock(returncode=0, stdout="", stderr="")

    mock_run.side_effect = _fake_run
    image = tmp_path / "data" / "hero.png"
    image.parent.mkdir(parents=True)
    from PIL import Image

    Image.new("RGB", (800, 450), (10, 10, 10)).save(image)
    template = get_render_template("tech_news_poster")
    result = render_with_remotion(
        article_id="p1",
        draft={"main_line1": "MiniMax 发布 M4", "summary": "小牛说：总参数 2.74 万亿。"},
        image_paths=[str(image)],
        bgm_path="",
        template=template,
        durations=[8.0],
    )
    assert result["success"] is True
    assert result["composition"] == "PosterNewsVideo"
    assert result["cover_image_path"] is None
    props = json.loads((tmp_path / "data" / "videos" / "p1_poster_props.json").read_text(encoding="utf-8"))
    assert props["titleLines"][0]["text"] == "MiniMax 发布 M4"
    assert props["images"][0]["aspect"] == 0.5625
    assert "mediaFontFaces" in props
```

（这里不断言字体条目：`Config.ROOT_DIR` 被改到临时目录后找不到仓库里的字体文件；字体收集由 `tests/test_poster_template.py::test_font_collection_includes_cover_and_label_fonts` 覆盖。）

在 `tests/test_poster_template.py` 末尾追加：

```python
def test_font_collection_includes_cover_and_label_fonts():
    from services.ingestion.media_fonts import collect_typography_font_ids

    spec = get_render_template("tech_news_poster")
    ids = collect_typography_font_ids(spec["typography"])
    assert ids[0] == "poster_display"
    assert "space_grotesk" in ids
    assert ids.count("poster_display") == 1
```

- [ ] **Step 2: 运行确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_remotion_render_service.py tests/test_poster_template.py -v`
Expected: FAIL（`_composition_for_layout("poster_news")` 返回 `ClassicOverlayVideo`；字体列表不含 `space_grotesk`）。

- [ ] **Step 3: 字体收集**

`services/ingestion/media_fonts.py` 的 `collect_typography_font_ids` 改为：

```python
_EXTRA_FONT_KEYS = ("cover_font_id", "label_font_id")


def collect_typography_font_ids(typography: dict[str, Any] | None) -> list[str]:
    typo = resolve_typography_fonts(typography)
    seen: set[str] = set()
    ordered: list[str] = []
    for key in ("title_font_id", "subtitle_font_id", "summary_font_id"):
        fid = str(typo.get(key) or "").strip()
        if not fid:
            fid = resolve_font_id(None, role=key.replace("_font_id", ""))
        if fid not in seen:
            seen.add(fid)
            ordered.append(fid)
    for key in _EXTRA_FONT_KEYS:
        fid = str(typo.get(key) or "").strip()
        if fid and get_media_font(fid) and fid not in seen:
            seen.add(fid)
            ordered.append(fid)
    return ordered
```

- [ ] **Step 4: Python 侧分派**

`services/ingestion/remotion_render_service.py`：

```python
def _composition_for_layout(layout_kind: str) -> str:
    if layout_kind == "chronicle_frame":
        return "ChronicleVideo"
    if layout_kind == "poster_news":
        return "PosterNewsVideo"
    return "ClassicOverlayVideo"
```

在 `render_with_remotion` 中，把 `if layout_kind == "chronicle_frame": props = _build_chronicle_props(...)` 的 `if/else` 改为 `if / elif / else`，新增分支：

```python
    elif layout_kind == "poster_news":
        from services.ingestion.poster_render import build_poster_video_props

        props = build_poster_video_props(
            article_id=article_id,
            draft=draft,
            image_paths=image_paths,
            durations=clip_durations,
            bgm_path=bgm_path,
            template=spec,
            stage=lambda path, index: _rel_asset_path(path, article_id=article_id, index=index),
        )
        suffix = "poster"
```

（封面不在 Remotion 内渲染：`cover_path` 保持空，片头由流水线的 `prepend_cover_intro_to_video` 拼接。）

- [ ] **Step 5: 类型**

`remotion/src/lib/types.ts` 末尾追加：

```ts
export type PosterTone = 'gold' | 'plain' | 'number' | 'turn';

export type PosterTitleLine = {
  text: string;
  tone: PosterTone;
  fontSize: number;
};

export type PosterRun = {
  text: string;
  tone: PosterTone;
};

export type PosterClip = {
  path: string;
  duration: number;
  aspect?: number;
  isVideo?: boolean;
};

export type PosterNewsProps = {
  articleId: string;
  titleLines: PosterTitleLine[];
  bodyLines: PosterRun[][];
  sourceLabel?: string;
  dateText: string;
  images: PosterClip[];
  audioPath?: string;
  longImageRatio?: number;
  template: ChronicleTemplate;
  mediaFontFaces?: MediaFontFace[];
};
```

- [ ] **Step 6: 合成组件**

`remotion/src/compositions/PosterNewsVideo.tsx`：

```tsx
import React from 'react';
import {
  AbsoluteFill,
  Audio,
  Img,
  Sequence,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {fontStyleForId} from '../lib/mediaFonts';
import type {PosterClip, PosterNewsProps, PosterTone} from '../lib/types';
import {useMediaFontFaces} from '../lib/useMediaFontFaces';
import {MediaLayer, resolveMediaSrc} from './MediaLayer';

const DEFAULT_PALETTE: Record<string, string> = {
  ink: '#060912',
  blue_a: '#1E40FF',
  blue_b: '#2E8CFF',
  ice: '#5CE1FF',
  violet: '#7C5CFF',
  gold_a: '#FFDE80',
  gold_b: '#EEB040',
  title_gold: '#FFD166',
  text: '#F0F4FA',
  body_text: '#DEE6F2',
  muted: '#8A98B0',
};

const DEFAULT_LAYOUT: Record<string, number> = {
  title_top_percent: 8,
  card_top_percent: 33,
  card_bottom_percent: 70.5,
  card_left_percent: 4,
  card_right_percent: 96,
  body_top_percent: 72.5,
  text_width_percent: 90,
};

const TITLE_LINE_STEP = 74;
const BODY_LINE_STEP = 46;

type Box = {left: number; top: number; width: number; height: number};

const num = (value: unknown, fallback: number): number => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
};

const toneColor = (tone: PosterTone, palette: Record<string, string>, isTitle: boolean): string => {
  if (tone === 'gold' || tone === 'turn') {
    return palette.title_gold;
  }
  if (tone === 'number') {
    return palette.ice;
  }
  return isTitle ? palette.text : palette.body_text;
};

const resolveAudio = (path?: string): string | undefined => {
  if (!path) {
    return undefined;
  }
  if (/^https?:\/\//.test(path)) {
    return path;
  }
  return staticFile(path.replace(/^\//, ''));
};

const Backdrop: React.FC<{width: number; height: number; palette: Record<string, string>}> = ({
  width,
  height,
  palette,
}) => {
  const s = width / 1080;
  const step = 54 * s;
  const sweeps: Array<{points: string; hair: [number, number, number, number]}> = [
    {points: `0,${150 * s} ${230 * s},0 ${290 * s},0 0,${205 * s}`, hair: [0, 232 * s, 330 * s, 0]},
    {
      points: `${width},${height - 205 * s} ${width - 290 * s},${height} ${width - 230 * s},${height} ${width},${height - 150 * s}`,
      hair: [width, height - 232 * s, width - 330 * s, height],
    },
  ];
  return (
    <AbsoluteFill style={{backgroundColor: palette.ink}}>
      <AbsoluteFill
        style={{
          background: `radial-gradient(circle at 85% 88%, ${palette.blue_a}33 0%, transparent 40%), radial-gradient(circle at 8% 5%, ${palette.violet}22 0%, transparent 34%)`,
        }}
      />
      <AbsoluteFill
        style={{
          backgroundImage:
            'radial-gradient(rgba(150,190,255,0.16) 1.5px, transparent 2px), linear-gradient(rgba(120,160,255,0.055) 1px, transparent 1px), linear-gradient(90deg, rgba(120,160,255,0.055) 1px, transparent 1px)',
          backgroundSize: `${step}px ${step}px`,
          backgroundPosition: `${-step / 2}px ${-step / 2}px, 0 0, 0 0`,
        }}
      />
      <svg width={width} height={height} style={{position: 'absolute', left: 0, top: 0}}>
        <defs>
          <linearGradient id="posterSweep" x1="0" y1="0" x2={width} y2="0" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor={palette.blue_a} />
            <stop offset="1" stopColor={palette.ice} />
          </linearGradient>
          <filter id="posterGlow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation={14 * s} />
          </filter>
        </defs>
        {sweeps.map((sweep, index) => (
          <g key={index}>
            <polygon points={sweep.points} fill="url(#posterSweep)" filter="url(#posterGlow)" />
            <polygon points={sweep.points} fill="url(#posterSweep)" />
            <line
              x1={sweep.hair[0]}
              y1={sweep.hair[1]}
              x2={sweep.hair[2]}
              y2={sweep.hair[3]}
              stroke="rgba(220,240,255,0.67)"
              strokeWidth={2 * s}
            />
          </g>
        ))}
      </svg>
      <AbsoluteFill style={{background: 'radial-gradient(ellipse at center, transparent 58%, rgba(0,0,0,0.5) 100%)'}} />
    </AbsoluteFill>
  );
};

const Badge: React.FC<{
  label: string;
  dateText: string;
  palette: Record<string, string>;
  font: {fontFamily: string; fontWeight: number};
  width: number;
  s: number;
}> = ({label, dateText, palette, font, width, s}) => (
  <div
    style={{
      position: 'absolute',
      top: 44 * s,
      left: 0,
      width,
      display: 'flex',
      justifyContent: 'center',
      alignItems: 'center',
      gap: 18 * s,
      ...font,
    }}
  >
    <div style={{width: 12 * s, height: 12 * s, backgroundColor: palette.ice}} />
    <span style={{fontSize: 30 * s, color: palette.text, marginLeft: -6 * s}}>{label}</span>
    <div style={{width: 2 * s, height: 24 * s, backgroundColor: palette.muted}} />
    <span style={{fontSize: 22 * s, color: palette.muted}}>{dateText}</span>
  </div>
);

const ClipView: React.FC<{clip: PosterClip; box: Box; longRatio: number}> = ({clip, box, longRatio}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const total = Math.max(1, Math.round(clip.duration * fps));
  const aspect = clip.aspect ?? 0;
  if (!clip.isVideo && aspect >= longRatio) {
    const imageHeight = box.width * aspect;
    const travel = Math.max(0, imageHeight - box.height);
    const offset = interpolate(frame, [0, Math.max(1, total - 1)], [0, -travel], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
    return (
      <AbsoluteFill style={{overflow: 'hidden'}}>
        <Img
          src={resolveMediaSrc(clip.path)}
          style={{width: box.width, height: imageHeight, transform: `translateY(${offset}px)`, display: 'block'}}
        />
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center'}}>
      <MediaLayer
        src={clip.path}
        width={box.width}
        height={box.height}
        objectFit={clip.isVideo ? 'cover' : 'contain'}
        playbackRate={1}
      />
    </AbsoluteFill>
  );
};

const Corners: React.FC<{box: Box; color: string; s: number}> = ({box, color, s}) => {
  const length = 36 * s;
  const thick = 4 * s;
  const right = box.left + box.width;
  const bottom = box.top + box.height;
  const bars: React.CSSProperties[] = [
    {left: box.left, top: box.top, width: length, height: thick},
    {left: box.left, top: box.top, width: thick, height: length},
    {left: right - length, top: bottom - thick, width: length, height: thick},
    {left: right - thick, top: bottom - length, width: thick, height: length},
  ];
  return (
    <>
      {bars.map((style, index) => (
        <div key={index} style={{position: 'absolute', backgroundColor: color, ...style}} />
      ))}
    </>
  );
};

export const PosterNewsVideo: React.FC<PosterNewsProps> = ({
  titleLines,
  bodyLines,
  sourceLabel,
  dateText,
  images,
  audioPath,
  longImageRatio,
  template,
  mediaFontFaces,
}) => {
  const {width, height, fps} = useVideoConfig();
  useMediaFontFaces(mediaFontFaces);
  const palette = {...DEFAULT_PALETTE, ...(template.palette || {})};
  const rawLayout = template.layout || {};
  const layout: Record<string, number> = {};
  Object.entries(DEFAULT_LAYOUT).forEach(([key, value]) => {
    layout[key] = num(rawLayout[key], value);
  });
  const typo = template.typography || {};
  const chrome = template.chrome || {};
  const s = width / 1080;
  const box: Box = {
    left: (layout.card_left_percent / 100) * width,
    top: (layout.card_top_percent / 100) * height,
    width: ((layout.card_right_percent - layout.card_left_percent) / 100) * width,
    height: ((layout.card_bottom_percent - layout.card_top_percent) / 100) * height,
  };
  const textWidth = (layout.text_width_percent / 100) * width;
  const titleFont = fontStyleForId(typo.title_font_id as string | undefined, 'title', mediaFontFaces);
  const bodyFont = fontStyleForId(typo.summary_font_id as string | undefined, 'summary', mediaFontFaces);
  const labelFont = fontStyleForId(typo.label_font_id as string | undefined, 'subtitle', mediaFontFaces);
  const badge = typeof chrome.badge === 'string' ? chrome.badge : '';
  const audio = resolveAudio(audioPath);
  let cursor = 0;

  return (
    <AbsoluteFill>
      <Backdrop width={width} height={height} palette={palette} />
      {badge ? <Badge label={badge} dateText={dateText} palette={palette} font={labelFont} width={width} s={s} /> : null}
      <div
        style={{
          position: 'absolute',
          top: (layout.title_top_percent / 100) * height,
          left: (width - textWidth) / 2,
          width: textWidth,
          textAlign: 'center',
          ...titleFont,
        }}
      >
        {titleLines.map((line, index) => (
          <div
            key={index}
            style={{
              fontSize: line.fontSize,
              lineHeight: `${TITLE_LINE_STEP * s}px`,
              color: toneColor(line.tone, palette, true),
              whiteSpace: 'nowrap',
            }}
          >
            {line.text}
          </div>
        ))}
      </div>
      {sourceLabel ? (
        <div
          style={{
            position: 'absolute',
            top: box.top - 32 * s,
            left: box.left,
            width: box.width - 6 * s,
            textAlign: 'right',
            fontSize: 20 * s,
            color: palette.muted,
            ...labelFont,
          }}
        >
          {sourceLabel}
        </div>
      ) : null}
      <div
        style={{
          position: 'absolute',
          left: box.left,
          top: box.top,
          width: box.width,
          height: box.height,
          backgroundColor: '#080C16',
          border: `${Math.max(1, s)}px solid #3C5A96`,
          boxSizing: 'border-box',
          overflow: 'hidden',
        }}
      >
        {images.map((clip, index) => {
          const durationInFrames = Math.max(1, Math.round(clip.duration * fps));
          const from = cursor;
          cursor += durationInFrames;
          return (
            <Sequence key={`${clip.path}-${index}`} from={from} durationInFrames={durationInFrames}>
              <ClipView clip={clip} box={box} longRatio={longImageRatio ?? 1.6} />
            </Sequence>
          );
        })}
      </div>
      <Corners box={box} color={palette.ice} s={s} />
      <div
        style={{
          position: 'absolute',
          top: (layout.body_top_percent / 100) * height,
          left: (width - textWidth) / 2,
          width: textWidth,
          textAlign: 'center',
          fontSize: num(typo.summary_font_size, 30) * s,
          lineHeight: `${BODY_LINE_STEP * s}px`,
          ...bodyFont,
        }}
      >
        {bodyLines.map((runs, index) => (
          <div key={index}>
            {runs.map((run, runIndex) => (
              <span key={runIndex} style={{color: toneColor(run.tone, palette, false)}}>
                {run.text}
              </span>
            ))}
          </div>
        ))}
      </div>
      {audio ? <Audio src={audio} /> : null}
    </AbsoluteFill>
  );
};
```

- [ ] **Step 7: 注册合成**

`remotion/src/Root.tsx`：

import 区追加：

```tsx
import {PosterNewsVideo} from './compositions/PosterNewsVideo';
```

并把 `import {ChronicleVideoProps, ClassicOverlayProps} from './lib/types';` 改为：

```tsx
import {ChronicleVideoProps, ClassicOverlayProps, PosterNewsProps} from './lib/types';
```

在 `const defaultMotionMicroProps` 之前加：

```tsx
const defaultPosterProps: PosterNewsProps = {
  articleId: 'sample',
  titleLines: [
    {text: '国产AI扔出重磅炸弹！', tone: 'gold', fontSize: 50},
    {text: 'MiniMax祭出开源巨兽M4！', tone: 'gold', fontSize: 50},
    {text: '多项评测登顶开源第一', tone: 'plain', fontSize: 50},
  ],
  bodyLines: [
    [{text: '国产AI再迎重大突破！', tone: 'plain'}],
    [
      {text: '拥有', tone: 'plain'},
      {text: '2.74万亿', tone: 'number'},
      {text: '总参数', tone: 'plain'},
    ],
    [{text: '更重磅的是', tone: 'turn'}],
  ],
  sourceLabel: 'SOURCE · SAMPLE',
  dateText: '2026.12.08',
  images: [{path: 'static/imgs/bg.png', duration: 3, aspect: 0}],
  audioPath: '',
  template: {canvas: {width: 1080, height: 1440, fps: 30}, chrome: {badge: 'AI NEWS'}},
};

const posterMetadata: CalculateMetadataFunction<PosterNewsProps> = ({props}) => {
  const fps = props.template?.canvas?.fps || 30;
  return {
    durationInFrames: Math.max(1, Math.round(clipDurationSec(props.images) * fps)),
    fps,
    width: props.template?.canvas?.width || 1080,
    height: props.template?.canvas?.height || 1440,
  };
};
```

在 `RemotionRoot` 的 fragment 内、`MotionMicro` 的 `<Composition>` 之后加：

```tsx
      <Composition
        id="PosterNewsVideo"
        component={PosterNewsVideo}
        durationInFrames={90}
        fps={30}
        width={1080}
        height={1440}
        defaultProps={defaultPosterProps}
        calculateMetadata={posterMetadata}
      />
```

- [ ] **Step 8: 运行 Python 测试**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_remotion_render_service.py tests/test_poster_template.py tests/test_poster_render.py -v`
Expected: 全部 PASS。

- [ ] **Step 9: TypeScript 类型检查**

Run: `cd remotion; npx tsc --noEmit; cd ..`
Expected: 无输出、退出码 0。若报错来自 `NarratedCut.tsx` 或 `MotionMicro.tsx`（用户未提交的改动），先 `git stash` 不可用——改为只核对报错文件列表里没有 `PosterNewsVideo.tsx`、`Root.tsx`、`types.ts`，并在任务报告里写明。

- [ ] **Step 10: 真实渲染冒烟**

Run:

```powershell
.\venv\Scripts\python.exe -c "
from services.ingestion.render_templates import get_render_template
from services.ingestion.remotion_render_service import render_with_remotion
import tests.test_poster_render as t
a='docs/superpowers/specs/assets/2026-12-08-tech-news-poster/'
r=render_with_remotion(article_id='poster-smoke', draft=t.DRAFT, image_paths=[a+'ref-minimax-body.png', a+'ref-happywan-body.png'], bgm_path='', template=get_render_template('tech_news_poster'), durations=[2.0, 2.0])
print(r)
"
```

Expected: 打印 `{'success': True, ..., 'composition': 'PosterNewsVideo', ...}`，生成 `data/videos/poster-smoke_poster_remotion.mp4`（4 秒、1080×1440）。再抽第 1 秒一帧：

```powershell
& "D:\git\AINews\venv\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v7.1.exe" -y -loglevel error -ss 1 -i data\videos\poster-smoke_poster_remotion.mp4 -frames:v 1 agent-tools\poster_mock\task7-remotion.png
```

Expected: `task7-remotion.png` 与 Task 6 的 `task6-body.png` 版式一致（字体为阿里妈妈数黑体，标签为 Space Grotesk）。

---

### Task 8: 端到端验收与 spec 回写

**Files:**
- Modify: `docs/superpowers/specs/2026-12-08-tech-news-poster-template-design.md`
- 无代码改动

- [ ] **Step 1: 模板预览**

启动应用后，在「设置 → 成片模板」选择「海报快讯（3:4 科技）」，分别点「预览封面」「预览视频」。
Expected: 封面为 1080×1440 海报（无 `poster_copy` 时用基础标题回退）；预览视频为 Python 渲染的 3 秒正文版式。

- [ ] **Step 2: 真实文章跑一遍流水线**

挑一篇有 3 张以上配图、正文含数字的 AI 资讯（记下 `article_id`），运行：

```powershell
.\venv\Scripts\python.exe -c "
import json
from src.db.engine import get_session_factory
from services.ingestion.media_pipeline import run_media_pipeline
session = get_session_factory()()
result = run_media_pipeline(session, '<article_id>', config={'render_template_id': 'tech_news_poster'})
session.commit()
print(json.dumps(result.get('steps', {}).get('poster_copy'), ensure_ascii=False))
print(result.get('errors'))
"
```

Expected:
- `steps.poster_copy` 为 `{"fallback": false, "violations": []}`（LLM 可用时）。
- `errors` 为空列表。
- 成片 `data/videos/<id>_poster_remotion.mp4`（或 Python 兜底的 `<id>_poster.mp4`）前 3 帧是封面，之后是正文版式；总时长 ≥ 8 秒；只有 BGM。
- 用 ffmpeg 抽第 0 帧和第 2 秒帧，与 spec 样张并排比对。

- [ ] **Step 3: 文案抽检**

读取该文章 `video_draft_json.poster_copy`，逐条核对：封面 3–4 行且 role 正确；每个数字在原文中可找到；传闻类新闻带「被曝 / 网传」；正文 7–8 行、无「小牛说：」。

- [ ] **Step 4: 回写 spec 偏差**

在 spec 末尾追加一节：

```markdown
## 9. 实现偏差（2026-12-08）

- 正文版式背景由 Remotion 内的 React 组件绘制（CSS 网格 + SVG 光带），不再产出 `static/imgs/templates/poster_news/bg.png`；原因：Remotion `public/` 目录不包含仓库 `static/`。Python 预览与兜底渲染用 PIL 画同一套背景。
- 封面期号显示为 `TECH BRIEF / MM.DD`，不取当日发布序号。
- 素材排序只做「视频放最后」，不按图片评分类型细分。
- `publish_caption` 只存入草稿 `poster_copy`，未接入发布流程。
- 海报提示词放在 `config/poster_copy_prompts.yaml`，与 `config/content_prompts.yaml` 分离。
- 未新增 `video.voiceover` / `video.subtitles` 键：摄取流水线本无 TTS 与字幕步骤。
```

- [ ] **Step 5: 全量相关测试**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_poster_template.py tests/test_poster_copy.py tests/test_poster_pipeline.py tests/test_poster_render.py tests/test_remotion_render_service.py tests/test_render_templates.py tests/test_render_template_schema.py tests/test_render_template_preview.py tests/test_media_pipeline.py tests/test_media_pipeline_playbook.py -v`
Expected: 全部 PASS。

- [ ] **Step 6: 交给用户提交**

列出本计划新增或修改的文件清单（含 `static/fonts/media/AlimamaShuHeiTi-Bold.ttf`、`SpaceGrotesk-Variable.ttf`、`SpaceGrotesk-OFL.txt`，它们被 `.gitignore` 忽略，需要 `git add -f`），由用户决定如何提交。
