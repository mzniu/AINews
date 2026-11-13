"""ORM models for the media agent workbench."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.db.engine import Base


def _uuid() -> str:
    return uuid.uuid4().hex


class MediaAgentWork(Base):
    __tablename__ = "media_agent_works"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    article_id: Mapped[str | None] = mapped_column(String(32), nullable=True, unique=True)
    status: Mapped[str] = mapped_column(String(16), default="picking")
    mode: Mapped[str] = mapped_column(String(16), default="execute")
    plan_json: Mapped[str] = mapped_column(Text, default="[]")
    edited_fields_json: Mapped[str] = mapped_column(Text, default="[]")
    field_prev_json: Mapped[str] = mapped_column(Text, default="{}")
    image_selection: Mapped[str] = mapped_column(String(16), default="auto")
    cover_image_path: Mapped[str] = mapped_column(String(1024), default="")
    cover_template_id: Mapped[str] = mapped_column(String(64), default="")
    playbook_version_id: Mapped[str] = mapped_column(String(32), default="")
    fact_gate_json: Mapped[str] = mapped_column(Text, default="{}")
    media_job_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dirty_after_render: Mapped[bool] = mapped_column(Boolean, default=False)
    title_edited_before_render: Mapped[bool] = mapped_column(Boolean, default=False)
    fact_gate_bypassed: Mapped[bool] = mapped_column(Boolean, default=False)
    render_requested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class MediaAgentMessage(Base):
    __tablename__ = "media_agent_messages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    work_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), default="agent")
    body: Mapped[str] = mapped_column(Text, default="")
    card_json: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
