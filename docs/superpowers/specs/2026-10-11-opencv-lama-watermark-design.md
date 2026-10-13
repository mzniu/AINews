# OpenCV 边角智能检测 + LaMa 消除

> 日期：2026-10-11  
> 状态：**已决策，可实施**（§13）  
> 参考实现：`C:\Users\aindy\watermark-remover\watermark_remover\`（整合入库，见 §5.1）  
> 继承规格：`docs/superpowers/specs/2026-09-24-auto-watermark-clean-design.md`（sidecar、管线 seam、失败不挡成片）

---

## 1. 背景与动机

当前水印链路呈 **三套检测、一套修复** 的割裂状态：

| 场景 | 检测 | 修复 |
|------|------|------|
| 媒体管线自动清洗 | 视觉 VL 出框（`watermark_clean._DefaultVision`） | `services/watermark_inpaint.py`（SimpleLama） |
| 查看器 `/api/detect-watermark`、一键去水印 | 旧角标 CV（`services/image_watermark_detect.py`） | 同上 LaMa |
| 配图评分预过滤（默认关） | 同上旧 CV | 不修复 |

问题：

1. **成本与稳定性**：自动清洗每张静帧一次 VL 调用，依赖云端视觉模型；未配置则整步跳过。
2. **旧 CV 与参考实现差距大**：`image_watermark_detect` 仅为 Canny/高亮角区启发式；参考项目用 **形态学 top-hat/black-hat + 连通域过滤 + 文字带扩展**，专打边角台标/来源字。
3. **目标**：**纯 OpenCV 本地检测**（无 YOLO、无检测模型下载）+ **LaMa 修复**（沿用 AINews 已有加载与 GPU 策略）。

参考 CLI 行为摘要：

```text
smart — 在每个边角 ROI 内找「像水印」的笔画带，再生成 mask
rect  — 直接盖住整个边角矩形（强制擦角）
```

边角内 `pixels == 0` 时 **不涂 mask**（干净角不会被动 inpaint）。

---

## 2. 目标与非目标

### 2.1 目标

1. 将参考项目 **`corner` / `io_utils` 源码直接纳入本仓库**，作为唯一检测实现（`backend: opencv_smart`）。
2. 自动清洗、API 检测、（可选）评分预过滤 **共用** `services/watermark_detect` 封装；淘汰 `image_watermark_detect` 旧 Canny。
3. **修复** 仅走 `services/watermark_inpaint.py`；参考 `inpaint.py` 的 crop 推理可作为 Phase 1.5 吸收进 `watermark_inpaint`，**不**入库参考里的独立 LaMa 下载路径。
4. 保持 **`clean_images_for_render` 为唯一管线 seam**。
5. **保留 `backend: vl` 应急**。

### 2.2 非目标

- 对外 pip 依赖 `watermark-remover` 包（**已决策：不入 requirements，直接整合**）。
- YOLO / ultralytics / santifer。
- 视频帧水印、覆盖原图、清洗失败阻断成片。

---

## 3. 参考实现要点（须对齐的行为）

来源：参考 `watermark_remover/corner.py`

| 步骤 | 行为 |
|------|------|
| ROI | 四角矩形，`width_ratio` × `height_ratio`（参考 CLI 默认 0.32 × 0.20） |
| `smart` | 灰度 → top-hat/black-hat → 阈值 → 连通域过滤 → `_expand_to_band` |
| `rect` | ROI 全白 mask（强制擦角） |
| 输出 | 全图 mask + `report[]`：`corner`, `box`, `pixels` |

读图：`io_utils.read_image`（`fromfile` + `imdecode`，兼容 Windows 中文路径）。

---

## 4. 架构

```
selected_images + cover
        ▼
clean_images_for_render
        │   opencv_smart (默认) | vl (应急)
        │   → watermark_inpaint
        ▼
render_video / render_cover

/api/detect-watermark → services/watermark_detect
```

---

## 5. 设计与接口

### 5.1 代码库整合（已决策：不用 pip）

在仓库内新增目录（与参考包结构一致，便于 diff 同步）：

```text
services/watermark_remover/     # 自 reference 迁入，MIT 保留 LICENSE 或文件头注明来源
  __init__.py
  corner.py                     # 检测核心，首版原样迁入
  io_utils.py                   # 读图写图
  LICENSE                       # 若上游有单独许可证文件则一并复制
  # 不迁入 cli.py / __main__.py（无独立 CLI 需求时可省略）
  # 不迁入 inpaint.py（LaMa 由 services/watermark_inpaint.py 负责）
