"""The filters of the errors page: read from the address, written back into its links."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from urllib.parse import urlencode

from phoresis_core.models import ErrorLog

WINDOWS = ((1, "24 h"), (7, "7 d"), (30, "30 d"), (90, "90 d"))
DEFAULT_DAYS = 7
KINDS = (("crash", "500", "Crashes (500)"), ("logged", "E", "Logged errors"), ("handled", "H", "Handled"))
STATUSES = (("open", "Open"), ("resolved", "Resolved"), ("all", "All"))
SORTS = (("last", "Latest"), ("count", "Most frequent"))
TABS = (("groups", "Grouped by error"), ("rows", "Every occurrence"))
KEY_RE = re.compile(r"^[0-9a-f]{32,64}$")


@dataclass(frozen=True)
class Filters:
    days: int = DEFAULT_DAYS
    kind: str = ""
    source: str = ""
    app: str = ""
    q: str = ""
    status: str = "open"
    review: bool = False
    sort: str = "last"
    tab: str = "groups"
    page: int = 1
    group: str = ""
    occurrence: int | None = None

    @property
    def narrowing(self) -> bool:
        """A filter beyond the period and the tab is on (the page offers to clear them)."""
        return self != replace(self, kind="", source="", app="", q="", status="open", review=False)


DEFAULTS = Filters()
# (name in the address, field), in the order the address is written
PARAMS = (
    ("days", "days"),
    ("kind", "kind"),
    ("source", "source"),
    ("app", "app"),
    ("q", "q"),
    ("status", "status"),
    ("review", "review"),
    ("sort", "sort"),
    ("tab", "tab"),
    ("page", "page"),
    ("g", "group"),
    ("o", "occurrence"),
)


def to_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _choice(value, choices, default):
    return value if value in {choice[0] for choice in choices} else default


def _text(value, limit: int) -> str:
    return (value or "").strip()[:limit]


def clean_key(value) -> str:
    """An error's key as the address or a form carries it, or "" when it is not one."""
    key = (value or "").strip().lower()
    return key if KEY_RE.match(key) else ""


def _positive(value) -> int | None:
    number = to_int(value)
    return number if number and number > 0 else None


def parse_filters(params) -> Filters:
    """Read the address. Anything unknown falls back to its default, so no address is a 500."""
    return Filters(
        days=_choice(to_int(params.get("days")), WINDOWS, DEFAULT_DAYS),
        kind=_choice(params.get("kind"), KINDS, ""),
        source=_choice(params.get("source"), ErrorLog.SOURCE_TYPE_CHOICES, ""),
        app=_text(params.get("app"), 50),
        q=_text(params.get("q"), 200),
        status=_choice(params.get("status"), STATUSES, "open"),
        review=params.get("review") == "1",
        sort=_choice(params.get("sort"), SORTS, "last"),
        tab=_choice(params.get("tab"), TABS, "groups"),
        page=_positive(params.get("page")) or 1,
        group=clean_key(params.get("g")),
        occurrence=_positive(params.get("o")),
    )


def query(f: Filters, **changes) -> str:
    """The address of ``f`` with ``changes``, defaults left out."""
    f = replace(f, **changes)
    pairs = []
    for name, field in PARAMS:
        value = getattr(f, field)
        if value != getattr(DEFAULTS, field):
            pairs.append((name, "1" if value is True else value))
    return urlencode(pairs)


def refilter(f: Filters, **changes) -> str:
    """A link that changes a filter: back to page 1, nothing selected."""
    return query(f, page=1, group="", occurrence=None, **changes)
