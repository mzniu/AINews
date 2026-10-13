"""Detect QR codes in local images (OpenCV)."""
from __future__ import annotations

from pathlib import Path

from loguru import logger
from src.utils.paths import resolve_local_asset_path


def image_contains_qrcode(path: Path | str) -> bool:
    """Return True if OpenCV finds at least one QR code in the image."""
    file_path = path if isinstance(path, Path) else resolve_local_asset_path(str(path))
    if file_path is None or not file_path.is_file():
        return False
    try:
        import cv2
        import numpy as np
    except ImportError:
        logger.warning("opencv 未安装，跳过二维码检测")
        return False

    try:
        data = np.fromfile(str(file_path), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    except OSError:
        return False
    if image is None:
        return False

    detector = cv2.QRCodeDetector()
    try:
        decoded, points, _ = detector.detectAndDecode(image)
        if points is not None and len(points) > 0:
            return True
        if decoded:
            return True
        ok, _decoded_list, points_multi, _ = detector.detectAndDecodeMulti(image)
        if ok and points_multi is not None and len(points_multi) > 0:
            return True
    except Exception as exc:
        logger.debug(f"qrcode detect failed for {file_path}: {exc}")
    return False
