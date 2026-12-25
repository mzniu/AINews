# 视频号「转发优先」导演优化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 视频号任务按「值不值得转给某个人」来写角度、口播、标题和封面，并在发布前拦住未授权数字人与收益/医疗/投资话术。

**Architecture:** 不新增制作技能，不改路线 A/B/E、阶段闸和 Remotion 引擎。规则写进导演技能；可测的判断放进纯函数（`channels_plan`、`channels_compliance`、标题 lint、转发率）；`create_publish` 只在平台为 `wechat_channels` 时调用硬闸。软规则只产生 warning，不挡 `narrate` / `render`。

**Tech Stack:** Python 3.11、pytest（`.\venv\Scripts\python.exe -m pytest`）、现有 `services/premium_video/`、`services/publishing/`、`edge_tts`、Remotion `NarratedCut.tsx`、SQLite/Postgres 的 `ADD COLUMN`（`src/db/premium_job_schema.py` 同款）。

**规格：** [2026-12-01-channels-share-first-director-design.md](../specs/2026-12-01-channels-share-first-director-design.md)

## Global Constraints

- 观众不固定。每个任务由导演写入 `plan.meta.angle.audience`，不设全局默认人群。
- 规则只在 `plan.meta.platform == "wechat_channels"` 或发布账号平台为 `wechat_channels` 时生效。抖音、小红书、B 站沿用现有 `viral_writer.md`。
- 标题公式、句长、模板、封面字是 warning，不阻断 `narrate` / `render` / `create_publish`。
- 硬闸只有四条，且只拦视频号发布：出镜句所用形象 `likeness_authorized` 不为真；`plan.meta.uses_public_figure` 为真；口播/标题/描述命中收益、医疗、投资词表；描述里放不下 AI 声明。
- 「影响翻译」不得新增文章里没有的事实。`one_person` 没有 `angle.source_quote` 时只 warning，不靠程序判断文章里有没有真人。
- 时长保持现状：`qa.py` 仍是 30–60 秒 warning。三个模板都写成能放进 30–60 秒。90 秒和 3 分钟版不做。
- 视频号口播一律视为使用了 TTS。发布描述自动带「本视频含 AI 生成内容」，画面左下角同一句小字。发布页上若能点到「内容由AI生成」就点，点不到只记日志，不因此失败。
- 转发率 = `share_count / view_count`（`view_count` 来自视频号 `readCount`）。`view_count` 为空或 0 时，该条不进转发率，战报仍保留现有转发/点赞比。
- 先验分只在同一 `quadrant+template` 已有至少 5 条非空转发率时生效，数值夹在 -0.05 到 0.05，且不覆盖模型 `confidence == "high"` 的选择。
- 不新增 Alembic。新列走 `ensure_*_columns`，SQLite 用 `PRAGMA`，Postgres 用 `ADD COLUMN IF NOT EXISTS`。
- 单测不访问外网、不启动浏览器、不调用 TTS。
- 提交用 `git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com"`，不改 git config。用户没要求时不要 push。

---

## 交付分期

| 期 | 任务 | 可独立验收 |
| --- | --- | --- |
| P0 | Task 1–5 | 视频号计划会写角度和转发理由；结尾不再要求「关注本号」；未授权出镜和禁词发不出去 |
| P1 | Task 6–9 | 标题带公式和 lint；封面 brief 有 `cover_text`；缺字段和金句位置是 warning；视频号预置音色语速 -15% |
| P2 | Task 10–13 | 战报有转发率分组；打法排序能吃到先验；发布文案带首评和三条群配语；拆解 blueprint 有 `share_card` |

## File map

| Path | Responsibility |
| --- | --- |
| `services/premium_video/skills/channels_playbook.md` | 导演可读：象限、三模板、转发设计、语言、红线 |
| `services/premium_video/channels_plan.py` | `plan.meta` 读取与视频号 warning |
| `services/premium_video/channels_compliance.py` | 禁词、授权、公众人物、AI 声明文案 |
| `services/premium_video/title_suggestions.py` | 公式标注、lint、视频号候选排序 |
| `services/premium_video/cover_brief.py` | `cover_text` 等封面字段 |
| `services/premium_video/publish_task.py` | 视频号 `create_publish` 前调用硬闸 |
| `services/copy_agent/channels_prior.py` | 转发率与打法先验 |
| `services/viral_ref/share_card.py` | 拆解结果上的转发卡片 |
| `src/db/channels_schema.py` | `likeness_authorized`、`series_json` 补列 |
| `remotion/src/compositions/NarratedCut.tsx` | 左下角 AI 小字 |

---

## P0：规则与合规

### Task 1: 视频号导演技能与默认打法

**Files:**
- Create: `services/premium_video/skills/channels_playbook.md`
- Modify: `services/premium_video/skills.py`（`CATALOG` 第 22 行那句之后）
- Modify: `services/premium_video/skills/viral_writer.md`（约第 41–47 行）
- Modify: `services/premium_video/skills/content_studio_playbook.md`（第 1 节末、第 2 节表）
- Modify: `services/premium_video/skills/cover_hook.md`（文案节末）
- Modify: `config/default_copy_playbook.yaml`
- Test: `tests/test_channels_playbook_skill.py`

**Interfaces:**
- Consumes: 无
- Produces: 技能文件路径 `skills/channels_playbook.md`。后续任务只读它，不改它的字段名。字段名固定为：`angle.quadrant`、`angle.audience`、`angle.impact`、`angle.source_quote`、`template`、`share_line`、`forward_reason`、`comment_question`、`uses_public_figure`、`cover_text`、`series`。

- [ ] **Step 1: 写失败测试**

```python
from pathlib import Path

from services.premium_video.skills import CATALOG

ROOT = Path("services/premium_video/skills")


def test_catalog_sends_channels_jobs_to_the_playbook():
    assert "skills/channels_playbook.md" in CATALOG
    assert "wechat_channels" in CATALOG


def test_channels_playbook_states_the_share_rules():
    text = (ROOT / "channels_playbook.md").read_text(encoding="utf-8")
    for phrase in (
        "life_impact",
        "list3",
        "news_translate",
        "one_person",
        "share_line",
        "forward_reason",
        "uses_public_figure",
        "本视频含 AI 生成内容",
    ):
        assert phrase in text
    assert "不要在口播里说" in text


def test_viral_writer_channels_cta_is_a_forward_reason():
    text = (ROOT / "viral_writer.md").read_text(encoding="utf-8")
    assert "关注本号，继续跟这条线" not in text
    assert "forward_reason" in text


def test_default_playbook_aims_at_forwarding():
    body = Path("config/default_copy_playbook.yaml").read_text(encoding="utf-8")
    assert "值得转给某个人" in body
    assert "立人设" not in body
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_playbook_skill.py -v`

Expected: FAIL，`channels_playbook.md` 不存在，且 `viral_writer.md` 仍含「关注本号，继续跟这条线」。

- [ ] **Step 3: 写入技能与打法**

新建 `services/premium_video/skills/channels_playbook.md`：

