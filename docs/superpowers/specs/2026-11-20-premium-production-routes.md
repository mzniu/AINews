# 精品多制作路线（Production Routes）

> 日期：2026-11-20\
> 状态：已定稿（P0），待 P1 落地 `plan.meta.route` 与导演技能\
> 范围：自媒体 Agent / 精品任务在 **同一条** `PremiumVideoJob` + `NarratedCut` 管线内，按用户意图选择制作路线；不新增渲染引擎、不引入 qiaomu `qcut` CLI。\
> 上位规格：[自媒体 Agent DSH 成片](2026-11-13-media-agent-design.md)、[精品视频引擎](2026-10-20-premium-video-design.md)\
> 实施计划：[2026-11-20-premium-director-governance](../plans/2026-11-20-premium-director-governance.md)

---

## 已定决策

- **默认路线为 Route A**（`plan.meta.route = "talking_news"`）。用户未说明风格、平台特殊要求或「讲机制/纯素材」时，导演按 A 执行，不把 B/E 当默认。
- 三条路线共享同一阶段闸：`plan` → `narration` → `avatar`（可选）→ `render`；同意、计划模式、`tool_gate` 行为不变。
- 路线只影响 **导演技能偏序、计划写法、出镜比例、动效密度、审片关注点**；不改变 1080×1920、24 fps、30–60 秒总时长、质检基线（`qa.py`）。
- 路线 ID 写入 `plan.meta.route`（P1 起导演维护）；P0 仅规格，**不强制**校验器识别该字段。
- 乔木 [qiaomu-cut](https://github.com/joeseesun/qiaomu-cut-skill) 仅作概念对照；**不**映射 ListenHub 音色、33tc、explainer Autopilot 全量契约。

## 非目标

- 不新增第四条默认路线（如影视混剪、英文学习、全 HTML 科普厂）。
- 不把路线做成独立产品入口或独立任务类型。
- Route B **不**要求 Manim / HTML scene batch / `production-spec` contractVersion。
- Route E **不**把 ClipSeek 设为默认图源；仍以评估图库 + `search_images` 为主。
- 本规格不定义桌面发版与 DSH patch 变更（见治理计划 P1+）。

---

## 路线一览

| 代号 | `plan.meta.route` | 产品名 | 乔木 workflow 对照 | 一句话 |
| --- | --- | --- | --- | --- |
| **A** | `talking_news` | 口播资讯成片 | `talking-head` + `social-short` | 资讯口播 + 配图/数据卡/可选数字人，竖屏快讯节奏 |
| **B** | `explainer_light` | 概念机制加强 | `explainer-social`（轻量） | 在 A 上增加机制/图表小动画与「可见变化」镜头 |
| **E** | `stock_story` | 素材故事 | `stock-story` | 弱化出镜，高密度配图 + 叙述，仍 30–60 秒 |

命名说明：**A** / **B** / **E** 为文档代号；持久化字段用上表第三列枚举值。

---

## 选型规则（导演在计划阶段执行）

按 **第一条有视频输出意图的用户话** 或 **重开计划时的明确指令** 选型。冲突时按下表 **自上而下** 第一条命中即锁定，并写入 `plan.meta.route`；若用户随后明确改路线，可改 `route` 并重做受影响的计划内容（见各路线「作废范围」）。

| 优先级 | 用户意图信号（示例） | 路线 |
| --- | --- | --- |
| 1 | 「讲原理/机制/怎么运作」「科普动画感」「画个流程/对比」且接受小动画 | **B** |
| 2 | 「不要出镜/不要数字人」「纯配图讲故事」「素材蒙太奇」 | **E** |
| 3 | 「口播成片」「快讯」「竖屏短视频」「用这篇做片」或未特指 | **A**（默认） |
| 4 | 同时要科普动画 + 几乎无出镜 | **B**，`avatar` 句数置 0；不宜再叠 E |
| 5 | 用户点名乔木式「股票素材短片」但素材来自本库 | **E**，图源仍走 `search_images` |

**与乔木 `workflows.md` 差异：**

- 乔木规则 6：「科普介绍……」→ `explainer-social`。AINews 把 **资讯任务默认** 仍留在 **A**；仅当用户话里 **概念/机制** 权重高于「资讯快讯」时升 **B**。
- 乔木规则 9：本地口播 → `talking-head`。AINews **A** 已覆盖，且多一步 `select_playbook` / 同题素材包。

---

## 共享编辑契约（三路通用）

以下称 **口播成片契约**（对话中曾对照外部 table-video 口播规则；在 AINews 内以技能为准）：

| 规则 | 出处 / 落地 |
| --- | --- |
| **一句一事** | `skills/viral_writer.md`：口播短句，不用「此外」「因此」「综上」堆砌 |
| **读字停住** | 默认 `set_captions(words)` 或句级字幕时，镜头时长跟配音；逐词高亮见 `caption_pages.md`，不抢跑下一句 |
| **一章一事** | `select_effects`：每章 `copy` 一个判断/事实块，对应 `line_ids` |
| **数字可核对** | 2026-10-20：口播与数据卡数字为已装入正文子串 |
| **1× 审片** | 成片后 **至少一轮** `review_frames`；导演同一轮自动修订 **最多两轮**，第三轮须停住告知用户（`frame_review.md`） |
| **封面即第 0 帧** | P1 `cover_hook.md`：hook 在第一镜可读；审片含 t=0（P2 代码） |

**声画所有权（P1）：** 同一时刻只有一个视觉所有者承载整句语义——大字/数据卡 **或** 句级字幕，默认不双通道铺满全文。

---

## Route A — 口播资讯成片（`talking_news`）

### 适用

资讯自媒体默认成片：30–60 秒竖屏，允许部分出镜句，强调 hook、节奏与配图。

### 推荐技能序列（执行模式，已同意各阶段后）

| 阶段 | 技能（顺序可调，**不可跳过**加粗） |
| --- | --- |
| 计划 | **`select_playbook`** → `open_article` / 素材已装可略 → **`write_copy`**（channels 含视频号口播段）→ 整理进 `plan.json` → **`select_effects`** → **`search_images`** / `describe_images` → 可选 `set_*` 特效 |
| 配音 | **`narrate`** |
| 数字人 | 有出镜句时 **`avatar`**；全无出镜可跳 |
| 成片 | **`render`** → **`review_frames`** |

### 计划偏好

- 句数：以 30–60 秒为准，参考计划卡片 4.5 字/秒；不宜为凑镜硬拆硬并。
- 出镜：0–3 句常见；不强制出镜。
- 特效：以 `image_entrance`、`kinetic_title`、`magazine_split` 等为主；数据句可用 `pop_number`。
- 字幕：默认跟读友好（`words` 或 `sentence`，由 `set_captions`）。

### 禁止跳过

- 未 `render` 成功、`video_path` 空：**不得** `create_publish`。
- 未同意：**不得** `narrate` / `avatar` / `render`（现有闸）。
- 用户要看效果或刚出片：**应先** `review_frames`（导演 soft 要求，与 A 验收绑定）。

### 作废 / 重跑（摘要）

与 2026-10-20 阶段表一致；P1 将细化为 `plan_invalidation.md`：

- 改口播字 → 配音重跑；改出镜 → 数字人；只改配图/特效 → 仅渲染。

### Route A 验收

1. `plan.meta.route` 为 `talking_news` 或缺省（等价 A）。
2. 计划通过 `validate_plan`；总时长同意后在 30–60 秒。
3. 成片 1080×1920、24 fps；`qa_json.ok` 为技术底线（`releaseReady` 属 P3）。
4. 完成至少一次 `review_frames`，或用户明确放弃审片并记录在对话中。
5. 口播正文满足一句一事（抽检 `lines` / 视频号 `segments`）。

---

## Route B — 概念机制加强（`explainer_light`）

### 适用

抽象概念、机制、对比、流程——用户要「看懂怎么运作」，而不仅是资讯态度。

### 相对 A 的增量

| 维度 | 要求 |
| --- | --- |
| `insert_motion` | 至少 **1** 镜，kind 为 `mechanism` 或 `chart`；数据必须来自已装入正文 |
| 特效章 | `select_effects` 时 `copy` 须写清 **可见变化**（状态/过程），优先非纯 `quote_card` 堆叠 |
| 出镜 | 默认 **0–1** 句；多出镜需用户确认 |
| 时长 | 单镜动画 3–8 秒（`motion_clip.md`），计入总 30–60 秒 |

### 推荐技能序列

在 **A 的序列** 基础上：

- 计划：`select_effects` 之后、渲染前，对适合句调用 **`insert_motion`**。
- **不**调用乔木 `explainer init/materialize`；**不**要求 HTML 逐场景 batch。

### 选型边界

- 用户仅说「做科普视频：介绍 XXX」但任务是 **单篇资讯 Agent**：默认仍 **A**，除非同时出现机制/流程/对比等信号 → **B**。
- 用户要完整分镜 HTML 成片：超出本路线，导演说明当前仅支持 Remotion `NarratedCut` + 小动画，不承诺 explainer 工厂。

### 禁止跳过

- 路线为 B 时，计划里 **不得** 全程零 `insert_motion` 且无机制型特效而自称 B（P1 导演自检；P0 无硬校验）。

### Route B 验收

1. `plan.meta.route = "explainer_light"`。
2. 满足 Route A 验收 2–5。
3. 至少一处 `insert_motion` 或等效 `plan` 标记（`motion_clips[]` / 章级 mechanism 特效）在成片中可辨认。
4. `review_frames` 对机制章抽帧：问题含「原理是否在动」「字是否过密」。

---

## Route E — 素材故事（`stock_story`）

### 适用

几乎不出镜，靠配图 + 旁白讲故事；适合人物/事件/场景叙述。

### 相对 A 的增量

| 维度 | 要求 |
| --- | --- |
| 出镜 | **默认 0** 出镜句；若用户未禁止且有一句 hook 出镜，最多 1 句 |
| 配图 | 计划内 **≥ 80%** 句有 `image_id` 或数据卡；鼓励 `describe_images` + `search_images` 多镜 |
| 口播 | 章 `copy` 可略长（仍 80–160 字指引上限内），但 **一章一判断** |
| 特效 | 偏 `image_entrance`、`pan` 类 hold、`magazine_split`；少 `kinetic_title` 连打 |

### 推荐技能序列

- 强化：**`describe_images`** → **`search_images`**（多 query）→ `select_effects` → `narrate` → **跳 `avatar`** → `render` → `review_frames`。

### 禁止跳过

- E 路线 **不得** 在无用户同意下批量增加出镜句。

### Route E 验收

1. `plan.meta.route = "stock_story"`。
2. 满足 Route A 验收 2–5（除出镜预期）。
3. 出镜句数 ≤ 1，或用户书面同意更多。
4. 审片关注：配图与章 `copy` 一致、少大面积空白（`frame_review` problem 类）。

---

## 与阶段闸、发布的关系

| 事项 | 规则 |
| --- | --- |
| 计划模式 | 可改 `plan.meta.route` 与全文；不配音不渲染 |
| 同意 | 路线在 **首次 agree 前** 应已稳定；同意后发现路线错误应回到计划或改 plan 后按作废表重跑 |
| `create_publish` | 仅 `video_path` 存在且用户明确要求；`qa_failed` 时须提示质检原因（现有） |
| 默认平台响度 | P3：`douyin` → -14 LUFS 目标；其它 → -16（规格预埋，见治理计划） |

---

## `plan.meta` 字段（P1 起采纳）

```json
{
  "meta": {
    "route": "talking_news",
    "route_reason": "用户要求快讯口播成片",
    "brand_cta": {
      "spoken": "关注本号，继续跟踪这条线",
      "visual": "关注"
    },
    "platform": "douyin"
  }
}
```

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `route` | 否（缺省=`talking_news`） | `talking_news` \| `explainer_light` \| `stock_story` |
| `route_reason` | 否 | 导演一句话，便于审计选型 |
| `brand_cta` | 否 | 口播 + 画面双通道 CTA；禁止写入乔木默认品牌 |
| `platform` | 否 | 影响响度目标与发布；与 `create_publish.platform` 可对齐 |

旧任务无 `meta.route`：**视为 Route A**，兼容。

---

## 与乔木 workflow 完整对照（参考）

| 乔木 ID | AINews | 说明 |
| --- | --- | --- |
| `talking-head` | **A** | 口播精剪；我们用 NarratedCut 非 BaoCut |
| `social-short` | **A** | hook + 强字幕 |
| `explainer-social` | **B**（子集） | 无 Autopilot / spec v5 |
| `stock-story` | **E** | 图源不同 |
| `explainer` | — | 不默认提供 |
| `english-mix` / `movie-montage` | — | 非目标 |
| `motion-design` | 可选自定义 Composition | 非路线默认 |
| `hybrid-studio` | 人工拆任务 | 不自动进入 |

---

## 规格验收（P0 Done）

- [x] 三路线定义、默认 **A**、枚举值与乔木对照表。
- [x] 每路：技能序列、禁止跳过、验收条目。
- [x] 共享口播成片契约（一句一事、读字停住、1× 审片）。
- [x] `plan.meta` 契约草案。
- [ ] P1：导演读 `production_routes.md` 并写入 `plan.meta.route`（不在 P0 范围）。

---

## 人工评审记录

| 项 | 结论 | 日期 |
| --- | --- | --- |
| 自媒体 Agent 默认路线 | **Route A（`talking_news`）** | 2026-11-20 |
| 评审人 | 产品方口头「按计划做 P0」视为确认默认 A | 2026-11-20 |

P1 开工条件：本文件合并后，按治理计划 Task 1 实现 `services/premium_video/skills/production_routes.md`。