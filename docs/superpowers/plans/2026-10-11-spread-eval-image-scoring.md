---
name: 配图评估实施计划
overview: 按已定两层评估落地：先做可单测的几何/画幅/融合，再改 VL 与选图，最后改徽章和四画幅 UI（含传播分与构图参考线）。
todos:
  - id: types-yaml
    content: "Task 1: types.py + scorer 2.0 yaml/presets"
    status: completed
  - id: geometry
    content: "Task 2: OpenCV geometry digest + tests"
    status: in_progress
  - id: frames
    content: "Task 3: aspect projection, safe zones, composition guides"
    status: pending
  - id: fuse
    content: "Task 4: fuse + spread_score + verdict + artifact"
    status: pending
  - id: vl
    content: "Task 5: VL prompt/parser for editorial + per_aspect"
    status: pending
  - id: orchestrate
    content: "Task 6: score service persist spread-eval-v1"
    status: pending
  - id: selection
    content: "Task 7: rank/auto_select/video/cover use chronicle verdict"
    status: pending
  - id: api-settings
    content: "Task 8: bridge/API/settings weights"
    status: pending
  - id: ui
    content: "Task 9: library modal + homepage badges + guides"
    status: pending
  - id: docs
    content: "Task 10: update image_scoring_criteria.md"
    status: pending
isProject: false
---

# 配图评估 2.0 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把现有 7 维 VL 配图分升级为「选题层守门 + 四画幅传播可读性」，对外展示传播分和三分/黄金分割参考，选图默认吃 9:16 Chronicle 框。

**Architecture:** 新包 `services/ingestion/spread_eval/` 只做几何、画幅投影、融合和产物；[`image_score_vl.py`](services/ingestion/image_score_vl.py) 只改提示词与解析；[`image_scorer.py`](services/ingestion/image_scorer.py) / [`image_score_service.py`](services/ingestion/image_score_service.py) 编排并落库 `spread-eval-v1`；选图与 UI 只读产物，不重猜构图。

**Tech Stack:** Python 3、OpenCV（已有 `opencv-python-headless`）、Pillow、现有视觉模型调用、FastAPI DTO、资讯库/主页 JS。

## Global Constraints

- `scorer_version`: `"2.0"`；产物 `"schema": "spread-eval-v1"`。
- 一次 VL，禁止按画幅连打四次。几何锁死安全区/占比/对比的 level，模型不得改成 clear。
- 传播分 = `round(Σ(dim_0_100 × weight))` clamp 0–100；权重 focus 0.25 / scale 0.20 / safe_zone 0.20 / contrast 0.15 / narrative 0.12 / density 0.08。
- 三级：≥70 清楚，40–69 勉强，<40 弱。判断：`readable` / `fixable` / `weak_for_spread`。
- 三分/黄金分割不进主分、不当否决；说教必须点名画幅与画面零件；禁止「容易爆」。
- 去掉横图 +5 / 竖图 −5；动图 +8 可留。`visual_quality` 不进主分。
- 旧 `flash_fit_score` / `cover_fit_score` / `figure_prominence_score` 仍可从 breakdown 派生以免旧前端崩，但新 UI 不再主展示它们。
- 第一期不裁剪、不导出、不上人脸大模型。

---

## File map

**Create**

- [`services/ingestion/spread_eval/__init__.py`](services/ingestion/spread_eval/__init__.py) — 对外导出
- [`services/ingestion/spread_eval/types.py`](services/ingestion/spread_eval/types.py) — Box、GeometryDigest、FrameEval、SpreadArtifact
- [`services/ingestion/spread_eval/geometry.py`](services/ingestion/spread_eval/geometry.py) — 原图几何摘要
- [`services/ingestion/spread_eval/frames.py`](services/ingestion/spread_eval/frames.py) — 四画幅投影、安全区、letterbox/center-crop
- [`services/ingestion/spread_eval/composition.py`](services/ingestion/spread_eval/composition.py) — 三分/黄金交叉点距离
- [`services/ingestion/spread_eval/fuse.py`](services/ingestion/spread_eval/fuse.py) — 几何 + VL → 六项、传播分、verdict、fix_hint
- [`tests/test_spread_eval_geometry.py`](tests/test_spread_eval_geometry.py)
- [`tests/test_spread_eval_frames.py`](tests/test_spread_eval_frames.py)
- [`tests/test_spread_eval_fuse.py`](tests/test_spread_eval_fuse.py)
- [`tests/test_spread_eval_selection.py`](tests/test_spread_eval_selection.py)

**Modify**

