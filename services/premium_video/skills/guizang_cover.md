# 归藏封面 brief（第二层）

AINews **不内置**归藏渲染；程序自动生成 **封面制作 brief**，供人工或 [guizang-social-card-skill](https://github.com/op7418/guizang-social-card-skill) 使用。

## 自动生成时机

- `write_copy` 四份齐并落盘后。
- 或调用 `refresh_content_studio` / 打开任务时若缺 brief 会补算。

## 产出目录

`premium-videos/{job_id}/cover/`

| 文件 | 用途 |
| --- | --- |
| `brief.json` | 机器可读：标题、hook、各平台尺寸、配色关键词 |
| `README.md` | 人工/Agent 制作说明 |
| `prompts.json` | 与 `image_prompts` 中封面相关的条目 |

## 建议尺寸（与 viral_writer 一致）

| 用途 | 比例 |
| --- | --- |
| 视频号/竖屏成片 | 9:16 |
| 公众号头图 | 21:9 + 1:1 方图（归藏社媒卡常用） |
| 小红书 | 3:4 |

## 外部制作（可选）

1. 在 Cursor 安装：`npx skills add op7418/guizang-social-card-skill`
2. 把 `brief.json` 中的 `hook`、`title_line`、`palette_hint` 交给归藏技能。
3. 成品图放回发布流程或手动上传；**不改变** `NarratedCut` 片头，除非用户明确要求替换第一镜。

## 导演

brief 生成后可在回复中提示用户：「封面 brief 在 cover/，可按 guizang 技能出图」。不要在 brief 里编造正文没有的事实。