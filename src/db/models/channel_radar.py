"""Database models for the WeChat Channels source-validation pilot."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.db.engine import Base


def _uuid() -> str:
    return uuid.uuid4().hex


class ChannelRadarTarget(Base):
    __tablename__ = "channel_radar_targets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    normalized_value: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    provider_refs_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    config_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    enabled: Mapped[bool] = mapped_column(default=False, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class ChannelRadarProbeRun(Base):
    __tablename__ = "channel_radar_probe_runs"
    __table_args__ = (
        Index("idx_channel_radar_runs_created", "created_at"),
        Index("idx_channel_radar_runs_provider_status", "provider_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    group_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    target_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("channel_radar_targets.id", ondelete="SET NULL"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    provider_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", index=True)
    request_attempted: Mapped[bool] = mapped_column(default=False, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    billed_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    charge_state: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="USD")
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    input_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    result_summary_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    config_version: Mapped[str] = mapped_column(String(32), nullable=False, default="pilot-v1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class ChannelRadarObservation(Base):
    __tablename__ = "channel_radar_observations"
    __table_args__ = (
        UniqueConstraint(
            "probe_run_id", "provider_id", "platform_video_id", name="uq_channel_radar_run_video"
        ),
        Index("idx_channel_radar_observed_at", "observed_at"),
        Index("idx_channel_radar_observation_target", "target_id", "observed_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    probe_run_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("channel_radar_probe_runs.id", ondelete="CASCADE"), nullable=False
    )
    first_seen_run_id: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("channel_radar_targets.id", ondelete="SET NULL"), nullable=True
    )
    provider_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    platform_video_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    canonical_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    platform_account_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    account_name: Mapped[str | None] = mapped_column(String(240), nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    metrics_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    field_availability_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    filter_flags_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    source_refs_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")


class ChannelRadarLabel(Base):
    __tablename__ = "channel_radar_labels"
    __table_args__ = (
        UniqueConstraint("observation_id", "label_type", name="uq_channel_radar_label_type"),
        Index("idx_channel_radar_labels_type_value", "label_type", "label_value"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    observation_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("channel_radar_observations.id", ondelete="CASCADE"), nullable=False
    )
    label_type: Mapped[str] = mapped_column(String(32), nullable=False)
    label_value: Mapped[str] = mapped_column(String(32), nullable=False)
    reviewer: Mapped[str] = mapped_column(String(120), nullable=False, default="operator")
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class ChannelRadarBaseline(Base):
    """Human-observed WeChat client sample used as a limited benchmark set."""

    __tablename__ = "channel_radar_baselines"
    __table_args__ = (
        Index("idx_channel_radar_baseline_target_seen", "target_id", "observed_at"),
        Index("idx_channel_radar_baseline_video_id", "platform_video_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    target_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("channel_radar_targets.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    source_client: Mapped[str] = mapped_column(String(32), nullable=False, default="wechat_client")
    platform_video_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    canonical_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    platform_account_id: Mapped[str | None] = mapped_column(String(512), nullable=True)
    account_name: Mapped[str | None] = mapped_column(String(240), nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False, default="")
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    metrics_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    reviewer: Mapped[str] = mapped_column(String(120), nullable=False, default="operator")
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
