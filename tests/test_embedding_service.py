"""Embedding client resolution for image search."""
from __future__ import annotations

from services.ingestion.embedding_service import build_embedding_client


def test_build_embedding_client_from_env(monkeypatch):
    monkeypatch.delenv("EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert build_embedding_client() is None

    monkeypatch.setenv("EMBEDDING_API_KEY", "sk-test")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "https://example.com/v1")
    client = build_embedding_client()
    assert client is not None
    assert client.base_url.host == "example.com"
