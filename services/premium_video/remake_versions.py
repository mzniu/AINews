"""Copy a saved remake into an independent, editable edition."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from services.premium_video import jobs, remake, remake_media, remake_production, remake_regions
from services.premium_video.cutaway_assets import asset_path
from src.db.models.premium_video import PremiumVideoJob


def _copy(source: Path, target: Path, digest: str):
    if not source.is_file() or source.resolve() != source.absolute():
        raise ValueError("复制所需的素材已移走，请检查原稿")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    if not remake.matches(target, digest):
        raise ValueError("素材内容已变化，请检查原稿")
    return str(target)


def _copy_timeline(job, child, plan, current):
    if not current["audio_ready"]:
        return
    old = jobs._timeline(job)
    folder = remake.private_folder(child.id)
    for line in old["lines"]:
        source = Path(line["audio_path"])
        if source.parent != remake.private_folder(job.id) / "speech":
            raise ValueError("配音目录已变化，请重新配音")
        audio = folder / "speech" / source.name
        if not audio.is_file():
            _copy(source, audio, line["digest"])
            fields = {key: line[key] for key in ("duration", "words", "digest")}
            audio.with_suffix(".json").write_text(json.dumps(fields, ensure_ascii=False), encoding="utf-8")
        line["audio_path"] = str(audio)
    timeline = {"lines": old["lines"], "narration_sig": jobs.narration_input_signature(plan),
                "plan_sig": jobs.plan_signature(plan)}
    if current["avatar_ready"]:
        track = old["avatar"]
        target = folder.parent / "avatar" / "inherited"
        track["path"] = _copy(Path(track["path"]), target / "avatar.mp4", track["digest"])
        track["audio_path"] = _copy(Path(track["audio_path"]), target / "narration.wav", track["mix_digest"])
        if track.get("regions"):
            remake_regions.inherit(job, child, track["regions"])
        timeline["avatar"] = track
    jobs._save_timeline(child, timeline)
    child.stage = "narration"


def duplicate(db, job, version: int) -> str:
    plan, pack = jobs._load_json(job.plan_json), jobs._load_json(job.materials_json)
    remake.check_version(pack, version)
    current = remake_production.status(job, plan, pack)
    plan["title"] = plan["title"][:153] + " · 副本"
    if job.profile_id:
        try:
            remake.presenter(db, job.profile_id)
        except ValueError:
            plan.update(profile_id=None, voice_key="")
    used = [shot for track in pack["cutaways"].values() for shot in track["shots"]]
    ids = {shot["asset_id"] for shot in used if shot.get("asset_id")}
    images = {shot["image_id"] for shot in used if shot.get("image_id")}
    pack["images"] = [row for row in pack.get("images", []) if row["id"] in images]
    assets = [row for row in pack.get("cutaway_assets", []) if row["id"] in ids]
    if len(assets) != len(ids):
        raise ValueError("原稿缺少已选素材，请先替换")
    for asset in assets:
        if issue := remake_media.asset_issue(job.id, pack, asset):
            raise ValueError(issue)
    pack.update(remake_parent={"job_id": job.id, "version": version}, remake_version=1,
                cutaway_assets=assets, remake_history=[])
    child = PremiumVideoJob(entry_article_id="", profile_id=plan.get("profile_id"),
                            plan_json=json.dumps(plan, ensure_ascii=False),
                            materials_json=json.dumps(pack, ensure_ascii=False))
    jobs.touch(child)
    db.add(child)
    db.flush()
    child_id = child.id
    root = remake.private_folder(child_id).parent
    root.mkdir(parents=True, exist_ok=False)
    try:
        for asset in assets:
            _copy(asset_path(job.id, asset), asset_path(child_id, asset), asset.get("sha256"))
        local = remake.private_folder(job.id) / "source.mp4"
        if local.is_file():
            _copy(local, remake.private_folder(child_id) / "source.mp4", pack["remake"]["sha256"])
        _copy_timeline(job, child, plan, current)
        db.commit()
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return child_id