- [`config/image_scoring.yaml`](config/image_scoring.yaml)
- [`services/ingestion/image_score_vl.py`](services/ingestion/image_score_vl.py)
- [`services/ingestion/image_scorer.py`](services/ingestion/image_scorer.py)
- [`services/ingestion/image_score_service.py`](services/ingestion/image_score_service.py)
- [`services/ingestion/image_scoring_presets.py`](services/ingestion/image_scoring_presets.py)
- [`services/ingestion/image_scoring_settings.py`](services/ingestion/image_scoring_settings.py)
- [`services/ingestion/cover_picker.py`](services/ingestion/cover_picker.py)
- [`services/ingestion/video_image_selection.py`](services/ingestion/video_image_selection.py)（只改排序键，不改 MMR/库召回）
- [`services/ingestion/bridge.py`](services/ingestion/bridge.py)
- [`api/schemas/ingestion_models.py`](api/schemas/ingestion_models.py)
- [`tests/test_image_score_vl.py`](tests/test_image_score_vl.py)、[`tests/test_cover_picker.py`](tests/test_cover_picker.py)、[`tests/test_image_score_bridge.py`](tests/test_image_score_bridge.py) 及相关 scorer 测试
- [`static/js/ingestion_library.js`](static/js/ingestion_library.js)
- [`static/js/index/image_scores.js`](static/js/index/image_scores.js)
- [`static/js/settings_image_scoring.js`](static/js/settings_image_scoring.js)（若设置页绑死 7 维）
- [`docs/image_scoring_criteria.md`](docs/image_scoring_criteria.md)

---

### Task 1: 类型与 yaml 2.0

**Files:** Create `types.py`；Modify [`config/image_scoring.yaml`](config/image_scoring.yaml)、[`image_scoring_presets.py`](services/ingestion/image_scoring_presets.py)

**Produces:**

```python
# types.py
ASPECTS = ("1:1", "4:5", "9:16", "16:9")
READABILITY_DIMS = ("focus", "scale", "safe_zone", "contrast", "narrative", "density")
LEVELS = ("clear", "ok", "weak")
VERDICTS = ("readable", "fixable", "weak_for_spread")
FIX_HINTS = ("tighten_on_subject", "shift_from_safe_zone", "reduce_competing_mass", "none")

@dataclass
class Box:
    x: float; y: float; w: float; h: float; score: float = 0.0  # 归一化 0-1

@dataclass
class GeometryDigest:
    width: int; height: int
    primary_box: Box | None
    competing_boxes: list[Box]
    visual_center: tuple[float, float]
    palette: list[str]
    edge_energy: dict[str, float]  # top/right/bottom/left 0-1
    thumb_visibility: float  # 0-100
    contrast_score: float    # 0-100
    dual_peak: bool

@dataclass
class AspectLevels:
    # 每维: {"score": int, "level": "clear|ok|weak", "why": str}

@dataclass
class FrameEval:
    aspect: str
    slot: str  # "social" | "chronicle"
    verdict: str
    spread_score: int
    levels: dict[str, dict]
    why: str
    fix_hint: str
    composition: dict  # thirds/golden 距离
```

yaml 关键块（替换旧 7 维 weights 为主，旧键可留作兼容别名但默认不用）：

```yaml
scorer_version: "2.0"
editorial_weights:
  topic_relevance: 0.55
  info_value: 0.30
  compliance: 0.15
spread_weights:
  focus: 0.25
  scale: 0.20
  safe_zone: 0.20
  contrast: 0.15
  narrative: 0.12
  density: 0.08
primary_frame: { aspect: "9:16", slot: "chronicle" }
orientation:
  landscape_bonus: 0
  portrait_penalty: 0
```

预设改为调 `editorial_weights`，不再调 `visual_quality` / `flash_fit`。`figure_focus` 只提高「有 named_figure 时的选题加分」，无人物不扣。

- [ ] 写 `tests/test_spread_eval_types.py`：导入常量、权重和为 1.0
- [ ] 改 yaml / presets，跑该测试
- [ ] Commit：`feat: add spread-eval types and scorer 2.0 weights`

---

### Task 2: 几何摘要

**Files:** Create [`geometry.py`](services/ingestion/spread_eval/geometry.py)、[`tests/test_spread_eval_geometry.py`](tests/test_spread_eval_geometry.py)

**Produces:** `extract_geometry(path: Path) -> GeometryDigest`

实现要点（OpenCV，无人脸模型）：

