"""Alias normalization for knowledge graph names."""
from __future__ import annotations

import re
import unicodedata

_SUFFIXES = ("公司", "集团", "inc", "ltd", "llc", "corp")


def normalize_alias(value: str) -> str:
    text = unicodedata.normalize("NFKC", value or "").lower()
    chars = []
    for ch in text:
        if ch.isspace() or unicodedata.category(ch).startswith("P"):
            continue
        chars.append(ch)
    norm = "".join(chars)
    changed = True
    while changed and norm:
        changed = False
        for suffix in _SUFFIXES:
            if norm.endswith(suffix) and len(norm) > len(suffix):
                norm = norm[: -len(suffix)]
                changed = True
                break
    return norm
