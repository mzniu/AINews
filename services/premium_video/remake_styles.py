"""Editor-selected delivery styles; never carry source examples into the next work."""
from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from statistics import median

from pydantic import Field
from sqlalchemy.exc import IntegrityError

from services.premium_video import remake, video_review
from services.premium_video.jobs import _load_json
from services.premium_video.publish_task import account_options
from services.premium_video.reference import VideoStyle
from src.db.models.premium_video import PremiumVideoJob, RemakeStyleVersion
from src.db.models.publishing import PublishJob
from src.utils.paths import normalize_stored_path


class Style(remake.Input):
    account_id: str = Field(default="", max_length=32)
    base_id: str = Field(default="", max_length=32)
    name: str = Field(min_length=1, max_length=60)
    voice: str = Field(min_length=1, max_length=1200)
    avoid: str = Field(default="", max_length=400)
    video_style: VideoStyle


class Examples(remake.Input):
    account_id: str = Field(min_length=1, max_length=32)
    ids: list[str] = Field(min_length=3, max_length=5)


def _check_account(db, key):
    if key and not any(row["id"] == key for row in account_options(db)):
        raise ValueError("请选择可用的视频账号，或保存为本机风格")


def _view(row):
    return {"id": row.id, "account_id": row.account_id, "series_id": row.series_id,
            "revision": row.revision, "name": row.name, **_load_json(row.body_json)}


def get_style(db, key):
    row = db.get(RemakeStyleVersion, key)
    if not row:
        raise ValueError("所选风格版本不存在，请重新选择")
    return _view(row)


def save(db, data: Style):
    _check_account(db, data.account_id)
    if any(remake.contains_path(value) for value in (data.name, data.voice, data.avoid)):
        raise ValueError("风格中不可包含本机路径")
    series, rev = uuid.uuid4().hex, 1
    if data.base_id:
        old = get_style(db, data.base_id)
        if old["account_id"] != data.account_id:
            raise ValueError("不能将风格版本写入另一账号")
        series, rev = old["series_id"], old["revision"]+1
        if db.query(RemakeStyleVersion).filter_by(series_id=series, revision=rev).first():
            raise ValueError("已有更新版本，请选最新版本编辑或另存新风格")
    body = data.model_dump(include={"voice", "avoid", "video_style"})
    row = RemakeStyleVersion(account_id=data.account_id, series_id=series, revision=rev, name=data.name,
                             body_json=json.dumps(body, ensure_ascii=False))
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ValueError("版本已变化，请重新选择") from exc
    return _view(row)


def _published(db, account_id, selected=None):
    """At most one example per work. Require recorded attribution to the exact cut."""
    query = video_review._publications(db).filter(PublishJob.account_id == account_id, PublishJob.status == "published")
    if selected is not None:
        query = query.filter(PublishJob.source_id.in_(selected))
    seen = set()
    for row in query.yield_per(50):
        item = video_review._item(row)
        if item["attribution"] == "recorded" and item["work_id"] not in seen:
            seen.add(item["work_id"])
            yield item, row[0].video_path
            if len(seen) >= 100:
                return


def catalog(db, account_id):
    _check_account(db, account_id)
    model = RemakeStyleVersion
    rows = db.query(model).filter_by(account_id=account_id).order_by(model.created_at.desc(), model.revision.desc())
    examples = [{"id": v["work_id"], "title": v["title"]} for v, _ in _published(db, account_id)] if account_id else []
    return {"styles": [_view(row) for row in rows], "samples": examples}


def analyze(db, data: Examples):
    _check_account(db, data.account_id)
    selected = set(data.ids)
    rows = list(_published(db, data.account_id, selected))
    if len(rows) != len(data.ids) or len(selected) != len(data.ids):
        raise ValueError("请选择此账号下 3 至 5 条不同的已发布作品")
    questions, lengths, speeds, camera = 0, [], [], []
    styles = Counter()
    for item, path in rows:
        recorded = item.get("remake")
        if recorded:
            lines = recorded["lines"]
            durations = [l.get("duration_sec") for l in lines]
            camera.append(recorded["on_camera_ratio"])
        else:
            work = db.get(PremiumVideoJob, item["work_id"])
            if (not work or work.status != "ready" or not path or
                    normalize_stored_path(work.video_path) != normalize_stored_path(path)):
                raise ValueError("样本成片已变化或被移除，请改选其他作品")
            lines = _load_json(work.plan_json).get("lines") or []
            durations = [r.get("duration") for r in _load_json(work.timeline_json).get("lines", [])]
            if len(lines) == len(durations) and durations and all(durations) and all("on_camera" in l for l in lines):
                camera.append(sum(d for d, l in zip(durations, lines) if l["on_camera"]) / sum(durations))
        texts = [l.get("text", "").strip() for l in lines]
        if not any(texts):
            raise ValueError("样本缺少口播内容，请改选其他作品")
        questions += bool(re.search("[？?]", next(t for t in texts if t)))
        sizes = [len(re.sub(r"[\W_]", "", s)) for t in texts for s in re.split(r"[。？！!?]+", t)]
        lengths.extend(n for n in sizes if n)
        if len(lines) == len(durations) and all(durations):
            speeds.append(sum(sizes)/sum(durations))
        styles[VideoStyle.model_validate(item["video_style"] or {}).model_dump_json()] += 1
    rules = ["通常用提问开场" if questions > len(rows)/2 else "通常用陈述开场"]
    if lengths:
        rules.append(f"每句约 {round(median(lengths))} 字")
    if speeds:
        rules.append(f"语速约每秒 {median(speeds):.1f} 字")
    if camera:
        rules.append(f"主播出镜约占 {median(camera):.0%}")
    return {"voice": "，".join(rules) + "。", "video_style": json.loads(styles.most_common(1)[0][0]),
            "sample_count": len(rows), "speed_count": len(speeds), "camera_count": len(camera)}
