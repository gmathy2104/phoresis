"""The panel of the errors page: the selected error, and the occurrence of it shown in full."""

from __future__ import annotations

from django.db.models import CharField, Count, Max, Min, Q
from django.db.models.functions import Coalesce

from phoresis_core.models import ErrorResolution

from .filters import Filters, query
from .rows import group_rows, status_of, where, with_kind

OCCURRENCES_IN_PANEL = 20


def _shown(f: Filters, rows, occurrences: list):
    """The occurrence shown in full: the one asked for, else the latest of the period, else the latest ever."""
    asked = with_kind(rows).filter(pk=f.occurrence).first() if f.occurrence else None
    if asked is not None:
        return asked
    return occurrences[0] if occurrences else with_kind(rows).first()


def _top(qs, field: str) -> list[dict]:
    """The five most frequent values of ``field`` in ``qs``, with their count."""
    return list(qs.exclude(**{field: None}).values(field).annotate(n=Count("id")).order_by("-n")[:5])


def detail(f: Filters, key: str, start) -> dict | None:
    """The selected error: its facts in the period, its latest occurrences, the one shown in full."""
    rows = group_rows(key)
    in_window = rows.filter(timestamp__gte=start)
    occurrences = list(with_kind(in_window)[:OCCURRENCES_IN_PANEL])
    shown = _shown(f, rows, occurrences)
    if shown is None:
        return None
    ever = rows.aggregate(
        first=Min("timestamp"), last=Max("timestamp"), unack=Count("id", filter=Q(is_acknowledged=False))
    )
    counts = in_window.aggregate(n=Count("id"), users=Count("user", distinct=True))
    resolution = ErrorResolution.objects.filter(error_key=key).select_related("resolved_by").first()
    places = in_window.annotate(place=Coalesce("view_name", "task_name", output_field=CharField()))
    return {
        "key": key,
        "shown": shown,
        "where": where(shown),
        "occurrences": occurrences,
        "n": counts["n"],
        "n_users": counts["users"],
        "users": _top(in_window, "user__username"),
        "places": _top(places, "place"),
        "first_ever": ever["first"],
        "last_ever": ever["last"],
        "unack": ever["unack"],
        "resolution": resolution,
        "status": status_of(resolution, ever["last"]),
        "query": query(f, group=key, occurrence=None),  # the panel's occurrences append o=<pk>
    }
