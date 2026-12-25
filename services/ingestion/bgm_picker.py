"""Local music selection shared by template previews and ingestion renders."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Any, Callable, Sequence

from services.ingestion.editorial_scorer import ANGLE_LABELS
from src.utils.paths import get_data_dir, get_resource_dir, resolve_local_asset_path

MUSIC_DIR = "static/music"
DEFAULT_BGM = "static/music/Memories.mp3"
FALLBACK_BGM = "static/music/background.mp3"
PIANO_TRACK_WEIGHT = 3

# Topic -> news label, music series name, and MP3 basename.
SCORES = {
    "release": ("新品与突破", "点火", "Ignition"),
    "research": ("技术与实测", "棱镜", "Prism"),
    "market": ("商业与市场", "刻度", "Ticker"),
    "risk": ("风险与监管", "暗线", "Undercurrent"),
    "people": ("人物与教程", "近景", "Closeup"),
    "general": ("综合资讯", "晨讯", "Daybreak"),
}
ALTERNATE_SERIES = {
    "release": ("迸发", "Accelerate"),
    "research": ("频谱", "Trace"),
    "market": ("动能", "Momentum"),
    "risk": ("警报", "Alert"),
    "people": ("焦点", "Spotlight"),
    "general": ("快剪", "Quickcut"),
}
SERIES_BY_TOPIC = {
    topic: ((name, stem), ALTERNATE_SERIES[topic])
    for topic, (_, name, stem) in SCORES.items()
}
TRACKS = {
    f"AINews-{stem}{suffix}.mp3": (topic, f"{name} {version} · {SCORES[topic][0]}")
    for topic, series in SERIES_BY_TOPIC.items()
    for name, stem in series
    for suffix, version in (("", "A"), ("-B", "B"))
}
PREFERRED_TRACKS = frozenset(
    f"AINews-{stem}{suffix}.mp3"
    for _, stem in ALTERNATE_SERIES.values()
    for suffix in ("", "-B")
)

# These locally stored reference beds have a firmer low end and more pronounced
# transients than the first generated arrangements. Keep them dominant in short
# news videos while the newer, revised energetic arrangements remain available.
LEGACY_TOPIC_TRACKS = {
    "release": (
        "REVENGE.mp3",
        "Overturn(funk).mp3",
        "Levels-JordanBeats.mp3",
        "DeathIsNoMore.mp3",
        "\u8d77\u52bf\u4e86.mp3",
    ),
    "research": (
        "Levels-JordanBeats.mp3",
        "REVENGE.mp3",
        "\u8d77\u52bf\u4e86.mp3",
        "Overturn(funk).mp3",
    ),
    "market": (
        "Overturn(funk).mp3",
        "Overturn.mp3",
        "Levels-JordanBeats.mp3",
        "REVENGE.mp3",
    ),
    "risk": (
        "DeathIsNoMore.mp3",
        "REVENGE.mp3",
        "Overturn.mp3",
        "Overturn(funk).mp3",
    ),
    "people": (
        "Night Cruising.mp3",
        "REVENGE.mp3",
        "\u8d77\u52bf\u4e86.mp3",
    ),
    "general": (
        "\u8d77\u52bf\u4e86.mp3",
        "REVENGE.mp3",
        "Overturn(funk).mp3",
        "Levels-JordanBeats.mp3",
        "DeathIsNoMore.mp3",
    ),
}
LEGACY_TRACK_WEIGHTS = {
    "\u8d77\u52bf\u4e86.mp3": 1,
    "REVENGE.mp3": 5,
    "Overturn(funk).mp3": 5,
    "Overturn.mp3": 4,
    "DeathIsNoMore.mp3": 3,
    "Levels-JordanBeats.mp3": 3,
    "Night Cruising.mp3": 1,
}
ENERGETIC_GENERATED_TRACKS = frozenset(
    {
        "AINews-Ignition.mp3",
        "AINews-Ignition-B.mp3",
        "AINews-Accelerate.mp3",
        "AINews-Accelerate-B.mp3",
        "AINews-Quickcut.mp3",
        "AINews-Quickcut-B.mp3",
        "AINews-Momentum.mp3",
        "AINews-Momentum-B.mp3",
    }
)
_ANGLE_TOPICS = {
    "product_availability": "release",
    "technical_result": "research",
    "person_opinion": "people",
    "practical_tutorial": "people",
    "unexpected_event": "risk",
}

# Apply specific news events before generic verbs such as “发布” in “发布财报”.
_TOPIC_RULES = [
    ("risk", re.compile(
        r"监管|禁令|封禁|制裁|反垄断|诉讼|起诉|被诉|罚款|处罚|违规|侵权|召回|叫停|关停|停运|下架|"
        r"裁员|破产|暴跌|崩盘|宕机|停机|中断|故障|事故|泄露|泄漏|漏洞|遭攻击|被盗|诈骗|去世|遇难|"
        r"\b(?:lawsuits?|sues?|sued|antitrust|regulators?|fined|sanctions?|bans?|layoffs?|outage|"
        r"shutdown|data breach|leak(?:ed|s)?|vulnerability|recall|bankruptcy)\b", re.I)),
    ("general", re.compile(r"(?:AI|科技|新闻|行业)\s*(?:日报|周报|早报|晚报)|一周(?:观察|盘点|热点)|新闻汇总|news roundup|daily briefing", re.I)),
    ("market", re.compile(
        r"融资|估值|营收|利润|财报|股价|市值|上市交易|收购|并购|涨价|降价|定价|股市|降息|加息|"
        r"\b(?:IPO|funding|valuation|earnings|revenue|stocks?|shares|acquisition|merger|pricing)\b", re.I)),
    ("people", re.compile(
        r"专访|访谈|对话|采访|自述|创始人谈|人物|教程|实操|手把手|入门指南|使用指南|怎么用|如何使用|"
        r"\b(?:interview|tutorial|walkthrough|how to|hands.on)\b", re.I)),
    ("research", re.compile(
        r"论文|研究发现|研究团队|技术报告|基准测试|实测|评测|测评|跑分|实验结果|消融实验|"
        r"推理(?:机制|效率|加速|延迟|成本)|隐藏推理|吞吐量|准确率|算法原理|"
        r"\b(?:research|paper|benchmarks?|study|latency|accuracy|throughput)\b", re.I)),
    ("release", re.compile(
        r"发布|推出|上线|首发|首秀|亮相|开源|开放(?:申请|使用|下载)|公测|内测|突破|量产|"
        r"\b(?:launch(?:es|ed)?|releases?|released|unveils?|open.sourced|now available|breakthrough)\b", re.I)),
]
_NEGATED_INCIDENT = re.compile(
    r"(?:零|无|未|未发生|没有发生|未出现|未发现|不存在|避免|消除)(?:任何)?(?:数据|隐私|服务|安全)?"
    r"(?:泄露|泄漏|停机|中断|宕机|故障|事故|漏洞)"
    r"|\b(?:no|without|zero)\s+(?:any\s+)?(?:an?\s+)?"
    r"(?:(?:data\s+)?(?:breach(?:es)?|leak(?:s)?|outage(?:s)?|downtime)|"
    r"vulnerabilit(?:y|ies))\b",
    re.I,
)


def _match_topic(text: str) -> tuple[str, str] | None:
    text = _NEGATED_INCIDENT.sub("", unicodedata.normalize("NFKC", text))
    for topic, pattern in _TOPIC_RULES:
        match = pattern.search(text)
        if match:
            return topic, f"命中「{match.group()}」"
    return None


def _classify(title: str, draft: dict, summary: str, theme: str) -> tuple[str, str]:
    poster = draft.get("poster_copy")
    poster = poster if isinstance(poster, dict) else {}
    lines = poster.get("title_lines")
    headlines = [title, draft.get("main_line1"), draft.get("main_line2")]
    if isinstance(lines, list):
        headlines.extend(lines[:4])
    found = _match_topic(" ".join(str(line or "")[:250] for line in headlines))
    if found:
        return found
    angle = str(poster.get("editorial_angle") or "")
    if angle in _ANGLE_TOPICS:
        return _ANGLE_TOPICS[angle], f"海报角度「{ANGLE_LABELS[angle]}」"
    # Background mentions in the body must not change a clear headline.
    for field in ("sub_title", "sub_title2", "summary"):
        found = _match_topic(str(draft.get(field) or "")[:180])
        if found:
            return found
    return _match_topic(f"{theme or ''} {(summary or '')[:180]}") or ("general", "常规快讯")


def _available_music(directory: str | Path) -> list[Path]:
    folder = Path(directory)
    if folder.is_absolute():
        root = folder
    elif folder.parts and folder.parts[0] == "data":
        root = get_data_dir() / Path(*folder.parts[1:])
    else:
        root = get_resource_dir() / folder
    try:
        return sorted(
            folder / p.name for p in root.iterdir()
            if p.suffix.lower() == ".mp3" and p.is_file() and p.stat().st_size
        )
    except (OSError, ValueError):
        return []


def _tagged_tracks(files: list[Path], topic: str) -> list[Path]:
    return [
        path for path in files
        if TRACKS.get(path.name, ("", ""))[0] == topic
        or path.name.lower().startswith(topic + "-")
        or _custom_track_topic(path) == topic
    ]


def _legacy_tracks(files: list[Path], topic: str) -> list[Path]:
    names = set(LEGACY_TOPIC_TRACKS.get(topic, LEGACY_TOPIC_TRACKS["general"]))
    return [path for path in files if path.name in names]


def _energetic_tracks(files: list[Path], topic: str) -> list[Path]:
    tracks = _legacy_tracks(files, topic)
    # Only filter our generated series. An enabled upload or a topic-prefixed
    # custom file is an explicit choice to participate in this topic.
    tracks.extend(
        path
        for path in _tagged_tracks(files, topic)
        if path.name not in TRACKS or path.name in ENERGETIC_GENERATED_TRACKS
    )
    return tracks


def is_energetic_news(config: dict[str, Any]) -> bool:
    return str(config.get("news_energy") or "").strip().lower() in {"high", "energetic", "news"}


def _custom_track_metadata(path: str | Path) -> dict[str, Any]:
    if str(path).replace("\\", "/").startswith("data/music/"):
        try:
            from services.ingestion.bgm_library import metadata_for

            return metadata_for(Path(path).name)
        except Exception:
            return {}
    return {}


def is_piano_track(path: str | Path) -> bool:
    metadata = _custom_track_metadata(path)
    labels = (
        Path(path).name,
        str(metadata.get("name") or ""),
        str(metadata.get("original_filename") or ""),
    )
    searchable = " ".join(labels).casefold()
    return "钢琴" in searchable or re.search(r"\bpiano\b", searchable) is not None


def _piano_tracks(files: list[Path]) -> list[Path]:
    tracks = []
    for path in files:
        if not is_piano_track(path):
            continue
        if str(path).replace("\\", "/").startswith("data/music/"):
            if not _custom_track_metadata(path).get("enabled", True):
                continue
        tracks.append(path)
    return tracks


def _custom_track_topic(path: str | Path) -> str:
    metadata = _custom_track_metadata(path)
    return str(metadata.get("topic") or "") if metadata.get("enabled", True) else ""


def track_name(path: str) -> str:
    file = Path(path)
    custom_name = _custom_track_metadata(path).get("name")
    if custom_name:
        return str(custom_name)
    return TRACKS[file.name][1] if file.name in TRACKS else file.stem


def select_bgm(
    config: dict[str, Any],
    *,
    article_id: str = "",
    title: str = "",
    draft: dict[str, Any] | None = None,
    summary: str = "",
    theme: str = "",
) -> dict[str, Any]:
    """Return a JSON-ready selection for both the renderer and the job detail."""
    fixed = str(config.get("bgm_path") or "").strip()
    if fixed:
        if resolve_local_asset_path(fixed) is None:
            return {"mode": "fixed", "path": "", "reason": "指定的配乐文件不存在"}
        return {"mode": "fixed", "path": fixed, "name": track_name(fixed), "reason": "指定配乐"}
    if not config.get("random_bgm", True):
        if config.get("layout_kind") != "poster_news":
            fallback = resolve_local_asset_path(FALLBACK_BGM)
            if fallback is not None:
                return {
                    "mode": "fallback",
                    "path": FALLBACK_BGM,
                    "name": track_name(FALLBACK_BGM),
                    "reason": "沿用原有默认配乐",
                }
        return {"mode": "off", "path": "", "reason": "已关闭自动配乐"}
    directory = config.get("bgm_dir") or MUSIC_DIR
    if not config.get("topic_bgm", config.get("layout_kind") == "poster_news"):
        path = pick_random_bgm(directory)
        return {"mode": "random", "path": path, "name": track_name(path), "reason": "随机选曲"}

    draft = draft or {}
    topic, reason = _classify(title, draft, summary, theme)
    files = _available_music(directory)
    if Path(directory) == Path(MUSIC_DIR):
        files.extend(_available_music("data/music"))
    energetic = is_energetic_news(config)
    candidates = _energetic_tracks if energetic else _tagged_tracks
    pool = candidates(files, topic)
    fallback = not pool
    if not pool and energetic:
        pool = _energetic_tracks(files, "general")
    if not pool:
        pool = _tagged_tracks(files, "general")
    if not pool and Path(directory) != Path(MUSIC_DIR):
        builtins = _available_music(MUSIC_DIR)
        pool = candidates(builtins, topic) or _tagged_tracks(builtins, topic)
        if pool:
            files.extend(path for path in builtins if path not in files)
    if not pool:
        pool = [p for p in files if p.name in {"TimeFlows.mp3", "Night Cruising.mp3", "Memories.mp3"}]
    piano_tracks = _piano_tracks(files)
    existing = set(pool)
    pool.extend(path for path in piano_tracks if path not in existing)
    piano_track_set = set(piano_tracks)
    path = ""
    if pool:
        weights = LEGACY_TRACK_WEIGHTS if energetic else {}
        weighted_pool = []
        for candidate in pool:
            weight = (
                PIANO_TRACK_WEIGHT
                if candidate in piano_track_set
                else weights.get(candidate.name, 2 if candidate.name in PREFERRED_TRACKS else 1)
            )
            weighted_pool.extend([candidate] * weight)
        seed = str(article_id or title or draft.get("main_line1") or topic)
        index = int.from_bytes(hashlib.sha256(seed.encode("utf-8")).digest()[:4], "big") % len(weighted_pool)
        path = weighted_pool[index].as_posix()
    selected_piano = bool(path and Path(path) in piano_track_set)
    if selected_piano:
        selection_reason = f"{reason} · 好友钢琴曲优先"
    elif path and energetic:
        selection_reason = f"{reason} · 新闻高能曲库"
    else:
        selection_reason = reason if path else "未找到可用的题材配乐"
    return {
        "mode": "topic",
        "topic": topic,
        "topic_label": SCORES[topic][0],
        "name": track_name(path),
        "path": path,
        "reason": selection_reason,
        "fallback": fallback,
    }


def pick_random_bgm(
    music_dir: str | Path,
    *,
    rng: Callable[[Sequence[str]], str] | None = None,
) -> str:
    available = _available_music(music_dir)
    piano_tracks = set(_piano_tracks(available))
    files = []
    for path in available:
        weight = PIANO_TRACK_WEIGHT if path in piano_tracks else 1
        files.extend([path.as_posix()] * weight)
    if files:
        if rng:
            return rng(files)
        import random

        return random.choice(files)
    if resolve_local_asset_path(DEFAULT_BGM) is not None:
        return DEFAULT_BGM
    if resolve_local_asset_path(FALLBACK_BGM) is not None:
        return FALLBACK_BGM
    return DEFAULT_BGM
