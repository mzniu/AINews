"""Compare TikHub WeChat Channels endpoints for downloadable video URL size."""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Any

import requests

from services.wechat_channels_download.settings import get_tikhub_base_url
from src.utils.config import Config
from src.utils.paths import load_runtime_dotenv

SHARE_URL = "https://weixin.qq.com/sph/Aahlx5sYqS"
TIMEOUT = 90


@dataclass
class UrlCandidate:
    source: str
    url: str
    meta_file_size: int | None
    head_length: int | None
    head_status: int | None
    decode_key: str | None
    note: str = ""


def _api_key() -> str:
    load_runtime_dotenv()
    key = (os.getenv("TIKHUB_API_KEY") or "").strip()
    if not key:
        print("TIKHUB_API_KEY missing", file=sys.stderr)
        sys.exit(1)
    return key


def _headers(key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _post(key: str, path: str, body: dict[str, Any]) -> dict[str, Any]:
    url = f"{get_tikhub_base_url()}{path}"
    resp = requests.post(url, headers=_headers(key), json=body, timeout=TIMEOUT)
    try:
        payload = resp.json()
    except ValueError:
        return {"_http_status": resp.status_code, "_text": resp.text[:500]}
    payload["_http_status"] = resp.status_code
    return payload


def _get(key: str, path: str, params: dict[str, Any]) -> dict[str, Any]:
    url = f"{get_tikhub_base_url()}{path}"
    resp = requests.get(url, headers=_headers(key), params=params, timeout=TIMEOUT)
    try:
        payload = resp.json()
    except ValueError:
        return {"_http_status": resp.status_code, "_text": resp.text[:500]}
    payload["_http_status"] = resp.status_code
    return payload


def _pick_int(*values: Any) -> int | None:
    for value in values:
        if value is None:
            continue
        try:
            return int(value)
        except (TypeError, ValueError):
            continue
    return None


def _build_full_url(media: dict[str, Any]) -> str:
    full = (media.get("full_url") or media.get("fullUrl") or "").strip()
    if full:
        return full
    base = (media.get("url") or "").strip()
    token = (media.get("url_token") or media.get("urlToken") or "").strip()
    if base and token:
        if token.startswith("&") or token.startswith("?"):
            return f"{base}{token}"
        return f"{base}&{token.lstrip('&')}"
    return base


def _head_length(url: str) -> tuple[int | None, int | None]:
    if not url:
        return None, None
    headers = {
        "User-Agent": Config.USER_AGENT,
        "Referer": "https://channels.weixin.qq.com/",
    }
    try:
        resp = requests.head(url, headers=headers, timeout=30, allow_redirects=True)
        cl = resp.headers.get("content-length")
        return resp.status_code, int(cl) if cl and cl.isdigit() else None
    except requests.RequestException:
        return None, None


def _probe(source: str, url: str, meta_size: int | None, decode_key: str | None, note: str = "") -> UrlCandidate:
    status, length = _head_length(url)
    return UrlCandidate(source, url[:120] + ("..." if len(url) > 120 else ""), meta_size, length, status, decode_key, note)


def extract_from_media(source: str, media: dict[str, Any]) -> list[UrlCandidate]:
    out: list[UrlCandidate] = []
    if not media:
        return out
    meta_size = _pick_int(media.get("file_size"), media.get("fileSize"), media.get("full_file_size"), media.get("fullFileSize"))
    dk = str(media.get("decode_key") or media.get("decodeKey") or "").strip() or None
    full = _build_full_url(media)
    if full:
        out.append(_probe(f"{source}:full_url", full, meta_size, dk))
    base = (media.get("url") or "").strip()
    if base and base != full:
        out.append(_probe(f"{source}:url_only", base, meta_size, dk, "no token"))

    specs = media.get("spec") or media.get("specs") or []
    if isinstance(specs, list):
        for idx, spec in enumerate(specs[:3]):
            if not isinstance(spec, dict):
                continue
            for key in ("url", "full_url", "download_url"):
                u = (spec.get(key) or "").strip()
                if u:
                    out.append(_probe(f"{source}:spec[{idx}].{key}", u, meta_size, dk))
    return out


def test_fetch_video_detail(key: str, **kwargs: Any) -> tuple[dict[str, Any], list[UrlCandidate]]:
    body = {**kwargs}
    payload = _post(key, "/api/v1/wechat_channels/v2/fetch_video_detail", body)
    candidates: list[UrlCandidate] = []
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}

    if kwargs.get("raw") is False and isinstance(data.get("media"), dict):
        candidates.extend(extract_from_media("v2/detail raw=false", data["media"]))

    if kwargs.get("raw") is True:
        objects = data.get("objects")
        if isinstance(objects, list) and objects:
            obj = objects[0] if isinstance(objects[0], dict) else {}
            desc = obj.get("objectDesc") or obj.get("object_desc") or {}
            media_list = desc.get("media") or []
            if media_list and isinstance(media_list[0], dict):
                candidates.extend(extract_from_media("v2/detail raw=true", media_list[0]))
        elif data.get("object_desc"):
            ml = (data.get("object_desc") or {}).get("media") or []
            if ml and isinstance(ml[0], dict):
                candidates.extend(extract_from_media("v2/detail raw=true nested", ml[0]))

    return payload, candidates


