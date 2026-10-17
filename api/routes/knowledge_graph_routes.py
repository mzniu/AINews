"""Read and control the knowledge graph without touching other pipelines."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from services.knowledge_graph.config import set_knowledge_graph_enabled, status_payload

router = APIRouter(prefix="/api/knowledge-graph", tags=["知识图谱"])


class SettingsBody(BaseModel):
    enabled: bool


@router.get("/status")
def knowledge_graph_status():
    return status_payload(None)


@router.put("/settings")
def knowledge_graph_settings(body: SettingsBody):
    set_knowledge_graph_enabled(body.enabled)
    return status_payload(None)
