"""The bars of the errors page (per hour for 24 h, per day otherwise) and the sparkline of each error."""

from __future__ import annotations

import math
from datetime import datetime, timedelta

from django.db.models import Count
from django.db.models.functions import TruncDate, TruncHour
from django.utils import timezone

from phoresis_core.models import ErrorLog

from .filters import Filters
from .rows import CRASH, GROUP_KEY, HANDLED

EMPTY = {"n": 0, "crash": 0, "handled": 0}


def buckets(f: Filters, start):
    """(bucket keys, trunc function, label, long label): hours for 24 h, local days otherwise."""
    if f.days == 1:
        keys = [start + timedelta(hours=i) for i in range(24)]
        return keys, TruncHour, (lambda k: k.strftime("%Hh")), (lambda k: k.strftime("%d %b, %H:00"))
    first = timezone.localtime(start).date()
    keys = [first + timedelta(days=i) for i in range(f.days)]
    return keys, TruncDate, (lambda k: k.strftime("%d %b").lstrip("0")), (lambda k: k.strftime("%a %d %b %Y"))


def bucket_key(value):
    return timezone.localtime(value) if isinstance(value, datetime) else value


def _bar(count: dict, top: int) -> dict:
    logged = count["n"] - count["crash"] - count["handled"]
    stacked = (("crash", count["crash"]), ("logged", logged), ("handled", count["handled"]))
    return {
        "total": count["n"],
        "crash": count["crash"],
        "logged": logged,
        "handled": count["handled"],
        # bottom to top: the crashes sit on the axis
        "parts": [(kind, n, round(100 * n / top, 2)) for kind, n in stacked if n],
    }


def chart(f: Filters, qs, start) -> dict:
    keys, trunc, label, long = buckets(f, start)
    counts = {
        bucket_key(r["b"]): r
        for r in qs.annotate(b=trunc("timestamp"))
        .values("b")
        .annotate(n=Count("id"), crash=Count("id", filter=CRASH), handled=Count("id", filter=HANDLED))
        .order_by()
    }
    top = max((c["n"] for c in counts.values()), default=0)
    step = max(1, math.ceil(len(keys) / 10))
    bars = [
        {"label": label(k), "long": long(k), "show_label": i % step == 0, **_bar(counts.get(k, EMPTY), top)}
        for i, k in enumerate(keys)
    ]
    return {"bars": bars, "top": top, "hours": f.days == 1}


def spark(values: list[int]) -> str:
    """SVG polyline points for a 64×18 sparkline."""
    if len(values) < 2:
        return ""
    top = max(values) or 1
    dx = 62 / (len(values) - 1)
    return " ".join(f"{1 + i * dx:.1f},{17 - 15 * v / top:.1f}" for i, v in enumerate(values))


def sparks(f: Filters, keys_of_errors: list[str], start) -> dict[str, str]:
    """The sparkline of each of these errors over the period."""
    keys, trunc, _label, _long = buckets(f, start)
    counted = (
        ErrorLog.objects.filter(timestamp__gte=start)
        .annotate(gkey=GROUP_KEY, b=trunc("timestamp"))
        .filter(gkey__in=keys_of_errors)
        .values("gkey", "b")
        .annotate(n=Count("id"))
        .order_by()
    )
    per_bucket = {(r["gkey"], bucket_key(r["b"])): r["n"] for r in counted}
    return {key: spark([per_bucket.get((key, k), 0) for k in keys]) for key in keys_of_errors}