```markdown
# 视频号：转发优先

只在 `plan.meta.platform` 为 `wechat_channels` 时读这份。抖音、小红书、B 站不按这份改。

观众不固定。先从已装入的文章判断这条是说给谁听的，写入 `plan.meta.angle.audience`。不要套用上一个任务的人群。

## 角度

先写 `plan.meta.angle`：

| 字段 | 取值 |
| --- | --- |
| `quadrant` | `tech_breakthrough`（技术突破，少做）、`industry_judgment`、`term_explainer`、`life_impact`（工作、收入、孩子、父母、日常工具，优先） |
| `audience` | 这篇文章实际在影响的那一类人 |
| `impact` | 一句话：对他们的工作、收入、孩子、父母或手头工具有什么影响 |
| `source_quote` | 文章里支撑 `impact` 的原句。没有原句就不要写影响，把 `impact` 改成「这事值得留意的一点」 |

影响只能换一种说法，不能加文章里没有的人、数字和年份。

## 模板

`plan.meta.template` 取一个，总长仍按 30–60 秒写：

| 值 | 结构 | 何时用 |
| --- | --- | --- |
| `list3` | 钩子 → 三条，每条一个事实加一句影响 → 转发理由 | 默认 |
| `news_translate` | 发生了什么 → 跟听众有什么关系 → 现在能做什么 → 转发理由 | 只有一件大事 |
| `one_person` | 文章里的一个真实的人或机构 → 遇到什么 → 怎么变的 → 对听众的启示 | 文章里没有真人就不要用 |

大约每 20 秒给一个新信息。不要为了加长去写 90 秒或 3 分钟。

## 转发

- `plan.meta.share_line`：一句不超过 25 字，写进口播，落在全片大约 60% 到 80% 的位置。
- `plan.meta.forward_reason`：结尾说明转给谁、为什么。例如「转给那个天天对账到半夜的同事」。
- `plan.meta.comment_question`：一个不用想就能答的问题，同时作为视频号首评。
- 不要在口播里说「点赞」「关注本号」。画面角标可以留「关注」。
- `plan.meta.brand_cta.spoken` 用 `forward_reason`，不要写「关注本号」。

## 口播

- 每句不超过 20 字。
- 不用网络梗（yyds、绝了、卷、破防）。
- 术语第一次出现时，下一句用生活里的东西作类比。
- 拿数字作比较时，参照物必须来自文章。

## 标题和封面

- 视频号标题不超过 12 字，前 6 个字里要有信息，不用「震惊」。
- `plan.meta.cover_text` 不超过 6 字，并且不等于标题。
- 封面：深色底、大字、一个主体、不出现人脸、不用四宫格。用户指定了栏目时，把栏目名写入 `plan.meta.series`。

## 红线

- 用了数字人、配音或 AI 图：描述和画面都要有「本视频含 AI 生成内容」。程序会补描述和左下角小字。
- 出镜形象必须是本人或已授权。没在出镜方案里勾选授权，就不要安排出镜句。
- 封面或出镜用了公众人物：写 `plan.meta.uses_public_figure` 为 true，并且不要发布。
- 不写「月入」「躺赚」「保证赚」「日入」「稳赚」「包治」「治愈率」「药到病除」「必涨」「稳赚不赔」「内幕消息」「荐股」。
- 不给买卖建议、诊疗建议。只能转述文章里的事实。

本条若相对上一条只改了一个点（角度、模板、标题公式或封面），把那个点写进 `plan.meta.changed_variable`。
```

在 `skills.py` 的 `CATALOG` 里，紧接「写计划或重选路线前读 skills/production_routes.md」那一句之后加：

```text
目标平台是视频号时，把 plan.meta.platform 写成 wechat_channels，并先读 skills/channels_playbook.md。按它写 angle、template、share_line、forward_reason、comment_question 和 cover_text。口播结尾用转发理由，不要说关注本号。
```

把 `viral_writer.md` 视频号那两条：

```markdown
- **口播**：`cta` 里用一句能念出来的关注/跟进引导（例如「关注本号，继续跟这条线」），不要只有画面小字。
- 可选写入 `plan.meta.brand_cta`：`spoken` 与 `visual` 各一句，便于一致出片。
```

换成：

```markdown
- **口播**：`cta` 等于 `plan.meta.forward_reason`（转给谁、为什么）。不要在口播里说「关注本号」。
- `plan.meta.brand_cta.spoken` 用同一句转发理由；`visual` 仍可以是画面小字「关注」。视频号细则见 `channels_playbook.md`。
```

`content_studio_playbook.md` 开头第一句的流程改为「调研 → 角度 → 剧本/口播 → 多平台文案 → 标题与封面 → 出片 → 发布」。第 1 节完成标准后加一段：

```markdown
视频号（`plan.meta.platform = wechat_channels`）在写剧本前先写 `plan.meta.angle`，规则见 `channels_playbook.md`。`impact` 必须有 `source_quote`，否则改成「这事值得留意的一点」。
```

第 2 节表的「结尾」行改为：`channels.cta` 用 `plan.meta.forward_reason`；`share_line` 写在口播后段。

`cover_hook.md` 文案节末加：

```markdown
视频号封面大字用 `plan.meta.cover_text`（不超过 6 字，不等于标题），深色底、一个主体、不出现人脸。第 0 帧与这句封面字一致。
```

`config/default_copy_playbook.yaml` 的 `body` 整段换成：

```yaml
body: |
  【默认打法：口播要值得转发】
  本段只决定 voiceover_script 的结构与口吻。
  main_line1、short_title、main_line2、sub_title、sub_title2 以宪法为准，不要按本段改写。
  main_line2 有可反驳的点就以「网友：」开头。

  【方法论：两类都要能转给某个人】
  视频号先被好友转发，再被推荐。口播要让人愿意转给一个具体的人。
  实用型：帮听众省时间、省钱或少踩坑。
  情绪型：说出听众想说但没说出口的话。
  事实仍以文章为准，不为了好转发而加文章里没有的人和数字。

  【口播 voiceover_script】
  前 3 秒点出主体和冲突；中间讲清跟听众有什么关系；结尾给一个转发理由，再留一个不用想就能回答的问题。
  不要以「小牛说：」开头。禁止点赞关注。不要把标题五行再念一遍。

  【阶段 1 补充】
  - praise_tags：0～3 个，无合适则空数组，禁止「识货」「有前瞻性」套话。
  - traffic_hook：只回显 sub_title2 实际用到的钩子；sub_title2 为空则 ""。不要默认「观众想看看真假」。
```

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_playbook_skill.py -v`

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/skills/channels_playbook.md services/premium_video/skills.py services/premium_video/skills/viral_writer.md services/premium_video/skills/content_studio_playbook.md services/premium_video/skills/cover_hook.md config/default_copy_playbook.yaml tests/test_channels_playbook_skill.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: point the director at share-first channels rules"
```

### Task 2: 视频号计划字段的软检查

**Files:**
- Create: `services/premium_video/channels_plan.py`
- Modify: `services/premium_video/content_studio_brief.py`（`_studio_summary_text`）
- Test: `tests/test_channels_plan.py`

**Interfaces:**
- Consumes: Task 1 的字段名
- Produces:
  - `channels_target(plan: dict) -> bool`
  - `channels_plan_warnings(plan: dict) -> list[str]`
  - 常量 `QUADRANTS`、`TEMPLATES`、`SLANG`

- [ ] **Step 1: 写失败测试**

```python
from services.premium_video.channels_plan import channels_plan_warnings, channels_target


def _plan(**meta):
    meta.setdefault("platform", "wechat_channels")
    return {"meta": meta, "lines": [{"text": "对账会先被拿走。"}, {"text": "转给同事。"}]}


def test_other_platforms_get_no_warnings():
    plan = {"meta": {"platform": "douyin"}, "lines": []}
    assert channels_target(plan) is False
    assert channels_plan_warnings(plan) == []


def test_missing_share_fields_warn_but_stay_a_list():
    warnings = channels_plan_warnings(_plan())
    assert any("angle" in item for item in warnings)
    assert any("share_line" in item for item in warnings)
    assert any("forward_reason" in item for item in warnings)


def test_one_person_without_quote_warns():
    warnings = channels_plan_warnings(_plan(
        template="one_person",
        angle={"quadrant": "life_impact", "audience": "会计", "impact": "对账", "source_quote": ""},
        share_line="对账会先被拿走",
        forward_reason="转给同事",
    ))
    assert any("source_quote" in item for item in warnings)


def test_long_sentence_and_slang_warn():
    plan = _plan(
        angle={"quadrant": "life_impact", "audience": "会计", "impact": "对账", "source_quote": "原文"},
        template="list3",
        share_line="对账会先被拿走",
        forward_reason="转给同事",
    )
    plan["lines"] = [{"text": "这件事情真的是太绝了我们一定要马上搞清楚它到底影响谁的饭碗。"}]
    warnings = channels_plan_warnings(plan)
    assert any("20" in item for item in warnings)
    assert any("绝了" in item for item in warnings)


def test_complete_plan_has_no_warnings():
    plan = _plan(
        angle={
            "quadrant": "life_impact",
            "audience": "做财务的上班族",
            "impact": "对账会先被接手",
            "source_quote": "对账岗位在收缩",
        },
        template="list3",
        share_line="对账会先被拿走",
        forward_reason="转给那个天天对账的同事",
    )
    assert channels_plan_warnings(plan) == []
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_plan.py -v`

