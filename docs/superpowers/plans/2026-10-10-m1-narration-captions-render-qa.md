# M1 配音 + 逐词字幕 + 质检门 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 入库自动出片合成配音、镜头时长跟随语音、画面逐词字幕；渲染后质检不通过的成片不进入自动发布。

**Architecture:** 在 `media_pipeline` 渲染前增加 `narration` 步骤（edge-tts → 词级时间戳 → 按句切镜 → 混音成单一 `audioPath`）；Remotion 用同一份词级时间戳画 `CaptionOverlay`。渲染完成后、`maybe_enqueue_auto_publish_jobs` 之前跑 `render_qa`；阻断则 `media_pipeline_status=qa_failed`，前端可「忽略质检并发布」。

**Tech Stack:** Python 3.11、pytest、edge-tts、ffmpeg/ffprobe（`src/utils/ffmpeg_bin.py`）、Remotion React、SQLAlchemy、FastAPI、现有 `media_pipeline` / `auto_publish`。

## Global Constraints

- 不把流水线改成 agent 编排；不接入付费 AI 视频；不把数字人并入主流水线。
- 本里程碑不做节拍卡片、人声闪避、空镜、Research、搜索层。
- 配音默认 `edge-tts`，音色 `zh-CN-YunyangNeural`；IndexTTS 本轮不接。
- `resolve_ingested_clip_durations` 仅作无配音回退；viral_ref 对齐的 `target_clip_durations` 仍优先于配音切镜。
- 质检插在渲染成功之后、`maybe_enqueue_auto_publish_jobs` 之前。
- 桌面安装包不在本计划发版范围内。

---

## File map

| Path | Responsibility |
|------|----------------|
| `services/ingestion/narration.py` | 口播切句、词级时间戳、镜头时长、edge-tts、与 BGM 混音 |
| `services/ingestion/render_qa.py` | ffprobe / blackdetect / silencedetect / ebur128 门 |
| `services/ingestion/media_pipeline.py` | 调用 narration → render → qa → 条件入队 |
| `services/ingestion/remotion_render_service.py` | props 增加 `audioPath`（混音后）和 `captions` |
| `services/ingestion/video_render_service.py` | 把 captions 传入两个渲染器（MoviePy 本轮可忽略字幕，只吃混音） |
| `services/ingestion/chronicle_render.py` | Python 回退路径播放混音轨（已有 BGM；改为混音文件） |
| `remotion/src/components/CaptionOverlay.tsx` | 逐词高亮，每页最多 8 个词 |
| `remotion/src/lib/types.ts`、`Root.tsx`、`ChronicleVideo.tsx`、`ClassicOverlayVideo.tsx` | captions props |
| `config/render_templates.yaml` | `video.narration` / `video.captions` 默认开 |
| `config/render_template_schema.yaml` | 设置页字段 |
| `src/db/models/ingestion.py`、`src/db/engine.py` | `MediaGenerationJob.render_qa_json` |
| `services/publishing/auto_publish.py` | `qa_failed` 不入队 |
| `api/routes/ingestion_routes.py`、`static/js/ingestion_library.js` | 质检原因 + 忽略并发布 |
| `requirements.txt` | `edge-tts` |
| `tests/test_narration.py`、`tests/test_render_qa.py`、现有 pipeline/auto_publish 测试 | 单测 |

---

### Task 1: 模板配置 narration / captions

**Files:**
- Modify: `config/render_templates.yaml`（每个模板的 `video:` 下；至少默认快讯 + 证据卡）
- Modify: `config/render_template_schema.yaml`
- Modify: `services/ingestion/render_templates.py`（缺省合并，避免旧 local yaml 缺键就关掉配音）
- Test: `tests/test_render_templates.py`（已有则追加；没有则新建）

**Interfaces:**
- Consumes: `get_render_template(id)["video"]`
- Produces: `video.narration = {enabled: bool, voice: str, pad_head_sec: float, pad_tail_sec: float}`；`video.captions = {enabled: bool, position: "bottom", max_words_per_page: int}`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_render_templates.py
from services.ingestion.render_templates import get_render_template


def test_default_template_enables_narration_and_captions():
    spec = get_render_template("flash_news_portrait")
    narration = (spec.get("video") or {}).get("narration") or {}
    captions = (spec.get("video") or {}).get("captions") or {}
    assert narration.get("enabled") is True
    assert narration.get("voice") == "zh-CN-YunyangNeural"
    assert captions.get("enabled") is True
    assert captions.get("position") == "bottom"
    assert int(captions.get("max_words_per_page") or 0) == 8
```

若 `get_render_template` 目前没有这些键，测试失败。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_render_templates.py::test_default_template_enables_narration_and_captions -v`

