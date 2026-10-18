# 素材库入选：用传播判断代替 60 分地板

> 日期：2026-10-18
> 状态：v1.1，首席架构师有条件通过，审阅已写入正文
> 范围：成片选图的素材库 tier（向量、关键词回退、槽位查询）。本文配图和同题库不改。

## 问题

成片从素材库补图时，选题档已经限定为 A，不够再找 B。在此之外，向量检索和关键词回退还要求 `relevance_score >= library_min_relevance_score`（默认 60）。

`relevance_score` 存的是 9:16 档案框传播分，加上动图加分。它回答的是这张图在竖屏卡片里好不好读，不是它跟文章贴不贴。选题档已经回答了贴不贴。

2026-10-18 对本地库的统计（已有向量的评估）：

| 选题档 | 已有向量 | 传播分 ≥ 60 | 传播分 < 60 |
| --- | ---: | ---: | ---: |
| A | 1,988 | 1,149 | 839 |
| B | 3,714 | 1,196 | 2,518 |

被挡住的 839 张 A 里，传播判断是：不适合硬发 731、可修 104、可读 4。被挡住的 A 平均传播分 40.8。占比只占传播分的 20%，把占比从弱拉满大约加 15 分，到不了 60。所以这版不改占比公式。

门槛同时漏进了已经判成不适合硬发、但传播分仍 ≥ 60 的图：A 档 25 张，B 档 3 张。

## 目标

素材库自动选图认传播判断，不再用一条传播分把可修、可读的图挡在外面。

- 有传播判断时：`readable` 和 `fixable` 可以进，即使传播分低于 60。`weak_for_spread` 不进，即使传播分不低于 60。
- 没有传播判断的旧评估：仍要求传播分不低于配置的地板。
- 排序不变：余弦距离，然后主题分，然后短语序，然后传播分。传播分只在已经入选的一批里排先后。
- 本文配图、同题库、文章内自动勾选、浏览页上用户自己填的最低分，保持现在的分数比较。

## 非目标

- 不重算几何，不重跑视觉模型，不改占比、焦点、安全区公式。
- 不改选题档线，不改动图加分。
- 不把 C、D 放进成片。
- 不改余弦门槛、短语过滤、冷却、MMR、同一来源文章的张数上限。这些仍在入选之后生效。
- 浏览页 `min_score` 查询参数仍是「传播分不低于这个数」，不改成传播判断。
- 不为非法 JSON 加兜底，不加数据库函数，不把开关做成设置页控件。

## 入选谓词

传播判断只读 `breakdown_json` 顶层的 `frame_verdict`。这是主画幅（9:16 档案框）的判断，取值 `readable`、`fixable`、`weak_for_spread`。不读表上的 `verdict` 列，那是文字结论。不从 `frames` 里现算。顶层判断和 `frames` 里的 chronicle 判断不一致时，素材库仍只看顶层。不要用 `is_weak_for_spread` 取反：缺判断时它得到假，会把旧图放进来。

`library_admit_by_verdict` 为真时，用下面这一条换掉原来的 `relevance_score >= 地板`。两道不要同时上。成片调用始终传入地板数字。

```text
frame_verdict IS DISTINCT FROM 'weak_for_spread'
AND (
  frame_verdict IN ('readable', 'fixable')
  OR relevance_score >= :min_score
)
```

`NULL NOT IN (...)` 不是真。所以上面用 `IS DISTINCT FROM`，没有判断且分数够的旧图才能留下来。三个值之外的字符串走分数地板。`weak_for_spread` 整句为假，排除。

「没有判断」只包括这些合法情况：列值是 SQL NULL；合法 JSON 里没有这个键；值为 JSON null；值为 `""`。这里的空串是 `frame_verdict` 的值，不是整列 `breakdown_json` 的空串。

列值是空串、空白或非法 JSON 时，SQLite 3.45 的 `json_extract` 和 PostgreSQL 的 `::jsonb` 都会让这一次查询失败，不会变成空再去比分数。这版不捕获。失败发生在 `knn_image_evaluations` 或 `image_assets_query` 里面。`select_video_flash_images` 没有接住，整次选图抛错，不是素材库变空，也不是退回「张数不足」。

`library_admit_by_verdict` 为假时，恢复现在的规则：只比较 `relevance_score >= library_min_relevance_score`。此时传播分 ≥ 60 的不适合硬发仍可入选。

地板的配置键不改：先读 `library_min_relevance_score`，没有则读 `library_min_score`，默认 60。它只在上面的 `OR` 分支和关闭开关时使用。

按 2026-10-18 的快照，开关打开后的进出是：

| 变化 | A | B |
| --- | ---: | ---: |
| 新进入（可修或可读，且低于 60） | 108 | 235 |
| 新排除（不适合硬发，且不低于 60） | 25 | 3 |
| 仍然排除（不适合硬发且低于 60，或没有判断且低于 60） | 731 | 2,283 |

没有判断且不低于 60 的旧图保持可入选。A 档里这类有 1,083 张，B 档 1,192 张。这些张数不是验收阈值。

## 哪里生效

谓词必须写在 `LIMIT` 之前。先取出固定条数再在 Python 里过滤，会把名额花在不适合硬发的图上。

两套默认不要合成一个。`knn_image_evaluations` 和 `image_assets_query` 的参数默认关闭，函数自己不读 yaml。成片三处传入合并后的 `video_selection.library_admit_by_verdict`，缺这个键时按真：