1. 读图 → RGB；缩到最长边 640 做检测。
2. 灰度 + 拉普拉斯/边缘能量图；Otsu 或高分位阈值取连通域，最大域为主框，面积 ≥ 主框 40% 且中心距 > 0.25 画幅的为竞争框 → `dual_peak`。
3. `visual_center` = 显著性加权质心（归一化）。
4. k-means 或量化 5 色 → hex `palette`。
5. 四边各 8% 带宽的平均边缘能量。
6. 缩到宽 160px，主框面积占比 × 对比 → `thumb_visibility`；主框内/外明度差 → `contrast_score`。

测试（Pillow 合成图，不读网图）：

- 白底中央黑矩形：`primary_box` 覆盖中心，`dual_peak` False，`contrast_score` ≥ 70
- 左右各一块高对比：`dual_peak` True，`competing_boxes` ≥ 1
- 浅灰上浅色块：`contrast_score` < 40

- [ ] 先写失败测试，再实现 `extract_geometry`
- [ ] `pytest tests/test_spread_eval_geometry.py -v`
- [ ] Commit：`feat: extract OpenCV geometry digest for spread eval`

---

### Task 3: 画幅投影、安全区、构图参考

**Files:** Create [`frames.py`](services/ingestion/spread_eval/frames.py)、[`composition.py`](services/ingestion/spread_eval/composition.py)、[`tests/test_spread_eval_frames.py`](tests/test_spread_eval_frames.py)

**Produces:**

```python
SOCIAL_SAFE = {
    "1:1": {"inset": 0.06},
    "4:5": {"top": 0.08},
    "9:16": {"top": 0.11, "bottom": 0.20},
    "16:9": {"left": 0.08, "right": 0.08, "must_keep_center": 0.50},
}
CHRONICLE_9_16 = {
    "title_top": 0.00, "title_bottom": 0.12,
    "card": {"left": 0.08, "right": 0.92, "top": 0.32, "bottom": 0.68},
    "summary_top": 0.75, "footer_top": 0.85,
}

def project_box(box: Box, *, src_w: int, src_h: int, aspect: str, mode: str) -> Box
# mode: "center_crop" | "letterbox"

def subject_in_risk_zone(box: Box, aspect: str, slot: str) -> bool
def scale_score(box: Box, thumb_visibility: float) -> float  # 0-100
def composition_guides(aspect: str) -> dict  # thirds + golden points
def nearest_guide(point: tuple[float,float], aspect: str) -> dict
# {"guide": "thirds|golden", "name": "top-right", "distance": 0.0-1.0, "band": "near|mid|far"}
# near <0.08, mid <0.18, else far
```

- 1:1 / 4:5 / 16:9：`center_crop` 示意（标注非正式裁切）。
- 9:16 `social`：同 center_crop + social 安全区。
- 9:16 `chronicle`：原图 **letterbox 进 card 矩形**，再查主体是否落入 title/summary 带或卡片外。Ken Burns 只加 `edge_risk_if_zoom` 布尔，不加第二套分。

测试：

- 主体贴 9:16 底边 → social `subject_in_risk_zone` True
- 横图 letterbox 进 chronicle card → 投影框在 card 内，高度小于 social center-crop
- 点 (0.33, 0.33) → thirds `near`

- [ ] 测试 → 实现 → `pytest tests/test_spread_eval_frames.py -v`
- [ ] Commit：`feat: project geometry into four aspect safe zones`

---

### Task 4: 融合、传播分、verdict

**Files:** Create [`fuse.py`](services/ingestion/spread_eval/fuse.py)、[`tests/test_spread_eval_fuse.py`](tests/test_spread_eval_fuse.py)

**Produces:**

```python
def score_spread_frame(geom: GeometryDigest, aspect: str, slot: str, vl_aspect: dict | None, cfg: dict) -> FrameEval
def fuse_artifact(geom, vl_payload: dict, cfg: dict) -> dict  # spread-eval-v1
def editorial_total(vl_payload, cfg) -> tuple[float, str]  # 选题分 + A/B/C
def primary_spread(artifact: dict, cfg) -> FrameEval
```

融合：

- `scale` / `safe_zone`：只用几何；VL 只填 `why`。几何弱则 level 不得 clear。
- `contrast`：`min(geom.contrast_score, vl_or_100)`。
- `focus`：VL 为主；`dual_peak` 则最高 `ok`，why 追加「画面上有第二处高能量」。
- `narrative` / `density`：VL 为主；VL 缺失则 level=`ok` 且 why=`意义层暂缺`。
- 传播分按 `spread_weights`。
- verdict：任两维 weak 且含 focus/scale/contrast → `weak_for_spread`；仅 safe_zone/scale 可靠改框 → `fixable`；否则 `readable`。
- `fix_hint`：风险区 → `shift_from_safe_zone`；占比弱 → `tighten_on_subject`；dual_peak → `reduce_competing_mass`；否则 `none`。

