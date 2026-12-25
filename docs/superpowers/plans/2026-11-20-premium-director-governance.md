# 精品导演治理改进（借鉴 qiaomu-cut）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不大改 Remotion / DSH 架构的前提下，把 [qiaomu-cut-skill](https://github.com/joeseesun/qiaomu-cut-skill) 中可复用的「导演操作系统」——工作流路由、声画所有权、最小重跑、封面第 0 帧、分档验收与素材账本——落到 AINews 精品任务的技能、审片与质检上。

**Architecture:** 继续以 `PremiumVideoJob` + `plan.json` + `NarratedCut` 为唯一成片路径；借鉴乔木的 **spec 单源 + 阶段门 + 硬门报告** 思想，用 **导演技能文档、抽帧审片、`qa_json` 扩展、plan 可选字段** 表达，不引入 `qcut` CLI、不引入 `timeline.json` / ffmpeg-full 三档渲染栈。多制作路线（口播成片 / 概念动画加强 / 素材故事）先写成规格与导演路由表，再按需开放 plan 字段。

**Tech Stack:** Python 3.11、pytest（`.\venv\Scripts\python.exe -m pytest`）、现有 `services/premium_video/`、`frame_review.py`、`qa.py`、DSH `ainews-premium-tools.mjs`、Remotion `NarratedCut.tsx`、导演 `skills/*.md`。

**参考克隆（本地）：** `D:\git\AINews\agent-tools\qiaomu-cut-skill`（只读对照，不作为运行时依赖）。

## Global Constraints

- **不** 集成 `scripts/qcut.js`、33tc、ListenHub 音色契约、英文混剪工作流、Manim/HTML scene batch 整条管线。
- **不** 把成片从 Remotion 迁回 ffmpeg timeline；自定义 Composition 仍走现有 `plan.render.composition` 路径。
- 导演对话、计划模式 / 阶段闸、`tool_gate` 行为与 `docs/superpowers/plans/2026-11-14-media-agent-dsh.md` 一致；本计划只增规则与校验，不削弱闸。
- 默认竖屏 **1080×1920、24 fps**；技术 QA 基线保持现有 `qa.py`，仅扩展字段与平台化阈值。
- 乔木品牌 CTA（向阳乔木 / @vista8）**禁止**原样写入产品；只借「口播 + 画面双通道 CTA」结构，文案用 AINews / 任务级 `plan.meta.brand_cta`。
- 单测不访问外网；涉及 DSH 仅测 Python 桥与 JSON 契约。
- 不自动发桌面安装包；`bundle-resources` 与 DSH patch 仅在 Task 标明时同步。
- 提交用 `git -c user.name="Mingzhu Niu" -c user.email="aindy@126.com"`，不改 git config。

---

## 交付分期（建议执行顺序）

| 期 | 名称 | 可独立验收 |
| --- | --- | --- |
| P0 | 规格：多路线 + 验收定义 | 文档评审 |
| P1 | 导演技能与参考 md | 单测 `test_premium_skills_catalog` / 导演 prompt 快照 |
| P2 | 抽帧审片强化 | `test_premium_frame_review` |
| P3 | 质检 `releaseReady` + 平台响度 | `test_premium_qa` |
| P4 | plan 素材账本（可选字段） | `test_premium_plan_provenance` |
| P5 | 用户反馈沉淀协议 | 文档 + `skills/user/README` |

---

## File map

| Path | Responsibility |
| --- | --- |
| `docs/superpowers/specs/2026-11-20-premium-production-routes.md` | 多制作路线 A/B/E、与乔木 workflow ID 对照、默认选型 |
| `services/premium_video/skills/production_routes.md` | 导演可读：意图 → `plan.meta.route` → 技能偏序 |
| `services/premium_video/skills/visual_ownership.md` | 一句一事、画面/字幕所有权、梗图 off 字幕 |
| `services/premium_video/skills/plan_invalidation.md` | 改 plan 后 narrate / avatar / render 最小重跑表 |
| `services/premium_video/skills/cover_hook.md` | 封面 = 第 0 帧、hook 可读、前 5 秒兑现 |
| `services/premium_video/skills/social_safe_zones.md` | 9:16 字幕与平台 UI 保守安全区（摘自乔木思路，AINews 像素值） |
| `services/premium_video/skills/feedback_evolution.md` | 用户偏好 → `skills/user/` 或项目规则 |
| `services/premium_video/skills/effect_library.md` | 增：禁用左侧色条装饰、机制镜与 `insert_motion` 指引 |
| `services/premium_video/skills.py` | `CATALOG` 摘要：路由、所有权、重跑、审片顺序 |
| `services/premium_video/turns.py` | 系统提示片段与 agree 后流程提示对齐 |
| `services/premium_video/frame_review.py` | 必抽 t=0、hook/CTA 点；返回 `checklist` |
| `services/premium_video/skills/frame_review.md` | 与代码一致的审片清单 |
| `services/premium_video/qa.py` | `profile`、`releaseReady`、平台 LUFS 目标 |
| `tests/test_premium_frame_review.py` | 抽帧点选择 |
| `tests/test_premium_qa.py` | releaseReady / 抖音 -14 等 |
| `tests/test_premium_plan_provenance.py` | plan 账本字段校验（若做 P4） |
| `desktop/bundle-resources/dsh/patches/ainews-premium-tools.mjs` | 仅当工具契约变时同步 |
| `desktop/dsh-patches/ainews-premium-tools.mjs` | 同上 |