Expected: FAIL（`enabled` 缺失或断言失败）

- [ ] **Step 3: Defaults in loader + YAML**

在 `services/ingestion/render_templates.py` 增加：

```python
_DEFAULT_NARRATION = {
    "enabled": True,
    "voice": "zh-CN-YunyangNeural",
    "pad_head_sec": 0.3,
    "pad_tail_sec": 0.3,
}
_DEFAULT_CAPTIONS = {
    "enabled": True,
    "position": "bottom",
    "max_words_per_page": 8,
}


def apply_narration_defaults(template: dict[str, Any]) -> dict[str, Any]:
    video = dict(template.get("video") or {})
    video["narration"] = {**_DEFAULT_NARRATION, **(video.get("narration") or {})}
    video["captions"] = {**_DEFAULT_CAPTIONS, **(video.get("captions") or {})}
    out = dict(template)
    out["video"] = video
    return out
```

在 `get_render_template` 返回前调用 `apply_narration_defaults`。

在 `config/render_templates.yaml` 的 `flash_news_portrait.video` 与 `chronicle_evidence_stack.video` 显式写出同样键，便于设置页编辑。其它模板靠 loader 缺省。

在 `config/render_template_schema.yaml` 的 `video` group 追加字段：`video.narration.enabled`、`video.narration.voice`、`video.captions.enabled`、`video.captions.position`。

`requirements.txt` 增加一行：`edge-tts>=7.0.0`

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_render_templates.py -v`

Expected: PASS。再跑现有 `tests/test_render_keyword.py tests/test_chronicle_render.py -q` 确认模板加载未破。

- [ ] **Step 5: Commit**

```bash
git add config/render_templates.yaml config/render_template_schema.yaml services/ingestion/render_templates.py tests/test_render_templates.py requirements.txt
git commit -m "feat: enable narration and caption flags on render templates"
```

---

### Task 2: 词级时间戳 → 切句 → 镜头时长

**Files:**
- Create: `services/ingestion/narration.py`
- Test: `tests/test_narration.py`

**Interfaces:**
- Consumes: `voiceover_script: str`，`words: list[WordTiming]`（`text, start_sec, end_sec`）
- Produces:
  - `split_voiceover_sentences(script: str) -> list[str]`
  - `sentences_from_words(words) -> list[dict]` 每项 `{text, start_sec, end_sec, words}`
  - `clip_durations_from_narration(*, sentence_count, image_count, pad_head_sec, pad_tail_sec, sentence_timings) -> list[float]`
  - `paginate_caption_words(words, max_per_page=8) -> list[list[WordTiming]]`

切句规则：按 `。！？；\n` 以及英文 `.!?` 切；去掉空段；保留原词时间戳（按累计文本对齐，失败则按句均分总时长）。

镜头规则：

1. `n = max(sentence_count, 1)`
2. 每句一个目标时长 = `end-start`，第一句加上 `pad_head_sec`，最后一句加上 `pad_tail_sec`
3. 图片张数 `k`：若 `k == 0` 返回 `[]`；若 `k < n` 循环复用图片对应的时长列表长度仍为 `k`（把多句时长加到同一张图上，按 round-robin 累加）；若 `k > n` 只用前 `n` 张，多余图丢弃（VL 已排序，调用方传入的就是选定列表）
4. 无词级时间戳时：按句数字数比例切总时长；总时长未知则回退调用方不要走本函数

- [ ] **Step 1: Write the failing test**

```python
# tests/test_narration.py
from services.ingestion.narration import (
    WordTiming,
    clip_durations_from_narration,
    paginate_caption_words,
    sentences_from_words,
    split_voiceover_sentences,
)


def test_split_voiceover_sentences_zh_punct():
    parts = split_voiceover_sentences("OpenAI一次放出七百二十二篇。你信几篇能站住？")
    assert parts == ["OpenAI一次放出七百二十二篇", "你信几篇能站住"]


def test_sentences_from_words_keeps_timing():
    words = [
        WordTiming("一次", 0.30, 0.60),
        WordTiming("放出", 0.60, 0.90),
        WordTiming("七百二十二篇。", 0.90, 1.80),
        WordTiming("你信", 1.90, 2.20),
        WordTiming("几篇", 2.20, 2.50),
        WordTiming("能站住？", 2.50, 3.10),
    ]
    sents = sentences_from_words(words)
    assert len(sents) == 2
    assert sents[0]["start_sec"] == 0.30
    assert sents[1]["end_sec"] == 3.10