Expected: FAIL，`channels_plan` 无法导入。

- [ ] **Step 3: 实现检查，并写进工作室摘要**

`services/premium_video/channels_plan.py`：

```python
"""Soft checks for a WeChat Channels plan. Never a publish or narrate gate."""
from __future__ import annotations

import re

QUADRANTS = frozenset({
    "tech_breakthrough",
    "industry_judgment",
    "term_explainer",
    "life_impact",
})
TEMPLATES = frozenset({"list3", "news_translate", "one_person"})
SLANG = ("yyds", "绝了", "破防", "卷")
_SENTENCE = re.compile(r"[^。！？!?]+[。！？!?]?")


def _meta(plan: dict) -> dict:
    meta = plan.get("meta") if isinstance(plan.get("meta"), dict) else {}
    return meta


def channels_target(plan: dict) -> bool:
    return str(_meta(plan).get("platform") or "") == "wechat_channels"


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE.findall(text or "") if part.strip()]


def channels_plan_warnings(plan: dict) -> list[str]:
    if not channels_target(plan):
        return []
    meta = _meta(plan)
    warnings: list[str] = []
    angle = meta.get("angle") if isinstance(meta.get("angle"), dict) else {}
    if not angle:
        warnings.append("还没有 angle。先写这篇文章影响谁。")
    else:
        quadrant = str(angle.get("quadrant") or "")
        if quadrant not in QUADRANTS:
            warnings.append("angle.quadrant 要是 tech_breakthrough、industry_judgment、term_explainer 或 life_impact。")
        if not str(angle.get("audience") or "").strip():
            warnings.append("angle.audience 还空着。")
        if not str(angle.get("impact") or "").strip():
            warnings.append("angle.impact 还空着。")
    template = str(meta.get("template") or "list3")
    if template not in TEMPLATES:
        warnings.append("template 要是 list3、news_translate 或 one_person。")
    if template == "one_person" and not str(angle.get("source_quote") or "").strip():
        warnings.append("one_person 需要 angle.source_quote。文章里没有真人就改用 list3。")
    share = str(meta.get("share_line") or "").strip()
    if not share:
        warnings.append("还没有 share_line。")
    elif len(share) > 25:
        warnings.append("share_line 超过 25 字。")
    else:
        spoken = "\n".join(
            str(row.get("text") or "")
            for row in plan.get("lines") or []
            if isinstance(row, dict)
        )
        if share not in spoken:
            warnings.append("share_line 没有出现在口播里。")
    if not str(meta.get("forward_reason") or "").strip():
        warnings.append("还没有 forward_reason。结尾要说转给谁。")
    for row in plan.get("lines") or []:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "")
        for sentence in _sentences(text):
            if len(sentence) > 20:
                warnings.append(f"有一句超过 20 字：{sentence[:20]}")
                break
        for word in SLANG:
            if word in text:
                warnings.append(f"口播里有网络梗「{word}」。")
    return warnings
```

在 `content_studio_brief._studio_summary_text` 末尾、`return` 之前（函数现在用 `"\n".join(lines)` 返回；保持这个返回方式）追加：

```python
    from services.premium_video.channels_plan import channels_plan_warnings

    for warning in channels_plan_warnings(plan):
        lines.append(f"视频号提醒：{warning}")
```

若该函数目前是直接 `return "\n".join(lines)`，把这三行放在 join 之前。不要把 warning 写成会挡住 `narrate` 的原因。`plan_readiness.narrate_block_reason` 保持只检查有没有口播句。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_plan.py tests/test_premium_content_studio.py -v`

Expected: PASS。原有工作室测试不因摘要多一行而失败；若某个测试对摘要全文做了相等比较，只放宽那一条断言，不要删掉警告。

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/channels_plan.py services/premium_video/content_studio_brief.py tests/test_channels_plan.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: warn when a channels plan has no share reason"
```

### Task 3: 发布硬闸（禁词、公众人物、未授权出镜、AI 声明）

**Files:**
- Create: `services/premium_video/channels_compliance.py`
- Modify: `services/premium_video/publish_task.py`（`validate_publish_payload` 通过之后、写 `PublishJob` 之前）
- Modify: `src/db/models/premium_video.py`（`PresenterProfile`）
- Create: `src/db/channels_schema.py`
- Modify: `src/db/engine.py`（`ensure_premium_job_columns` 调用旁）
- Modify: `services/premium_video/profiles.py`（`_assign_profile` 末尾）
- Modify: `api/routes/digital_human_routes.py`（`_profile_payload`）
- Modify: `static/digital_human.html`、`static/js/digital_human.js`
- Test: `tests/test_channels_compliance.py`

**Interfaces:**
- Consumes: `plan.meta.uses_public_figure`、`plan.meta.platform`；`PresenterProfile.likeness_authorized: bool`
- Produces:
  - `AI_DISCLOSURE = "本视频含 AI 生成内容"`
  - `channels_block_reason(plan: dict, *, platform: str, likeness_authorized: bool, title: str, description: str) -> str` 空字符串表示通过
  - `with_ai_disclosure(description: str, *, limit: int = 1000) -> str`
  - `uses_on_camera(plan: dict) -> bool`

- [ ] **Step 1: 写失败测试**

```python
from services.premium_video.channels_compliance import (
    AI_DISCLOSURE,
    channels_block_reason,
    uses_on_camera,
    with_ai_disclosure,
)


def _plan(on_camera=False, public=False):
    return {
        "meta": {"platform": "wechat_channels", "uses_public_figure": public},
        "lines": [{"text": "对账会先被拿走。", "on_camera": on_camera}],
    }


def test_douyin_is_not_blocked():
    assert channels_block_reason(
        _plan(on_camera=True),
        platform="douyin",
        likeness_authorized=False,
        title="月入十万",
        description="",
    ) == ""


def test_unauthorized_on_camera_blocks():
    reason = channels_block_reason(
        _plan(on_camera=True),
        platform="wechat_channels",
        likeness_authorized=False,
        title="对账",
        description=AI_DISCLOSURE,
    )
    assert "授权" in reason


def test_authorized_on_camera_passes():
    assert channels_block_reason(
        _plan(on_camera=True),
        platform="wechat_channels",
        likeness_authorized=True,
        title="对账",
        description=AI_DISCLOSURE,
    ) == ""


def test_income_and_public_figure_block():
    assert "月入" in channels_block_reason(
        _plan(), platform="wechat_channels", likeness_authorized=True,
        title="月入十万", description=AI_DISCLOSURE,
    )
    assert "公众人物" in channels_block_reason(
        _plan(public=True), platform="wechat_channels", likeness_authorized=True,
        title="对账", description=AI_DISCLOSURE,
    )


def test_disclosure_is_appended_and_kept_inside_the_limit():
    assert with_ai_disclosure("今天的对账").endswith(AI_DISCLOSURE)
    assert with_ai_disclosure(f"已经有了。{AI_DISCLOSURE}").count(AI_DISCLOSURE) == 1
    packed = with_ai_disclosure("字" * 1000, limit=1000)
    assert len(packed) <= 1000
    assert packed.endswith(AI_DISCLOSURE)


def test_on_camera_reads_plan_lines():
    assert uses_on_camera(_plan(on_camera=True)) is True
    assert uses_on_camera(_plan(on_camera=False)) is False
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_compliance.py -v`

Expected: FAIL，模块不存在。

- [ ] **Step 3: 实现闸、补列、勾选框**

