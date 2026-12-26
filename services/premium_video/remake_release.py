"""A remake requires a reviewed export and explicit account selection before publication."""
from __future__ import annotations

from pydantic import Field, StrictBool

from services.premium_video import jobs, remake, remake_production
from services.premium_video.channels_compliance import channels_block_reason
from services.premium_video.plan import REMAKE_MODE
from services.publishing.path_guard import resolve_video_path
from src.db.models.premium_video import PremiumVideoJob, VideoRelease
from src.db.models.publishing import PublishJob


class Publish(remake.Version):
    account_id: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=160)
    cut_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: StrictBool
    description: str = Field(default="", max_length=1000)
    tags: str = Field(default="", max_length=500)
    scheduled_at: str = Field(default="", max_length=40)


def _validate(db, manifest, video, job):
    if not remake.matches(video, manifest.get("cut_digest")):
        raise ValueError("成片已变化或丢失，请重新核对后再发布")
    host = remake.presenter(db, manifest.get("profile_id"))
    if remake_production.presenter_key(host) != manifest.get("presenter"):
        raise ValueError("数字人形象已变化，请重新核对成片")
    if not job:
        # Removing an editor cannot delete or silently substitute a queued cut.
        return
    qa = jobs._load_json(job.qa_json)
    if job.status != "ready" or not qa.get("ok") or not qa.get("releaseReady") or qa.get("remake") != manifest:
        raise ValueError("这版成片尚未通过发布质检或已变化")
    pack, plan = jobs._load_json(job.materials_json), jobs._load_json(job.plan_json)
    source = pack.get("remake") or {}
    if (source.get("rights") != manifest.get("rights") or source.get("sha256") != manifest.get("source_sha256")
            or pack.get("remake_version") != manifest.get("version") or plan.get("profile_id") != host.id):
        raise ValueError("原片、使用范围或分镜已变化，请重新确认")
    if issues := remake.issues(job, plan, pack):
        raise ValueError(issues[0]["message"])
    if remake_production.image_digests(db, pack) != manifest.get("images"):
        raise ValueError("图库画面已变化，请重新核对")


def validate_request(db, job, params, video):
    manifest = jobs._load_json(job.qa_json).get("remake") or {}
    if params.get("confirm") is not True or not params.get("account_id") or not (params.get("title") or "").strip():
        raise ValueError("复刻成片须在工作台确认账号、标题和发布操作")
    if not manifest or any(params.get(k) != manifest.get(k) for k in ("version", "cut_digest")):
        raise ValueError("请确认当前版本的成片")
    _validate(db, manifest, video, job)
    active = db.query(PublishJob).filter_by(source_type="premium_video", source_id=job.id,
                                           account_id=params["account_id"]).filter(
        PublishJob.status.notin_(("failed", "cancelled", "canceled")))
    if active.first():
        raise ValueError("此账号已提交过该版本，请到发布队列查看，或另存一版")


def validate_queued(db, post, account):
    release = db.get(VideoRelease, post.id)
    record = jobs._load_json(release.style_json) if release else {}
    manifest = record.get("remake")
    work = db.get(PremiumVideoJob, post.source_id) if post.source_id else None
    if not manifest:
        if work and jobs.production_mode_for_job(work) == REMAKE_MODE:
            raise ValueError("缺少复刻成片的发布记录，请重新确认")
        return
    if (release.work_id != post.source_id or release.video_path != post.video_path
            or record.get("account_id") != account.id or record.get("platform") != account.platform):
        raise ValueError("复刻成片或账号已变化，请重新确认")
    _validate(db, manifest, resolve_video_path(post.video_path), work)
    reason = channels_block_reason({"lines": manifest["lines"]}, platform=account.platform,
                                   likeness_authorized=True, title=post.title, description=post.description or "")
    if reason:
        raise ValueError(reason)