def test_clip_durations_reuse_images_when_fewer_than_sentences():
    timings = [
        {"text": "a", "start_sec": 0.0, "end_sec": 2.0, "words": []},
        {"text": "b", "start_sec": 2.0, "end_sec": 5.0, "words": []},
        {"text": "c", "start_sec": 5.0, "end_sec": 6.0, "words": []},
    ]
    durs = clip_durations_from_narration(
        sentence_count=3,
        image_count=2,
        pad_head_sec=0.3,
        pad_tail_sec=0.3,
        sentence_timings=timings,
    )
    assert len(durs) == 2
    assert durs[0] == pytest.approx(2.0 + 0.3 + 1.0)  # sent0 + pad_head + sent2
    assert durs[1] == pytest.approx(3.0 + 0.3)  # sent1 + pad_tail


def test_paginate_caption_words_caps_at_eight():
    words = [WordTiming(str(i), float(i), float(i) + 0.2) for i in range(10)]
    pages = paginate_caption_words(words, max_per_page=8)
    assert [len(p) for p in pages] == [8, 2]
```

（文件顶部加 `import pytest`。）

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_narration.py -v`

Expected: FAIL `ModuleNotFoundError: services.ingestion.narration`

- [ ] **Step 3: Implement `services/ingestion/narration.py`**

```python
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any


_SENT_SPLIT = re.compile(r"(?<=[。！？；.!?])\s*")


@dataclass(frozen=True)
class WordTiming:
    text: str
    start_sec: float
    end_sec: float


def split_voiceover_sentences(script: str) -> list[str]:
    text = (script or "").strip()
    if not text:
        return []
    parts = [p.strip(" \t「」\"'") for p in _SENT_SPLIT.split(text) if p.strip()]
    return parts


def sentences_from_words(words: list[WordTiming]) -> list[dict[str, Any]]:
    if not words:
        return []
    chunks: list[list[WordTiming]] = []
    current: list[WordTiming] = []
    for word in words:
        current.append(word)
        if re.search(r"[。！？；.!?]", word.text):
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)
    out = []
    for chunk in chunks:
        text = "".join(w.text for w in chunk).strip()
        out.append({
            "text": text,
            "start_sec": chunk[0].start_sec,
            "end_sec": chunk[-1].end_sec,
            "words": chunk,
        })
    return out


def clip_durations_from_narration(
    *,
    sentence_count: int,
    image_count: int,
    pad_head_sec: float,
    pad_tail_sec: float,
    sentence_timings: list[dict[str, Any]],
) -> list[float]:
    if image_count <= 0:
        return []
    n = max(int(sentence_count), 1)
    raw: list[float] = []
    for i in range(n):
        if i < len(sentence_timings):
            item = sentence_timings[i]
            dur = float(item["end_sec"]) - float(item["start_sec"])
        else:
            dur = 1.5
        if i == 0:
            dur += float(pad_head_sec)
        if i == n - 1:
            dur += float(pad_tail_sec)
        raw.append(max(0.4, dur))
    if image_count >= n:
        return raw[:image_count] if image_count == n else raw  # drop extra images at call site
    durs = [0.0] * image_count
    for i, dur in enumerate(raw):
        durs[i % image_count] += dur
    return durs


def paginate_caption_words(words: list[WordTiming], max_per_page: int = 8) -> list[list[WordTiming]]:
    cap = max(1, int(max_per_page))
    return [words[i : i + cap] for i in range(0, len(words), cap)] if words else []
```

修正 `clip_durations_from_narration`：当 `image_count > n` 时返回长度为 `n` 的列表（调用方截断图片）。测试里 `image_count=2 < 3` 走累加分支。给「图片多于句子」另写一条断言：

```python
def test_clip_durations_drop_extra_images():
    timings = [{"text": "a", "start_sec": 0.0, "end_sec": 2.0, "words": []}]
    durs = clip_durations_from_narration(
        sentence_count=1, image_count=4, pad_head_sec=0.3, pad_tail_sec=0.3, sentence_timings=timings,
    )
    assert durs == [2.6]
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_narration.py -v`

Expected: PASS。若 `test_clip_durations_reuse_images_when_fewer_than_sentences` 的数值与实现不一致，以「round-robin 累加 + 头尾 pad 只加在第一句/最后一句原始时长上」为准，改测试或实现使两者一致并在注释写清。

- [ ] **Step 5: Commit**

```bash
git add services/ingestion/narration.py tests/test_narration.py
git commit -m "feat: map voiceover word timings onto clip durations"
```

---

### Task 3: edge-tts 合成 + 与 BGM 混音（无闪避）

**Files:**
- Modify: `services/ingestion/narration.py`
- Test: `tests/test_narration.py`