`services/premium_video/channels_compliance.py`：

```python
"""Hard stops for WeChat Channels publish. Other platforms are untouched."""
from __future__ import annotations

AI_DISCLOSURE = "本视频含 AI 生成内容"
_BANNED = (
    "月入",
    "躺赚",
    "保证赚",
    "日入",
    "稳赚",
    "包治",
    "治愈率",
    "药到病除",
    "必涨",
    "稳赚不赔",
    "内幕消息",
    "荐股",
)


def uses_on_camera(plan: dict) -> bool:
    return any(
        isinstance(row, dict) and bool(row.get("on_camera"))
        for row in plan.get("lines") or []
    )


def with_ai_disclosure(description: str, *, limit: int = 1000) -> str:
    text = str(description or "").strip()
    if AI_DISCLOSURE in text:
        return text[:limit]
    suffix = f" {AI_DISCLOSURE}" if text else AI_DISCLOSURE
    room = limit - len(suffix)
    if room < 0:
        return AI_DISCLOSURE[:limit]
    return (text[:room].rstrip() + suffix).strip()


def channels_block_reason(
    plan: dict,
    *,
    platform: str,
    likeness_authorized: bool,
    title: str,
    description: str,
) -> str:
    if platform != "wechat_channels":
        return ""
    meta = plan.get("meta") if isinstance(plan.get("meta"), dict) else {}
    if bool(meta.get("uses_public_figure")):
        return "封面或出镜用了公众人物，视频号不能发。"
    if uses_on_camera(plan) and not likeness_authorized:
        return "出镜形象还没确认授权。到出镜方案里勾选「本人或已授权」再发。"
    blob = f"{title}\n{description}\n" + "\n".join(
        str(row.get("text") or "")
        for row in plan.get("lines") or []
        if isinstance(row, dict)
    )
    for word in _BANNED:
        if word in blob:
            return f"视频号文案里有「{word}」，先改掉再发。"
    if AI_DISCLOSURE not in description:
        return "视频号描述里还没有 AI 生成声明。"
    return ""
```

`PresenterProfile` 在 `created_at` 前加：

```python
likeness_authorized: Mapped[bool] = mapped_column(Boolean, default=False)
```

`src/db/channels_schema.py` 按 `src/db/premium_job_schema.py` 的写法：SQLite 用 `PRAGMA table_info`，缺列再 `ALTER TABLE`；Postgres 用 `ADD COLUMN IF NOT EXISTS`。两张表：

- `presenter_profiles.likeness_authorized BOOLEAN DEFAULT 0`（Postgres 用 `BOOLEAN DEFAULT FALSE`）
- `publisher_accounts.series_json TEXT DEFAULT '{}'`（Task 12 会读它；这一步把列加上，避免再改一次启动迁移）

在 `src/db/engine.py` 里 `ensure_premium_job_columns(_engine)` 之后调用 `ensure_channels_columns(_engine)`。

`profiles._assign_profile` 末尾：只有 payload 里带了这个键才赋值，避免旧客户端把已授权形象覆盖成 false。

```python
if "likeness_authorized" in payload:
    profile.likeness_authorized = bool(payload.get("likeness_authorized"))
```

`_profile_payload` 增加 `"likeness_authorized": bool(profile.likeness_authorized)`。

`static/digital_human.html` 的 `settings-grid` 里加：

```html
<label class="toggle-row">
    <input type="checkbox" id="likenessAuthorizedToggle">
    <span>本人或已授权（视频号出镜必选）</span>
</label>
```

`static/js/digital_human.js` 的 `profileBody().body` 加 `likeness_authorized: document.getElementById('likenessAuthorizedToggle').checked`。加载已有方案时（`preset_voice_id` 赋值附近）把勾选框设为 `Boolean(row.likeness_authorized)`。`clearEditing` 时取消勾选。

`publish_task.create_publish_task` 在 `validate_publish_payload` 通过之后：

```python
from services.premium_video.channels_compliance import (
    channels_block_reason,
    with_ai_disclosure,
)

plan = json.loads(job.plan_json or "{}")
if chosen.platform == "wechat_channels":
    description = with_ai_disclosure(description or "")
    authorized = False
    if job.profile_id:
        from src.db.models.premium_video import PresenterProfile
        host = session.get(PresenterProfile, job.profile_id)
        authorized = bool(host and host.likeness_authorized)
    blocked = channels_block_reason(
        plan,
        platform=chosen.platform,
        likeness_authorized=authorized,
        title=title,
        description=description,
    )
    if blocked:
        return _fail(blocked)
```

`description` 用补过声明的值写入 `PublishJob`。非视频号账号不改描述。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_compliance.py tests/test_premium_video_schema.py -v`

Expected: PASS

出镜页是界面改动。启动应用后打开数字人方案页，确认勾选「本人或已授权」保存后再打开，勾选还在。没有浏览器时说明没做这一步。

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/channels_compliance.py services/premium_video/publish_task.py services/premium_video/profiles.py src/db/models/premium_video.py src/db/channels_schema.py src/db/engine.py api/routes/digital_human_routes.py static/digital_human.html static/js/digital_human.js tests/test_channels_compliance.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: block unauthorized or banned channels publishes"
```

### Task 4: 视频号发布页尝试勾选 AI 声明

**Files:**
- Modify: `services/publishing/adapters/wechat_channels_form.py`
- Modify: `services/publishing/adapters/wechat_channels.py`（`declare_wechat_original` 成功或失败之后、确认描述之前）
- Test: `tests/test_wechat_channels_ai_declaration.py`

**Interfaces:**
- Consumes: `AI_DISCLOSURE` 不在这里用。点击只认页面文案。
- Produces: `declare_wechat_ai_generated(page, *, timeout_ms: int) -> bool`

- [ ] **Step 1: 写失败测试**

```python
from services.publishing.adapters.wechat_channels_form import declare_wechat_ai_generated


class _Locator:
    def __init__(self, page, label):
        self.page = page
        self.label = label

    @property
    def first(self):
        return self

    def click(self, timeout=0):
        self.page.clicks.append(self.label)
        if self.label not in self.page.present:
            raise RuntimeError("missing")


class _Page:
    def __init__(self, present):
        self.present = present
        self.clicks = []

    def get_by_text(self, label, exact=False):
        return _Locator(self, label)


def test_clicks_the_first_label_that_exists():
    page = _Page({"内容由 AI 生成"})
    assert declare_wechat_ai_generated(page, timeout_ms=1000) is True
    assert page.clicks == ["内容由AI生成", "内容由 AI 生成"]


def test_missing_button_returns_false():
    page = _Page(set())
    assert declare_wechat_ai_generated(page, timeout_ms=1000) is False
```

`_Locator.click` 在文案不在 `present` 里时抛异常，函数应吞掉并试下一句。两个都不在时返回 False。

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_wechat_channels_ai_declaration.py -v`

Expected: FAIL，函数未定义。

- [ ] **Step 3: 实现并接上发布**

在 `wechat_channels_form.py` 增加：

```python
def declare_wechat_ai_generated(page: Page, *, timeout_ms: int) -> bool:
    """Click an AI-generated declaration when the composer shows one."""
    for label in ("内容由AI生成", "内容由 AI 生成"):
        try:
            locator = page.get_by_text(label, exact=False).first
            locator.click(timeout=min(timeout_ms, 3_000))
            return True
        except Exception:
            continue
    return False
```

`wechat_channels.py` 在声明原创的 if 块之后：

```python
from services.publishing.adapters.wechat_channels_form import declare_wechat_ai_generated

pause_publish_step(page, "AI 生成声明")
if not declare_wechat_ai_generated(page, timeout_ms=min(self.upload_timeout_sec * 1000, 8_000)):
    logger.warning("视频号页面上没有点到 AI 生成声明，描述里已保留文字声明")