---

## P0：多路线规格（设计闸门）

### Task 0: 撰写 `premium-production-routes` 规格

**Files:**
- Create: `docs/superpowers/specs/2026-11-20-premium-production-routes.md`

**内容要点（写入规格，不在此计划展开全文）：**

- **Route A — 口播资讯成片**（对标乔木 `talking-head` + `social-short`）：`select_playbook` → `write_copy` 口播段 → `select_effects` → `search_images` → `narrate` → 可选 `avatar` → `render` → `review_frames`。
- **Route B — 概念/机制加强**（对标 `explainer-social` 轻量子集）：在 A 上提高 `insert_motion`（`mechanism`/`chart`）与特效章「可见变化」要求；**不**上 HTML scene batch。
- **Route E — 素材故事**（对标 `stock-story`）：弱化数字人、强化配图密度与 `describe_images`；口播句子可略长但仍一章一事。
- 冲突时：**用户明确竖屏科普动画** → B；**纯口播精剪** → A；**几乎无出镜** → E。
- 验收：每路线列出 **必选技能序列**、**禁止跳过**（如 A 未成成片不得 `create_publish`）、**与 table-video 规则对齐**（一句一事、读字停住、1× 审片）。

- [x] **Step 1:** 起草规格，含与乔木 workflow ID 对照表。
- [x] **Step 2:** 团队评审勾选默认路线（自媒体 Agent 默认 **Route A**）。
- [x] **Step 3:** 规格定稿后再进入 P1 代码与技能引用 `plan.meta.route`。

---

## P1：导演技能包（高 ROI，无渲染改动）

### Task 1: `production_routes.md` + `plan.meta.route`

**Files:**
- Create: `services/premium_video/skills/production_routes.md`
- Modify: `services/premium_video/skills.py`（`CATALOG` 增加：读路由 md、写入/遵守 `plan.meta.route`）
- Modify: `services/premium_video/turns.py`（计划为空或换题时提示选 route）
- Test: 扩展 `tests/test_premium_skills_catalog.py`（或新建）断言 catalog 含 `production_routes` 关键字

**Interfaces:**
- `plan.meta.route`: `"talking_news" | "explainer_light" | "stock_story"`（字符串可扩展）
- 未写 route 时导演默认 `talking_news`，不写死工具参数

- [ ] **Step 1: Write the failing test** — catalog 含 `plan.meta.route` 说明。
- [ ] **Step 2: Run test** — 确认失败。
- [ ] **Step 3: Implement** md + catalog 片段。
- [ ] **Step 4: Run test** — 通过。

### Task 2: 声画所有权 `visual_ownership.md`

**Files:**
- Create: `services/premium_video/skills/visual_ownership.md`
- Modify: `services/premium_video/skills/caption_pages.md`（交叉引用）
- Modify: `services/premium_video/skills/effect_library.md`（杂志分栏与 headline 不与全句字幕重复）
- Modify: `services/premium_video/skills.py`

**规则摘要（须写入 md）：**
- 同一时刻 **只有一个视觉所有者** 承载完整句意：大字/数据卡 **或** 句级字幕，默认不同时铺满。
- `set_captions(words)` 跟读时，画面避免重复同句全文；数据用 `pop_number`，结论用 headline。
- `set_captions(off)` 用于梗图/画面自带文案镜。

- [ ] **Step 1–4:** 同上 TDD 风格（catalog 关键词测试 → 实现）。

### Task 3: 计划变更最小重跑 `plan_invalidation.md`

**Files:**
- Create: `services/premium_video/skills/plan_invalidation.md`
- Modify: `services/premium_video/skills.py`、`turns.py`

**矩阵（须写入 md）：**

| 变更 | narrate | avatar | render |
| --- | --- | --- | --- |
| `lines[].text` / 章节 copy | 是 | 若出镜句变 | 是 |
| 仅 `effect` / 特效技能 | 否 | 否 | 是 |
| 仅 `image_id` / 配图 | 否 | 否 | 是 |
| `set_captions` / plate / template | 否 | 否 | 是 |
| 出镜句增删 | 视配音 | 是 | 是 |

