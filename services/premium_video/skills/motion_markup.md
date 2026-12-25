# 画面写法

计划字段能表达的转场、质感、缓动、扫光、数字弹出和背景，继续用 `visual_effects.md` 里的技能。用户要的画面超出那些字段时，再改 `video-project/src`。

## 先选改哪里

- 口播、配图、数字人、时间轴仍然来自当前计划。默认成片是 `NarratedCut`。
- 只改某一镜的入场、光效或字幕时，优先改 `NarratedCut.tsx` 里对应的那一段，不要另起一条时间轴。
- 用户要一整套新版式时，可以新建 Composition，注册进 `src/index.ts`，并把 `plan.render.composition` 指过去。不要删除 `src/index.ts`。

## 动画必须跟帧走

- 用 `useCurrentFrame()` 取当前帧，放在真正用到帧的最小组件里。
- 秒换帧用 `useVideoConfig()` 的 `fps`，写在 JSX 上，例如 `durationInFrames={2 * fps}`。
- 用 `interpolate()` 和 `Easing.spring()`。缓动写在 `interpolate()` 的参数里，不要先算成变量再塞进样式。
- 位移、缩放、旋转写 `translate`、`scale`、`rotate`。缩放用 `output: 'perceptual-scale'`。
- 不要用 CSS `transition`、CSS `animation` 或 Tailwind 的动画类。它们在出片时不会按帧走。

## 素材和文字

- 工程里的新图片、字体放 `video-project/public`，用 `staticFile()` 引用。
- 配音和配图由出片流程放进 `public/runtime/premium/`，不要改那些路径的生成方式。
- 中文标题先量宽度再定字号，避免溢出。量文字的函数以 `docs_lookup.md` 里查到的当前文档为准，不要凭记忆写函数名。

## 光效和转场

- 计划里的 `set_look`、`set_shine`、`set_transition` 已经覆盖暗角、发光、颗粒、扫光，以及 fade、slide、wipe。
- 还要模糊、色调、漏光或更细的转场时，用 `remotion_add` 安装对应的官方包，再按文档把效果加到画面组件的 `effects` 上。普通文字节点没有 `effects`，要包一层能接受效果的容器。
- 句与句的转场时长会重叠，总时长用计划里的配音时长，不要另算一套。

## 改完

先 `studio` 看一帧和一句的衔接，再 `render`。配音文字没变就不要重新 `narrate`。
