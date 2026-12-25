"""Select the on-screen label and one source-backed quantity for a digital-news card."""
from __future__ import annotations

import re
import unicodedata

_QUALIFIERS = "不低于|不高于|不超过|不到|不足|超过|至少|至多|大约|接近|将近|约|近|超|逾"
_UNITS = (
    "个百分点|平方公里|平方米|亿美元|万美元|人民币|美元|欧元|港元|"
    "个参数|参数|小时|分钟|毫秒|个月|公里/小时|公里每小时|公里|千米|微米|纳米|"
    "千瓦时|兆瓦|千瓦|焦耳|亿元|万元|克|元|米|岁|年|月|天|周|秒|倍|份|条|台|款|个|家|件|次|人|起|篇|轮|分|"
    "tokens?|[KMGT]i?B|[KMG]?Hz|FPS|[%‰]"
)
_QUANTITY = re.compile(
    rf"(?<![\w.,])(?:(?P<qualifier>{_QUALIFIERS})\s*)?"
    r"(?P<number>[+−-]?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)\s*"
    rf"(?P<unit>[万亿]?(?:{_UNITS})|[万亿])"
    r"(?![a-zA-Z0-9])(?P<approximation>\s*左右)?",
    re.IGNORECASE | re.ASCII,
)
_DATE = re.compile(r"(?:19|20)[0-9]{2}年(?:[0-9]+月)?(?:[0-9]+[日号])?|[0-9]+月[0-9]+[日号]")
_BARE_NUMBER = re.compile(r"[+−-]?[0-9]+(?:\.[0-9]+)?")


def _quantities(text: str) -> list[dict[str, str]]:
    normalized = unicodedata.normalize("NFKC", text)
    # Month and year tokens within dates are labels, not standalone statistics.
    normalized = _DATE.sub(lambda match: " " * len(match.group()), normalized)
    return [
        {"number": match["number"], "unit": match["unit"],
         "qualifier": match["qualifier"] or ((match["approximation"] or "").strip())}
        for match in _QUANTITY.finditer(normalized)
    ]


def _quantity_key(value: dict[str, str]) -> tuple[str, str]:
    return value["number"].replace(",", "").replace("−", "-"), value["unit"].lower()


def native_card_motion(line: dict, visual: dict, source: str) -> dict[str, str]:
    label = str(visual.get("text") or line.get("text") or "").strip()
    spoken = str(line.get("text") or "")
    value = str(visual.get("value") or "").strip()
    available = _quantities(source)
    narration = _quantities(spoken)
    preferred = _quantities(value)
    if _BARE_NUMBER.fullmatch(value):
        # A bare numeric value can select a more specific quantity from the narration.
        preferred = [item for item in narration if _quantity_key(item)[0] == value]
    for candidate in [*preferred, *narration, *_quantities(label)]:
        key = _quantity_key(candidate)
        matches = [item for item in available if _quantity_key(item) == key]
        if not matches:
            continue
        narrated = next((item for item in narration if _quantity_key(item) == key), candidate)
        qualifier = narrated["qualifier"] or candidate["qualifier"]
        verified = next((item for item in matches if item["qualifier"] == qualifier), None)
        if verified is None and qualifier:
            continue
        return {"label": label, **(verified or matches[0])}
    return {"label": label}