- [ ] **Step 1–4:** catalog 测试 + 文档 + 导演「改 plan 时在 reply 写明下一步技能」一句。

### Task 4: 封面与 hook `cover_hook.md`

**Files:**
- Create: `services/premium_video/skills/cover_hook.md`
- Modify: `services/premium_video/skills/viral_writer.md`（hook 与第一镜一致）
- Modify: `services/premium_video/skills.py`

**规则：** 第一镜 0 帧可读 hook；定帧不宜过长；正片前数秒兑现封面承诺；缩略思考 168px 仍可读（人工审）。

- [ ] **Step 1–4:** 文档 + catalog。

### Task 5: 审美禁用项

**Files:**
- Modify: `services/premium_video/skills/effect_library.md`
- Modify: `services/premium_video/skills/aesthetic` — 若不存在则 **不新建独立文件**，合并进 `effect_library.md` 一节「禁用：左侧色条 border-left 层级」

- [ ] **Step 1–4:** 仅文档；可选后续在 Remotion 模板审查 issue 中跟踪。

### Task 6: 竖屏安全区 `social_safe_zones.md`

**Files:**
- Create: `services/premium_video/skills/social_safe_zones.md`（写清 AINews 默认：底字幕区、顶 hook 区像素建议，对齐 `NarratedCut` 现有 padding）
- Modify: `services/premium_video/skills/frame_review.md`（检查项：字幕挡主体）

- [ ] **Step 1–4:** 文档；不改变 `NarratedCut.tsx` 除非验收发现常发挡脸（则单开 Task）。

### Task 7: CTA 双通道（品牌中立）

**Files:**
- Modify: `services/premium_video/skills/viral_writer.md`（视频号/口播 CTA 口播句 + 画面字）
- Modify: `docs/superpowers/specs/2026-11-20-premium-production-routes.md`（`plan.meta.brand_cta` 可选字段）

- [ ] **Step 1–4:** 文档；**不**写乔木真名进默认文案。

### Task 8: 反馈进化 `feedback_evolution.md`

**Files:**
- Create: `services/premium_video/skills/feedback_evolution.md`
- Modify: `services/premium_video/skills/user/` 下 `README.md` 或 `.gitkeep` 旁说明（若无 README 则创建短 README）

**规则：** 用户说「以后都这样」→ 优先写入 `skills/user/*.md`；与平台/安全冲突时以用户最新指令为准；改 skill 后跑相关 pytest。

- [ ] **Step 1–4:** 文档。

---

## P2：抽帧审片强化

### Task 9: `frame_review` 必抽点与 checklist

**Files:**
- Modify: `services/premium_video/frame_review.py`
- Modify: `services/premium_video/skills/frame_review.md`
- Modify: `services/premium_video/turns.py`（成片后先 `review_frames` 的提示与 P1 一致）
- Test: `tests/test_premium_frame_review.py`

**Interfaces:**
- `choose_frames()`：**始终包含** `second=0`（封面帧）；若有 `plan.hook` 或第一章，包含 hook 进入后 ~0.5s；**最后一章或 CTA 附近**一帧。
- 返回 JSON 增加 `checklist: { cover_readable, hook_delivered, cta_visible, subtitle_safe }`，初版可由规则启发（秒数位置）+ 现有 VL `problem` 文本解析，**不要求**新模型字段。
- 仍遵守 `_MAX_FRAMES=8`：若超限，优先保留 t=0、CTA、均匀章节采样。

- [x] **Step 1: Write failing test** — 给定 props，`choose_frames` 含 `second==0` 且含最大 `second` 附近 CTA 点。
- [x] **Step 2: Run test** — fail。
- [x] **Step 3: Implement** `choose_frames` + 返回结构（保持向后兼容 `frames` / `problem`）。
- [x] **Step 4: Run test** — pass。
- [ ] **Step 5: 手测** — 用本地已有 `premium-videos` 成片 job 调 `review_frames`（开发机）。

---

## P3：质检分档与 `releaseReady`

### Task 10: 扩展 `qa.assess` 输出

**Files:**
- Modify: `services/premium_video/qa.py`
- Modify: `services/premium_video/jobs.py` 或 `advance.py`（render 后写 `qa_json` 时无行为变化，仅字段变）
- Modify: `services/premium_video/skills.py`（导演读 `qa_json.releaseReady`）
- Test: `tests/test_premium_qa.py`

