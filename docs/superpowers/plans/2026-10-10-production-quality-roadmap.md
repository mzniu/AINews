# 成片质量 + Research 改进路线图

> 对应规格：`docs/superpowers/specs/2026-10-10-production-quality-and-research-agent-design.md`
> 原则：每个里程碑一份独立实现计划，做完即可验收、可回滚；不把流水线改成 OpenMontage 式 agent 编排。

## 先做哪一步

**第一步做 M1（§5.1 + §5.3）。**

原因：规格里成功标准的前两条（有声成片、不发坏片）都不依赖 Research / 搜索 / 空镜；当前入库路径已经有 `voiceover_script` 却从未合成，自动发布也没有任何 ffprobe 门。先把「能听、能拦坏片」接到现有 `media_pipeline`，后面的节拍卡片、闪避、research 才有时长轴和质量闸。

不要先做搜索层或 Research Agent：它们不解决「库里的片还是无声幻灯片」；M4 还依赖 M3 的 brief 校验接口。

## 里程碑与计划文件

| 阶段 | 规格 | 计划 | 依赖 | 验收 |
|------|------|------|------|------|
| **M1（本轮）** | §5.1 配音+逐词字幕；§5.3 质检门 | [2026-10-10-m1-narration-captions-render-qa.md](./2026-10-10-m1-narration-captions-render-qa.md) | 无 | 样片带配音，时长跟语音；静音/黑帧/时长异常 100% 阻断自动发布 |
| M2 | §5.2 节拍卡片；§6.3 人声闪避 | 待 M1 合入后另写 | M1 的词级时间戳 | 数字以卡片呈现；配音段 BGM 下降 |
| M3 | §7 Research（仅聚类内核对） | 待另写 | M2 的 `beats.stat` 只吃 verified 数字（可先用 fact_gate 兜底） | 引文校验；未核实不进卡片 |
| M4a | §8 DuckDuckGo+Bing+抓正文+缓存+API | 待另写 | 无（可与 M2/M3 并行，但接入 research 要等 M3） | §8.8 离线夹具 + Lambda 查询用例 |
| M4b | research 联网 + Tavily + 可选百度 | 待另写 | M3 + M4a | 单篇 ≤90s；失败不卡流水线 |
| M5 | §6.1 空镜、§6.2 风险分、§9 `edit_decisions` | 待另写 | M1 时长轴；空镜可后于卡片 | 少图稿件幻灯片风险下降；两套渲染器吃同一份计划 |
| 可选 | §10 S 级导出 OpenMontage | 不进主线 | 文件交换，不合并代码 | — |

## 本轮明确不做

规格 §4：agent 编排整条流水线、付费 AI 视频、数字人并入主流水线、时间线编辑器、自动调打分门槛。M1 也不做闪避、节拍卡片、空镜、联网搜索。

## 执行约定

- 产品代码改动走测试；桌面打包（1.0.48）不在本里程碑范围，除非用户要求发版。
- `resolve_ingested_clip_durations` 只作为无配音回退；viral_ref 对齐切片仍优先于配音切镜（避免打乱对标片节奏）。
- 配音默认 `edge-tts` / `zh-CN-YunyangNeural`；IndexTTS 作为后续可选，不阻塞 M1。
