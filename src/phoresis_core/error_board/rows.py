"""The querysets of the errors page: the three kinds, the key that makes an error, the period."""

from __future__ import annotations

from datetime import datetime, time, timedelta

from django.db.models import Case, CharField, Count, Max, Min, Q, TextField, Value, When
from django.db.models.functions import MD5, Cast, Coalesce, Concat, NullIf
from django.utils import timezone

from phoresis_core.models import ErrorLog, ErrorResolution

from .filters import Filters

CRASH = Q(is_handled=False, source_type=ErrorLog.SOURCE_TYPE_HTTP, error_id__isnull=False)
HANDLED = Q(is_handled=True)
LOGGED = Q(is_handled=False) & ~CRASH
KIND_Q = {"crash": CRASH, "logged": LOGGED, "handled": HANDLED}
KIND_EXPR = Case(
    When(HANDLED, then=Value("handled")),
    When(CRASH, then=Value("crash")),
    default=Value("logged"),
    output_field=CharField(),
)


def _text(expr):
    return Coalesce(expr, Value(""), output_field=TextField())


# A row's error: its signature, else generate_error_signature("", pathname, func_name, lineno) written in SQL
# (":".join of the four parts, a line 0 as ""), so a row logged without an exception is keyed by its place.
GROUP_KEY = Coalesce(
    "error_signature",
    MD5(
        Concat(
            Value(":"),
            _text("pathname"),
            Value(":"),
            _text("func_name"),
            Value(":"),
            _text(Cast(NullIf("lineno", Value(0)), TextField())),
            output_field=TextField(),
        )
    ),
    output_field=CharField(),
)


def window(days: int, at=None):
    """(start, previous start) of the period shown and of the one before it, for the trend."""
    at = timezone.localtime(at or timezone.now())
    if days == 1:
        start = at.replace(minute=0, second=0, microsecond=0) - timedelta(hours=23)
        return start, start - timedelta(hours=24)
    first_day = at.date() - timedelta(days=days - 1)
    start = timezone.make_aware(datetime.combine(first_day, time.min))
    return start, timezone.make_aware(datetime.combine(first_day - timedelta(days=days), time.min))


def _search(q: str) -> Q:
    fields = ("message", "error_id", "exception_type", "request_path", "view_name", "task_name", "exception_text")
    found = Q()
    for field in fields:
        found |= Q(**{f"{field}__icontains": q})
    return found


def scoped(f: Filters, start, end=None):
    """The rows of the period that the source, app and search filters keep (not kind, status, review)."""
    qs = ErrorLog.objects.filter(timestamp__gte=start)
    if end is not None:
        qs = qs.filter(timestamp__lt=end)
    if f.source:
        qs = qs.filter(source_type=f.source)
    if f.app:
        qs = qs.filter(app_label=f.app)
    if f.q:
        qs = qs.filter(_search(f.q))
    return qs


def with_kind(qs):
    """Rows as the page lists them: their kind, their people, latest first."""
    return qs.annotate(kind=KIND_EXPR).select_related("user", "acknowledged_by").order_by("-timestamp", "-id")


def group_rows(key: str):
    """Every row of one error, whatever the period."""
    return ErrorLog.objects.annotate(gkey=GROUP_KEY).filter(gkey=key)


def key_of(row_id: int) -> str:
    """The error a row belongs to ("" when the row is gone)."""
    return ErrorLog.objects.filter(pk=row_id).annotate(gkey=GROUP_KEY).values_list("gkey", flat=True).first() or ""


def status_of(resolution, last_seen) -> str:
    if resolution is None:
        return "open"
    return "came_back" if last_seen and last_seen > resolution.resolved_at else "resolved"


def _main_kind(n_crash: int, n_logged: int) -> str:
    """The kind an error is listed under: its worst one."""
    if n_crash:
        return "crash"
    return "logged" if n_logged else "handled"


def _group(r: dict, resolution) -> dict:
    n_logged = r["n"] - r["n_crash"] - r["n_handled"]
    return {
        "key": r["gkey"],
        "n": r["n"],
        "kind": _main_kind(r["n_crash"], n_logged),
        "last": r["last"],
        "latest_id": r["latest_id"],
        "unack": r["unack"],
        "users": r["users"],
        "resolution": resolution,
        "status": status_of(resolution, r["last"]),
    }


def groups(qs) -> list[dict]:
    """One dict per error in ``qs``, with its status read from its resolution."""
    counted = list(
        qs.annotate(gkey=GROUP_KEY)
        .values("gkey")
        .annotate(
            n=Count("id"),
            first=Min("timestamp"),
            last=Max("timestamp"),
            latest_id=Max("id"),
            n_crash=Count("id", filter=CRASH),
            n_handled=Count("id", filter=HANDLED),
            unack=Count("id", filter=Q(is_acknowledged=False)),
            users=Count("user", distinct=True),
        )
        .order_by()
    )
    resolutions = {
        r.error_key: r
        for r in ErrorResolution.objects.filter(error_key__in=[c["gkey"] for c in counted]).select_related(
            "resolved_by"
        )
    }
    return [_group(c, resolutions.get(c["gkey"])) for c in counted]


def short_path(pathname: str | None) -> str:
    """The last two parts of a path: views/api.py, whatever machine wrote it."""
    if not pathname:
        return ""
    return "/".join(pathname.replace("\\", "/").rstrip("/").split("/")[-2:])


def where(row) -> str:
    """Where an error happened, short: views/api.py:412 · api_detect_bands."""
    if row is None:
        return ""
    place = short_path(row.pathname)
    if place and row.lineno:
        place = f"{place}:{row.lineno}"
    return " · ".join(part for part in (place, row.func_name) if part)
