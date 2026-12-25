"""Library image search for the premium director."""
from __future__ import annotations

import pytest

from services.ingestion.image_search.index import ImageSearchHit
from services.premium_video.image_library import find_library_images, search_and_attach


class _Eval:
    source_type = "article_image"
    source_id = "img1"
    content_description = "展位上只有一张空桌子，牌子写着 OpenAI。"
    caption = ""
    relevance_score = 0.91
    relevance_grade = "A"


class _Image:
    id = "img1"
    article_id = "art1"
    local_path = "data/booth.png"
    content_sha256 = "abc"


class _MissingFile:
    id = "img2"
    article_id = "art2"
    local_path = "data/gone.png"
    content_sha256 = "def"


class _Session:
    def get(self, model, key):
        if key == "ev1":
            return _Eval()
        if key == "ev2":
            row = _Eval()
            row.source_id = "img2"
            return row
        if key == "img1":
            return _Image()
        if key == "img2":
            return _MissingFile()
        return None


def test_search_attaches_a_hit_the_plan_can_use(monkeypatch):
    monkeypatch.setattr(
        "services.premium_video.image_library.find_library_images",
        lambda *_args, **_kwargs: [{
            "image_id": "img1",
            "article_id": "art1",
            "description": "展位上只有一张空桌子",
            "score": 0.91,
            "grade": "A",
            "article_title": "财富新闻",
        }],
    )
    pack = {"images": [{"id": "already", "description": "旧图"}]}
    hits, note = search_and_attach(_Session(), pack, "展位空桌")
    assert hits[0]["image_id"] == "img1"
    assert [row["id"] for row in pack["images"]] == ["already", "img1"]
    assert "检索到 1 张" in note

    again, _note = search_and_attach(_Session(), pack, "展位空桌")
    assert [row["id"] for row in pack["images"]] == ["already", "img1"]
    assert again[0]["image_id"] == "img1"


def test_empty_query_is_rejected():
    with pytest.raises(ValueError):
        find_library_images(_Session(), "  ")


def test_find_keeps_only_renderable_article_images(monkeypatch):
    from services.ingestion import embedding_service, render_image_utils
    from services.ingestion.image_search import capability, index

    monkeypatch.setattr(capability, "get_image_search_capability", lambda: "pgvector")
    monkeypatch.setattr(embedding_service, "embed_query", lambda _text: [0.1, 0.2])

    def knn(_session, _vector, **kwargs):
        if kwargs.get("grade") != "A":
            return []
        return [
            ImageSearchHit("ev2", 0.1, 0.5, "缺文件"),
            ImageSearchHit("ev1", 0.2, 0.91, "财富新闻"),
        ]

    monkeypatch.setattr(index, "knn_image_evaluations", knn)
    monkeypatch.setattr(
        render_image_utils,
        "is_renderable_local_image",
        lambda path: "booth" in str(path),
    )

    hits = find_library_images(_Session(), "展位空桌", limit=8)
    assert [row["image_id"] for row in hits] == ["img1"]
    assert "空桌子" in hits[0]["description"]