```

点不到不影响发表。描述里的文字声明来自 Task 3。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_wechat_channels_ai_declaration.py -v`

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/publishing/adapters/wechat_channels_form.py services/publishing/adapters/wechat_channels.py tests/test_wechat_channels_ai_declaration.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: tick the channels AI declaration when the button exists"
```

### Task 5: 成片左下角的 AI 小字

**Files:**
- Modify: `services/premium_video/render_props.py`（`build_narrated_cut_props` 的返回字典）
- Modify: `remotion/src/compositions/NarratedCut.tsx`（`NarratedCutProps` 与 `AbsoluteFill` 内、字幕层之前）
- Test: `tests/test_channels_ai_label_props.py`

**Interfaces:**
- Consumes: `channels_target`、`AI_DISCLOSURE`
- Produces: props 字段 `aiDisclosure: str`。非视频号任务为 `""`。

- [ ] **Step 1: 写失败测试**

```python
from types import SimpleNamespace

from services.premium_video.render_props import build_narrated_cut_props
from services.premium_video.channels_compliance import AI_DISCLOSURE


def _job(platform):
    import json
    plan = {"meta": {"platform": platform}, "lines": [{"id": "l1", "text": "对账会先被拿走。"}]}
    return SimpleNamespace(plan_json=json.dumps(plan), timeline_json="{}", materials_json="{}")


def test_channels_props_carry_the_disclosure():
    assert build_narrated_cut_props(_job("wechat_channels"))["aiDisclosure"] == AI_DISCLOSURE


def test_other_platforms_leave_the_label_blank():
    assert build_narrated_cut_props(_job("douyin"))["aiDisclosure"] == ""
```

若 `build_narrated_cut_props` 还读取别的属性，在 `SimpleNamespace` 上补空字符串，让它走到返回字典。不要为这个测试去连数据库。

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_ai_label_props.py -v`

Expected: FAIL，返回值没有 `aiDisclosure`。

- [ ] **Step 3: 写入 props 和画面**

`build_narrated_cut_props` 的返回字典加：

```python
from services.premium_video.channels_compliance import AI_DISCLOSURE
from services.premium_video.channels_plan import channels_target

"aiDisclosure": AI_DISCLOSURE if channels_target(plan) else "",
```

`NarratedCutProps` 加 `aiDisclosure?: string`。组件参数默认 `aiDisclosure = ''`。在字幕层之前放：

```tsx
{aiDisclosure ? (
  <div style={{
    position: 'absolute',
    left: 28,
    bottom: 28,
    color: 'rgba(255,255,255,0.85)',
    fontSize: 22,
    fontFamily: fonts.notoSansSc,
  }}
  >
    {aiDisclosure}
  </div>
) : null}
```

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_ai_label_props.py tests/test_premium_render_props.py -v`

Expected: PASS。Remotion 这层没有单测；不要为了小字去跑整次出片。

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/render_props.py remotion/src/compositions/NarratedCut.tsx tests/test_channels_ai_label_props.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: show the AI disclosure on channels cuts"
```

---

## P1：标题、封面、语速、审片

### Task 6: 视频号标题公式和 lint

**Files:**
- Modify: `services/premium_video/title_suggestions.py`
- Test: `tests/test_channels_titles.py`

**Interfaces:**
- Consumes: 无（不读 `channels_plan`，避免循环导入）
- Produces: 每个候选多两个键：`formula: str`、`lint: list[str]`。`formula` 为 `identity_call` | `number_promise` | `counter_intuitive` | `suspense_gap` | `comparison` | `unclassified`。只对 `platform_id == "wechat_channels"` 的候选按「无 lint 优先」排序，其它平台保持原顺序。

- [ ] **Step 1: 写失败测试**

```python
from services.premium_video.title_suggestions import annotate_title, build_title_suggestions


def test_formula_priority():
    assert annotate_title("做财务的注意了")["formula"] == "identity_call"
    assert annotate_title("3个工具省一半")["formula"] == "number_promise"
    assert annotate_title("AI先取代的不是工人")["formula"] == "counter_intuitive"
    assert annotate_title("这事大厂没告诉你")["formula"] == "suspense_gap"
    assert annotate_title("同样加班他更早走")["formula"] == "comparison"


def test_channels_lint_flags_length_slang_and_income():
    long = annotate_title("这是一个明显超过十二个字的标题", platform_id="wechat_channels")
    assert any("12" in item for item in long["lint"])
    shock = annotate_title("震惊市场", platform_id="wechat_channels")
    assert any("震惊" in item for item in shock["lint"])
    money = annotate_title("月入三万", platform_id="wechat_channels")
    assert any("月入" in item for item in money["lint"])
    assert annotate_title("月入三万", platform_id="douyin")["lint"] == []


def test_channels_candidates_put_clean_titles_first():
    plan = {
        "viral_copy_draft": {
            "channels": {
                "title": "震惊这是一个很长的标题啊",
                "hook": "做财务的注意",
            }
        }
    }
    payload = build_title_suggestions(plan)
    row = next(item for item in payload["by_platform"] if item["platform_id"] == "wechat_channels")
    assert row["candidates"][0]["lint"] == []
    assert row["candidates"][0]["formula"] == "identity_call"
```

`build_title_suggestions` 的返回里已有 `by_platform`。测试若发现顶层没有 `candidates`，不要去造这个键，只断言 `by_platform`。

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_titles.py -v`

Expected: FAIL，`annotate_title` 不存在。

- [ ] **Step 3: 实现标注**

判定顺序固定，先命中先返回：

1. 含「注意了」或以「做」开头且含「的」→ `identity_call`
2. 含阿拉伯数字 → `number_promise`
3. 含「不是」「反而」或以「先」开头 → `counter_intuitive`
4. 含「没告诉」「为什么」「真相」→ `suspense_gap`
5. 含「同样」或「比」→ `comparison`
6. 否则 `unclassified`

视频号 `lint`：

- `len(text) > 12` → `超过 12 字`
- 前 6 字去掉标点后，只剩「震惊」「注意」「快看」「居然」「竟然」「天呐」之一或为空 → `前 6 字没有信息`
- 含 `yyds`、`绝了`、`破防` → `有网络梗`
- 含 Task 3 的 `_BANNED` 任一词 → `有禁词`。从 `channels_compliance` 引出词表常量给两边用，不要复制一份后各改各的。把 `_BANNED` 改名为 `BANNED_PHRASES` 并在 Task 3 的模块里导出；Task 6 再改调用。若 Task 3 已提交，这一步只改名字并让旧测试继续通过。

排序只发生在 `wechat_channels` 的 `picks` 满 5 条之前：先收 `lint` 为空的，再收有 lint 的。`_clip` 仍按平台 `max_title_length` 截断；lint 用截断前的原文，这样「超过 12 字」不会被 30 字上限截掉后消失。实现时把原文交给 `annotate_title`，展示文本仍用 `_clip`。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_titles.py tests/test_premium_content_studio.py -v`

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/title_suggestions.py services/premium_video/channels_compliance.py tests/test_channels_titles.py tests/test_channels_compliance.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: score channels titles against the five formulas"
```

### Task 7: 封面 brief 的短句和禁忌

**Files:**
- Modify: `services/premium_video/cover_brief.py`
- Modify: `services/premium_video/channels_plan.py`（`channels_plan_warnings` 增加封面两条）
- Test: `tests/test_channels_cover.py`

**Interfaces:**
- Consumes: `plan.meta.cover_text`、`plan.meta.series`、`plan.meta.platform`
- Produces: `brief["channels_cover"]` 字典，键为 `cover_text`、`cover_subject`、`cover_style`、`series_badge`、`avoid`。`cover_style` 恒为 `dark_bold`。`avoid` 恒为 `["AI 人脸", "四宫格", "满屏字"]`。

- [ ] **Step 1: 写失败测试**

```python
from services.premium_video.cover_brief import build_cover_brief
from services.premium_video.channels_plan import channels_plan_warnings