**Interfaces:**
- Produces:
  - `parse_edge_word_boundaries(events: list[dict]) -> list[WordTiming]`
  - `synthesize_voiceover(script, *, voice, out_dir: Path) -> dict` 键：`audio_path`, `duration_sec`, `words`
  - `mix_narration_with_bgm(*, narration_path, bgm_path, duration_sec, out_path) -> str`

edge-tts `WordBoundary` 的 `offset`/`duration` 单位是 100ns ticks：`sec = ticks / 10_000_000`。

混音（M1 固定增益，闪避留给 M2）：ffmpeg

```
[0:a]volume=1.0[vo];[1:a]volume=0.28[bg];[vo][bg]amix=inputs=2:duration=first:dropout_transition=0[a]
```

TTS 失败返回 `{"success": False, "error": "..."}`，调用方回退无配音，不抛死整个 pipeline。

- [ ] **Step 1: Write the failing test**

```python
def test_parse_edge_word_boundaries_converts_ticks():
    from services.ingestion.narration import parse_edge_word_boundaries
    events = [
        {"type": "WordBoundary", "offset": 3_000_000, "duration": 2_000_000, "text": "OpenAI"},
        {"type": "WordBoundary", "offset": 5_000_000, "duration": 1_000_000, "text": "一次"},
    ]
    words = parse_edge_word_boundaries(events)
    assert words[0].text == "OpenAI"
    assert words[0].start_sec == pytest.approx(0.3)
    assert words[0].end_sec == pytest.approx(0.5)


def test_synthesize_voiceover_writes_mp3(tmp_path, monkeypatch):
    from services.ingestion import narration as n

    async def fake_save(self, path):
        Path(path).write_bytes(b"ID3fake")

    class FakeComm:
        def __init__(self, text, voice):
            self.text = text
            self.voice = voice
        def stream(self):
            async def gen():
                yield {"type": "WordBoundary", "offset": 0, "duration": 10_000_000, "text": "hi"}
            return gen()
        save = fake_save

    monkeypatch.setattr(n, "_edge_communicate_cls", lambda: FakeComm)
    result = n.synthesize_voiceover("hi", voice="zh-CN-YunyangNeural", out_dir=tmp_path)
    assert result["success"] is True
    assert Path(result["audio_path"]).is_file()
    assert result["words"][0].text == "hi"
```

`mix_narration_with_bgm` 用 monkeypatch 掉 `subprocess.run`，断言 argv 含 `amix` 和两个 `-i`。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_narration.py::test_parse_edge_word_boundaries_converts_ticks tests/test_narration.py::test_synthesize_voiceover_writes_mp3 -v`

Expected: FAIL 缺函数

- [ ] **Step 3: Implement synthesize + mix**

要点：

- `_edge_communicate_cls()` 返回 `edge_tts.Communicate`，测试可替换。
- 同步封装：`asyncio.run` 收集 WordBoundary 并 `save`。
- `duration_sec`：优先最后一词 `end_sec`，否则 ffprobe。
- `mix_narration_with_bgm` 使用 `resolve_ffmpeg_exe()`；输出 wav/m4a 到 `get_data_dir()/videos/`。
- 无 BGM 时直接拷贝配音。

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_narration.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/ingestion/narration.py tests/test_narration.py
git commit -m "feat: synthesize ingested voiceover with edge-tts and mix over BGM"
```

---

### Task 4: Remotion CaptionOverlay

**Files:**
- Create: `remotion/src/components/CaptionOverlay.tsx`
- Modify: `remotion/src/lib/types.ts`
- Modify: `remotion/src/compositions/ChronicleVideo.tsx`
- Modify: `remotion/src/compositions/ClassicOverlayVideo.tsx`
- Modify: `remotion/src/Root.tsx`（sample props 可空 captions）
- Modify: `services/ingestion/remotion_render_service.py`（`_build_chronicle_props` / `_build_classic_props` 增加 `captions`）
- Test: `tests/test_remotion_render_service.py`（已有则追加）

**Interfaces:**
- Consumes: `captions?: {enabled: boolean; position: 'bottom'; words: {text: string; startSec: number; endSec: number}[]; maxWordsPerPage?: number}`
- Produces: 底部安全区内逐词高亮；当前页最多 8 词；高亮当前 `startSec<=t<endSec` 的词

Python 侧把 `WordTiming` 转成：

```python
{"enabled": True, "position": "bottom", "maxWordsPerPage": 8,
 "words": [{"text": w.text, "startSec": w.start_sec, "endSec": w.end_sec} for w in words]}
```

`audioPath` 改为混音文件；没有配音时行为与现在相同。

- [ ] **Step 1: Write the failing test**

在现有 remotion props 测试中断言 `_build_chronicle_props` 在传入 `captions=` 后 JSON 含 `captions.words`。若没有现成测试，新建 `tests/test_remotion_captions_props.py`，mock `_rel_asset_path` 为恒等。

