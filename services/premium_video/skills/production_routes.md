# 制作路线

下面的 A、B、E 路线用于普通口播 `narrated_cut`。规格见 `docs/superpowers/specs/2026-11-20-premium-production-routes.md`。

## 数字人口播快讯

选择 `production_mode: digital_human_news`，在 `plan.meta.route` 写 `talking_news`。标题按海报快讯写足三行。核心事实放第二行，确认过的后续措施或影响放第三行。主播常驻画面下方，所有句子写 `on_camera: true`。

`talking_news` 默认按题材自动选曲，优先轮换本地常用曲和节奏鲜明的新闻器乐。口播时系统会按实际旁白响度压低配乐。改文案时保留用户选定的曲目或静音设置。

- 用户点名曲目时，在 `plan.bgm` 写入 `{"mode":"fixed","asset":"static/music/Overturn(funk).mp3"}`，将示例替换为曲库里实际存在的 `static/music/` 或 `data/music/` 资源标识。
- 用户要求关闭配乐时写入 `{"mode":"off"}`，恢复自动选曲时写入 `{"mode":"topic"}`。
- 只换配乐时复用已有旁白和口型，重新执行 `render`、`review_frames`。

先给证据章保留来源截图，明确 `evidence_asset_id`。没有合适配图的句子用 `visual.type: card`。`visual.text` 写短标签，`visual.value` 只填来源确认的数值、单位和约数口径。模板自动把数字或关键词做成 Remotion 动效。需要表达流程、引文或多组对照时，可对非证据镜头调用 `insert_motion`，主播仍会同屏。

计划通过后依次执行 `narrate`、`avatar`、`render`、`review_frames`。数字人口型含句间停顿，画面改动且口播与主播方案未变时可复用。

## 路线 ID（写入 plan.meta）

| `plan.meta.route` | 代号 | 何时选 |
| --- | --- | --- |
| `talking_news` | A | 默认。资讯口播快讯、竖屏短视频、用户未特指 |
| `explainer_light` | B | 讲机制/流程/对比，要 `insert_motion` 或机制感镜头 |
| `stock_story` | E | 几乎不出镜，靠配图讲故事 |

缺省或不写时当作 `talking_news`。选定后写 `plan.meta.route` 和一句 `plan.meta.route_reason`。

## 选型（第一条有做片意图的用户话）

1. 机制/原理/流程/对比 > 资讯快讯 → **B**
2. 不要出镜、纯配图叙述 → **E**
3. 其它 → **A**

用户改口后更新 `route` 和 `route_reason`，并按 `plan_invalidation.md` 重跑受影响步骤。

## 技能偏序（执行模式，已同意后）

### A — talking_news

`select_playbook` → 多平台文案（`write_copy` 四次）→ 整理 `plan` → `select_effects` → `search_images` / `describe_images` → 可选 `set_*` → `narrate` → 有出镜则 `avatar` → `render` → `review_frames`

### B — explainer_light

在 A 基础上：计划阶段对合适句 `insert_motion`（`mechanism` 或 `chart`）；出镜默认 0–1 句；特效章 `copy` 要写可见变化。

### E — stock_story

强化 `describe_images` → `search_images`；默认无出镜；跳过 `avatar`；`render` → `review_frames`

## 禁止

- 没有 `video_path` 不得 `create_publish`
- 路线 **B** 不得全程零 `insert_motion` 且无机制型章特效仍标 B
- 路线 **E** 不得未经用户同意批量加出镜句

## 与其它技能

- 口播契约：一句一事 → `viral_writer.md`
- 声画分工 → `visual_ownership.md`
- 改计划重跑 → `plan_invalidation.md`
- 封面 hook → `cover_hook.md`
