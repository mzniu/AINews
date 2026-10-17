"""Read and control the knowledge graph without touching other pipelines."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.knowledge_graph.config import set_knowledge_graph_enabled, status_payload
from services.knowledge_graph.jobs import enqueue_backfill, enqueue_manual
from src.db.engine import session_scope

router = APIRouter(prefix="/api/knowledge-graph", tags=["知识图谱"])


class SettingsBody(BaseModel):
    enabled: bool


@router.get("/status")
def knowledge_graph_status():
    try:
        with session_scope() as session:
            return status_payload(session)
    except Exception:
        return status_payload(None)


@router.put("/settings")
def knowledge_graph_settings(body: SettingsBody):
    set_knowledge_graph_enabled(body.enabled)
    return knowledge_graph_status()


@router.post("/backfill")
def knowledge_graph_backfill():
    try:
        with session_scope() as session:
            return enqueue_backfill(session)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/articles/{article_id}/extract")
def knowledge_graph_extract(article_id: str):
    try:
        with session_scope() as session:
            return enqueue_manual(session, article_id)
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

