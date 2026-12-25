# 改计划后的最小重跑

改 `drafts/plan.json` 后，在 `reply.txt` 里写明下一步：要不要 `narrate`、`avatar`、`render`。

| 变更 | narrate | avatar | render |
| --- | --- | --- | --- |
| `lines[].text`、章节口播 | 是 | 若出镜句或文案变 | 是 |
| 仅 `chapters` / `effect` / headline / left / right | 否 | 否 | 是 |
| 仅 `image_id`、配图 reason | 否 | 否 | 是 |
| `set_captions`、`set_caption_plate`、`set_template`、`set_*` 特效 | 否 | 否 | 是 |
| 增删出镜句、`on_camera` | 是 | 是 | 是 |
| `insert_motion` 增删改 | 否 | 否 | 是 |
| 换 `profile_id` | 否 | 是 | 是 |
| 仅 `meta.route` / `title`（不动 lines） | 否 | 否 | 否 |

配音未过期时（`narration` 阶段且用户只改字幕模式），仍只 `render`。

用户要求「只改画面不动口播」时，不要调用 `narrate`。