"""Link a newly downloaded article image to an existing file."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from services.ingestion.image_fingerprint import file_sha256, hamming_distance
from src.utils.paths import get_data_dir, path_relative_to_data


@dataclass(frozen=True)
class ImageCandidate:
    image_id: str | None
    article_id: str
    original_url: str
    local_path: str
    content_sha256: str
    image_dhash: str | None
    linked_image_id: str | None


def _rank(candidate: ImageCandidate) -> tuple:
    owns_file = 0 if not candidate.linked_image_id else 1
    normalized = candidate.local_path.replace("\\", "/")
    in_store = 0 if "image-store/" in normalized else 1
    identity = candidate.image_id if candidate.image_id is not None else "\uffff"
    return (owns_file, in_store, identity)


def choose_content_match(
    candidates: list[ImageCandidate],
    *,
    sha256: str,
    dhash: str | None,
    max_distance: int,
) -> ImageCandidate | None:
    sha_hits = [item for item in candidates if item.content_sha256 == sha256]
    if sha_hits:
        return min(sha_hits, key=_rank)
    if not dhash:
        return None
    near = [
        item
        for item in candidates
        if item.image_dhash and hamming_distance(item.image_dhash, dhash) <= max_distance
    ]
    if not near:
        return None
    return min(near, key=_rank)


def promote_file_to_content_store(source: Path) -> str | None:
    sha = file_sha256(source)
    if not sha or not source.is_file():
        return None
    ext = source.suffix.lower() or ".img"
    dest_dir = get_data_dir() / "image-store" / sha[:2]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{sha}{ext}"
    if dest.is_file():
        if file_sha256(dest) == sha:
            return path_relative_to_data(dest)
        return None
    temporary = dest.with_name(dest.name + ".part")
    try:
        shutil.copyfile(source, temporary)
        if file_sha256(temporary) != sha:
            temporary.unlink(missing_ok=True)
            return None
        temporary.replace(dest)
    except OSError:
        temporary.unlink(missing_ok=True)
        return None
    return path_relative_to_data(dest)
