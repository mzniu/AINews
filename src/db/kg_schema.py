"""PostgreSQL pgvector table for knowledge graph node names."""
from __future__ import annotations

from services.knowledge_graph.embeddings import ensure_kg_embedding_table

__all__ = ["ensure_kg_embedding_table"]
