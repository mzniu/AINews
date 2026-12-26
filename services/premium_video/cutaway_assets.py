"""Private, normalized inserts for a single video draft."""
from __future__ import annotations

import math
import re
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps

from src.utils import paths
from src.utils.ffmpeg_bin import resolve_ffmpeg_exe
from services.viral_ref.ffprobe_util import FfprobeError, probe_video

MAX_BYTES = 200 * 1024 * 1024
MAX_SECONDS = 180
_IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
_VIDEO_FORMATS = {".mp4": "mov", ".mov": "mov", ".webm": "matroska"}


def asset_path(job_id: str, asset: dict) -> Path:
    """Resolve only app-generated names. Neither the upload name nor a plan supplies a path."""
    key = asset.get("id") or ""
    if not re.fullmatch(r"[a-f0-9]{32}", key) or not re.fullmatch(r"[a-zA-Z0-9_-]+", job_id):
        raise ValueError("素材编号无效")
    suffix = {"video": ".mp4", "image": ".png"}.get(asset.get("kind"))
    if not suffix:
        raise ValueError("素材类型无效")
    root = (paths.get_data_dir() / "premium-videos").resolve()
    path = root / job_id / "cutaways" / (key + suffix)
    if path.resolve() != path:
        raise ValueError("素材目录无效")
    return path


def _image(source: Path, output: Path, suffix: str) -> dict:
    try:
        with Image.open(source, formats=[_IMAGE_FORMATS[suffix]]) as image:
            if image.width * image.height > 32_000_000 or getattr(image, "is_animated", False):
                raise ValueError("请选择 3200 万像素以内的静态图片")
            image = ImageOps.exif_transpose(image).convert("RGBA")
            image.thumbnail((3840, 3840), Image.Resampling.LANCZOS)
            image.info.clear()
            image.save(output, "PNG")
            return {"width": image.width, "height": image.height}
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取图片，请确认文件格式和内容") from exc


def _video(source: Path, output: Path, suffix: str) -> dict:
    # Force a local container demuxer. Do not interpret uploads as playlists or URLs.
    try:
        subprocess.run([
            resolve_ffmpeg_exe(), "-nostdin", "-v", "error", "-xerror",
            "-protocol_whitelist", "file", "-f", _VIDEO_FORMATS[suffix], "-i", str(source),
            "-map", "0:V:0", "-an", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1",
            "-vf", "scale=w='min(1920,iw)':h='min(1920,ih)':force_original_aspect_ratio=decrease:"
                   "force_divisible_by=2,setsar=1,fps=24",
            "-t", str(MAX_SECONDS + 1), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output),
        ], check=True, capture_output=True, timeout=300)
        meta = probe_video(str(output))
    except (OSError, subprocess.SubprocessError, FfprobeError) as exc:
        raise ValueError("录屏转码失败，请检查视频内容和本机 FFmpeg") from exc
    seconds = meta["duration_sec"]
    if not meta["width"] or not meta["height"] or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("视频中没有可用画面")
    if seconds > MAX_SECONDS:
        raise ValueError(f"请选择 {MAX_SECONDS} 秒以内的视频")
    return {key: meta[key] for key in ("width", "height", "duration_sec")}


def import_asset(job_id: str, filename: str, stream: BinaryIO) -> dict:
    name = Path(filename.replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    if suffix not in _IMAGE_FORMATS and suffix not in _VIDEO_FORMATS:
        raise ValueError("支持 PNG、JPG、WebP 图片和 MP4、MOV、WebM 视频")
    asset = {"id": uuid.uuid4().hex, "name": name[:180],
             "kind": "image" if suffix in _IMAGE_FORMATS else "video"}
    dest = asset_path(job_id, asset)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        raw = Path(folder) / ("input" + suffix)
        size = 0
        with raw.open("wb") as output:
            while chunk := stream.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("单个文件不能超过 200 MB")
                output.write(chunk)
        if not size:
            raise ValueError("文件为空")
        result = Path(folder) / dest.name
        process = _image if asset["kind"] == "image" else _video
        asset.update(process(raw, result, suffix))
        result.replace(dest)
    return asset
