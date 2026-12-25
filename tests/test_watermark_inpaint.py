from PIL import Image

from services.watermark_inpaint import inpaint_regions


class _FakeLama:
    def __call__(self, image, mask):
        return image.copy()


def test_inpaint_writes_sidecar(tmp_path, monkeypatch):
    src = tmp_path / "shot.jpg"
    Image.new("RGB", (80, 80), (10, 20, 30)).save(src)
    monkeypatch.setattr("services.watermark_inpaint.get_lama_model", lambda: _FakeLama())
    out = inpaint_regions(
        src,
        [{"x": 4, "y": 4, "width": 10, "height": 10}],
        output_stem_suffix="_auto_clean",
        expand_px=8,
        allow_mock=False,
    )
    assert out.name == "shot_auto_clean.jpg"
    assert out.parent.name == "watermark_removed"
    assert src.is_file()
    assert out.is_file()


def test_get_lama_model_reuses_one_instance(monkeypatch):
    from services.watermark_inpaint import get_lama_model, reset_lama_model_cache

    reset_lama_model_cache()
    calls = {"n": 0}
    sentinel = object()

    def fake_load():
        calls["n"] += 1
        return sentinel

    monkeypatch.setattr("services.watermark_inpaint._load_lama_model", fake_load)
    try:
        assert get_lama_model() is sentinel
        assert get_lama_model() is sentinel
        assert calls["n"] == 1
    finally:
        reset_lama_model_cache()


def test_get_lama_model_does_not_cache_mock(monkeypatch):
    from services.watermark_inpaint import _make_mock_lama, get_lama_model, reset_lama_model_cache

    reset_lama_model_cache()
    calls = {"n": 0}

    def fake_load():
        calls["n"] += 1
        return _make_mock_lama()

    monkeypatch.setattr("services.watermark_inpaint._load_lama_model", fake_load)
    try:
        first = get_lama_model()
        second = get_lama_model()
        assert type(first).__name__ == "MockLamaModel"
        assert type(second).__name__ == "MockLamaModel"
        assert calls["n"] == 2
    finally:
        reset_lama_model_cache()


def test_get_lama_model_without_torch_returns_mock(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "torch":
            raise ModuleNotFoundError("No module named 'torch'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    from services.watermark_inpaint import get_lama_model, is_mock_lama

    assert is_mock_lama(get_lama_model())


def test_auto_path_rejects_mock(tmp_path, monkeypatch):
    src = tmp_path / "shot.jpg"
    Image.new("RGB", (40, 40), (1, 2, 3)).save(src)

    class MockLama:
        def __call__(self, image, mask):
            return image

    monkeypatch.setattr("services.watermark_inpaint.get_lama_model", lambda: MockLama())
    monkeypatch.setattr("services.watermark_inpaint.is_mock_lama", lambda _model: True)
    try:
        inpaint_regions(
            src,
            [{"x": 1, "y": 1, "width": 8, "height": 8}],
            output_stem_suffix="_auto_clean",
            allow_mock=False,
        )
    except RuntimeError as exc:
        assert "lama_unavailable" in str(exc)
    else:
        raise AssertionError("expected lama_unavailable")
    assert not (src.parent / "watermark_removed" / "shot_auto_clean.jpg").exists()