def test_channels_cover_uses_meta_text():
    plan = {
        "title": "AI先动的是加班",
        "meta": {"platform": "wechat_channels", "cover_text": "饭碗要变", "series": "周一清单"},
        "lines": [],
    }
    cover = build_cover_brief(plan, job_id="job-1")["channels_cover"]
    assert cover["cover_text"] == "饭碗要变"
    assert cover["cover_style"] == "dark_bold"
    assert cover["series_badge"] == "周一清单"
    assert "AI 人脸" in cover["avoid"]


def test_cover_text_falls_back_to_six_characters():
    plan = {"title": "对账岗位在收缩", "meta": {"platform": "wechat_channels"}, "lines": []}
    cover = build_cover_brief(plan, job_id="job-2")["channels_cover"]
    assert cover["cover_text"] == "对账岗位在收"
    assert len(cover["cover_text"]) <= 6


def test_cover_matching_the_title_warns():
    plan = {
        "meta": {
            "platform": "wechat_channels",
            "cover_text": "对账",
            "angle": {"quadrant": "life_impact", "audience": "会计", "impact": "对账", "source_quote": "原文"},
            "template": "list3",
            "share_line": "对账会先被拿走",
            "forward_reason": "转给同事",
        },
        "title": "对账",
        "lines": [{"text": "对账会先被拿走。"}],
    }
    assert any("cover_text" in item for item in channels_plan_warnings(plan))
```

非视频号的 brief 仍要有 `channels_cover`，但 `cover_text` 为 `""`，这样旧调用方忽略该键即可。

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_cover.py -v`

Expected: FAIL，没有 `channels_cover`。

- [ ] **Step 3: 实现**

`build_cover_brief` 在返回前写入 `channels_cover`。视频号：`cover_text` 取 `plan.meta.cover_text`，空则取 `title_line` 的前 6 个字。`cover_subject` 取 `plan.meta.cover_subject` 或 `""`。`series_badge` 取 `plan.meta.series` 或 `""`。把 `cover_text` 写进 brief 的 markdown（`write_cover_brief` 已有的标题列表下面加一行「封面大字」）。

`channels_plan_warnings` 在视频号分支追加：

- `cover_text` 超过 6 字
- `cover_text` 非空且等于 `plan["title"]` 或等于视频号标题候选的全文

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_cover.py tests/test_channels_plan.py tests/test_premium_content_studio.py -v`

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/cover_brief.py services/premium_video/channels_plan.py tests/test_channels_cover.py tests/test_channels_plan.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: give channels covers a six-character line"
```

### Task 8: 视频号预置音色放慢 15%

**Files:**
- Modify: `services/premium_video/narration.py`（`production_backends` 与 `apply_narration`）
- Test: `tests/test_channels_tts_rate.py`

**Interfaces:**
- Consumes: `channels_target(plan)`
- Produces: `edge_rate_for_plan(plan: dict) -> str`，视频号返回 `"-15%"`，否则 `"+0%"`。只传给 `edge_tts.Communicate` 的 `rate`。克隆音色（IndexTTS）不改速率。

- [ ] **Step 1: 写失败测试**

```python
from services.premium_video.narration import edge_rate_for_plan


def test_channels_voice_is_slower():
    assert edge_rate_for_plan({"meta": {"platform": "wechat_channels"}}) == "-15%"


def test_other_platforms_keep_the_default_rate():
    assert edge_rate_for_plan({"meta": {"platform": "douyin"}}) == "+0%"
    assert edge_rate_for_plan({}) == "+0%"
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_tts_rate.py -v`

Expected: FAIL

- [ ] **Step 3: 把 rate 传给 edge-tts**

```python
def edge_rate_for_plan(plan: dict) -> str:
    from services.premium_video.channels_plan import channels_target
    return "-15%" if channels_target(plan) else "+0%"
```

`production_backends(rate: str = "+0%")` 把 `rate` 放进闭包。`Communicate(text, voice, rate=rate, boundary="WordBoundary")`。`apply_narration` 调用 `production_backends(rate=edge_rate_for_plan(plan))`。`profiles.py` 里试听仍调用 `production_backends()`，保持 `+0%`。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_tts_rate.py -v`

Expected: PASS。不要真的合成语音。

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/narration.py tests/test_channels_tts_rate.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: slow channels narration by fifteen percent"
```

### Task 9: 金句是否落在后段

**Files:**
- Modify: `services/premium_video/channels_plan.py`
- Modify: `services/premium_video/frame_review.py`（`review_frames` 拼 `note` 处）
- Modify: `services/premium_video/skills/frame_review.md`
- Test: `tests/test_channels_share_line_slot.py`

**Interfaces:**
- Consumes: `plan.meta.share_line`、`plan["lines"]`
- Produces: `share_line_warning(plan: dict) -> str`。口播行若自带 `duration`（秒）就用它；否则每行权重为 1。金句所在行的中点落在总长的 0.6 到 0.8 之外时返回一句警告，否则 `""`。

- [ ] **Step 1: 写失败测试**

```python
from services.premium_video.channels_plan import share_line_warning


def test_share_line_in_the_last_third_is_quiet():
    plan = {
        "meta": {"platform": "wechat_channels", "share_line": "对账会先被拿走"},
        "lines": [
            {"text": "开头", "duration": 10},
            {"text": "中间", "duration": 10},
            {"text": "对账会先被拿走", "duration": 10},
            {"text": "结尾", "duration": 5},
        ],
    }
    assert share_line_warning(plan) == ""


def test_share_line_in_the_opening_warns():
    plan = {
        "meta": {"platform": "wechat_channels", "share_line": "对账会先被拿走"},
        "lines": [
            {"text": "对账会先被拿走", "duration": 5},
            {"text": "后面还有很多", "duration": 30},
        ],
    }
    assert "60%" in share_line_warning(plan)


def test_non_channels_plan_is_quiet():
    plan = {"meta": {"platform": "douyin", "share_line": "对账会先被拿走"}, "lines": [{"text": "对账会先被拿走"}]}
    assert share_line_warning(plan) == ""
```

中点计算：第三行从 20 秒开始、长 10 秒，中点 25 秒，总长 35 秒，25/35 ≈ 0.71，落在区间内。第二例中点在开头。

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_share_line_slot.py -v`

Expected: FAIL

- [ ] **Step 3: 实现并写进审片备注**

`share_line_warning` 找不到金句或没有行时返回 `""`（缺金句已由 `channels_plan_warnings` 报过）。中点落在区间外时返回这句，测试靠里面的 `60%`：

```python
return "share_line 不在全片 60% 到 80% 之间。"
```

`review_frames` 在拼 `checklist_note` 之后，若 `share_line_warning(plan)` 非空，把它加进 `note`。`plan` 用该函数已经读到的 plan。不要新增 checklist 布尔项，避免旧测试对四个键做相等比较时失败。

`frame_review.md` 的人工核对列表加一条：视频号核对 `share_line` 是否在全片 60%–80%，以及结尾是否念了 `forward_reason`。`note` 里的程序警告只覆盖位置。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_share_line_slot.py tests/test_premium_frame_review.py -v`

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/channels_plan.py services/premium_video/frame_review.py services/premium_video/skills/frame_review.md tests/test_channels_share_line_slot.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: flag a channels share line that lands too early"
```

---

## P2：数据、发布套件、拆解卡片

### Task 10: 战报按转发率分组

**Files:**
- Create: `services/copy_agent/channels_prior.py`
- Modify: `services/copy_agent/battle_report.py`（`_row` 与 `build_battle_report`）
- Test: `tests/test_channels_forward_rate.py`

**Interfaces:**
- Consumes: 快照上已有的 `share_count`、`view_count`。`PublishJob.source_type == "premium_video"` 时，`source_id` 是 `PremiumVideoJob.id`，从 `plan_json` 读 `meta.angle.quadrant`、`meta.template`、`meta.changed_variable`。
- Produces:
  - `forward_rate(share: int | None, views: int | None) -> float | None`
  - `group_forward_rates(rows: list[dict]) -> list[dict]`，每组含 `quadrant`、`template`、`count`、`mean_rate`。`forward_rate` 为 `None` 的行不进组。

- [ ] **Step 1: 写失败测试**

```python
from services.copy_agent.channels_prior import forward_rate, group_forward_rates


