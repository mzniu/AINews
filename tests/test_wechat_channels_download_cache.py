from __future__ import annotations

import json
import os

import pytest

from services.wechat_channels_download import service
from services.wechat_channels_download.errors import (
    KeystreamUnavailableError,
    WechatChannelsDecryptError,
)

DECRYPTED = b"\x00\x00\x00\x18ftypmp42-decrypted"
DETAIL = {
    "title": "sample clip",
    "media": {
        "full_url": "https://finder.video.qq.com/123/media.mp4?token=temporary",
        "decode_key": "temporary-decode-key",
        "cover_url": "https://mmvideo.qpic.cn/cover/1.jpg",
    },
}


def _patch_download(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "get_cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(service, "_download_media", lambda url, **kwargs: b"encrypted")
    monkeypatch.setattr(
        service,
        "decrypt_wechat_channels_video",
        lambda encrypted, decode_key: DECRYPTED,
    )


def test_atomic_cache_write_failure_leaves_no_usable_entry_or_temp_file(monkeypatch, tmp_path):
    _patch_download(monkeypatch, tmp_path)

    def fail_meta(path, meta):
        raise OSError("disk full")

    monkeypatch.setattr(service, "write_cache_meta", fail_meta)

    with pytest.raises(service.WechatChannelsDownloadError) as excinfo:
        service.prepare_download_for_detail(DETAIL, source_key="obs-atomic")
    assert excinfo.value.code == "cache_write_failed"
    cache_dir = tmp_path / "cache"
    assert list(cache_dir.glob("*.tmp")) == []
    assert list(cache_dir.glob("*.json")) == []
    assert service.cached_download_link_for_source("obs-atomic") is None


def test_cache_entry_with_mismatched_size_is_discarded(monkeypatch, tmp_path):
    _patch_download(monkeypatch, tmp_path)
    video_path, meta = service.prepare_download_for_detail(DETAIL, source_key="obs-size")
    meta_path = video_path.with_suffix(".json")
    corrupted = dict(meta)
    corrupted["file_size"] = len(DECRYPTED) + 10
    meta_path.write_text(json.dumps(corrupted), encoding="utf-8")

    assert service.cached_download_link_for_source("obs-size") is None
    assert not video_path.exists()
    assert not meta_path.exists()


def test_purge_expired_cache_files_removes_expired_entries_and_stale_temps(monkeypatch, tmp_path):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setattr(service, "get_cache_dir", lambda: cache_dir)
    now = 1_800_000_000
    expired_at = now - 86400 - 10

    def write_pair(name: str, cached_at: int) -> tuple[object, object]:
        video = cache_dir / f"{name}.mp4"
        video.write_bytes(b"x" * 4)
        meta = cache_dir / f"{name}.json"
        meta.write_text(json.dumps({"cached_at": cached_at, "file_size": 4}), encoding="utf-8")
        return video, meta

    expired_video, expired_meta = write_pair("a" * 24, expired_at)
    fresh_video, fresh_meta = write_pair("b" * 24, now - 60)
    orphan_meta = cache_dir / f"{'c' * 24}.json"
    orphan_meta.write_text(json.dumps({"cached_at": expired_at, "file_size": 4}), encoding="utf-8")
    stale_tmp = cache_dir / "stale.mp4.tmp"
    stale_tmp.write_bytes(b"partial")
    os.utime(stale_tmp, (now - 7200, now - 7200))
    fresh_tmp = cache_dir / "fresh.mp4.tmp"
    fresh_tmp.write_bytes(b"partial")
    os.utime(fresh_tmp, (now - 10, now - 10))

    removed = service.purge_expired_cache_files(now=now)

    assert not expired_video.exists() and not expired_meta.exists()
    assert fresh_video.exists() and fresh_meta.exists()
    assert not orphan_meta.exists()
    assert not stale_tmp.exists()
    assert fresh_tmp.exists()
    assert removed == 4


def test_cache_entry_with_malformed_metadata_is_discarded(monkeypatch, tmp_path):
    _patch_download(monkeypatch, tmp_path)
    video_path, meta = service.prepare_download_for_detail(DETAIL, source_key="obs-malformed")
    meta_path = video_path.with_suffix(".json")
    meta_path.write_text('{"cached_at": 1, "file_size": "not-a-number"}', encoding="utf-8")

    assert service.cached_download_link_for_source("obs-malformed") is None
    assert not video_path.exists()
    assert not meta_path.exists()


def test_cache_entry_with_non_utf8_metadata_is_ignored(monkeypatch, tmp_path):
    _patch_download(monkeypatch, tmp_path)
    video_path, _meta = service.prepare_download_for_detail(DETAIL, source_key="obs-binary-meta")
    video_path.with_suffix(".json").write_bytes(b"\xff\xfe\x00not-json")

    assert service.cached_download_link_for_source("obs-binary-meta") is None


def test_expired_source_cache_is_treated_as_miss(monkeypatch, tmp_path):
    _patch_download(monkeypatch, tmp_path)
    video_path, meta = service.prepare_download_for_detail(DETAIL, source_key="obs-expired")
    meta_path = video_path.with_suffix(".json")
    expired = dict(meta)
    expired["cached_at"] = 1000
    meta_path.write_text(json.dumps(expired), encoding="utf-8")

    assert service.cached_download_link_for_source("obs-expired") is None
    assert video_path.exists()


def test_purge_removes_expired_orphans_but_keeps_fresh_metadata(monkeypatch, tmp_path):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setattr(service, "get_cache_dir", lambda: cache_dir)
    now = 1_800_000_000

    expired_orphan_video = cache_dir / f"{'d' * 24}.mp4"
    expired_orphan_video.write_bytes(b"orphan")
    os.utime(expired_orphan_video, (now - 90000, now - 90000))
    fresh_orphan_meta = cache_dir / f"{'e' * 24}.json"
    fresh_orphan_meta.write_text(json.dumps({"cached_at": now - 60, "file_size": 4}), encoding="utf-8")

    removed = service.purge_expired_cache_files(now=now)

    assert not expired_orphan_video.exists()
    assert fresh_orphan_meta.exists()
    assert removed == 1


def test_write_cache_meta_failure_leaves_no_temp_file(tmp_path, monkeypatch):
    from services.wechat_channels_download import tokens

    meta_path = tmp_path / "abc.json"
    meta_path.write_text('{"cached_at": 1}', encoding="utf-8")

    def fail_replace(src, dst):
        raise OSError("cannot replace")

    monkeypatch.setattr(tokens.os, "replace", fail_replace)
    with pytest.raises(OSError):
        tokens.write_cache_meta(meta_path, {"cached_at": 2})
    assert meta_path.read_text(encoding="utf-8") == '{"cached_at": 1}'
    assert list(tmp_path.glob("*.tmp")) == []


def test_prepare_download_for_detail_classifies_errors(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "get_cache_dir", lambda: tmp_path / "cache")

    with pytest.raises(service.WechatChannelsDownloadError) as excinfo:
        service.prepare_download_for_detail(
            {"title": "x", "media": {"full_url": "https://evil.example/a.mp4", "decode_key": "k"}},
            source_key="obs-bad-host",
        )
    assert excinfo.value.code == "media_url_rejected"

    with pytest.raises(service.WechatChannelsDownloadError) as excinfo:
        service.prepare_download_for_detail({"title": "x"}, source_key="obs-bad-detail")
    assert excinfo.value.code == "invalid_detail"

    monkeypatch.setattr(service, "_download_media", lambda url, **kwargs: b"encrypted")

    def raise_keystream(encrypted, decode_key):
        raise KeystreamUnavailableError("本地解密组件不可用")

    monkeypatch.setattr(service, "decrypt_wechat_channels_video", raise_keystream)
    with pytest.raises(KeystreamUnavailableError) as excinfo:
        service.prepare_download_for_detail(DETAIL, source_key="obs-keystream")
    assert excinfo.value.code == "keystream_unavailable"

    def raise_decrypt(encrypted, decode_key):
        raise WechatChannelsDecryptError("视频解密失败")

    monkeypatch.setattr(service, "decrypt_wechat_channels_video", raise_decrypt)
    with pytest.raises(service.WechatChannelsDownloadError) as excinfo:
        service.prepare_download_for_detail(DETAIL, source_key="obs-decrypt")
    assert excinfo.value.code == "decrypt_failed"

    def raise_download(url, **kwargs):
        raise service.WechatChannelsDownloadError("下载视频失败（HTTP 502）")

    monkeypatch.setattr(service, "_download_media", raise_download)
    with pytest.raises(service.WechatChannelsDownloadError) as excinfo:
        service.prepare_download_for_detail(DETAIL, source_key="obs-download")
    assert excinfo.value.code == "download_failed"
