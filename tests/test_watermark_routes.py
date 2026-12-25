from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from api.routes.watermark_routes import router


def test_manual_remove_watermark_smoke(tmp_path, monkeypatch):
    src = tmp_path / "manual.jpg"
    Image.new("RGB", (40, 40), (9, 9, 9)).save(src)

    class MockLama:
        def __call__(self, image, mask):
            return image.copy()

    monkeypatch.setattr("services.watermark_inpaint.get_lama_model", lambda: MockLama())
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    response = client.post(
        "/api/remove-watermark",
        json={
            "image_path": str(src).replace("\\", "/"),
            "regions": [{"x": 2, "y": 2, "width": 8, "height": 8}],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["regions_count"] == 1


def test_remove_watermark_refuses_mock_lama(tmp_path, monkeypatch):
    src = tmp_path / "manual.jpg"
    Image.new("RGB", (40, 40), (9, 9, 9)).save(src)
    from services.watermark_inpaint import _make_mock_lama

    monkeypatch.setattr("services.watermark_inpaint.get_lama_model", _make_mock_lama)
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    response = client.post(
        "/api/remove-watermark",
        json={
            "image_path": str(src).replace("\\", "/"),
            "regions": [{"x": 2, "y": 2, "width": 8, "height": 8}],
        },
    )
    body = response.json()
    assert body["success"] is False
    assert body["code"] == "lama_unavailable"


def test_detect_watermark_resolves_data_dir(tmp_path, monkeypatch):
    import cv2
    import numpy as np

    monkeypatch.setenv("AINEWS_DATA_DIR", str(tmp_path))
    from src.utils.paths import get_data_dir

    get_data_dir.cache_clear()
    src = tmp_path / "ingested" / "plain.jpg"
    src.parent.mkdir(parents=True)
    cv2.imwrite(str(src), np.full((400, 500, 3), 180, dtype=np.uint8))

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    response = client.post(
        "/api/detect-watermark",
        json={"image_path": "data/ingested/plain.jpg", "force_corner": True, "corners": "bottom-right"},
    )
    body = response.json()
    assert body["success"] is True
    assert len(body["regions"]) >= 1


def test_install_watermark_runtime_route(monkeypatch):
    monkeypatch.setattr(
        "services.watermark_runtime.install_watermark_runtime",
        lambda: {"success": True, "message": "ready"},
    )
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    response = client.post("/api/watermark-runtime/install")
    body = response.json()
    assert response.status_code == 200
    assert body["success"] is True


def test_detect_watermark_force_corner_on_plain(tmp_path):
    import cv2
    import numpy as np

    src = tmp_path / "plain.jpg"
    img = np.full((400, 500, 3), 180, dtype=np.uint8)
    cv2.imwrite(str(src), img)

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    response = client.post(
        "/api/detect-watermark",
        json={
            "image_path": str(src).replace("\\", "/"),
            "force_corner": True,
            "corners": "bottom-right",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert len(body["regions"]) >= 1
