from __future__ import annotations

from collections import defaultdict
from decimal import Decimal


def forward_rate(share: int | None, views: int | None) -> float | None:
    if views is None or not isinstance(views, int) or views <= 0:
        return None
    if share is None:
        return None
    if not isinstance(share, int):
        share = 0
    return share / views


def group_forward_rates(rows: list[dict]) -> list[dict]:
    buckets: dict[tuple[str, str], list[float]] = defaultdict(list)
    meta: dict[tuple[str, str], tuple[str, str]] = {}
    for row in rows:
        rate = row.get("forward_rate")
        if rate is None:
            continue
        quadrant = row.get("quadrant") or ""
        template = row.get("template") or ""
        key = (quadrant, template)
        buckets[key].append(rate)
        meta[key] = (quadrant, template)
    groups: list[dict] = []
    for key, rates in buckets.items():
        quadrant, template = meta[key]
        groups.append(
            {
                "quadrant": quadrant,
                "template": template,
                "count": len(rates),
                "mean_rate": float(
                    sum(Decimal(str(rate)) for rate in rates) / len(rates)
                ),
            }
        )
    return groups