**Interfaces:**
- `assess(..., *, target_lufs: float | None = None) -> dict`
  - 新增 `profile`: `"preview" | "standard"`（精品任务默认 `"standard"`；未来若加快照渲染再接 `"preview"`）。
  - 新增 `releaseReady: bool`：`ok && len(warnings)==0` 且响度在目标 ±3 LUFS 内（可配置放宽 1 条 warning 仍 false，在测试中写死）。
- `target_lufs` 解析顺序：`plan.delivery.lufs` → `plan.meta.platform` 为 `douyin`/`抖音` → **-14**；`wechat_channels` / 默认 → **-16**（与现文案一致）。

- [x] **Step 1: Write failing test** — 抖音 plan 用 -14 边界；纯错误仍 `ok=false`。
- [x] **Step 2–4:** 实现 + 通过。
- [x] **Step 5:** API 若向前端暴露 `qa_json`，确认 UI 不必改（仅多字段）；若有状态文案可后续单 Task。

### Task 11: 导演交付门（软）

**Files:**
- Modify: `services/premium_video/turns.py`、`skills.py`

**规则：** `releaseReady=false` 时导演仍可 `create_publish` 若用户明确要求，但 `reply` 必须列出 `qa_json.warnings`；默认建议先改 plan/特效再 render。

- [x] **Step 1–4:** 字符串级单测或 turns 常量测试（可选）。

---

## P4：plan 素材账本（轻量）

### Task 12: `plan.provenance` 可选块

**Files:**
- Create: `services/premium_video/plan_provenance.py`（校验 + 从 `search_images` 结果归一化）
- Modify: `services/premium_video/skills.py`（`search_images` 后鼓励写入）
- Test: `tests/test_premium_plan_provenance.py`

**Schema 示例:**

```json
"provenance": {
  "images": [
    { "image_id": "…", "source": "library", "watermark_removed": false, "license": "library_evaluated" }
  ],
  "narration": { "engine": "job_narrate", "voice": "…" }
}
```

- [x] **Step 1: Write failing test** — 合法 provenance 通过；缺 `image_id` 丢弃。
- [x] **Step 2–4:** 实现纯函数，**不**强制导演每镜填写（软门）。

---

## P5：DSH 与桌面同步（按需）

### Task 13: 同步 DSH patch（仅当 Task 9–10 改变工具返回 JSON 形状且前端/DSH 解析依赖时）

**Files:**
- Modify: `desktop/bundle-resources/dsh/patches/ainews-premium-tools.mjs`
- Modify: `desktop/dsh-patches/ainews-premium-tools.mjs`
- Modify: `tests/test_premium_dsh_profile.py`（若有 schema 断言）

- [ ] **Step 1:** 评估 `premium_review_frames` 返回是否被 DSH 展示；无则 **跳过本 Task**。

---

## 验收总表（Done gate）

- [ ] P0 规格已合并，默认 Route A 写明。
- [ ] 导演 `CATALOG` + 新增 skills md 可被 `load_skill` 读到（现有机制）。
- [ ] `review_frames` 含 t=0；`frame_review` 单测绿。
- [ ] `qa_json` 含 `releaseReady`、`profile`、平台 LUFS；`test_premium_qa` 绿。
- [ ] 全量 `.\venv\Scripts\python.exe -m pytest tests/test_premium_*.py` 绿。
- [ ] **未** 引入 qcut、未改默认渲染引擎。
- [ ] 发布说明（若发版）：导演行为变更摘要给运营/测试。

---

## 风险与不做清单

| 风险 | 缓解 |
| --- | --- |
| 导演 prompt 变长导致 DSH 掉工具 | P1 用独立 md，`CATALOG` 只保留索引句 |
| `releaseReady` 过严阻塞发布 | 软门 + 用户明确要求可发布 |
| 与 table-video / 1.1.2  protected jobs 冲突 | 改 skills 不动历史 job plan；渲染回归用 fixture plan |

**明确不做（除非新开专项）：** `motion-design` probe、explainer contractVersion=5、英文混剪、ClipSeek 主源、ListenHub 音色硬编码、Remotion 全面改字幕引擎。

---

## Test plan（人工）

1. 自媒体 Agent：一篇资讯 → Route A 默认成片 → `review_frames` 报 t=0 可读性。
2. 同篇改仅特效 → 导演 reply 标明 **无需 narrate** → 只 render。
3. `plan.delivery.lufs=-14` 成片 → `qa_json.releaseReady` 与响度 warning 符合预期。
4. 用户说「字幕不要和画面大字重复」→ 下次任务 `skills/user/` 出现记录（P1 Task 8 流程走通）。

---

## 参考

- 乔木 Skill：`agent-tools/qiaomu-cut-skill/SKILL.md`、`references/workflows.md`
- AINews 现状：`services/premium_video/skills.py`、`frame_review.md`、`qa.py`、`docs/superpowers/plans/2026-11-14-media-agent-dsh.md`