def test_fetch_search(key: str, keyword: str) -> tuple[dict[str, Any], list[UrlCandidate]]:
    # GET per tikhub wechat search v2
    payload = _get(
        key,
        "/api/v1/wechat_search/v2/fetch_search",
        {"keyword": keyword, "offset": 0, "search_type": 0},
    )
    candidates: list[UrlCandidate] = []
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    items = data.get("items") or data.get("list") or data.get("results") or []
    if not isinstance(items, list):
        return payload, candidates

    for idx, item in enumerate(items[:8]):
        if not isinstance(item, dict):
            continue
        export_id = (item.get("export_id") or item.get("exportId") or "").strip()
        nonce = str(item.get("object_nonce_id") or item.get("feedNonceId") or item.get("nonce_id") or "").strip()
        if export_id:
            detail, cands = test_fetch_video_detail(
                key,
                export_id=export_id,
                object_nonce_id=nonce or None,
                raw=False,
            )
            for c in cands:
                c.source = f"search→detail[{idx}] " + c.source
            candidates.extend(cands)
    return payload, candidates


def main() -> None:
    key = _api_key()
    all_candidates: list[UrlCandidate] = []
    meta: dict[str, Any] = {}

    p1, c1 = test_fetch_video_detail(key, share_url=SHARE_URL, raw=False)
    meta["detail_share_raw_false"] = {
        "http": p1.get("_http_status"),
        "code": p1.get("code"),
        "message": p1.get("message_zh") or p1.get("message"),
    }
    all_candidates.extend(c1)

    p2, c2 = test_fetch_video_detail(key, share_url=SHARE_URL, raw=True)
    meta["detail_share_raw_true"] = {"http": p2.get("_http_status"), "code": p2.get("code")}
    all_candidates.extend(c2)

    object_id = None
    object_nonce_id = None
    data1 = p1.get("data") if isinstance(p1.get("data"), dict) else {}
    if isinstance(data1.get("media"), dict):
        pass
    object_id = _pick_int(data1.get("id"), data1.get("object_id"))
    object_nonce_id = (data1.get("object_nonce_id") or data1.get("objectNonceId") or "")
    if isinstance(object_nonce_id, str):
        object_nonce_id = object_nonce_id.strip() or None
    else:
        object_nonce_id = str(object_nonce_id) if object_nonce_id else None

    if not object_id:
        data2 = p2.get("data") if isinstance(p2.get("data"), dict) else {}
        object_id = _pick_int(data2.get("id"), data2.get("object_id"))
        if isinstance(data2.get("objects"), list) and data2["objects"]:
            o = data2["objects"][0]
            if isinstance(o, dict):
                object_id = object_id or _pick_int(o.get("id"))
                object_nonce_id = object_nonce_id or (o.get("objectNonceId") or o.get("object_nonce_id"))

    if object_id:
        p3, c3 = test_fetch_video_detail(
            key,
            object_id=str(object_id),
            object_nonce_id=object_nonce_id,
            raw=False,
        )
        meta["detail_object_id"] = {"http": p3.get("_http_status"), "code": p3.get("code"), "object_id": object_id}
        all_candidates.extend(c3)

        p4, c4 = test_fetch_video_detail(
            key,
            object_id=str(object_id),
            object_nonce_id=object_nonce_id,
            raw=True,
        )
        meta["detail_object_id_raw"] = {"http": p4.get("_http_status"), "code": p4.get("code")}
        all_candidates.extend(c4)

    # Search with keyword from title if available
    title = ""
    if isinstance(data1.get("media"), dict):
        title = (data1.get("title") or data1.get("description") or "")[:40]
    if not title:
        title = "Alexandr Wang"
    ps, cs = test_fetch_search(key, title.split("#")[0].strip() or "Alexandr Wang")
    meta["search"] = {"http": ps.get("_http_status"), "code": ps.get("code"), "keyword": title[:40]}
    all_candidates.extend(cs)

    # Dedupe by full url prefix
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for cand in all_candidates:
        key_url = cand.url
        if key_url in seen:
            continue
        seen.add(key_url)
        rows.append(
            {
                "source": cand.source,
                "meta_file_size": cand.meta_file_size,
                "head_status": cand.head_status,
                "head_content_length": cand.head_length,
                "size_match": cand.meta_file_size == cand.head_length if cand.meta_file_size and cand.head_length else None,
                "decode_key": cand.decode_key,
                "note": cand.note,
                "url_preview": cand.url,
            }
        )

    report = {
        "share_url": SHARE_URL,
        "object_id": object_id,
        "object_nonce_id": object_nonce_id,
        "requests": meta,
        "url_candidates": rows,
        "best_by_length": max(
            (r for r in rows if r.get("head_content_length")),
            key=lambda r: r["head_content_length"],
            default=None,
        ),
    }
    out_path = os.path.join(os.path.dirname(__file__), "..", "data", "tikhub_wechat_url_test_report.json")
    out_path = os.path.abspath(out_path)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("\nReport saved:", out_path)


if __name__ == "__main__":
    main()