```python
def test_chronicle_props_include_captions(monkeypatch):
    from services.ingestion import remotion_render_service as r
    monkeypatch.setattr(r, "_rel_asset_path", lambda path, **k: path)
    monkeypatch.setattr(r, "_cover_intro_sec", lambda t: 0.0)
    props = r._build_chronicle_props(
        article_id="a",
        draft={"main_line1": "t"},
        image_paths=["x.jpg"],
        durations=[2.0],
        bgm_path="mix.wav",
        template={"canvas": {"fps": 24}},
        captions={"enabled": True, "position": "bottom", "words": [{"text": "OpenAI", "startSec": 0.1, "endSec": 0.4}]},
    )
    assert props["captions"]["words"][0]["text"] == "OpenAI"
    assert props["audioPath"]
```

- [ ] **Step 2: Run test to verify it fails**

Expected: FAIL `_build_chronicle_props() got an unexpected keyword argument 'captions'` 或缺键

- [ ] **Step 3: Types + overlay + wire compositions**

`types.ts` 增加：

```ts
export type CaptionWord = {text: string; startSec: number; endSec: number};
export type CaptionsProps = {
  enabled?: boolean;
  position?: 'bottom' | 'top';
  maxWordsPerPage?: number;
  words?: CaptionWord[];
};
```

`ChronicleVideoProps` / `ClassicOverlayProps` 增加 `captions?: CaptionsProps`。

`CaptionOverlay.tsx`：`useCurrentFrame` + `fps` 得 `t`；过滤出当前页（按 `maxWordsPerPage` 切，当前词所在页）；当前词 `color` 用模板 `palette.accent` 或 `#FFE56A`，其余半透明白；容器 `bottom: 8%`、左右 8%、`pointerEvents: none`、字号约 44。

两个 Video 组件在 `Audio` 旁渲染 `{captions?.enabled ? <CaptionOverlay .../> : null}`。

`_build_*_props` 增加可选参数 `captions: dict | None = None`，写入 props。

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_remotion_captions_props.py tests/test_video_render_service.py -v`

Expected: PASS。Remotion 无单测框架则不做 `npm test`；改完可用 `npx remotion compositions` 确认 composition 仍注册（可选）。

- [ ] **Step 5: Commit**

```bash
git add remotion/src services/ingestion/remotion_render_service.py tests/test_remotion_captions_props.py
git commit -m "feat: overlay word-level captions on Remotion ingested videos"
```

---

### Task 5: 接入 media_pipeline

**Files:**
- Modify: `services/ingestion/media_pipeline.py`
- Modify: `services/ingestion/video_render_service.py`（`render_ingested_video` 增加 `audio_path` / `captions` 并传给 remotion；python 回退把 `bgm_path` 换成混音路径即可）
- Modify: `services/viral_ref/durations.py` 不必改；pipeline 在 `aligned` 时跳过配音切镜
- Test: `tests/test_media_pipeline.py`

**Interfaces:**
- 新步骤 `steps["narration"]`
- 仅当 `template.video.narration.enabled` 且 draft 有非空 `voiceover_script` 且 **不是** viral_ref aligned 时合成
- 成功则：`clip_durations` 来自 narration；`bgm_path` 传给 renderer 的是 **混音文件**；`captions` 传入
- 失败或未启用：现有 `clip_durations_for_render` + 原 BGM

- [ ] **Step 1: Write the failing test**

在 `tests/test_media_pipeline.py` 增加（沿用现有 `db_session` fixture 与 mock `render_ingested_video`）：

```python
@patch("services.ingestion.media_pipeline.render_ingested_video")
@patch("services.ingestion.media_pipeline.synthesize_voiceover")  # 按实际 import 路径 mock
def test_pipeline_passes_mixed_audio_and_caption_words(mock_tts, mock_render, db_session):
    mock_tts.return_value = {
        "success": True,
        "audio_path": "data/videos/vo.mp3",
        "duration_sec": 4.0,
        "words": [WordTiming("突发", 0.0, 0.5), WordTiming("。", 0.5, 0.6)],
    }
    mock_render.return_value = {"success": True, "video_path": "/data/videos/out.mp4", "duration": 4.6}
    # 准备带 voiceover_script 的 article 与 2 张图……（复制该文件现有成功用例的 seed）
    run_media_pipeline(db_session, "art_pipe")
    kwargs = mock_render.call_args.kwargs
    assert kwargs["bgm_path"].endswith(".wav") or "mix" in kwargs["bgm_path"] or kwargs.get("captions")
    assert kwargs.get("captions", {}).get("enabled") is True
