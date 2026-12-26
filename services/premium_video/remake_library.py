"""Local excerpt library. Private work files never participate in cross-work search."""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from pydantic import Field, StrictBool

from services.premium_video import remake, remake_media
from services.premium_video.cutaway_assets import asset_path
from services.premium_video.jobs import _load_json
from src.db.models.premium_video import RemakeLibraryItem
from src.utils import paths


class Share(remake.Version):
    asset_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    name: str = Field(min_length=1, max_length=120)
    tags: str = Field(default="", max_length=300)
    product_version: str = Field(default="", max_length=60)
    start_sec: float = Field(default=0, ge=0)
    end_sec: float | None = Field(default=None, gt=0)
    confirm: StrictBool


class Query(remake.Input):
    query: str = Field(default="", max_length=300)
    product_version: str = Field(default="", max_length=60)
    duration_sec: float = Field(default=0, ge=0)
    browse: StrictBool = False
    offset: int = Field(default=0, ge=0)


def path_for(item):
    if not re.fullmatch(r"[a-f0-9]{32}", item["id"]):
        raise ValueError("素材编号无效")
    root = paths.get_data_dir().resolve()
    path = root / "remake-library" / (item["id"] + (".mp4" if item["kind"] == "video" else ".png"))
    if path.resolve() != path:
        raise ValueError("素材目录无效")
    return path


def share(db, job, data: Share):
    pack = _load_json(job.materials_json)
    remake.check_version(pack, data.version)
    asset = next((a for a in pack.get("cutaway_assets", []) if a["id"] == data.asset_id), None)
    if not asset or asset.get("origin") or asset.get("library"):
        raise ValueError("只有本稿单独上传的自有或获跨作品授权的素材可以加入")
    if not data.confirm:
        raise ValueError("请确认有权跨作品使用此素材")
    if any(remake.contains_path(t) for t in [data.name, data.tags, data.product_version]):
        raise ValueError("素材名称、标签和版本请勿填写本机路径")
    source = asset_path(job.id, asset)
    if not remake.matches(source, asset.get("sha256")):
        raise ValueError("原素材已变化，请重新上传")
    item = {"id": uuid.uuid4().hex, "name": data.name, "kind": asset["kind"], "tags": data.tags,
            "product_version": data.product_version, "scope": "cross_work"}
    path = path_for(item)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        result = Path(tmp) / path.name
        if item["kind"] == "video":
            start, end = data.start_sec, data.end_sec
            if end is None:
                raise ValueError("请明确选择要入库的视频出点")
            if not 0 <= start < end <= asset["duration_sec"] or remake_media.whole_frames(end - start) < 1:
                raise ValueError("请选择视频内至少一帧的区间")
            clip = remake_media.Extraction(version=data.version, kind="video", start_sec=start, end_sec=end)
            item.update(remake_media._trim(source, result, clip), start_sec=start, end_sec=end)
        else:
            if data.start_sec or data.end_sec:
                raise ValueError("仅视频可以设置取用时间")
            shutil.copyfile(source, result)
            item.update(width=asset["width"], height=asset["height"])
        if not remake.matches(source, asset["sha256"]):
            raise ValueError("原素材已变化，请重新上传")
        item["sha256"] = remake.file_digest(result)
        result.replace(path)
    try:
        db.add(RemakeLibraryItem(id=item["id"], body_json=json.dumps(item, ensure_ascii=False)))
        db.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return item


_TERM = re.compile(r"[a-z0-9]+(?:\.[0-9]+)*|[\u3400-\u9fff]+")


def search_terms(text):
    words = set()
    for word in _TERM.findall(text.casefold()):
        if not word[0].isascii() and len(word) > 2:
            words.update(word[i:i+2] for i in range(len(word)-1))
        else:
            words.add(word)
    return words


def match_label(text, hits):
    """Show the original phrases instead of the overlapping pairs used for retrieval."""
    phrases = []
    for word in _TERM.findall(text.casefold()):
        if word in hits:
            phrases.append(word)
        elif not word[0].isascii():
            start = None
            for i in range(len(word)):
                if word[i:i+2] in hits and i + 1 < len(word):
                    if start is None:
                        start = i
                elif start is not None:
                    phrases.append(word[start:i+1])
                    start = None
    return "、".join(list(dict.fromkeys(phrases))[:4])


def search(db, query: Query):
    """Rank only opted-in metadata, without opening or sending the media."""
    needle, need = query.query.casefold(), search_terms(query.query)
    version = query.product_version.casefold()
    ranked = []
    for row in db.query(RemakeLibraryItem).order_by(RemakeLibraryItem.created_at.desc()).yield_per(100):
        item = _load_json(row.body_json)
        haystack = " ".join(item[k] for k in ("name", "tags", "product_version")).casefold()
        keywords = need & search_terms(haystack)
        exact = bool(needle and needle in haystack)
        if needle and not exact and not keywords:
            continue
        same = bool(version and version == item["product_version"].casefold())
        enough = item["kind"] == "video" and item["duration_sec"] >= query.duration_sec
        reasons = []
        if version:
            reasons.append("版本相同" if same else "版本不同或未知，请核对")
        if keywords or exact:
            reasons.append("匹配 " + (needle if exact else match_label(needle, keywords)))
        if item["kind"] == "video" and query.duration_sec:
            reasons.append("时长充足" if enough else "短于当前镜头，请补画面")
        score = (same, exact, len(keywords), enough)
        ranked.append((score, {**item, "reasons": reasons, "version_match": same}))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    limit = 12 if query.browse else 3
    return {"total": len(ranked), "items": [item for _, item in ranked[query.offset:query.offset + limit]]}


def get_item(db, key, *, verify=True):
    record = db.get(RemakeLibraryItem, key)
    if record is None:
        raise LookupError("素材已移出，请重新选择")
    item = _load_json(record.body_json)
    path = path_for(item)
    if verify and not remake.matches(path, item.get("sha256")):
        raise ValueError("素材已变化或丢失，请重新入库")
    return record, item, path


def use(db, job, key, version):
    remake.check_version(_load_json(job.materials_json), version)
    _, item, path = get_item(db, key)
    asset = {k: item[k] for k in ("kind", "name", "width", "height", "duration_sec", "sha256") if k in item}
    asset.update(id=uuid.uuid4().hex, library=item)
    target = asset_path(job.id, asset)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copyfile(path, target)
        if not remake.matches(target, item["sha256"]):
            raise ValueError("素材复制期间发生变化，请重试")
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return asset
