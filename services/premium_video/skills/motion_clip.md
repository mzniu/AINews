# 句间小动画

照片讲不清的那一句，可以嵌一段竖屏小动画。口播声音不变，画面换成这段动画。新闻、截图和人物仍然用素材库的图。

`line_id` 是计划里那一句的 id。`duration` 写 3 到 8 秒。上屏的字不超过 14 个字（Remotion 金句可更长，见下）。数字必须能在来源正文里原样找到。普通口播的出镜句继续使用数字人画面。数字人口播的无图数据卡自带 Remotion 动效，需要另做机制或对照时可用本技能，默认走 `remotion`，数字人圆窗继续展示。保留绑定的证据图片。打招呼和闲聊不要调用。

## 制作方式（provider）

| provider | 说明 |
| --- | --- |
| `huashu`（默认） | 本地引擎，快、离线。适合资讯数字、图表、白板。 |
| `remotion` | 任务内 Remotion `MotionMicro` 模板，动效更丰富；需已装好出片 Node/Remotion。 |

参数：`provider` 可选，`kind` 决定内容与模板。Remotion 下可加 `template` 覆盖默认映射。

| kind | 何时用 | huashu | remotion template |
| --- | --- | --- | --- |
| `number` | 一个关键数字 | 数字落下 | `kinetic_counter` |
| `chart` | 2–5 个可比数字 | 柱状图 | `compare`（取前两组） |
| `compare` | 明确左右对照 | 双柱图 | `compare` |
| `mechanism` | 2–3 步流程 | 白板 | —（请用 `list` + remotion 或 huashu） |
| `timeline` | 2–4 个时间节点 | 白板节点 | `timeline` |
| `quote` | 金句、监管引文 | 引文≤28 字 | `quote`（≤80 字） |
| `list` | 2–4 条要点清单 | 白板条目 | `list` |

## 字段摘要

- **number**：`label`（14 字内）、`value`、`suffix`、`decimals`。
- **chart**：`title`、`unit`、`series`（`label`+`value`），`highlight.index` / `highlight.text`。
- **compare**：`title`、`unit`、`left`/`right`（各 `label`、`value`）、`highlight`（`left` 或 `right`）、可选 `callout`。
- **mechanism**：`steps` 每步 `text`、`icon`（chart、gear、check、bulb、network、stack、target、clock、doc、screen）。
- **timeline**：`title`、 `events`（`when` 可选、`text`）。
- **quote**：`text`、`source`（可选）。
- **list**：`title`（可选）、`items` 字符串数组。

做完之后，这句的 `visual.type` 保持 `motion`。改计划时不要把它改回配图，除非用户明确要换掉这段动画。

Route B（机制加强）优先对「讲不清」的句用 `timeline` / `compare` / `list`；要更炫的字卡用 `quote` + `provider=remotion`。
