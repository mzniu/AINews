"""Extended TikHub endpoint probe for one share URL."""
from __future__ import annotations

import json
import os
import sys

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.utils.config import Config
from src.utils.paths import load_runtime_dotenv

load_runtime_dotenv()
KEY = os.environ["TIKHUB_API_KEY"]
BASE = os.getenv("TIKHUB_BASE_URL", "https://api.tikhub.io").rstrip("/")
SHARE = "https://weixin.qq.com/sph/Aahlx5sYqS"
H = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json", "Accept": "application/json"}


def post(path, body):
    r = requests.post(f"{BASE}{path}", headers=H, json=body, timeout=90)
    try:
        j = r.json()
    except ValueError:
        j = {"text": r.text[:300]}
    return r.status_code, j


def get(path, params=None):
    r = requests.get(f"{BASE}{path}", headers=H, params=params or {}, timeout=90)
    try:
        j = r.json()
    except ValueError:
        j = {"text": r.text[:300]}
    return r.status_code, j


def head_len(url):
    rr = requests.head(
        url,
        headers={"User-Agent": Config.USER_AGENT, "Referer": "https://channels.weixin.qq.com/"},
        timeout=30,
        allow_redirects=True,
    )
    cl = rr.headers.get("content-length")
    return rr.status_code, int(cl) if cl and cl.isdigit() else None


def main():
    out = {}

    st, j = post("/api/v1/wechat_channels/v2/fetch_video_detail", {"share_url": SHARE, "raw": False})
    out["detail_raw_false_code"] = j.get("code")
    data = j.get("data") or {}
    media = data.get("media") or {}
    out["title"] = (data.get("title") or "")[:100]
    out["object_id"] = data.get("id")
    out["object_nonce_id"] = data.get("object_nonce_id")
    out["username"] = data.get("username")
    full = media.get("full_url") or ""
    out["raw_false_full_url_len"] = len(full)
    if full:
        out["raw_false_head"] = head_len(full)

    st2, j2 = post("/api/v1/wechat_channels/v2/fetch_video_detail", {"share_url": SHARE, "raw": True})
    out["detail_raw_true_http"] = st2
    out["detail_raw_true_code"] = j2.get("code")
    d2 = j2.get("data") or {}
    out["raw_true_top_keys"] = list(d2.keys())[:25]
    # try multiple shapes
    media2 = None
    if isinstance(d2.get("media"), dict):
        media2 = d2["media"]
    elif isinstance(d2.get("object_desc"), dict):
        ml = d2["object_desc"].get("media") or []
        media2 = ml[0] if ml else None
    objs = d2.get("objects")
    if not media2 and isinstance(objs, list) and objs:
        desc = (objs[0] or {}).get("objectDesc") or (objs[0] or {}).get("object_desc") or {}
        ml = desc.get("media") or []
        media2 = ml[0] if ml else None
    if media2:
        out["raw_true_file_size"] = media2.get("fileSize") or media2.get("file_size")
        u = media2.get("url") or ""
        tok = media2.get("urlToken") or media2.get("url_token") or ""
        full2 = media2.get("full_url") or media2.get("fullUrl") or (u + tok if u else "")
        out["raw_true_full_len"] = len(full2)
        if full2:
            out["raw_true_head"] = head_len(full2)
        specs = media2.get("spec") or []
        out["raw_true_spec_count"] = len(specs)
        spec_urls = []
        for sp in specs[:6]:
            if not isinstance(sp, dict):
                continue
            for k in ("url", "full_url", "download_url"):
                if sp.get(k):
                    spec_urls.append(k)
        out["raw_true_spec_url_fields"] = spec_urls

    oid = str(out.get("object_id") or "")
    nonce = out.get("object_nonce_id")
    if oid:
        for label, body in [
            ("object_id_str", {"object_id": oid, "object_nonce_id": nonce, "raw": False}),
            ("object_id_int", {"object_id": int(oid), "object_nonce_id": nonce, "raw": False}),
            ("object_id_only", {"object_id": oid, "raw": False}),
        ]:
            st3, j3 = post("/api/v1/wechat_channels/v2/fetch_video_detail", body)
            out[f"detail_{label}"] = {"http": st3, "code": j3.get("code"), "detail": (j3.get("detail") or j3.get("message") or "")[:200]}

    # search: try POST
    for path, body in [
        ("/api/v1/wechat_search/v2/fetch_search", {"keyword": "Alexandr Wang 视频号", "offset": 0}),
        ("/api/v1/wechat_search/v2/fetch_search", {"keyword": "Alexandr Wang", "search_type": 1}),
    ]:
        st4, j4 = post(path, body)
        out[f"search_post_{body['keyword'][:20]}"] = {"http": st4, "code": j4.get("code"), "keys": list((j4.get("data") or {}).keys())[:10]}

    un = out.get("username")
    if un:
        st5, j5 = post("/api/v1/wechat_channels/v2/fetch_user_videos", {"username": un, "raw": False})
        out["user_videos"] = {"http": st5, "code": j5.get("code")}
        vids = (j5.get("data") or {}).get("videos") or []
        out["user_videos_count"] = len(vids) if isinstance(vids, list) else 0
        for v in vids[:5] if isinstance(vids, list) else []:
            if str(v.get("id")) == oid:
                m = v.get("media") or {}
                fu = m.get("full_url") or ""
                out["user_videos_matching_media"] = {
                    "full_url_len": len(fu),
                    "head": head_len(fu) if fu else None,
                    "meta_size": m.get("file_size"),
                }
                break

    # deprecated v1 GET if exists
    st6, j6 = get("/api/v1/wechat_channels/fetch_video_detail", {"share_url": SHARE})
    out["deprecated_get"] = {"http": st6, "code": j6.get("code"), "message": (j6.get("message") or j6.get("detail") or "")[:120]}

    # Range download test on best full_url
    if full:
        headers = {
            "User-Agent": Config.USER_AGENT,
            "Referer": "https://channels.weixin.qq.com/",
            "Range": "bytes=0-8895184",
        }
        rr = requests.get(full, headers=headers, timeout=60, stream=True)
        total = sum(len(c) for c in rr.iter_content(1024 * 512) if c)
        out["range_get"] = {
            "status": rr.status_code,
            "content_range": rr.headers.get("content-range"),
            "bytes_read": total,
        }

    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