def test_rate_needs_views():
    assert forward_rate(10, 100) == 0.1
    assert forward_rate(10, 0) is None
    assert forward_rate(None, 100) is None


def test_groups_ignore_empty_rates_and_need_no_database():
    rows = [
        {"quadrant": "life_impact", "template": "list3", "forward_rate": 0.2},
        {"quadrant": "life_impact", "template": "list3", "forward_rate": 0.4},
        {"quadrant": "life_impact", "template": "list3", "forward_rate": None},
        {"quadrant": "term_explainer", "template": "news_translate", "forward_rate": 0.1},
    ]
    groups = group_forward_rates(rows)
    listed = next(item for item in groups if item["template"] == "list3")
    assert listed["count"] == 2
    assert listed["mean_rate"] == 0.3
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_forward_rate.py -v`

Expected: FAIL

- [ ] **Step 3: 实现并挂到战报**

`forward_rate`：`views` 不是正整数就返回 `None`；`share` 不是整数时按 0。`group_forward_rates` 用 `(quadrant, template)` 分组，`mean_rate` 为算术平均。

`battle_report._row` 增加 `view_count` 和 `forward_rate`。保留原来的 `ratio`（转发/点赞）和 `ratio_note`。`build_battle_report` 对 `source_type == "premium_video"` 的任务解析 plan，把 `quadrant`、`template`、`changed_variable` 放进行；解析失败就用空字符串。返回值增加 `"channels_groups": group_forward_rates(rows)`。

现有战报测试若用全等比较字典，只给断言补上新键，不要改旧键的含义。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_forward_rate.py -v`

再跑仓库里名字含 `battle_report` 的测试：

Run: `.\venv\Scripts\python.exe -m pytest tests -k battle_report -v`

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/copy_agent/channels_prior.py services/copy_agent/battle_report.py tests/test_channels_forward_rate.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: report channels forward rate by angle and template"
```

### Task 11: 打法排序的先验分

**Files:**
- Modify: `services/copy_agent/channels_prior.py`
- Modify: `services/copy_agent/pattern_ranking.py`（`choose_playbook_from_ranking`）
- Test: `tests/test_channels_prior.py`

**Interfaces:**
- Consumes: `group_forward_rates` 的输出
- Produces: `prior_for(groups: list[dict], *, quadrant: str, template: str) -> float`。该组 `count < 5` 时返回 `0.0`。否则返回 `clamp(mean_rate - 全部组的平均 mean_rate, -0.05, 0.05)`。
- `choose_playbook_from_ranking(..., priors: dict[str, float] | None = None)`。`priors` 的键是 `cluster_key`。`None` 时行为与现在一致。有值时，只在 `confidence != "high"` 的情况下把先验加到 `ranked` 分数上再比较差距。`confidence == "high"` 仍用模型选中的版本。

- [ ] **Step 1: 写失败测试**

```python
from services.copy_agent.channels_prior import prior_for
from services.copy_agent.pattern_ranking import choose_playbook_from_ranking


def _groups(count, mean):
    return [{"quadrant": "life_impact", "template": "list3", "count": count, "mean_rate": mean}]


def test_prior_stays_zero_under_five_samples():
    assert prior_for(_groups(4, 0.9), quadrant="life_impact", template="list3") == 0.0


def test_prior_is_clamped():
    groups = _groups(5, 0.5) + [
        {"quadrant": "term_explainer", "template": "news_translate", "count": 5, "mean_rate": 0.1}
    ]
    value = prior_for(groups, quadrant="life_impact", template="list3")
    assert value == 0.05


def test_high_confidence_ignores_priors():
    parsed = {
        "chosen_cluster_key": "a",
        "confidence": "high",
        "ranked": [
            {"cluster_key": "a", "score": 0.4},
            {"cluster_key": "b", "score": 0.9},
        ],
    }
    candidates = [
        {"cluster_key": "a", "representative_version_id": "ver-a"},
        {"cluster_key": "b", "representative_version_id": "ver-b"},
    ]
    chosen, fallback, _recommended = choose_playbook_from_ranking(
        parsed, candidates, current_version_id="ver-current", priors={"b": 0.05}
    )
    assert chosen == "ver-a"
    assert fallback is False
```

`choose_playbook_from_ranking` 的返回是 `(version_id, fallback, recommended_id)`。以 `pattern_ranking.py` 里现有实现为准；若第三个值的含义与测试注释不一致，改测试里的解包，不要改函数的返回顺序。

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_prior.py -v`

Expected: FAIL，`prior_for` 不存在；`priors` 是意外参数。

- [ ] **Step 3: 实现**

`prior_for` 按接口实现。全部组的平均只统计 `count >= 5` 的组。

`choose_playbook_from_ranking` 增加关键字参数 `priors=None`。在算出 `scores` 之后：

```python
if priors and str(parsed.get("confidence") or "").strip().lower() != "high":
    scores = [(key, value + float(priors.get(key) or 0)) for key, value in scores]
    scores.sort(key=lambda item: item[1], reverse=True)
```

这一步不把先验写进 `rank_playbook_for_material` 的数据库查询。调用方下一轮若要接上，自己把 `channels_groups` 算成 `{cluster_key: prior}` 再传入。本任务只保证函数可用、默认参数不改变旧测试。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_prior.py tests/test_channels_forward_rate.py -v`

再跑现有 ranking 测试：

Run: `.\venv\Scripts\python.exe -m pytest tests -k "pattern_ranking or playbook_rank" -v`

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/copy_agent/channels_prior.py services/copy_agent/pattern_ranking.py tests/test_channels_prior.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: let channels forward-rate nudge a low-confidence playbook pick"
```

### Task 12: 首评、群配语、栏目

**Files:**
- Create: `services/premium_video/channels_kit.py`
- Modify: `services/premium_video/publish_copy.py`（`build_all_publish_copy`）
- Modify: `services/premium_video/publish_task.py`（视频号且 `comment_question` 非空、任务还没有首评时写入 `first_comment_text`）
- Modify: `src/db/models/publishing.py`（`PublisherAccount.series_json`）
- Test: `tests/test_channels_kit.py`

**Interfaces:**
- Consumes: `plan.meta.forward_reason`、`comment_question`、`series`。`PublisherAccount.series_json` 已在 Task 3 补列。
- Produces:
  - `build_channels_kit(plan: dict) -> dict`，键 `first_comment`、`group_share_texts`（正好 3 条）、`series`。非视频号返回三个空值（`series` 为 `{}`，文案为空列表）。
  - `parse_series(raw: str | None) -> dict`，非法 JSON 返回 `{}`。栏目不自动排期。
  - `set_account_series(session, account_id: str, series: dict) -> dict`。把 `series` 用 `json.dumps` 写入 `PublisherAccount.series_json`，账号不存在时抛 `ValueError("账号不存在")`。只接受键 `name`、`badge`、`opening`、`closing`，其它键丢掉。`name` 为空则写成 `"{}"`。

- [ ] **Step 1: 写失败测试**

```python
from services.premium_video.channels_kit import build_channels_kit, parse_series


def test_kit_uses_the_question_and_the_reason():
    plan = {
        "meta": {
            "platform": "wechat_channels",
            "comment_question": "你们公司开始用 AI 报销了吗？",
            "forward_reason": "转给那个天天对账的同事",
            "series": "周一清单",
        }
    }
    kit = build_channels_kit(plan)
    assert kit["first_comment"] == "你们公司开始用 AI 报销了吗？"
    assert len(kit["group_share_texts"]) == 3
    assert all("转给那个天天对账的同事" in item for item in kit["group_share_texts"])
    assert kit["series"]["name"] == "周一清单"


def test_other_platforms_get_an_empty_kit():
    kit = build_channels_kit({"meta": {"platform": "douyin"}})
    assert kit["group_share_texts"] == []


def test_bad_series_json_is_empty():
    assert parse_series("{") == {}
    assert parse_series('{"name":"周一清单"}')["name"] == "周一清单"


def test_set_account_series_keeps_only_the_four_keys():
    from services.premium_video.channels_kit import set_account_series

    class _Account:
        series_json = "{}"

    class _Session:
        def get(self, model, account_id):
            return _Account()

    saved = set_account_series(_Session(), "acc-1", {"name": "周一清单", "badge": "清单", "extra": "丢掉"})
    assert saved == {"name": "周一清单", "badge": "清单"}
    assert "opening" not in saved
```

