def test_cover_path_is_kept_and_skips_picker(monkeypatch):
    from services.ingestion.media_pipeline import resolve_cover_source
    from services.ingestion.media_pipeline_trigger import load_media_pipeline_config

    monkeypatch.setattr(
        "services.ingestion.media_pipeline.pick_best_cover_image",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("picker called")),
    )
    cfg = load_media_pipeline_config({"cover_image_path": "covers/picked.png", "generate_content": False})
    assert cfg["cover_image_path"] == "covers/picked.png"
    assert cfg["generate_content"] is False
    assert resolve_cover_source(None, "article", cfg) == {"local_path": "covers/picked.png"}


def test_missing_cover_path_uses_picker(monkeypatch):
    from services.ingestion.media_pipeline import resolve_cover_source

    monkeypatch.setattr(
        "services.ingestion.media_pipeline.pick_best_cover_image",
        lambda session, article_id: {"local_path": "auto.png"},
    )
    assert resolve_cover_source(object(), "a", {})["local_path"] == "auto.png"