```

先写能编译的完整 seed（从 `test_pipeline_renders_when_images_ok` 复制 article id / patches）。断言优先：`mock_render` 收到 `captions["words"]` 非空，且 `clip_durations` 之和 ≈ 语音时长 + 0.6s pad。

同时加一条：`synthesize_voiceover` 返回失败时仍调用 `render_ingested_video`，且 `captions` 为空/`enabled` False，`clip_durations` 走旧表。

- [ ] **Step 2: Run test to verify it fails**

Expected: FAIL 未调用 TTS 或 kwargs 无 captions

- [ ] **Step 3: Wire pipeline**

在选图成功、调用 `clip_durations_for_render` 之后：

```python
narration_cfg = ((cfg.get("render_template") or {}).get("video") or {}).get("narration") or {}
captions_cfg = ((cfg.get("render_template") or {}).get("video") or {}).get("captions") or {}
captions_payload = None
if narration_cfg.get("enabled") and not aligned:
    script = str((draft or {}).get("voiceover_script") or "").strip()
    if script:
        from services.ingestion.narration import (
            synthesize_voiceover,
            sentences_from_words,
            clip_durations_from_narration,
            mix_narration_with_bgm,
        )
        from src.utils.paths import get_data_dir
        tts = synthesize_voiceover(
            script,
            voice=str(narration_cfg.get("voice") or "zh-CN-YunyangNeural"),
            out_dir=get_data_dir() / "videos",
        )
        steps["narration"] = {k: tts.get(k) for k in ("success", "error", "duration_sec")}
        if tts.get("success"):
            timings = sentences_from_words(tts["words"])
            clip_durations = clip_durations_from_narration(
                sentence_count=max(len(timings), 1),
                image_count=len(image_paths),
                pad_head_sec=float(narration_cfg.get("pad_head_sec") or 0.3),
                pad_tail_sec=float(narration_cfg.get("pad_tail_sec") or 0.3),
                sentence_timings=timings,
            )
            if len(image_paths) > len(clip_durations):
                image_paths = image_paths[: len(clip_durations)]
            mix_path = get_data_dir() / "videos" / f"{article.id}_mix.wav"
            bgm_path = mix_narration_with_bgm(
                narration_path=tts["audio_path"],
                bgm_path=bgm_path or "static/music/background.mp3",
                duration_sec=float(tts["duration_sec"]) + 0.6,
                out_path=str(mix_path),
            )
            if captions_cfg.get("enabled"):
                captions_payload = {
                    "enabled": True,
                    "position": captions_cfg.get("position") or "bottom",
                    "maxWordsPerPage": int(captions_cfg.get("max_words_per_page") or 8),
                    "words": [
                        {"text": w.text, "startSec": w.start_sec, "endSec": w.end_sec}
                        for w in tts["words"]
                    ],
                }
```

把 `captions=captions_payload` 传入 `render_ingested_video`。扩展 `render_ingested_video` 签名，默认 `captions=None`，只传给 remotion 路径。

`steps["render_video"]` 增加 `narration: true/false`。

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_media_pipeline.py tests/test_viral_ref_remix.py tests/test_video_render_service.py -v`

Expected: PASS。viral_ref aligned 用例不得被配音切镜覆盖。

- [ ] **Step 5: Commit**

```bash
git add services/ingestion/media_pipeline.py services/ingestion/video_render_service.py tests/test_media_pipeline.py
git commit -m "feat: drive ingested clip timing from synthesized voiceover"
```

---

### Task 6: render_qa

**Files:**
- Create: `services/ingestion/render_qa.py`
- Test: `tests/test_render_qa.py`
- Fixtures: 不接真视频；全部 mock `subprocess.run`

**Interfaces:**

```python
@dataclass
class RenderQaResult:
    passed: bool          # False = 阻断
    blocking: list[str]   # 原因码
    warnings: list[str]
    probe: dict[str, Any]

def inspect_rendered_video(path: str, *, expect_narration: bool, template: dict | None) -> RenderQaResult
```

阻断（`passed=False`）：

| 码 | 条件 |
|----|------|
| `undecodable` | ffprobe 非 0 或无 video 流 |
| `bad_resolution` | 不是 1080×1920（允许 ±2px） |
| `duration_out_of_range` | 总时长 < 6s 或 > 60s（模板 `video.qa.min_sec/max_sec` 可覆盖） |
| `black_frame_ratio` | `blackdetect` 黑段合计 / 时长 > 0.10 |
| `silent_with_narration` | `expect_narration` 且 silencedetect 覆盖 ≥ 95% 时长 |

告警不阻断：`loudness_off_target`（ebur128 积分响度超出 -16±3 LUFS）；字幕越界 / ASR 读错本轮只留接口注释，不实现（规格允许告警，避免 Fun-ASR 依赖阻塞 M1）。