```

**AINews 对外 seam**（调用方只 import 这里）：

```text
services/watermark_detect/
  __init__.py                   # detect_watermark_regions, build_mask_from_path, …
  config.py                     # 读 config/watermark_detect.yaml
```

依赖：仅现有 **`opencv-python`、`numpy`、`Pillow`**（已在项目中）；**不**在 `requirements.txt` 增加 watermark-remover 包名。

同步策略：参考项目在 `C:\Users\aindy\watermark-remover` 迭代时，手动 cherry-pick `corner.py` / `io_utils.py` 变更；单测锁定行为防漂移。

### 5.2 `DetectConfig` 与 API

```python
@dataclass(frozen=True)
class DetectConfig:
    mode: Literal["smart", "rect"] = "smart"
    corners: tuple[str, ...]     # 默认四角
    width_ratio: float = 0.32
    height_ratio: float = 0.20
    padding_px: int = 6
    max_area_ratio: float = 0.20
    min_box_px: int = 8
```

`detect_watermark_regions`：读图 → `build_mask` → 无笔画返回 `[]` → 否则 mask 转 `{x,y,width,height}`。

`/api/detect-watermark` 支持 `mode`、`corners`、`force_corner`（等价 `rect`）、比例与 padding 覆盖。

### 5.3 LaMa

- Phase 0–1：`inpaint_regions` 不变。
- Phase 1.5（可选）：`inpaint_from_mask` + 参考 crop/`CONTEXT=64` 逻辑并入 `watermark_inpaint.py`。
- **LaMa 首次下载**：仍用 SimpleLama 现有机制；不进 bundle。

### 5.4 `watermark_clean`

- `_OpenCvSmartDetector`：`smart` + 配置四角；`model_id()` 含 mode/比例版本字符串。
- 全角 `pixels==0` → `skipped: no_regions`。
- 指纹：`WM_DETECT_VERSION = "wm_corner_smart_v1"`。
- `backend: vl` → `_DefaultVision` 不变。

### 5.5 配置 `config/watermark_detect.yaml`

```yaml
watermark_detect:
  backend: opencv_smart   # opencv_smart | vl
  mode: smart
  corners: all
  width_ratio: 0.32
  height_ratio: 0.20
  padding_px: 6
  manual:
    default_mode_on_force_corner: rect
```

---

## 6. 自动清洗数据流

1. `opencv_smart` 生成 mask。  
2. 有笔画 → regions + LaMa sidecar。  
3. 无笔画 → `no_regions`。  
4. 失败不挡成片。

---

## 7. 资源

| 项 | 说明 |
|----|------|
| 检测 | CPU OpenCV，无权重 |
| LaMa | ~200MB 首次下载 |

---

## 8. 分阶段交付

| 阶段 | 内容 |
|------|------|
| Phase 0 | 迁入 `services/watermark_remover` + `services/watermark_detect` + 单测 |
| Phase 1 | API + 替换 `image_watermark_detect` |
| Phase 2 | `watermark_clean` 默认 opencv_smart，保留 vl |
| Phase 1.5 | 可选 mask crop LaMa |
| Phase 3 | smart vs vl 质量抽样 |

---

## 9. 文件变更清单

| 文件 | 变更 |
|------|------|
| `services/watermark_remover/` | **新增**，自 reference 复制 corner + io_utils |
| `services/watermark_detect/` | **新增**，对外 API |
| `services/ingestion/watermark_clean.py` | opencv adapter |
| `services/image_watermark_detect.py` | 委托或删除旧 CV |
| `api/routes/watermark_routes.py` | 新字段 |
| `config/watermark_detect.yaml` | 新增 |
| `tests/test_watermark_*.py` | 更新 |
| `requirements.txt` | **无** watermark-remover 条目 |

---

## 10. 验收标准

1. 无视觉 API 时，边角台标可自动 sidecar。  
2. smart 无笔画 → 不 inpaint。  
3. `force_corner` / `rect` 仅手动路径。  
4. LaMa/GPU/原图契约不变。  
5. `backend: vl` 仍可用。

---

## 13. 已决策

| # | 决策 |
|---|------|
| 1 | **整合入库**：`services/watermark_remover/`，**不用 pip** |
| 2 | 仅 **LaMa 首次下载**；检测无权重 |
| 3 | **保留 `backend: vl` 应急** |
| 4 | 手动 **`force_corner` / `rect`**；自动仅 `smart` |

---

## 14. 参考

- `docs/superpowers/specs/2026-09-24-auto-watermark-clean-design.md`
- 源树：`C:\Users\aindy\watermark-remover\watermark_remover\`
- 旧 YOLO 方案：已废弃，见 `2026-10-11-yolo-lama-watermark-design.md`（跳转）
