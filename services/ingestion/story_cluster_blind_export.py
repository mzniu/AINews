"""Prepare blind, group-safe pair sets for human Story clustering review."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from bisect import bisect_left
from collections import Counter
from collections import defaultdict
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

from services.ingestion.story_cluster_evaluation import GOLD_LABELS, evaluate_labeled_pairs

_SPLIT_WEIGHTS = (("train", 0.70), ("validation", 0.15), ("test", 0.15))
_TOKEN = re.compile(r"[a-z0-9][a-z0-9._-]{2,}|[\u4e00-\u9fff]{2,}", re.IGNORECASE)
_STOP_TOKENS = {"人工智能", "最新消息", "有关报道", "行业动态", "公司表示", "科技公司", "宣布推出"}


def _article_date(article: Any) -> datetime | None:
    value = getattr(article, "published_at", None) or getattr(article, "created_at", None)
    if value is not None and value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _title_tokens(title: str) -> set[str]:
    tokens: set[str] = set()
    for match in _TOKEN.finditer((title or "").lower()):
        token = match.group(0).strip()
        if re.fullmatch(r"[\u4e00-\u9fff]+", token):
            tokens.update(token[index : index + 2] for index in range(len(token) - 1))
            if len(token) <= 6:
                tokens.add(token)
        elif token not in _STOP_TOKENS:
            tokens.add(token)
    return tokens - _STOP_TOKENS


def _title_similarity(left: str, right: str) -> float:
    from services.ingestion.story_cluster import normalize_title

    return SequenceMatcher(None, normalize_title(left), normalize_title(right)).ratio()


def _article_pair_digest(row: dict[str, Any], seed: int) -> str:
    left_id = str((row.get("left") or {}).get("id") or "")
    right_id = str((row.get("right") or {}).get("id") or "")
    first, second = sorted((left_id, right_id))
    return hashlib.sha256(f"{seed}:pair:{first}:{second}".encode("utf-8")).hexdigest()


def generate_candidate_pairs(
    articles: Iterable[Any],
    story_memberships: Iterable[tuple[str, str]],
    *,
    source_names: dict[str, str] | None = None,
    time_window_hours: int = 96,
    candidate_cap: int = 10000,
) -> list[dict[str, Any]]:
    """Build local, deterministic candidate pairs without embeddings or model calls."""
    from services.ingestion.story_cluster_event import classify_event_pair

    article_by_id = {article.id: article for article in articles if article.id}
    story_ids_by_article: dict[str, set[str]] = defaultdict(set)
    members_by_story: dict[str, list[str]] = defaultdict(list)
    for story_id, article_id in story_memberships:
        if story_id and article_id in article_by_id:
            story_ids_by_article[article_id].add(story_id)
            members_by_story[story_id].append(article_id)

    pair_kinds: dict[tuple[str, str], str] = {}

    def _add_pair(left_id: str, right_id: str, kind: str) -> None:
        if left_id == right_id or left_id not in article_by_id or right_id not in article_by_id:
            return
        pair = tuple(sorted((left_id, right_id)))
        if pair not in pair_kinds or kind == "same_story":
            pair_kinds[pair] = kind

    for story_id, member_ids in members_by_story.items():
        ordered_ids = sorted(set(member_ids))
        for index, left_id in enumerate(ordered_ids):
            for right_id in ordered_ids[index + 1 :]:
                _add_pair(left_id, right_id, "same_story")

    token_buckets: dict[str, set[str]] = defaultdict(set)
    for article_id, article in article_by_id.items():
        for token in _title_tokens(article.title or ""):
            token_buckets[token].add(article_id)
    article_dates = {
        article_id: _article_date(article)
        for article_id, article in article_by_id.items()
    }
    token_lists: dict[str, tuple[list[datetime], list[str]]] = {}
    for token, bucket in token_buckets.items():
        ordered = sorted(
            bucket,
            key=lambda article_id: (article_dates[article_id] or datetime.min, article_id),
        )
        token_lists[token] = (
            [article_dates[article_id] or datetime.min for article_id in ordered],
            ordered,
        )

    window_seconds = max(1, int(time_window_hours)) * 3600
    cross_pair_scores: dict[tuple[str, str], float] = {}
    for left_id, left in article_by_id.items():
        left_date = article_dates[left_id]
        neighbors: set[str] = set()
        for token in _title_tokens(left.title or ""):
            token_data = token_lists.get(token)
            if token_data is None:
                continue
            dates, ordered_ids = token_data
            position = bisect_left(dates, left_date or datetime.min)
            neighbors.update(ordered_ids[max(0, position - 40) : position + 41])
        scored_neighbors = []
        for right_id in neighbors:
            if left_id == right_id:
                continue
            right = article_by_id[right_id]
            right_date = article_dates[right_id]
            if left_date and right_date and abs((left_date - right_date).total_seconds()) > window_seconds:
                continue
            similarity = _title_similarity(left.title or "", right.title or "")
            if similarity >= 0.34:
                scored_neighbors.append((similarity, right_date, right_id))
        scored_neighbors.sort(
            key=lambda item: (
                -item[0],
                abs(((left_date or item[1] or datetime.min) - (item[1] or left_date or datetime.min)).total_seconds()),
                item[2],
            )
        )
        for similarity, _right_date, right_id in scored_neighbors[:40]:
            pair = tuple(sorted((left_id, right_id)))
            cross_pair_scores[pair] = max(similarity, cross_pair_scores.get(pair, 0.0))
            _add_pair(left_id, right_id, "cross_story")

    ordered_pairs = sorted(
        pair_kinds,
        key=lambda pair: (
            pair_kinds[pair] != "same_story",
            -cross_pair_scores.get(
                pair,
                _title_similarity(
                    article_by_id[pair[0]].title or "",
                    article_by_id[pair[1]].title or "",
                ),
            ),
            pair,
        ),
    )
    candidate_rows = []
    for index, (left_id, right_id) in enumerate(ordered_pairs, start=1):
        shared_story_ids = sorted(story_ids_by_article[left_id] & story_ids_by_article[right_id])
        involved_story_ids = sorted(story_ids_by_article[left_id] | story_ids_by_article[right_id])
        if shared_story_ids:
            group_key = f"story:{shared_story_ids[0]}"
        elif involved_story_ids:
            group_key = f"story-pair:{'|'.join(involved_story_ids)}"
        else:
            group_key = f"pair:{left_id}:{right_id}"
        candidate_rows.append(
            {
                "pair_id": f"candidate-{index:08d}",
                "group_key": group_key,
                "candidate_kind": pair_kinds[(left_id, right_id)],
                "title_similarity": cross_pair_scores.get(
                    (left_id, right_id),
                    _title_similarity(
                        article_by_id[left_id].title or "",
                        article_by_id[right_id].title or "",
                    ),
                ),
                "left": {"id": left_id},
                "right": {"id": right_id},
            }
        )
    if candidate_cap > 0:
        same_quota = (candidate_cap + 1) // 2
        cross_quota = candidate_cap // 2
        selected = select_candidate_sample(
            (row for row in candidate_rows if row["candidate_kind"] == "same_story"),
            limit=same_quota,
            seed=42,
        )
        selected.extend(
            select_candidate_sample(
                (row for row in candidate_rows if row["candidate_kind"] == "cross_story"),
                limit=cross_quota,
                seed=42,
            )
        )
        selected_pair_ids = {row["pair_id"] for row in selected}
        if len(selected) < candidate_cap:
            selected.extend(
                select_candidate_sample(
                    (row for row in candidate_rows if row["pair_id"] not in selected_pair_ids),
                    limit=candidate_cap - len(selected),
                    seed=42,
                )
            )
        candidate_rows = selected
    candidate_rows.sort(key=lambda row: _article_pair_digest(row, seed=42))

    names = source_names or {}
    results = []
    for index, candidate_row in enumerate(candidate_rows):
        left_id = str(candidate_row["left"]["id"])
        right_id = str(candidate_row["right"]["id"])
        kind = candidate_row["candidate_kind"]
        left = article_by_id[left_id]
        right = article_by_id[right_id]
        decision = classify_event_pair(left, right)
        shared_story_ids = sorted(story_ids_by_article[left_id] & story_ids_by_article[right_id])
        group_key = (
            f"story:{shared_story_ids[0]}"
            if shared_story_ids
            else f"pair:{left_id}:{right_id}"
        )
        results.append(
            {
                "pair_id": candidate_row["pair_id"],
                "group_key": candidate_row["group_key"],
                "candidate_kind": kind,
                "predicted_action": decision.recommended_action,
                "title_similarity": candidate_row["title_similarity"],
                "left": _blind_source_article(
                    left,
                    names,
                    story_ids=sorted(story_ids_by_article.get(left_id, ())),
                ),
                "right": _blind_source_article(
                    right,
                    names,
                    story_ids=sorted(story_ids_by_article.get(right_id, ())),
                ),
                "prediction_source": decision.version,
            }
        )
    return results


def _blind_source_article(
    article: Any,
    source_names: dict[str, str],
    *,
    story_ids: list[str] | None = None,
) -> dict[str, Any]:
    published_at = getattr(article, "published_at", None)
    created_at = getattr(article, "created_at", None)
    timestamp = published_at or created_at
    return {
        "id": str(article.id),
        "story_id": getattr(article, "story_id", None),
        "story_ids": list(story_ids or []),
        "title": article.title or "",
        "summary": article.summary or "",
        "source": source_names.get(article.source_id, article.source_id or ""),
        "published_at": timestamp.isoformat() if timestamp else None,
    }


def _opaque_group_id(seed: int, key: str) -> str:
    digest = hashlib.sha256(f"{seed}:{key}".encode("utf-8")).hexdigest()[:16]
    return f"group-{digest}"


def _allocate_group_splits(group_sizes: dict[str, int], seed: int) -> dict[str, str]:
    ordered = sorted(
        group_sizes,
        key=lambda key: (
            -group_sizes[key],
            hashlib.sha256(f"{seed}:{key}".encode("utf-8")).hexdigest(),
        ),
    )
    totals = Counter()
    counts = Counter()
    assignment: dict[str, str] = {}
    for index, key in enumerate(ordered):
        remaining_groups = len(ordered) - index
        empty_splits = [name for name, _weight in _SPLIT_WEIGHTS if counts[name] == 0]
        if remaining_groups <= len(empty_splits):
            selected = empty_splits[0]
        else:
            selected = min(
                _SPLIT_WEIGHTS,
                key=lambda pair: (totals[pair[0]] / pair[1], pair[0]),
            )[0]
        assignment[key] = selected
        totals[selected] += group_sizes[key]
        counts[selected] += 1
    return assignment


def _select_group_balanced(
    candidate_pairs: Iterable[dict[str, Any]],
    *,
    limit: int,
    seed: int,
) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in candidate_pairs:
        group_key = str(row.get("group_key") or row.get("pair_id") or "")
        groups[group_key].append(row)
    for group_key, rows in groups.items():
        rows.sort(key=lambda row: _article_pair_digest(row, seed))

    ordered_groups = sorted(
        groups,
        key=lambda group_key: hashlib.sha256(f"{seed}:group:{group_key}".encode("utf-8")).hexdigest(),
    )
    selected: list[dict[str, Any]] = []
    index = 0
    while len(selected) < limit:
        added = False
        for group_key in ordered_groups:
            rows = groups[group_key]
            if index < len(rows):
                selected.append(rows[index])
                added = True
                if len(selected) == limit:
                    break
        if not added:
            break
        index += 1
    return selected


def select_candidate_sample(
    candidate_pairs: Iterable[dict[str, Any]],
    *,
    limit: int = 500,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Stratify by candidate kind, then sample event groups without model labels."""
    if limit < 1:
        raise ValueError("limit must be positive")
    materialized = list(candidate_pairs)
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in materialized:
        buckets[str(row.get("candidate_kind") or "candidate")].append(row)
    kind_order = [
        kind
        for kind in ("same_story", "cross_story")
        if kind in buckets
    ]
    kind_order.extend(sorted(set(buckets) - set(kind_order)))
    base_quota, remainder = divmod(limit, max(1, len(kind_order)))
    selected: list[dict[str, Any]] = []
    for index, kind in enumerate(kind_order):
        quota = base_quota + (1 if index < remainder else 0)
        selected.extend(
            _select_group_balanced(buckets[kind], limit=quota, seed=seed)
        )
    if len(selected) < limit:
        selected_ids = {row.get("pair_id") for row in selected}
        remaining = (
            row
            for row in materialized
            if row.get("pair_id") not in selected_ids
        )
        selected.extend(
            _select_group_balanced(remaining, limit=limit - len(selected), seed=seed)
        )
    return sorted(selected, key=lambda row: _article_pair_digest(row, seed))


