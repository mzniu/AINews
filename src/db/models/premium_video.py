"""ORM models for premium videos and presenter profiles."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.db.engine import Base


def _uuid() -> str:
    return uuid.uuid4().hex


class PresenterProfile(Base):
    __tablename__ = "presenter_profiles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), default="")
    avatar_kind: Mapped[str] = mapped_column(String(16), default="video")
    avatar_path: Mapped[str] = mapped_column(String(1024), default="")
    voice_kind: Mapped[str] = mapped_column(String(16), default="preset")
    reference_audio_path: Mapped[str] = mapped_column(String(1024), default="")
    preset_voice_id: Mapped[str] = mapped_column(String(64), default="")
    engine: Mapped[str] = mapped_column(String(32), default="auto")
    mode: Mapped[str] = mapped_column(String(16), default="ai")
    use_super_resolution: Mapped[bool] = mapped_column(Boolean, default=False)
    use_action_generalization: Mapped[bool] = mapped_column(Boolean, default=False)
    batch_size: Mapped[int] = mapped_column(Integer, default=4)
    test_status: Mapped[str] = mapped_column(String(16), default="untested")
    resolved_engine: Mapped[str] = mapped_column(String(32), default="")
    sample_audio_path: Mapped[str] = mapped_column(String(1024), default="")
    sample_video_path: Mapped[str] = mapped_column(String(1024), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    likeness_authorized: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class PremiumVideoJob(Base):
    __tablename__ = "premium_video_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    story_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entry_article_id: Mapped[str] = mapped_column(String(32), nullable=False)
    stage: Mapped[str] = mapped_column(String(16), default="plan")
    status: Mapped[str] = mapped_column(String(16), default="active")
    plan_json: Mapped[str] = mapped_column(Text, default="{}")
    profile_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    materials_json: Mapped[str] = mapped_column(Text, default="{}")
    timeline_json: Mapped[str] = mapped_column(Text, default="{}")
    video_path: Mapped[str] = mapped_column(String(1024), default="")
    qa_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    mode: Mapped[str] = mapped_column(String(16), default="execute")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RemakeLibraryItem(Base):
    """Independent excerpts deliberately shared by the editor on this device."""
    __tablename__ = "remake_library_items"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    body_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class RemakeStyleVersion(Base):
    """Fixed personal delivery rules. An empty account_id means local, unassigned."""
    __tablename__ = "remake_style_versions"
    __table_args__ = (UniqueConstraint("series_id", "revision"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    account_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    series_id: Mapped[str] = mapped_column(String(32), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    body_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class VideoRecipeVersion(Base):
    """Immutable video direction. Only the current edition reserves a searchable name."""
    __tablename__ = "video_recipe_versions"
    __table_args__ = (UniqueConstraint("series_id", "revision"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    series_id: Mapped[str] = mapped_column(String(32), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    active_name: Mapped[str | None] = mapped_column(String(180), unique=True, nullable=True)
    body_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class VideoRelease(Base):
    """Record what entered the queue separately from copy attribution and editable drafts."""
    __tablename__ = "premium_video_releases"

    publish_job_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    work_id: Mapped[str] = mapped_column(String(32), nullable=False)
    video_path: Mapped[str] = mapped_column(String(512), nullable=False)
    recipe_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    target_sec: Mapped[int | None] = mapped_column(Integer, nullable=True)
    style_json: Mapped[str] = mapped_column(Text, nullable=False)


class PremiumVideoMessage(Base):
    __tablename__ = "premium_video_messages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), default="agent")
    stage: Mapped[str] = mapped_column(String(16), default="plan")
    body: Mapped[str] = mapped_column(Text, default="")
    card_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