- [ ] **Step 1: Write the failing test**

```python
# tests/test_render_qa.py
from services.ingestion.render_qa import inspect_rendered_video


def test_qa_blocks_when_ffprobe_fails(monkeypatch, tmp_path):
    clip = tmp_path / "bad.mp4"
    clip.write_bytes(b"not a video")
    monkeypatch.setattr("services.ingestion.render_qa._run", lambda *a, **k: (1, "error"))
    result = inspect_rendered_video(str(clip), expect_narration=True, template=None)
    assert result.passed is False
    assert "undecodable" in result.blocking


def test_qa_blocks_silent_when_narration_expected(monkeypatch, tmp_path):
    clip = tmp_path / "ok.mp4"
    clip.write_bytes(b"0")
    def fake_run(argv, **kwargs):
        joined = " ".join(argv)
        if "-show_streams" in joined or "ffprobe" in argv[0]:
            return 0, '{"streams":[{"codec_type":"video","width":1080,"height":1920,"avg_frame_rate":"24/1"}],"format":{"duration":"8.0"}}'
        if "silencedetect" in joined:
            return 0, "silence_start: 0\nsilence_end: 8.0 silence_duration: 8.0\n"
        if "blackdetect" in joined:
            return 0, ""
        if "ebur128" in joined:
            return 0, "I:         -16.0 LUFS"
        return 0, ""
    monkeypatch.setattr("services.ingestion.render_qa._run", fake_run)
    result = inspect_rendered_video(str(clip), expect_narration=True, template=None)
    assert result.passed is False
    assert "silent_with_narration" in result.blocking


def test_qa_passes_healthy_clip(monkeypatch, tmp_path):
    clip = tmp_path / "ok.mp4"
    clip.write_bytes(b"0")
    def fake_run(argv, **kwargs):
        joined = " ".join(argv)
        if "ffprobe" in argv[0] or "-show_streams" in joined:
            return 0, '{"streams":[{"codec_type":"video","width":1080,"height":1920,"avg_frame_rate":"24/1"}],"format":{"duration":"12.0"}}'
        if "silencedetect" in joined:
            return 0, ""
        if "blackdetect" in joined:
            return 0, ""
        if "ebur128" in joined:
            return 0, "I:         -15.5 LUFS"
        return 0, ""
    monkeypatch.setattr("services.ingestion.render_qa._run", fake_run)
    result = inspect_rendered_video(str(clip), expect_narration=True, template=None)
    assert result.passed is True
    assert result.blocking == []
```

实现 `_run` 时让测试里的 argv 检测稳定（用 `any(x == "silencedetect" or "silencedetect" in x for x in argv)`）。

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_render_qa.py -v`

Expected: FAIL 缺模块

- [ ] **Step 3: Implement `render_qa.py`**

使用 `resolve_ffprobe_exe()` / `resolve_ffmpeg_exe()`。`ffprobe -v error -print_format json -show_streams -show_format`。`ffmpeg -i file -af blackdetect=d=0.1:pix_th=0.10 -f null -` 与 `silencedetect=n=-40dB:d=0.5`、`ebur128`。解析 stderr。

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_render_qa.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/ingestion/render_qa.py tests/test_render_qa.py
git commit -m "feat: add ffprobe render QA gate for ingested videos"
```

---

### Task 7: 质检阻断自动发布 + 忽略入口

**Files:**
- Modify: `src/db/models/ingestion.py` — `MediaGenerationJob.render_qa_json: Mapped[str | None]`
- Modify: `src/db/engine.py` — sqlite/postgres 都 `ADD COLUMN`（inspector，表存在且缺列才加）
- Modify: `services/ingestion/media_job_service.py` — `mark_media_job_finished` 在 QA 失败时 `job.status = "qa_failed"`；`_pipeline_already_done` 不把 `qa_failed` 当完成（允许重新出片）
- Modify: `services/ingestion/media_pipeline.py` — 渲染成功后跑 QA；失败则 `article.media_pipeline_status = "qa_failed"`，**不要**调用 `maybe_enqueue_auto_publish_jobs`；`status_payload["render_qa"] = ...`；仍保存 `generated_video_path`（方便预览坏片）
- Modify: `services/publishing/auto_publish.py` — 若 `media_pipeline_status == "qa_failed"` 且 payload 未带 ignore，skip `reason=qa_failed`
- Modify: `api/routes/ingestion_routes.py` — `POST /articles/{id}/ignore-render-qa`：把最新 job / prep 的 qa 标 `ignored: true`，`media_pipeline_status="succeeded"`，再 `maybe_enqueue_auto_publish_jobs`
- Modify: `api/schemas/ingestion_models.py` — 详情可从 `video_prep_status.render_qa` 读，不必新字段
- Modify: `static/js/ingestion_library.js` — `qa_failed` 诊断文案 + 按钮「忽略质检并发布」
- Test: `tests/test_media_pipeline.py`、`tests/test_platform_jobs.py`、新建 `tests/test_ignore_render_qa.py`