def build_blind_pilot_artifacts(
    blind_rows: Iterable[dict[str, Any]],
    manifest_rows: Iterable[dict[str, Any]],
    *,
    limit: int = 40,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select a deterministic, group-balanced pilot from the training partition."""
    if limit < 1:
        raise ValueError("pilot limit must be positive")
    blind = list(blind_rows)
    manifest = list(manifest_rows)
    blind_by_id = {str(row.get("pair_id") or ""): row for row in blind}
    manifest_by_id = {str(row.get("pair_id") or ""): row for row in manifest}
    if (
        len(blind_by_id) != len(blind)
        or len(manifest_by_id) != len(manifest)
        or "" in blind_by_id
        or "" in manifest_by_id
    ):
        raise ValueError("pilot inputs require unique, non-empty pair_id values")
    if set(blind_by_id) != set(manifest_by_id):
        raise ValueError("blind pairs and manifest coverage differs")
    training_rows = [row for row in manifest if row.get("split") == "train"]
    if len(training_rows) < limit:
        raise ValueError(f"training split has fewer than {limit} pairs")
    if any(not str(row.get("group_id") or "").strip() for row in training_rows):
        raise ValueError("training manifest rows require group_id values")
    candidates = [
        {
            "pair_id": str(row["pair_id"]),
            "group_key": str(row["group_id"]),
            "candidate_kind": str(row.get("candidate_kind") or "candidate"),
        }
        for row in training_rows
    ]
    selected = select_candidate_sample(candidates, limit=limit, seed=seed)
    selected_ids = {str(row["pair_id"]) for row in selected}
    return (
        [row for row in blind if str(row["pair_id"]) in selected_ids],
        [row for row in manifest if str(row["pair_id"]) in selected_ids],
    )


def _index_annotation_export(
    rows: Iterable[dict[str, Any]], export_name: str
) -> tuple[str, dict[str, str]]:
    indexed: dict[str, str] = {}
    annotator_ids: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(f"{export_name} rows must be objects")
        pair_id = str(row.get("pair_id") or "").strip()
        annotator_id = str(row.get("annotator_id") or "").strip()
        label = str(row.get("label") or "").strip()
        if not pair_id:
            raise ValueError(f"{export_name} contains empty pair_id")
        if not annotator_id:
            raise ValueError(f"{export_name} contains empty annotator id")
        if label not in GOLD_LABELS:
            raise ValueError(f"{export_name} contains unsupported label")
        if pair_id in indexed:
            raise ValueError(f"{export_name} contains duplicate pair_id {pair_id}")
        indexed[pair_id] = label
        annotator_ids.add(annotator_id)
    if not indexed:
        raise ValueError(f"{export_name} is empty")
    if len(annotator_ids) != 1:
        raise ValueError(f"{export_name} must contain exactly one annotator id")
    return next(iter(annotator_ids)), indexed


def build_disagreement_review_pairs(
    blind_rows: Iterable[dict[str, Any]],
    first_rows: Iterable[dict[str, Any]],
    second_rows: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build an article-only packet for a third reviewer to judge disagreements."""
    blind = list(blind_rows)
    blind_by_id = {str(row.get("pair_id") or ""): row for row in blind}
    if len(blind_by_id) != len(blind) or "" in blind_by_id:
        raise ValueError("blind pairs require unique, non-empty pair_id values")
    first_annotator, first = _index_annotation_export(first_rows, "first export")
    second_annotator, second = _index_annotation_export(second_rows, "second export")
    if first_annotator == second_annotator:
        raise ValueError("the two exports must come from distinct annotators")
    if set(first) != set(second) or set(first) != set(blind_by_id):
        raise ValueError("pair coverage differs between blind pairs and annotators")
    disagreements = {
        pair_id for pair_id in first if first[pair_id] != second[pair_id]
    }
    return [row for row in blind if str(row["pair_id"]) in disagreements]


def require_external_output_path(path: str | Path, project_root: str | Path) -> Path:
    """Reject export paths inside the repository so article text stays local."""
    output_path = Path(path).expanduser().resolve()
    root_path = Path(project_root).expanduser().resolve()
    if output_path == root_path or root_path in output_path.parents:
        raise ValueError("blind review exports must be written outside the project directory")
    return output_path


def write_story_cluster_reviewer_packet(
    directory: str | Path,
    blind_rows: Iterable[dict[str, Any]],
) -> Path:
    """Write a self-contained offline reviewer folder without private metadata."""
    packet = require_external_output_path(directory, Path(__file__).resolve().parents[2])
    rows = list(blind_rows)
    if not rows:
        raise ValueError("reviewer packet must contain at least one pair")
    pair_ids: set[str] = set()
    allowed_pair_fields = {"pair_id", "left", "right"}
    allowed_article_fields = {"id", "title", "summary", "source", "published_at"}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("reviewer packet rows must be objects")
        pair_id = str(row.get("pair_id") or "").strip()
        if not pair_id or pair_id in pair_ids:
            raise ValueError("reviewer packet requires unique, non-empty pair_id values")
        pair_ids.add(pair_id)
        if set(row) - allowed_pair_fields:
            raise ValueError("reviewer packet contains a hidden field")
        if not isinstance(row.get("left"), dict) or not isinstance(row.get("right"), dict):
            raise ValueError("reviewer packet articles must be objects")
        for article, expected_id in ((row["left"], "A"), (row["right"], "B")):
            if article.get("id") != expected_id or set(article) - allowed_article_fields:
                raise ValueError("reviewer packet contains a hidden field or invalid blind side")

    if packet.exists():
        raise ValueError("reviewer packet directory already exists")
    packet.mkdir(parents=True)
    (packet / "js").mkdir()
    with (packet / "blind-pairs.jsonl").open("x", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    project_root = Path(__file__).resolve().parents[2]
    shutil.copyfile(project_root / "static" / "story_cluster_annotator.html", packet / "story_cluster_annotator.html")
    shutil.copyfile(project_root / "static" / "js" / "story_cluster_annotator.js", packet / "js" / "story_cluster_annotator.js")
    (packet / "README.txt").write_text(
        "同题判定独立标注\n\n"
        "1. 使用 Chrome 或 Edge 打开 story_cluster_annotator.html。页面离线运行。\n"
        "2. 输入你固定使用的标注者编号，然后加载 blind-pairs.jsonl。\n"
        "3. 独立判断每一对文章，不与其他标注者讨论，也不寻找算法建议。\n"
        "4. 完成后点击“导出我的标注”，并妥善保存导出的 JSONL 文件。\n"
        "5. 如需中断，可重新打开页面并载入同一盲标文件，浏览器会恢复本地进度。\n",
        encoding="utf-8",
    )
    return packet


def merge_independent_annotations(
    first_rows: Iterable[dict[str, Any]],
    second_rows: Iterable[dict[str, Any]],
    adjudication_rows: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Join two independent exports and require editor decisions for disagreements."""
    first_annotator, first = _index_annotation_export(first_rows, "first export")
    second_annotator, second = _index_annotation_export(second_rows, "second export")
    if first_annotator == second_annotator:
        raise ValueError("the two exports must come from distinct annotators")
    if set(first) != set(second):
        raise ValueError("pair coverage differs between annotators")

    disagreements = {pair_id for pair_id in first if first[pair_id] != second[pair_id]}
    third_rows = list(adjudication_rows)
    if third_rows:
        third_annotator, third = _index_annotation_export(third_rows, "third-review export")
        if third_annotator in {first_annotator, second_annotator}:
            raise ValueError("adjudication must come from an independent editor")
    else:
        third_annotator, third = "", {}
    extra = set(third) - disagreements
    if extra:
        unknown = extra - set(first)
        if unknown:
            raise ValueError(f"adjudication contains unknown pair_id {sorted(unknown)[0]}")
        raise ValueError(f"adjudication provided for consensus pair {sorted(extra)[0]}")
    missing = disagreements - set(third)
    if missing:
        raise ValueError(f"unresolved disagreements for {len(missing)} pair(s)")

    merged = []
    for pair_id in sorted(first):
        left_label = first[pair_id]
        right_label = second[pair_id]
        if pair_id in disagreements:
            human_label, adjudicator = third[pair_id], third_annotator
        else:
            human_label, adjudicator = left_label, ""
        ordered_annotators = sorted(
            ((first_annotator, left_label), (second_annotator, right_label))
        )
        merged.append(
            {
                "pair_id": pair_id,
                "annotations": [
                    {"annotator_id": annotator_id, "label": label}
                    for annotator_id, label in ordered_annotators
                ],
                "human_label": human_label,
                "adjudicated_by": adjudicator,
            }
        )
    return merged


def build_blind_artifacts(
    candidate_pairs: Iterable[dict[str, Any]],
    *,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Return blind article cards, private evaluation manifest, and label template."""
    pairs = list(candidate_pairs)
    if not pairs:
        raise ValueError("candidate pair set is empty")
    pair_ids = [str(row.get("pair_id") or "").strip() for row in pairs]
    if any(not pair_id for pair_id in pair_ids) or len(set(pair_ids)) != len(pair_ids):
        raise ValueError("candidate pairs require unique, non-empty pair_id values")

    parent: dict[str, str] = {}

    def find(item: str) -> str:
        parent.setdefault(item, item)
        if parent[item] != item:
            parent[item] = find(parent[item])
        return parent[item]

    def union(left_id: str, right_id: str) -> None:
        left_root = find(left_id)
        right_root = find(right_id)
        if left_root == right_root:
            return
        low, high = sorted((left_root, right_root))
        parent[high] = low

    first_by_group_key: dict[str, str] = {}
    first_by_story_id: dict[str, str] = {}
    article_ids: set[str] = set()
    for row in pairs:
        left = row.get("left") or {}
        right = row.get("right") or {}
        left_id = str(left.get("id") or "").strip()
        right_id = str(right.get("id") or "").strip()
        if not left_id or not right_id or left_id == right_id:
            raise ValueError(f"pair {row['pair_id']!r} requires two distinct article IDs")
        article_ids.update((left_id, right_id))
        find(left_id)
        find(right_id)
        union(left_id, right_id)
        for side, article_id in ((left, left_id), (right, right_id)):
            story_ids = set(side.get("story_ids") or [])
            if side.get("story_id"):
                story_ids.add(str(side["story_id"]))
            for story_id in story_ids:
                key = str(story_id).strip()
                if not key:
                    continue
                previous_story_article = first_by_story_id.setdefault(key, article_id)
                union(previous_story_article, article_id)
        group_key = str(row.get("group_key") or "").strip()
        if not group_key:
            raise ValueError(f"pair {row['pair_id']!r} requires a hidden group_key")
        previous_article = first_by_group_key.setdefault(group_key, left_id)
        union(previous_article, left_id)
        union(previous_article, right_id)

    roots = {article_id: find(article_id) for article_id in article_ids}
    pair_group_keys = {
        row["pair_id"]: roots[str(row["left"]["id"])]
        for row in pairs
    }
    group_sizes = Counter(pair_group_keys.values())
    group_splits = _allocate_group_splits(dict(group_sizes), seed)

    private_rows = []
    for row in pairs:
        left = dict(row["left"])
        right = dict(row["right"])
        left_id = str(left["id"])
        right_id = str(right["id"])
        ordered_article_ids = tuple(sorted((left_id, right_id)))
        digest = hashlib.sha256(
            f"{seed}:pair:{ordered_article_ids[0]}:{ordered_article_ids[1]}".encode("utf-8")
        ).hexdigest()[:16]
        pair_id = f"review-{digest}"
        if int(digest[-1], 16) % 2:
            left, right = right, left
        private_rows.append((pair_id, row, left, right, pair_group_keys[row["pair_id"]]))

    if len({row[0] for row in private_rows}) != len(private_rows):
        raise ValueError("article pairs produced duplicate opaque review IDs")
    private_rows.sort(
        key=lambda item: hashlib.sha256(f"{seed}:order:{item[0]}".encode("utf-8")).hexdigest()
    )
    blind_rows = []
    manifest_rows = []
    annotation_templates = []
    for pair_id, row, left, right, group_key in private_rows:
        left_story_ids = sorted(
            {
                str(value)
                for value in (left.get("story_ids") or [])
                if str(value).strip()
            }
            | ({str(left["story_id"])} if left.get("story_id") else set())
        )
        right_story_ids = sorted(
            {
                str(value)
                for value in (right.get("story_ids") or [])
                if str(value).strip()
            }
            | ({str(right["story_id"])} if right.get("story_id") else set())
        )
        blind_rows.append(
            {
                "pair_id": pair_id,
                "left": {
                    "id": "A",
                    "title": str(left.get("title") or ""),
                    "summary": str(left.get("summary") or "")[:800],
                    "source": str(left.get("source") or ""),
                    "published_at": left.get("published_at"),
                },
                "right": {
                    "id": "B",
                    "title": str(right.get("title") or ""),
                    "summary": str(right.get("summary") or "")[:800],
                    "source": str(right.get("source") or ""),
                    "published_at": right.get("published_at"),
                },
            }
        )
        manifest_rows.append(
            {
                "pair_id": pair_id,
                "group_id": _opaque_group_id(seed, group_key),
                "split": group_splits[group_key],
                "left_article_id": str(left["id"]),
                "right_article_id": str(right["id"]),
                "left_story_id": left.get("story_id"),
                "right_story_id": right.get("story_id"),
                "left_story_ids": left_story_ids,
                "right_story_ids": right_story_ids,
                "candidate_kind": row.get("candidate_kind", "candidate"),
                "predicted_action": row.get("predicted_action", "needs_review"),
                "prediction_source": str(
                    row.get("prediction_source") or "event_rule_v1"
                ),
            }
        )
        annotation_templates.append(
            {
                "pair_id": pair_id,
                "annotations": [
                    {"annotator_id": "", "label": ""},
                    {"annotator_id": "", "label": ""},
                ],
                "human_label": "",
                "adjudicated_by": "",
            }
        )
    return blind_rows, manifest_rows, annotation_templates


def assemble_labeled_pairs(
    manifest_rows: Iterable[dict[str, Any]],
    annotation_rows: Iterable[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Join private split metadata to independent human labels and validate metrics."""
    manifest = list(manifest_rows)
    annotations = list(annotation_rows)
    manifest_by_id = {str(row.get("pair_id") or ""): row for row in manifest}
    annotations_by_id = {str(row.get("pair_id") or ""): row for row in annotations}
    if len(manifest_by_id) != len(manifest) or "" in manifest_by_id:
        raise ValueError("manifest contains duplicate or empty pair_id values")
    if len(annotations_by_id) != len(annotations) or "" in annotations_by_id:
        raise ValueError("annotations contain duplicate or empty pair_id values")
    missing = sorted(set(manifest_by_id) - set(annotations_by_id))
    extra = sorted(set(annotations_by_id) - set(manifest_by_id))
    if missing:
        raise ValueError(f"missing annotations for {len(missing)} pair(s)")
    if extra:
        raise ValueError(f"annotations contain {len(extra)} unknown pair(s)")

    rows = []
    for pair_id, metadata in manifest_by_id.items():
        annotation = annotations_by_id[pair_id]
        rows.append(
            {
                "pair_id": pair_id,
                "group_id": metadata.get("group_id"),
                "split": metadata.get("split"),
                "left_article_id": metadata.get("left_article_id"),
                "right_article_id": metadata.get("right_article_id"),
                "left_story_ids": metadata.get("left_story_ids", []),
                "right_story_ids": metadata.get("right_story_ids", []),
                "candidate_kind": metadata.get("candidate_kind"),
                "predicted_action": metadata.get("predicted_action"),
                "prediction_source": metadata.get("prediction_source", "event_rule_v1"),
                "annotations": annotation.get("annotations"),
                "human_label": annotation.get("human_label"),
                "adjudicated_by": annotation.get("adjudicated_by"),
                "label_source": "human_adjudicated",
            }
        )
    report = evaluate_labeled_pairs(rows)
    return rows, report