`fuse_artifact` 顶层：

```json
{
  "schema": "spread-eval-v1",
  "intended_message": "",
  "primary_subject": "",
  "competing_subjects": [],
  "editorial": {"topic_relevance": {"score": 8}, "info_value": {}, "compliance": {}, "image_role": "hero", "named_figure": "n/a"},
  "geometry": {},
  "frames": {
    "1:1": {"social": {}},
    "4:5": {"social": {}},
    "16:9": {"social": {}},
    "9:16": {"social": {}, "chronicle": {}}
  }
}
```

VL 超时：`vl_payload` 无 per_aspect 仍出几何三维 + 传播分（那三维加权，其余按 50 中性），`meaning_missing: true`。

- [ ] 覆盖：双峰降级、安全区锁死、VL 缺失、传播分计算
- [ ] Commit：`feat: fuse geometry and VL into spread-eval-v1`

---

### Task 5: VL 提示词与解析

**Files:** Modify [`image_score_vl.py`](services/ingestion/image_score_vl.py)、[`tests/test_image_score_vl.py`](tests/test_image_score_vl.py)

`_build_prompt` 增加几何摘要 JSON（每图：primary_box、visual_center、palette、dual_peak）和四画幅安全区说明。去掉 `visual_quality` / `flash_fit` / `cover_fit` / `figure_prominence` 作为必填维。

输出契约：

```json
{
  "images": [{
    "source_id": "",
    "editorial": {
      "topic_relevance": {"score": 8, "signals": []},
      "info_value": {"score": 7, "signals": []},
      "compliance": {"score": 9, "signals": []},
      "image_role": "hero",
      "named_figure": "n/a"
    },
    "intended_message": "",
    "primary_subject": "",
    "competing_subjects": [],
    "gaze_or_gesture": "",
    "color_attention": "",
    "composition_note": "",
    "per_aspect": {
      "1:1": {"focus": {"level": "clear", "why": ""}, "scale": {}, "safe_zone": {}, "contrast": {}, "narrative": {}, "density": {}},
      "4:5": {}, "9:16": {}, "16:9": {}
    },
    "penalties": [],
    "caption": "",
    "content_description": "",
    "verdict": "",
    "reject": false
  }]
}
```

`_parse_vl_response` 兼容旧 7 维：若只有 `dimensions.flash_fit`，映射进 editorial + 空 per_aspect，便于回放旧夹具。新测试断言 prompt 含 `intended_message`、`per_aspect`、`image_role`，不含必填 `cover_fit`。

- [ ] 更新测试后改 prompt/parser
- [ ] Commit：`feat: score images with editorial plus per-aspect VL JSON`

---

### Task 6: 编排落库

**Files:** Modify [`image_scorer.py`](services/ingestion/image_scorer.py) `compute_final_score` / `ImageScoreResult.to_dict`、[`image_score_service.py`](services/ingestion/image_score_service.py)

流程（`score_article_images` 在 VL 前后）：

1. Intake/prefilter 不变。
2. 对通过的本地文件 `extract_geometry`；失败则空 digest，不中断。
3. `score_images_batch(..., geometry_by_id=...)`。
4. `fuse_artifact` + `editorial_total`；`chapter_title` / `transition_decor` / `logo` 仍走现网 penalty 分。
5. `ImageScoreResult.total` = **主画幅传播分**（9:16 chronicle）；`grade` = **选题档**（只由 editorial + 角色惩罚，阈值仍 A≥80/B≥60/C≥40）。
6. `breakdown` = spread-eval-v1；另写 `editorial_total`、`spread_score`、`frame_verdict` 顶层方便徽章。
7. `to_dict` 增加 `spread_score`、`frame_verdict`、`intended_message`；旧三字段：`flash_fit_score=spread_score`，`cover_fit_score=spread_score`，`figure_prominence_score` 仅当 `named_figure!="n/a"`。

`compute_orientation_adjustments` 在 bonus/penalty 均为 0 时返回空列表（yaml 已置 0）。

- [ ] 扩现有 scorer 单测：无横竖加减；reject 仍 D
- [ ] Commit：`feat: persist spread-eval-v1 as image score breakdown`

---

### Task 7: 选图与封面

