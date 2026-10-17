"""ORM models for the industry knowledge graph."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.db.engine import Base


def _uuid() -> str:
    return uuid.uuid4().hex


class KgNode(Base):
    __tablename__ = "kg_nodes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    node_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subtype: Mapped[str] = mapped_column(String(32), default="")
    canonical_name: Mapped[str] = mapped_column(String(512), default="")
    name_norm: Mapped[str] = mapped_column(String(512), default="")
    summary: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(16), default="active")
    merged_into_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_article_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class KgAlias(Base):
    __tablename__ = "kg_aliases"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    node_id: Mapped[str] = mapped_column(String(32), nullable=False)
    alias: Mapped[str] = mapped_column(String(512), default="")
    alias_norm: Mapped[str] = mapped_column(String(512), default="", index=True)
    source: Mapped[str] = mapped_column(String(16), default="extract")


class KgEdge(Base):
    __tablename__ = "kg_edges"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    src_id: Mapped[str] = mapped_column(String(32), nullable=False)
    dst_id: Mapped[str] = mapped_column(String(32), nullable=False)
    relation: Mapped[str] = mapped_column(String(32), nullable=False)
    props_json: Mapped[str] = mapped_column(Text, default="{}")
    date_bucket: Mapped[str] = mapped_column(String(16), default="")
    status: Mapped[str] = mapped_column(String(16), default="proposed")
    confidence: Mapped[str] = mapped_column(String(16), default="low")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class KgEdgeEvidence(Base):
    __tablename__ = "kg_edge_evidence"
    __table_args__ = (UniqueConstraint("edge_id", "article_id", name="uq_kg_edge_article"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    edge_id: Mapped[str] = mapped_column(String(32), nullable=False)
    article_id: Mapped[str] = mapped_column(String(32), nullable=False)
    span: Mapped[str] = mapped_column(String(240), default="")
    extractor: Mapped[str] = mapped_column(String(32), default="kg-extract-v1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class KgMention(Base):
    __tablename__ = "kg_mentions"
    __table_args__ = (UniqueConstraint("article_id", "node_id", name="uq_kg_mention_article_node"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    article_id: Mapped[str] = mapped_column(String(32), nullable=False)
    node_id: Mapped[str] = mapped_column(String(32), nullable=False)
    alias_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    industry_id: Mapped[str] = mapped_column(String(64), default="")
    method: Mapped[str] = mapped_column(String(16), default="extract")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class KgResolutionCandidate(Base):
    __tablename__ = "kg_resolution_candidates"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    left_node_id: Mapped[str] = mapped_column(String(32), nullable=False)
    right_node_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    proposed_name: Mapped[str] = mapped_column(String(512), default="")
    proposed_type: Mapped[str] = mapped_column(String(32), default="")
    proposed_subtype: Mapped[str] = mapped_column(String(32), default="")
    cosine: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class KgExtractionJob(Base):
    __tablename__ = "kg_extraction_jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    article_id: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    reason: Mapped[str] = mapped_column(String(16), default="backfill")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
