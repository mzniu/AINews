# ainews-premium 原生 Tool

桌面版安装包已自带 profile 与 Tool 补丁，导演轮会自动启用。开发仓库需存在 `desktop/bundle-resources/dsh/`（运行 `desktop/scripts/stage-premium-dsh-bundle.ps1`）。

请**优先用 tool**，不要用终端写 `drafts/actions.json`（`enqueue_skills` 除外）。

## 一期（写工作区文件）

| Tool | 作用 |
|------|------|
| `reply_to_user` | 写 `drafts/reply.txt`（用户可见回复，中文） |
| `read_plan` | 读当前 `drafts/plan.json` |
| `update_plan` | 写完整 `drafts/plan.json` |
| `list_material_images` | 读 `material/images/index.json` |
| `premium_search_images` | 按画面描述检索配图素材库。参数 `query`，可选 `limit`。返回 `image_id`、画面说明和 `watermark` |
| `premium_remove_watermark` | 去掉一张配图的水印。参数 `image_id`。选图时已经检测过 |
| `list_directory` | 列出工作区、数据目录、成片目录或出片工程 |
| `read_text_file` | 读这些目录里的文本。音视频只返回路径和大小 |
| `write_text_file` | 写这些目录里的文本。不要写 `node_modules`、`runtime`、`.env` |
| `enqueue_skills` | 写 `drafts/actions.json`，字段 `actions` 数组 |

## 二期（HTTP，本轮导演运行期间）

| Tool | 技能 |
|------|------|
| `premium_describe_images` | describe_images |
| `premium_narrate` | narrate |
| `premium_avatar` | avatar |
| `premium_render` | render |
| `premium_studio` | studio |
| `premium_remotion_add` | remotion_add（参数 `package_name`） |
| `premium_select_playbook` | select_playbook。写口播计划之前从打法库选择。可选 `name`。只约束这部成片的口播 |
| `premium_select_effects` | select_effects。每一章先写 `copy`（章节文案），再按文案选择特效和画面。参数 `chapters`，可选 `name`。连续几句共用一个特效 |
| `premium_review_frames` | review_frames。成片完成后抽帧，看特效和画面。有问题就改这一章再出片，然后再次调用。同一轮自动改两遍 |
| `premium_look_review_frame` | look_review_frame。用视觉模型看单张抽帧 path；禁止 read_image |
| `premium_write_wechat` / `premium_write_xiaohongshu` / `premium_write_channels` / `premium_write_image_prompts` | write_copy。写口播前分四次交稿，每次只交一份。`channels` 含 hook、segments、cta。`image_prompts` 里要有 `9:16` |
| `premium_studio_suggest` | studio_suggest（只读）。返回内容工作室阶段与建议技能序列；不自动执行。可选 `user_intent` |
| `premium_insert_motion` | insert_motion。3–8 秒小动画；kind：number、chart、mechanism、compare、timeline、quote、list；provider：huashu（默认）或 remotion |
| `premium_export_podcast` | export_podcast。导出分轨播客包；先 narrate |
| `premium_create_publish_job` | create_publish。成片完成后，用户要求发布时创建发布队列任务。`scheduled_at` 为北京时间 `YYYY-MM-DDTHH:MM:SS`，不写则尽快发布。可选 `title`、`description`、`tags`、`account_id`、`platform` |

桥接配置在 `drafts/bridge.json`，由 AINews 在每轮开始时写入。`roots` 含本轮工作区、数据目录、出片工程、仓库根（`get_resource_dir()`）、可选 `AINEWS_GIT_ROOT`，以及本机 `LocalAppData\AINews\bundle-resources`（若存在）。