**Files:** Modify [`image_scorer.py`](services/ingestion/image_scorer.py) `rank_evaluations` / `pick_auto_selected`、[`cover_picker.py`](services/ingestion/cover_picker.py)、[`video_image_selection.py`](services/ingestion/video_image_selection.py)；Create [`tests/test_spread_eval_selection.py`](tests/test_spread_eval_selection.py)

排序键：

1. 硬排除：`image_role in {chapter_title, transition_decor, logo}` 或 `reject` 或 `bad_url_hint`
2. 视频路径再排除 `frame_verdict == weak_for_spread`（auto_select UI 仍可露出，但不进 preferred）
3. 选题档 A > B > C
4. verdict `readable` > `fixable` > `weak_for_spread`
5. 传播分、动图、topic_relevance、来源、sort_order

`pick_best_cover_image`：按 `frame_verdict` 再 `spread_score`（即 `relevance_score`），删除对 `dimensions.cover_fit` 的依赖。

库召回阈值继续用 `library_min_score: 60`，含义改为传播分。

- [ ] 单测：标题卡不入选；weak 不进视频；封面选 chronicle 分最高者
- [ ] Commit：`feat: select clips and covers from 9:16 chronicle verdict`

---

### Task 8: API / bridge / 设置

**Files:** [`bridge.py`](services/ingestion/bridge.py)、[`api/schemas/ingestion_models.py`](api/schemas/ingestion_models.py)、[`image_scoring_settings.py`](services/ingestion/image_scoring_settings.py)、[`static/js/settings_image_scoring.js`](static/js/settings_image_scoring.js)、对应测试

- snapshot 增加 `spread_score`、`frame_verdict`、`intended_message`。
- 设置页展示 `editorial_weights` + `spread_weights`（只读说明：传播分不是爆款预测）。旧 7 维滑条映射到 editorial 三键，多余维隐藏或标「已并入传播层」。
- 若已有 `POST` 保存权重，校验两组权重分别和为 1.0±0.02。

- [ ] 更新 [`tests/test_image_score_bridge.py`](tests/test_image_score_bridge.py)
- [ ] Commit：`feat: expose spread score fields on image APIs`

---

### Task 9: 资讯库与主页 UI

**Files:** [`static/js/ingestion_library.js`](static/js/ingestion_library.js)、[`static/js/index/image_scores.js`](static/js/index/image_scores.js)；必要时小 CSS

资讯库弹窗：

- 大数字：当前画幅 `spread_score` + 选题档 + 中文判断（清楚 / 能靠裁切 / 不适合硬发）
- 可编辑 `intended_message`（第一期可先只展示；重跑意义层若本迭代来不及，按钮禁用并注明）
- 四画幅卡片：预览 + 各自分数；9:16 默认 chronicle，切换 social
- 预览标注「letterbox/居中示意，非正式裁切」
- 开关：三分线、黄金分割、重心（默认三分+重心开，检测框默认关）
- 构图 note + 六项短条（弱项高亮）

主页徽章：`选题A` + `传播 92` + `成片清楚`，去掉主画面/封面/人物主展示。

无 `schema=spread-eval-v1` 的旧数据：回退现网 7 维展示，不报错。

- [ ] 用现有静态页或手动点「评估配图」走一遍（本环境若无已登录资讯库，至少保证 JS 对 fixture breakdown 的纯函数渲染单测/抽样）
- [ ] Commit：`feat: show four-aspect spread scores and composition guides`

---

### Task 10: 文档

**Files:** [`docs/image_scoring_criteria.md`](docs/image_scoring_criteria.md)

写清两层、四画幅、传播分公式、构图参考不进主分、选图规则、`scorer_version` 2.0 会使旧缓存失效。删掉文档里仍写的 v1.2 / 水印检测默认开。

- [ ] Commit：`docs: update image scoring criteria for spread-eval v1`

---

## 自检

| 方案条目 | 任务 |
|---|---|
| 选题层四字段 + 条件人物 | 1, 5, 6 |
| 六项 × 四画幅 + chronicle 槽 | 3, 4 |
| 几何锁死 / VL 融合 | 2, 4, 5 |
| 传播分对外 | 4, 6, 8, 9 |
| 三分/黄金分割教学层 | 3, 9 |
| 选图改 verdict、去横竖奖惩 | 1, 6, 7 |
| 产物给裁剪预留 fix_hint | 4 |
| 不预测爆款、不裁剪、一次 VL | Global + 5 |

落地后把本计划同步到仓库 [`docs/superpowers/plans/2026-10-11-spread-eval-image-scoring.md`](docs/superpowers/plans/2026-10-11-spread-eval-image-scoring.md)（执行阶段再写文件，避免与设计稿分叉）。
