"""The errors page put together: the counts, the chart, the list, the panel, and every link it draws."""

from __future__ import annotations

from dataclasses import replace

from django.core.paginator import Paginator
from django.db.models import Count, Q

from phoresis_core.models import ErrorLog

from .chart import chart, sparks
from .filters import KINDS, SORTS, STATUSES, TABS, WINDOWS, Filters, query, refilter
from .panel import detail
from .rows import CRASH, GROUP_KEY, HANDLED, KIND_Q, groups, key_of, scoped, where, window, with_kind

GROUPS_PER_PAGE = 25
ROWS_PER_PAGE = 50


def _keep(f: Filters, group: dict) -> bool:
    if f.review and not group["unack"]:
        return False
    if f.status == "all":
        return True
    return (group["status"] == "resolved") == (f.status == "resolved")


def _sorted(f: Filters, kept: list[dict]) -> list[dict]:
    by_count = f.sort == "count"
    return sorted(kept, key=lambda g: (g["n"], g["last"]) if by_count else g["last"], reverse=True)


def _occurrences(f: Filters, listed, kept: list[dict]):
    """The rows of the "Every occurrence" tab: those of the errors the list keeps."""
    rows = listed.filter(is_acknowledged=False) if f.review else listed
    if f.status != "all":
        rows = rows.annotate(gkey=GROUP_KEY).filter(gkey__in=[g["key"] for g in kept])
    return with_kind(rows)


def _decorate(f: Filters, page_groups: list[dict], start) -> None:
    """What the list draws beyond the counts: the latest row, its place, the sparkline."""
    samples = ErrorLog.objects.select_related("user").in_bulk([g["latest_id"] for g in page_groups])
    lines = sparks(f, [g["key"] for g in page_groups], start)
    for g in page_groups:
        g["sample"] = samples.get(g["latest_id"])
        g["where"] = where(g["sample"])
        g["spark"] = lines[g["key"]]
        g["select_query"] = query(f, group=g["key"], occurrence=None)


def _selected_key(f: Filters, fallback: str = "") -> str:
    if f.group:
        return f.group
    return key_of(f.occurrence) if f.occurrence else fallback


def _groups_tab(f: Filters, kept: list[dict], start) -> dict:
    page = Paginator(kept, GROUPS_PER_PAGE).get_page(f.page)
    _decorate(f, page.object_list, start)
    first = page.object_list[0]["key"] if page.object_list else ""
    return {"filters": f, "group_page": page, "row_page": None, "selected_key": _selected_key(f, first)}


def _rows_tab(f: Filters, rows) -> dict:
    page = Paginator(rows, ROWS_PER_PAGE).get_page(f.page)
    if not f.group and not f.occurrence and page.object_list:
        f = replace(f, occurrence=page.object_list[0].pk)
    return {"filters": f, "group_page": None, "row_page": page, "selected_key": _selected_key(f)}


def _counts(f: Filters, base, previous_start, start, all_groups: list[dict]) -> dict:
    totals = base.aggregate(
        total=Count("id"),
        crash=Count("id", filter=CRASH),
        handled=Count("id", filter=HANDLED),
        unack=Count("id", filter=Q(is_acknowledged=False)),
    )
    open_groups = [g for g in all_groups if g["status"] != "resolved"]
    return {
        "total_errors": totals["total"],
        "crash_errors": totals["crash"],
        "logged_errors": totals["total"] - totals["crash"] - totals["handled"],
        "handled_errors": totals["handled"],
        "unacknowledged_errors": totals["unack"],
        "crash_trend": totals["crash"] - scoped(f, previous_start, start).filter(CRASH).count(),
        "open_groups": len(open_groups),
        "came_back": sum(1 for g in open_groups if g["status"] == "came_back"),
    }


def _choices(f: Filters, field: str, choices) -> list[dict]:
    """One link per choice of a filter, the current one marked."""
    current = getattr(f, field)
    return [
        {"key": c[0], "label": c[-1], "on": c[0] == current, "query": refilter(f, **{field: c[0]})} for c in choices
    ]


def _kinds(f: Filters) -> list[dict]:
    """The three kinds: a second click on the current one shows them all again."""
    return [
        {"key": k, "badge": b, "label": lbl, "on": k == f.kind, "query": refilter(f, kind="" if k == f.kind else k)}
        for k, b, lbl in KINDS
    ]


def _links(f: Filters) -> dict:
    return {
        "windows": _choices(f, "days", WINDOWS),
        "kinds": _kinds(f),
        "all_kinds_query": refilter(f, kind=""),
        "statuses": _choices(f, "status", STATUSES),
        "sorts": _choices(f, "sort", SORTS),
        "tabs": _choices(f, "tab", TABS),
        "clear_query": query(Filters(days=f.days, tab=f.tab)),
        "review_query": refilter(f, review=not f.review),
        "open_query": refilter(f, status="open"),
        "row_select_query": query(f, group="", occurrence=None),  # a row of Every occurrence appends o=<pk>
        "pager_query": refilter(f),  # page 1 is left out: the pager appends page=N
        "return_query": query(f),
    }


def _apps(f: Filters, start) -> list[str]:
    """The apps with an error in the period, and the one filtered on even if it has none."""
    labels = ErrorLog.objects.filter(timestamp__gte=start).values_list("app_label", flat=True).distinct()
    return sorted({label for label in [*labels, f.app] if label})


def dashboard(f: Filters) -> dict:
    start, previous_start = window(f.days)
    base = scoped(f, start)
    listed = base.filter(KIND_Q[f.kind]) if f.kind else base
    listed_groups = groups(listed)
    all_groups = groups(base) if f.kind else listed_groups
    kept = _sorted(f, [g for g in listed_groups if _keep(f, g)])
    rows = _occurrences(f, listed, kept)
    view = _groups_tab(f, kept, start) if f.tab == "groups" else _rows_tab(f, rows)
    shown = view["filters"]
    return {
        **view,
        **_links(shown),
        **_counts(f, base, previous_start, start, all_groups),
        "start": start,
        "chart": chart(f, base, start),
        "group_count": len(kept),
        "row_count": rows.count(),
        "panel": detail(shown, view["selected_key"], start) if view["selected_key"] else None,
        "available_apps": _apps(f, start),
        "source_choices": ErrorLog.SOURCE_TYPE_CHOICES,
    }
