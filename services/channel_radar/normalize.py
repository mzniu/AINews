"""Normalize provider responses while deliberately dropping media URLs and secrets."""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from itertools import chain
from typing import Any
from urllib.parse import urlsplit, urlunsplit


def _first(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        value = row.get(key)
        if value is not None and value != "":
            return value
    return None


def _text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    if isinstance(value, dict):
        value = _first(value, "name", "nickname", "title", "text")
    # Search responses can wrap matched terms in markup such as <em class="highlight">.
    text = html.unescape(re.sub(r"<[^>]*>", " ", str(value)))
    text = " ".join(text.split()).strip()
    return text[:limit] or None


def _nested(row: dict[str, Any], *keys: str) -> dict[str, Any]:
    for key in keys:
        value = row.get(key)
        if isinstance(value, dict):
            return value
        if isinstance(value, str) and len(value) <= 100_000:
            try:
                decoded = json.loads(value)
            except (TypeError, ValueError):
                continue
            if isinstance(decoded, dict):
                return decoded
    return {}


def _datetime(value: Any) -> datetime | None:
    if isinstance(value, (int, float)):
        number = float(value)
        if number > 10_000_000_000:
            number /= 1000
        try:
            return datetime.fromtimestamp(number, tz=timezone.utc).replace(tzinfo=None)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        try:
            number = float(raw)
            if number > 10_000_000_000:
                number /= 1000
            return datetime.fromtimestamp(number, tz=timezone.utc).replace(tzinfo=None)
        except (TypeError, ValueError, OverflowError, OSError):
            return None
    if parsed.tzinfo is not None:
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _integer(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            stripped = value.strip().replace(",", "")
            if not stripped:
                return None
            try:
                return int(stripped)
            except ValueError:
                return int(float(stripped))
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def _canonical_channel_url(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 4096:
        return None
    try:
        parsed = urlsplit(value.strip())
        host = (parsed.hostname or "").lower()
    except ValueError:
        return None
    if parsed.scheme != "https" or host not in {"channels.weixin.qq.com", "weixin.qq.com"}:
        return None
    if parsed.username or parsed.password:
        return None
    if parsed.query or parsed.fragment:
        return None
    return urlunsplit(("https", host, parsed.path[:900], "", ""))[:1024]


def _tencent_image_url(value: Any) -> str | None:
    """Accept only HTTPS cover URLs served from Tencent image/CDN domains."""
    if isinstance(value, dict):
        image = value
        value = _first(image, "url", "src", "cover_url", "coverUrl")
        if value is None:
            urls = _first(image, "url_list", "urlList", "urls")
            value = urls[0] if isinstance(urls, list) and urls else None
    if isinstance(value, list):
        value = value[0] if value else None
    if not isinstance(value, str) or len(value) > 4096:
        return None
    try:
        parsed = urlsplit(value.strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        return None
    trusted = ("qpic.cn", "qlogo.cn", "qq.com")
    if parsed.scheme != "https" or port not in (None, 443) or not host or not any(
        host == suffix or host.endswith("." + suffix) for suffix in trusted
    ):
        return None
    if parsed.username or parsed.password:
        return None
    return urlunsplit(("https", parsed.netloc, parsed.path[:1800], parsed.query[:1800], ""))[:4096]


def video_topics(tags: list[str] | None, *texts: str | None) -> list[str]:
    """Keep the provider's order, then add unique hashtags from the copy."""
    result: dict[str, str] = {}
    hashtags = (
        match.group(1)
        for text in texts if isinstance(text, str)
        for match in re.finditer(r"[#＃]([\w·-]+)", text)
    )
    for tag in chain(tags if isinstance(tags, list) else [], hashtags):
        if not isinstance(tag, str):
            continue
        tag = tag.strip().strip("#＃").strip()
        if tag and len(tag) <= 80 and "://" not in tag:
            result.setdefault(tag.casefold(), tag)
            if len(result) == 32:
                break
    return list(result.values())


def _video_copy(item: dict[str, Any], obj: dict[str, Any]) -> dict[str, Any]:
    """Allowlist public text. Never stringify nested provider objects or media."""
    def text(*keys: str) -> str | None:
        for row in (item, obj):
            for key in keys:
                value = row.get(key)
                if isinstance(value, str) and (clean := _text(value, 4000)):
                    return clean
        return None

    tags = []
    for row in (item, obj):
        for key in ("tags", "topics", "hashtags", "hashTags", "tagList", "tag_list", "topicList", "topic_list"):
            values = row.get(key)
            if isinstance(values, str):
                values = re.split(r"[,，、;；#＃]", values)
            if not isinstance(values, list):
                continue
            for value in values[:64]:
                if isinstance(value, dict):
                    value = _first(value, "name", "title", "text", "tag_name", "tagName", "topic_name", "topicName")
                if isinstance(value, str) and (tag := _text(value, 81)):
                    tags.append(tag)
    fields = {
        "short_title": text("short_title", "shortTitle"),
        "description": text("description", "desc", "content", "text"),
        "summary": text("summary", "abstract"),
        "tags": video_topics(tags),
    }
    return {key: value for key, value in fields.items() if value}


def normalize_video(
    item: dict[str, Any], *, provider_id: str, unavailable_fields: dict[str, str] | None = None
) -> dict[str, Any]:
    """Return allowed metadata plus a trusted cover URL, omitting media keys and tokens."""
    author = _nested(item, "author", "account", "user", "finder", "creator")
    jump_info = _nested(item, "jumpInfo", "jump_info", "jumpinfo")
    ext_info = _nested(jump_info, "extInfo", "ext_info", "extinfo")
    # feedNonceId is a lookup nonce accepted by TikHub's detail endpoint. It is
    # not the durable Channels object ID returned by that endpoint.
    item_id = _first(item, "id", "object_id", "objectId", "video_id", "videoId", "docID", "doc_id")
    export_id = _first(item, "exportId", "export_id")
    feed_nonce_id = _first(item, "feedNonceId", "feed_nonce_id") or _first(
        ext_info, "feedNonceId", "feed_nonce_id"
    )
    stable_item_id = item_id
    if isinstance(item_id, str) and item_id.startswith("export/"):
        # AnyData documents these search IDs as short-lived export IDs. Retain the
        # observation without pretending this is a durable platform identity.
        stable_item_id = None
    if item_id is not None:
        item_id = str(item_id)[:512]
    account_id = _first(
        author,
        "id",
        "finder_id",
        "finderId",
        "account_id",
        "username",
        "userName",
        "userid",
        "user_id",
    ) or _first(item, "account_id", "finder_id", "author_id", "user_id", "username", "userName") or _first(
        jump_info, "username", "userName", "finderUsername", "finder_username", "finderId"
    ) or _first(ext_info, "username", "userName", "finderUsername", "finder_username", "finderId")
    if account_id is not None:
        account_id = str(account_id)[:512]
    metrics_source = _nested(item, "metrics", "statistics", "interaction", "interactions")
    if not metrics_source:
        metrics_source = item
    metric_aliases = {
        "likes": ("like_count", "likes", "digg_count", "liked_count", "likeCount"),
        "comments": ("comment_count", "comments", "commentCount"),
        "shares": ("share_count", "shares", "forward_count", "forwardCount", "shareCount"),
        "favorites": (
            "favorite_count", "favorites", "collect_count", "collectCount", "fav_count", "favCount", "favoriteCount"
        ),
        "views": (
            "view_count", "viewCount", "views", "play_count", "playCount", "read_count", "readCount"
        ),
    }
    unavailable = unavailable_fields or {}
    metrics: dict[str, int | None] = {}
    field_availability: dict[str, dict[str, str]] = {}
    for name, aliases in metric_aliases.items():
        value = _integer(_first(metrics_source, *aliases))
        metrics[name] = value
        unavailable_reason = unavailable.get(name) or unavailable.get(f"metrics.{name}")
        field_availability[name] = (
            {"state": "available"}
            if value is not None
            else {"state": "missing", "reason": unavailable_reason or "not_returned"}
        )
    object_desc = _nested(item, "object_desc", "objectDesc")
    copy = _video_copy(item, object_desc)
    title = _text(_first(item, "title", "text", "desc", "description", "content"), 2000)
    title = title or copy.get("short_title") or copy.get("description")
    published_at = _datetime(
        _first(
            item,
            "published_at",
            "publishedAt",
            "dateTime",
            "pubTime",
            "pub_time",
            "create_time",
            "createTime",
            "created_at",
            "publish_time",
            "publishTime",
            "timestamp",
        )
    )
    field_availability["platform_video_id"] = (
        {"state": "available"}
        if stable_item_id
        else {
            "state": "missing",
            "reason": "provider_export_id_only" if export_id else "not_returned",
        }
    )
    field_availability["platform_account_id"] = (
        {"state": "available"} if account_id else {"state": "missing", "reason": "not_returned"}
    )
    field_availability["title"] = (
        {"state": "available"} if title else {"state": "missing", "reason": "not_returned"}
    )
    field_availability["published_at"] = (
        {"state": "available"} if published_at else {"state": "missing", "reason": "not_returned"}
    )
    canonical_url = _canonical_channel_url(
        _first(item, "canonical_url", "share_url", "shareUrl", "url")
        or _first(jump_info, "canonical_url", "share_url", "shareUrl", "jumpUrl", "url")
    )
    field_availability["canonical_url"] = (
        {"state": "available"}
        if canonical_url
        else {"state": "missing", "reason": "not_returned_or_unsafe_url"}
    )
    media = _nested(item, "media")
    if not media:
        media_list = _first(object_desc, "media")
        if isinstance(media_list, list) and media_list and isinstance(media_list[0], dict):
            media = media_list[0]
    cover_url = _tencent_image_url(
        _first(item, "cover_url", "coverUrl", "cover_img_url", "coverImgUrl", "full_cover_url", "fullCoverUrl", "thumb_url", "thumbUrl")
        or _first(object_desc, "cover_url", "coverUrl", "cover_img_url", "coverImgUrl", "full_cover_url", "fullCoverUrl", "thumb_url", "thumbUrl")
        or _first(media, "cover_url", "coverUrl", "cover_img_url", "coverImgUrl", "full_cover_url", "fullCoverUrl", "thumb_url", "thumbUrl")
    )
    return {
        "provider_id": provider_id,
        "platform_video_id": str(stable_item_id)[:512] if stable_item_id is not None else None,
        "canonical_url": canonical_url,
        "cover_url": cover_url,
        "platform_account_id": account_id,
        "account_name": _text(
            _first(author, "name", "nickname", "nickName", "display_name", "finder_name")
            or _first(item, "account_name", "author_name", "nickname", "nickName")
            or _first(jump_info, "nickname", "nickName", "name", "finderName", "finder_name")
            or _first(ext_info, "nickname", "nickName", "name", "finderName", "finder_name"),
            240,
        ),
        "title": title,
        "published_at": published_at,
        "metrics": metrics,
        "field_availability": field_availability,
        "source_refs": {
            "tikhub_export_id": str(export_id)[:1024] if export_id is not None else None,
            "tikhub_feed_nonce_id": str(feed_nonce_id)[:512] if feed_nonce_id is not None else None,
            "tikhub_cover_url": cover_url,
            **copy,
        } if provider_id == "tikhub" else copy,
    }


def normalize_account(item: dict[str, Any], *, provider_id: str) -> dict[str, Any]:
    account_id = _first(item, "id", "finder_id", "finderId", "account_id", "username", "user_id")
    return {
        "provider_id": provider_id,
        "account_id": str(account_id)[:512] if account_id is not None else None,
        "name": _text(_first(item, "name", "nickname", "display_name", "finder_name"), 240),
        "description": _text(_first(item, "description", "signature", "intro"), 500),
        "verified": bool(_first(item, "verified", "is_verified")) if _first(item, "verified", "is_verified") is not None else None,
    }
