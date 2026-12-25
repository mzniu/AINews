"""Link a newly downloaded article image to an existing file."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from services.ingestion.image_fingerprint import file_sha256, hamming_distance, image_dhash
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


def _candidate_from_row(row) -> ImageCandidate:
    return ImageCandidate(
        image_id=row.id,
        article_id=row.article_id,
        original_url=row.original_url,
        local_path=row.local_path,
        content_sha256=row.content_sha256,
        image_dhash=row.image_dhash,
        linked_image_id=row.linked_image_id,
    )


def _first_existing(rows) -> ImageCandidate | None:
    from src.utils.paths import resolve_local_asset_path

    viable = [
        _candidate_from_row(row)
        for row in rows
        if row.local_path and row.content_sha256
    ]
    for item in sorted(viable, key=_rank):
        path = resolve_local_asset_path(item.local_path)
        if path is not None and path.is_file():
            return item
    return None


def _first_existing_candidates(candidates: list[ImageCandidate]) -> ImageCandidate | None:
    from src.utils.paths import resolve_local_asset_path

    for item in sorted(candidates, key=_rank):
        path = resolve_local_asset_path(item.local_path)
        if path is not None and path.is_file():
            return item
    return None


def load_near_dhash_index(session) -> list[ImageCandidate]:
    """Load passed near-duplicate fingerprints once for a crawl task."""
    from src.db.models.ingestion import ArticleImage

    rows = (
        session.query(ArticleImage)
        .filter(
            ArticleImage.download_status == "ok",
            ArticleImage.local_path.isnot(None),
            ArticleImage.screen_status == "passed",
            ArticleImage.content_sha256.isnot(None),
            ArticleImage.image_dhash.isnot(None),
        )
        .all()
    )
    return [_candidate_from_row(row) for row in rows]


def find_reusable_match(
    session,
    *,
    sha256: str,
    dhash: str | None,
    max_distance: int,
    near_index: list[ImageCandidate] | None = None,
) -> ImageCandidate | None:
    """Exact hash uses the sha256 index. Near-duplicates use the preloaded list when given."""
    from src.db.models.ingestion import ArticleImage

    passed = (
        ArticleImage.download_status == "ok",
        ArticleImage.local_path.isnot(None),
        ArticleImage.screen_status == "passed",
        ArticleImage.content_sha256.isnot(None),
    )
    sha_rows = (
        session.query(ArticleImage)
        .filter(*passed, ArticleImage.content_sha256 == sha256)
        .all()
    )
    sha_match = _first_existing(sha_rows)
    if sha_match is not None:
        return sha_match
    if not dhash:
        return None
    if near_index is not None:
        near = [
            item
            for item in near_index
            if item.image_dhash and hamming_distance(item.image_dhash, dhash) <= max_distance
        ]
        return _first_existing_candidates(near)
    dhash_rows = (
        session.query(ArticleImage)
        .filter(*passed, ArticleImage.image_dhash.isnot(None))
        .all()
    )
    near_rows = [
        row
        for row in dhash_rows
        if row.image_dhash and hamming_distance(row.image_dhash, dhash) <= max_distance
    ]
    return _first_existing(near_rows)


def _stored_path_keys(local_path: str | None) -> list[str]:
    raw = str(local_path or "").strip()
    if not raw:
        return []
    norm = raw.replace("\\", "/")
    keys = {raw, norm}
    if norm.startswith("/"):
        keys.add(norm[1:])
    else:
        keys.add("/" + norm)
    return [key for key in keys if key]


def retarget_rows_to_store(
    session,
    old_local_path: str,
    store_path: str,
    sha256: str,
    dhash: str | None,
) -> None:
    """Point rows that share this hash or stored path at the content-store file."""
    from sqlalchemy import or_

    from src.db.models.ingestion import ArticleImage

    filters = []
    if sha256:
        filters.append(ArticleImage.content_sha256 == sha256)
    keys = _stored_path_keys(old_local_path)
    if keys:
        filters.append(ArticleImage.local_path.in_(keys))
    if not filters:
        return
    rows = session.query(ArticleImage).filter(or_(*filters)).all()
    for row in rows:
        row.local_path = store_path
        row.content_sha256 = sha256
        if dhash:
            row.image_dhash = dhash


def _delete_new_file(local_path: str | None) -> None:
    from src.utils.paths import resolve_local_asset_path

    path = resolve_local_asset_path(local_path) if local_path else None
    if path is not None and path.is_file():
        try:
            path.unlink()
        except OSError:
            pass


_SHA_MISS = object()


def _promote_linked_duplicate(session, match: ImageCandidate, local_path: str | None) -> dict | None:
    """Move the canonical file into the content store and drop the new copy."""
    from services.ingestion.image_intake import probe_local_image
    from src.utils.paths import resolve_local_asset_path

    source = resolve_local_asset_path(match.local_path)
    store_path = promote_file_to_content_store(source) if source is not None else None
    if store_path is None:
        return None
    store_file = resolve_local_asset_path(store_path)
    canonical_sha = (file_sha256(store_file) if store_file is not None else None) or match.content_sha256
    canonical_dhash = (image_dhash(store_file) if store_file is not None else None) or match.image_dhash
    retarget_rows_to_store(session, match.local_path, store_path, canonical_sha, canonical_dhash)
    _delete_new_file(local_path)
    width, height, nbytes = probe_local_image(store_file)
    return {
        "width": width if width > 0 else None,
        "height": height if height > 0 else None,
        "byte_size": nbytes if nbytes > 0 else None,
        "screen_status": "passed",
        "screen_reason": "linked_duplicate",
        "download_status": "ok",
        "local_path": store_path,
        "content_sha256": canonical_sha,
        "image_dhash": canonical_dhash,
        "linked_image_id": match.image_id,
    }


def _link_exact_sha(
    session,
    *,
    article_id: str,
    local_path: str,
    sha: str,
    batch: list[ImageCandidate],
    max_distance: int,
):
    """Indexed content_sha256 lookup. Returns _SHA_MISS when the bytes are new."""
    if _matches_batch(
        batch,
        article_id=article_id,
        sha256=sha,
        dhash=None,
        max_distance=max_distance,
    ):
        _delete_new_file(local_path)
        return None
    match = find_reusable_match(
        session,
        sha256=sha,
        dhash=None,
        max_distance=max_distance,
        near_index=(),
    )
    if match is None:
        return _SHA_MISS
    if match.article_id == article_id:
        _delete_new_file(local_path)
        return None
    linked = _promote_linked_duplicate(session, match, local_path)
    if linked is None:
        return _SHA_MISS
    return linked


def _matches_batch(
    batch: list[ImageCandidate],
    *,
    article_id: str,
    sha256: str,
    dhash: str | None,
    max_distance: int,
) -> bool:
    for item in batch:
        if item.article_id != article_id:
            continue
        if item.content_sha256 == sha256:
            return True
        if dhash and item.image_dhash and hamming_distance(item.image_dhash, dhash) <= max_distance:
            return True
    return False


def settle_downloaded_image(
    session,
    *,
    article_id: str,
    original_url: str,
    local_path: str | None,
    sha256: str | None,
    download_status: str,
    batch: list[ImageCandidate],
    config: dict | None = None,
    near_index: list[ImageCandidate] | None = None,
    exact_only: bool = False,
) -> dict | None:
    from services.ingestion.image_intake import (
        load_image_intake_config,
        process_post_download_intake,
    )
    from src.utils.paths import resolve_local_asset_path

    if download_status != "ok" or not local_path:
        return {}
    path = resolve_local_asset_path(local_path)
    sha = sha256 or (file_sha256(path) if path is not None else None)
    settings = load_image_intake_config(config)
    if exact_only:
        near_index = ()
    if exact_only and settings["dedupe_enabled"] and sha:
        linked = _link_exact_sha(
            session,
            article_id=article_id,
            local_path=local_path,
            sha=sha,
            batch=batch,
            max_distance=settings["dhash_max_distance"],
        )
        if linked is not _SHA_MISS:
            return linked
    fields = process_post_download_intake(
        original_url=original_url,
        download_status=download_status,
        local_path=local_path,
        config=config,
    )
    if fields.get("screen_status") != "passed":
        return fields

    path = resolve_local_asset_path(local_path)
    sha = sha256 or (file_sha256(path) if path is not None else None)
    dhash = image_dhash(path) if path is not None else None
    settings = load_image_intake_config(config)
    if not settings["dedupe_enabled"]:
        fields["content_sha256"] = sha
        fields["image_dhash"] = dhash
        fields["linked_image_id"] = None
        return fields
    if sha and _matches_batch(
        batch,
        article_id=article_id,
        sha256=sha,
        dhash=dhash,
        max_distance=settings["dhash_max_distance"],
    ):
        _delete_new_file(local_path)
        return None

    match = None
    if sha:
        match = find_reusable_match(
            session,
            sha256=sha,
            dhash=dhash,
            max_distance=settings["dhash_max_distance"],
            near_index=near_index,
        )
    if match is not None and match.article_id == article_id:
        _delete_new_file(local_path)
        return None
    if match is not None:
        linked = _promote_linked_duplicate(session, match, local_path)
        if linked is None:
            fields["content_sha256"] = sha
            fields["image_dhash"] = dhash
            fields["linked_image_id"] = None
            return fields
        return linked

    fields["content_sha256"] = sha
    fields["image_dhash"] = dhash
    fields["linked_image_id"] = None
    return fields


def resolved_path_shared(session, local_path: str | None, *, exclude_id: str | None) -> bool:
    from src.db.models.ingestion import ArticleImage
    from src.utils.paths import resolve_local_asset_path

    target = resolve_local_asset_path(local_path) if local_path else None
    if target is None:
        return False
    target = target.resolve()
    rows = session.query(ArticleImage).filter(ArticleImage.local_path.isnot(None))
    if exclude_id:
        rows = rows.filter(ArticleImage.id != exclude_id)
    for row in rows:
        other = resolve_local_asset_path(row.local_path)
        if other is not None and other.resolve() == target:
            return True
    return False


def batch_has_same_url(url: str, batch: list[ImageCandidate]) -> bool:
    from services.ingestion.image_dedupe import normalize_image_url

    needle = normalize_image_url(url)
    if not needle:
        return False
    return any(normalize_image_url(item.original_url) == needle for item in batch)


def candidate_from_record(article_id: str, record: dict) -> ImageCandidate | None:
    sha = record.get("content_sha256")
    path = record.get("local_path")
    if record.get("screen_status") != "passed" or not sha or not path:
        return None
    return ImageCandidate(
        image_id=None,
        article_id=article_id,
        original_url=str(record.get("original_url") or ""),
        local_path=str(path),
        content_sha256=str(sha),
        image_dhash=record.get("image_dhash"),
        linked_image_id=record.get("linked_image_id"),
    )


def referenced_image_paths(
    session,
    *,
    exclude_article_id: str | None = None,
    path_prefix: str | None = None,
) -> set[Path]:
    from src.db.models.ingestion import ArticleImage
    from src.utils.paths import resolve_local_asset_path

    query = session.query(ArticleImage).filter(ArticleImage.local_path.isnot(None))
    if exclude_article_id:
        query = query.filter(ArticleImage.article_id != exclude_article_id)
    prefix = (path_prefix or "").replace("\\", "/").strip()
    if prefix:
        query = query.filter(ArticleImage.local_path.contains(prefix))
    found: set[Path] = set()
    for row in query:
        path = resolve_local_asset_path(row.local_path)
        if path is not None:
            found.add(path.resolve())
    return found


def unlink_unreferenced_files(images_dir: Path, referenced: set[Path]) -> None:
    if not images_dir.is_dir():
        return
    for path in images_dir.iterdir():
        if not path.is_file():
            continue
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in referenced:
            continue
        try:
            path.unlink()
        except OSError:
            pass


def backfill_image_hashes(session) -> dict:
    from sqlalchemy import or_

    from src.db.models.ingestion import ArticleImage
    from src.utils.paths import resolve_local_asset_path

    rows = (
        session.query(ArticleImage)
        .filter(
            ArticleImage.download_status == "ok",
            ArticleImage.local_path.isnot(None),
            or_(ArticleImage.screen_status.is_(None), ArticleImage.screen_status == "passed"),
            or_(ArticleImage.content_sha256.is_(None), ArticleImage.image_dhash.is_(None)),
        )
        .all()
    )
    updated = 0
    skipped_missing = 0
    sha_only = 0
    for row in rows:
        path = resolve_local_asset_path(row.local_path)
        sha = file_sha256(path) if path is not None and path.is_file() else None
        if not sha:
            skipped_missing += 1
            continue
        if not row.content_sha256:
            row.content_sha256 = sha
        dhash = image_dhash(path)
        if dhash and not row.image_dhash:
            row.image_dhash = dhash
        elif not dhash:
            sha_only += 1
        updated += 1
    session.commit()
    return {"updated": updated, "skipped_missing": skipped_missing, "sha_only": sha_only}