**Interfaces:**
- Consumes: `RenderQaResult`
- Produces: 自动发布只在 `passed or ignored`

- [ ] **Step 1: Write the failing tests**

```python
def test_auto_publish_skips_qa_failed(db_session):
    article = db_session.get(IngestedArticle, "art_slot")  # 或该文件的 seed
    article.media_pipeline_status = "qa_failed"
    article.generated_video_path = "data/videos/x.mp4"
    article.score_grade = "S"
    result = maybe_enqueue_auto_publish_jobs(db_session, article, config=_AUTO_PUBLISH_CFG)
    assert result.get("skipped") is True
    assert result.get("reason") == "qa_failed"
    assert db_session.query(PublishJob).count() == 0
```

pipeline 测试：mock `inspect_rendered_video` 返回 `passed=False, blocking=["silent_with_narration"]`，断言 `article.media_pipeline_status == "qa_failed"` 且 **没有** enqueue（patch `maybe_enqueue_auto_publish_jobs` 断言未调用）。

ignore 测试：状态 `qa_failed` 的文章调用路由函数（直接调 service 更稳）：

```python
def ignore_render_qa_and_publish(session, article_id: str) -> dict:
    ...
```

放在 `services/publishing/auto_publish.py` 或 `services/ingestion/render_qa.py`，路由只转调。成功后 `PublishJob` 数量 ≥ 1（账户 fixture 与 `test_platform_jobs` 相同）。

- [ ] **Step 2: Run tests to verify they fail**

Expected: FAIL 缺 `qa_failed` 分支 / 仍入队

- [ ] **Step 3: Implement persistence + gate + UI**

`engine.py` 在 `_ensure_sqlite_columns` 旁增加对 `media_generation_jobs` 的 `render_qa_json TEXT`；Postgres 用：

```python
from sqlalchemy import inspect
insp = inspect(engine)
if "media_generation_jobs" in insp.get_table_names():
    cols = {c["name"] for c in insp.get_columns("media_generation_jobs")}
    if "render_qa_json" not in cols:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE media_generation_jobs ADD COLUMN render_qa_json TEXT"))
```

`init_db` 里 sqlite 与 postgres 都走这一段（不要只写 PRAGMA）。

`mark_media_job_finished(..., qa_failed: bool = False)`：`qa_failed` 时 status 用 `qa_failed`。`process_next_media_job` 读 pipeline 返回的 `render_qa.passed`。

前端：`pipeStatus === 'qa_failed'` 时 outcome = 「质检未通过」；展示 `prep.render_qa.blocking`；按钮 `id="ignoreQaPublishBtn"` POST `/api/ingestion/articles/${id}/ignore-render-qa`（路径与现有 ingestion router 前缀保持一致，实现时先 grep `APIRouter(prefix=`）。

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_render_qa.py tests/test_platform_jobs.py tests/test_media_pipeline.py tests/test_ignore_render_qa.py tests/test_media_job_service.py -v`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/db/models/ingestion.py src/db/engine.py services/ingestion/media_pipeline.py services/ingestion/media_job_service.py services/publishing/auto_publish.py api/routes/ingestion_routes.py api/schemas/ingestion_models.py static/js/ingestion_library.js tests/
git commit -m "feat: block auto-publish when ingested render QA fails"
```

---

## Self-review

**Spec coverage (M1 only):**
- §5.1 TTS + 词级时间戳 + 按句镜头 + 总时长 pad：Task 2–5
- CaptionOverlay 每页 6–8 词：Task 2 paginate + Task 4 `maxWordsPerPage=8`
- `resolve_ingested_clip_durations` 回退：Task 5 TTS 失败分支
- 模板 `narration` / `captions`：Task 1
- §5.3 ffprobe / 时长 / 黑帧 / 静音：Task 6
- 阻断自动发布、`render_qa_json`、`qa_failed`、忽略并发布：Task 7
- 响度告警：Task 6 warnings
- ASR 读错、字幕越界抽帧：本里程碑刻意不做（避免 Fun-ASR / 抽帧拖住有声成片）
- §5.2 / §6 / §7 / §8 / §9：不在本计划

**Type names:** `WordTiming`, `RenderQaResult`, `captions.words[].startSec`, job status `qa_failed` — 后续任务必须沿用。