`set_account_series` 的测试不连数据库：`session.get` 返回一个带 `series_json` 的对象即可。实现里用 `session.get(PublisherAccount, account_id)`。空 `name` 时把 `series_json` 写成 `"{}"` 并返回 `{}`。

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_kit.py -v`

Expected: FAIL

- [ ] **Step 3: 实现**

三条群配语用固定句式，不调用模型：

1. `这条我讲得对不对：{forward_reason}`
2. `想转给具体的人：{forward_reason}`
3. `你们那边是不是也这样？{forward_reason}`

`first_comment` 用 `comment_question`，空则 `""`。`series` 在 plan 里只是字符串时变成 `{"name": 该字符串}`。

`build_all_publish_copy` 的返回加 `"channels_kit": build_channels_kit(plan)`。

`create_publish_task` 在视频号分支、硬闸通过之后：若 `PublishJob.first_comment_text` 还空，且 kit 的 `first_comment` 非空，写入它，并把 `comment_status` 保持为现有默认值（不要在这里发评）。

`PublisherAccount` 增加 `series_json: Mapped[str] = mapped_column(Text, default="{}")`。不另做设置页面。

```python
_SERIES_KEYS = ("name", "badge", "opening", "closing")


def set_account_series(session, account_id: str, series: dict) -> dict:
    from src.db.models.publishing import PublisherAccount

    account = session.get(PublisherAccount, account_id)
    if account is None:
        raise ValueError("账号不存在")
    name = str((series or {}).get("name") or "").strip()
    if not name:
        account.series_json = "{}"
        return {}
    kept = {key: str(series.get(key) or "").strip() for key in _SERIES_KEYS if str(series.get(key) or "").strip()}
    account.series_json = json.dumps(kept, ensure_ascii=False)
    return kept
```

导演仍把用户说的栏目名写进 `plan.meta.series`。账号上的 JSON 留给以后的设置入口调用 `set_account_series`。`channels_playbook.md` 已说明栏目名写进 plan，不必再改技能，除非 Task 1 的正文没有「用户指定了栏目」。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_kit.py tests/test_channels_compliance.py -v`

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/channels_kit.py services/premium_video/publish_copy.py services/premium_video/publish_task.py src/db/models/publishing.py tests/test_channels_kit.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: attach a channels comment and three forward blurbs"
```

### Task 13: 下一条开场，以及拆解卡片

**Files:**
- Modify: `services/premium_video/channels_kit.py`
- Create: `services/viral_ref/share_card.py`
- Modify: `services/viral_ref/jobs.py`（`analyze_job` 写 blueprint 之前）
- Test: `tests/test_channels_next_hook.py`
- Test: `tests/test_viral_ref_share_card.py`

**Interfaces:**
- Consumes: `CommentInbox.content`。该表没有赞数，所以用调用方已经按 `commented_at` 倒序排好的文本，取第一条。
- Produces:
  - `next_hook_from_comments(texts: list[str]) -> str`。空列表返回 `""`。否则返回 `下一条可以用这条评论开场：` 加上第一条的前 40 个字。
  - `attach_share_card(blueprint: dict) -> dict`。写入 `blueprint["share_card"]`，不覆盖已有非空卡片。卡片键：`quadrant`、`title_formula`、`template`、`cover_text`、`why`、`reusable`。`cover_text` 取第一段 `on_screen_text` 的前 6 字，没有则为 `""`。`template` 只按 `duration_sec` 给提示：`<= 60` 为 `list3`，否则 `news_translate`。其余键为 `""`。

`why` 和 `reusable` 留给之后看拆解的人写。本任务不新增一次视觉模型调用。

- [ ] **Step 1: 写失败测试**

```python
from services.premium_video.channels_kit import next_hook_from_comments
from services.viral_ref.share_card import attach_share_card


def test_next_hook_uses_the_first_comment_only():
    text = next_hook_from_comments(["我们组已经在用自动报销了，后面还有很多字" * 3, "第二条"])
    assert text.startswith("下一条可以用这条评论开场：")
    assert len(text) <= len("下一条可以用这条评论开场：") + 40


def test_next_hook_is_empty_without_comments():
    assert next_hook_from_comments([]) == ""


def test_share_card_reads_the_opening_text_and_does_not_clobber():
    card = attach_share_card({
        "duration_sec": 45,
        "segments": [{"on_screen_text": "饭碗要变天"}],
    })["share_card"]
    assert card["cover_text"] == "饭碗要变"
    assert card["template"] == "list3"
    assert card["why"] == ""

    again = attach_share_card({"share_card": {"why": "已经写过"}, "duration_sec": 90, "segments": []})
    assert again["share_card"]["why"] == "已经写过"
```

- [ ] **Step 2: 跑测试，确认失败**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_next_hook.py tests/test_viral_ref_share_card.py -v`

Expected: FAIL

- [ ] **Step 3: 实现并接到拆解结果**

`next_hook_from_comments` 按接口实现。不在这个任务里查数据库；评论列表由调用方准备。`build_channels_kit` 不调用它，避免发布文案生成时去扫评论表。

`attach_share_card` 按接口实现。`analyze_job` 在 `_write_json(job_blueprint_path(job_id), blueprint)` 之前执行 `blueprint = attach_share_card(blueprint)`。

- [ ] **Step 4: 跑测试，确认通过**

Run: `.\venv\Scripts\python.exe -m pytest tests/test_channels_next_hook.py tests/test_viral_ref_share_card.py tests/test_channels_kit.py -v`

Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add services/premium_video/channels_kit.py services/viral_ref/share_card.py services/viral_ref/jobs.py tests/test_channels_next_hook.py tests/test_viral_ref_share_card.py
git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com" commit -m "feat: add a channels follow-up hook and a breakdown share card"
```

---

## 规格覆盖自检

| 规格章节 | 任务 |
| --- | --- |
| 1 导演技能 | Task 1 |
| 2 默认打法与 CTA | Task 1 |
| 3 三个模板、30–60 秒 | Task 1、Task 2。不加长版 |
| 4 标题公式 | Task 6 |
| 5 封面 | Task 1 的 `cover_hook.md`、Task 7 |
| 6 合规闸 | Task 3、Task 4、Task 5 |
| 7 软检查与语速 | Task 2、Task 8、Task 9 |
| 8 栏目 | Task 12。只存名称，不排期 |
| 9 首评与群配语 | Task 12。下一条开场是 Task 13，用最新评论而不是赞数，因为 `comment_inbox` 没有赞 |
| 10 转发率与先验 | Task 10、Task 11 |
| 11 拆解同词汇 | Task 13。`why` / `reusable` 先留空，不新增模型调用 |

不做的事：90 秒和 3 分钟模板；按周一三五自动排期；自动把视频发到微信群；用模型判断封面是不是名人脸（改由 `uses_public_figure` 由导演填写）。

## 人工评审记录

| 项 | 结论 | 日期 |
| --- | --- | --- |
| 观众 | 每条任务由导演按文章判断 | 2026-12-01 |
| 长模板 | 本计划不做，维持 30–60 秒 | 2026-12-01 |
| AI 声明 | 描述和画面小字必有；页面按钮点得到才点 | 2026-12-01 |
| 转发率分母 | 用已有 `view_count`（视频号 `readCount`） | 2026-12-01 |
| 出镜授权 | 新列 `likeness_authorized`，默认 false，出镜页勾选 | 2026-12-01 |
