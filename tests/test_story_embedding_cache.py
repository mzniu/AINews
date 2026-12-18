from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from services.ingestion import story_cluster_embedding as embeddings


def setup_function():
    embeddings.clear_embedding_cache()


def test_hash_embedding_cache_is_keyed_by_text_and_dimensions(monkeypatch):
    monkeypatch.setenv("AINEWS_STORY_EMBEDDING_CACHE_SIZE", "8")
    small = embeddings.hashing_embedding("dimension cache behavior", dimensions=32)
    large = embeddings.hashing_embedding("dimension cache behavior", dimensions=64)

    assert len(small) == 32
    assert len(large) == 64
    assert embeddings.hashing_embedding("dimension cache behavior", dimensions=32) == small
    assert embeddings.embedding_cache_info() == {
        "hits": 1,
        "misses": 2,
        "evictions": 0,
        "current_size": 2,
        "capacity": 8,
    }


def test_hash_embedding_cache_uses_lru_and_enforces_runtime_capacity(monkeypatch):
    monkeypatch.setenv("AINEWS_STORY_EMBEDDING_CACHE_SIZE", "2")
    first = embeddings.hashing_embedding("first")
    embeddings.hashing_embedding("second")
    assert embeddings.hashing_embedding("first") == first
    embeddings.hashing_embedding("third")

    assert embeddings.embedding_cache_info() == {
        "hits": 1,
        "misses": 3,
        "evictions": 1,
        "current_size": 2,
        "capacity": 2,
    }
    embeddings.hashing_embedding("second")
    assert embeddings.embedding_cache_info()["misses"] == 4

    monkeypatch.setenv("AINEWS_STORY_EMBEDDING_CACHE_SIZE", "1")
    assert embeddings.embedding_cache_info()["current_size"] == 1


def test_hash_embedding_cache_can_be_disabled_and_invalid_capacity_falls_back(
    monkeypatch,
):
    monkeypatch.setenv("AINEWS_STORY_EMBEDDING_CACHE_SIZE", "0")
    first = embeddings.hashing_embedding("zero capacity")
    second = embeddings.hashing_embedding("zero capacity")
    assert first == second
    assert embeddings.embedding_cache_info() == {
        "hits": 0,
        "misses": 2,
        "evictions": 0,
        "current_size": 0,
        "capacity": 0,
    }

    monkeypatch.setenv("AINEWS_STORY_EMBEDDING_CACHE_SIZE", "invalid")
    embeddings.hashing_embedding("fallback capacity")
    info = embeddings.embedding_cache_info()
    assert info["capacity"] == embeddings._DEFAULT_CACHE_CAPACITY
    assert info["current_size"] == 1


def test_concurrent_hash_embedding_calls_keep_vectors_and_cache_consistent(
    monkeypatch,
):
    monkeypatch.setenv("AINEWS_STORY_EMBEDDING_CACHE_SIZE", "16")
    texts = [f"article {index % 5}" for index in range(200)]
    with ThreadPoolExecutor(max_workers=8) as executor:
        vectors = list(executor.map(embeddings.hashing_embedding, texts))

    by_text: dict[str, list[float]] = {}
    for text, vector in zip(texts, vectors):
        if text in by_text:
            assert vector == by_text[text]
        else:
            by_text[text] = vector
    info = embeddings.embedding_cache_info()
    assert info["current_size"] == 5
    assert info["hits"] + info["misses"] == len(texts)
