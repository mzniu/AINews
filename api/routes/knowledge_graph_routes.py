"""Read and control the knowledge graph without touching other pipelines."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from services.knowledge_graph.config import (
    set_daily_extract_cap,
    set_knowledge_graph_enabled,
    status_payload,
)
from services.knowledge_graph.jobs import enqueue_backfill, enqueue_manual
from services.knowledge_graph.query import (
    get_node_detail,
    graph_snapshot,
    list_candidates,
    neighbor_edges,
    search_nodes,
)
from services.knowledge_graph.store import dismiss_candidate, merge_nodes, reject_edge
from src.db.engine import get_session_factory, session_scope

router = APIRouter(prefix="/api/knowledge-graph", tags=["知识图谱"])


class SettingsBody(BaseModel):
    enabled: bool | None = None
    daily_extract_cap: int | None = None


class MergeBody(BaseModel):
    into_id: str


def get_session():
    return get_session_factory()()


def _using_session(fn):
    session = get_session()
    try:
        result = fn(session)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@router.get("/status")
def knowledge_graph_status():
    try:
        with session_scope() as session:
            return status_payload(session)
    except Exception:
        return status_payload(None)


@router.put("/settings")
def knowledge_graph_settings(body: SettingsBody):
    if body.enabled is None and body.daily_extract_cap is None:
        raise HTTPException(status_code=400, detail="nothing to update")
    if body.daily_extract_cap is not None:
        try:
            set_daily_extract_cap(body.daily_extract_cap)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.enabled is not None:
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


@router.get("/graph")
def knowledge_graph_graph(include_proposed: bool = False, limit: int = 400):
    return _using_session(
        lambda session: graph_snapshot(session, include_proposed=include_proposed, limit=limit)
    )


@router.get("/nodes")
def knowledge_graph_nodes(q: str = "", type: str | None = None, limit: int = 20):
    return _using_session(lambda session: search_nodes(session, q=q, node_type=type, limit=limit))


@router.get("/nodes/{node_id}")
def knowledge_graph_node(node_id: str):
    def read(session):
        detail = get_node_detail(session, node_id)
        if detail is None:
            raise LookupError(node_id)
        return detail

    try:
        return _using_session(read)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/nodes/{node_id}/neighbors")
def knowledge_graph_neighbors(node_id: str, include_proposed: bool = False):
    return _using_session(
        lambda session: neighbor_edges(session, node_id, include_proposed=include_proposed)
    )


@router.get("/candidates")
def knowledge_graph_candidates(status: str = "open"):
    return _using_session(lambda session: list_candidates(session, status=status))


@router.post("/candidates/{candidate_id}/dismiss")
def knowledge_graph_dismiss(candidate_id: str):
    try:
        return _using_session(lambda session: dismiss_candidate(session, candidate_id) or {"status": "dismissed"})
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/nodes/{node_id}/merge")
def knowledge_graph_merge(node_id: str, body: MergeBody):
    try:
        survivor = _using_session(lambda session: merge_nodes(session, node_id, body.into_id))
        return {"id": survivor}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/edges/{edge_id}/reject")
def knowledge_graph_reject(edge_id: str):
    try:
        _using_session(lambda session: reject_edge(session, edge_id))
        return {"status": "rejected"}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