- `_library_grade_pool_vector`：主池和槽位查询的向量都从这里进 `knn_image_evaluations`。
- `_library_grade_pool` 的关键词查询。
- `_first_library_for_query` 的关键词查询。槽位关键词不经过 `_library_grade_pool`，要单独传。

`list_assets_by_vector` 和路由里的 `_image_assets_query` 不传这个参数。

本文 `_own_grade_pool`、同题 `_story_grade_pool`、`pick_auto_selected` 不使用这条谓词。不要把谓词放进共用的 `_evaluation_entry`。文章内「不适合硬发不进优先勾选、但可以补足张数」的现有行为保留。成片素材库不拿不适合硬发来补 `min_count`。A 不够就找 B，B 仍不够就保持现在的「张数不足」失败，不降级到不适合硬发或 C/D。

向量 SQL 只写 PostgreSQL。`knn_image_evaluations` 在能力不是 pgvector 时直接返回，SQL 里已经有 `<=>`。谓词用 `breakdown_json::jsonb->>'frame_verdict'`，写在 `LIMIT` 之前。`json_extract` 只放在 `image_assets_query`，按连接的方言选择：PostgreSQL 用同一条 jsonb 取值，SQLite 用 `json_extract(breakdown_json, '$.frame_verdict')`。没有 pgvector 时向量分支返回空，成片素材库只走关键词，SQLite 谓词会在真正的选图里执行。

关键词路径把谓词放进 `image_assets_query` 的 WHERE。`_library_rows_fresh_first` 再按传播分降序 `LIMIT`（每个短语至少 24）。不适合硬发不再占这 24 个名额。传播分 40 的可修仍可能排不进窗口；这不改变池内排序。池内排序仍是现有的 `library_sort_key`。

余弦距离全部超过门槛时，最近邻回退仍从谓词之后的命中里取最近 12 条，其中可以有低于 60 的可修。回退里不再套分数地板。

`select_video_flash_images` 在 `library_trace` 里写一次 `admit_by_verdict` 为真或假。不新增每张图的入选原因字段。没有 pgvector 时向量分支进不去，这个布尔值仍要写上。

## 配置与界面

`config/image_scoring.yaml` 的 `video_selection` 增加：

```yaml
library_admit_by_verdict: true
```

`image_scoring.local.yaml` 没有这个键时，合并结果为真。回滚是在本地文件把该键写成 `false`，不需要重评，也不改已存的 `relevance_score`。

设置页保留「库内最低综合分」，不改这几个字。`videoLibraryMinScore` 现在没有说明，新增一句：有传播判断时，可修和可读不受这个分数限制，不适合硬发不入选；没有传播判断的旧图才用这个分数。这句话按开关打开来写。开关关掉时它会暂时说偏，可以接受。

保存不新增这个键。`collectVideoSelection` 不发送它，`_VIDEO_SELECTION_UI_KEYS` 也不收它。本地 yaml 里手写的 `false` 在保存其它项之后还在。控件 id 不改。

`video_selection` 上「不适合硬发不参与自动选图」的注释，改成只描述素材库 tier。文章内自动勾选仍可在优先档不够时用它补张数。

## 测试

- 关键词路径（SQLite）：传播分 40、判断 `fixable` 或 `readable` 的 A 档入选；传播分 80、判断 `weak_for_spread` 的 A 档不入选；`breakdown_json` 为 SQL NULL、传播分 40 的不入选；SQL NULL、传播分 80 的入选。没有判断的用例用 SQL NULL，不只用 `{}`。不写「非法 JSON 仍按分数入选」。
- 关键词窗口：同一个短语下，高分 `weak_for_spread` 的张数不少于该短语的 `LIMIT`，后面仍有一张低分 `fixable`。这张可修要能进来。
- 开关为假：传播分 80 的不适合硬发入选，传播分 40 的可修不入选。
- 向量 SQL 字符串：打开开关时，`breakdown_json::jsonb->>'frame_verdict'` 出现在 `LIMIT` 之前，并保留没有判断时的分数比较。默认调用的 SQL 里没有这条谓词。假 session 没有方言，所以这条测试只断言 PostgreSQL 写法。
- 槽位关键词单独断言它把开关传进 `image_assets_query`。只测主池关键词不够。
- 浏览关键词列表不传开关时，传播分低于参数的图仍然不出现，即使判断是可修。向量浏览只断言调用 `knn_image_evaluations` 时不传开关；SQLite 上向量能力是关的，不能靠浏览结果证明这件事。
- 本文配图池不因这条规则丢掉不适合硬发。现有 `test_selection_includes_weak_for_spread_when_ab_graded` 继续通过。

## 观测

看选进成片的素材库图：其中可以有传播分低于 60、判断为可修或可读的；其中没有 `frame_verdict = weak_for_spread`。`library_trace` 的计数字段看不出这两件事，只看 `admit_by_verdict` 是否为真。不把 2026-10-18 的张数写成验收阈值。

## 首席架构师审阅

> 2026-10-18，结论：有条件通过。审阅人：首席架构师。

阻断项已改入「入选谓词」：空串和非法 JSON 不会被 SQLite 收成空值。应当写入的边界已改入「哪里生效」「配置与界面」「测试」「观测」。占比公式、浏览页最低分、设置页控件、非法 JSON 兜底维持不动。
