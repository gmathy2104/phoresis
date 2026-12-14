"""The errors page's service (phoresis_core.error_board): filters, kinds, grouping, status, actions."""

from __future__ import annotations

from datetime import timedelta

import pytest

from django.http import QueryDict
from django.utils import timezone

from accounts.tests.factories import UserFactory
from phoresis_core.error_board import actions
from phoresis_core.error_board.filters import DEFAULTS, Filters, parse_filters, query, refilter
from phoresis_core.error_board.page import dashboard
from phoresis_core.error_board.rows import group_rows, groups, key_of, window
from phoresis_core.error_handling.utils import generate_error_signature
from phoresis_core.models import ErrorLog, ErrorResolution

pytestmark = pytest.mark.django_db

SIGNATURE = generate_error_signature("ValueError", "/app/src/gel_analyzer/views/api.py", "api_crop", 12)


def _row(**fields) -> ErrorLog:
    defaults = {"level": "ERROR", "message": "boom", "source_type": ErrorLog.SOURCE_TYPE_OTHER}
    return ErrorLog.objects.create(**{**defaults, **fields})


def _crash(**fields) -> ErrorLog:
    number = ErrorLog.objects.count()
    defaults = {
        "source_type": ErrorLog.SOURCE_TYPE_HTTP,
        "error_id": f"PHOR-20261214-{number:06d}",
        "exception_type": "ValueError",
        "error_signature": SIGNATURE,
        "app_label": "gel_analyzer",
    }
    return _row(**{**defaults, **fields})


def _handled(**fields) -> ErrorLog:
    return _row(is_handled=True, pathname="/app/src/gel_analyzer/views/api.py", func_name="api_crop", **fields)


def _ago(**delta):
    return timezone.now() - timedelta(**delta)


# ── the address ─────────────────────────────────────────────────────────────────────────


def test_an_empty_address_is_the_defaults():
    assert parse_filters(QueryDict("")) == DEFAULTS
    assert query(DEFAULTS) == ""


@pytest.mark.parametrize(
    "address",
    ["days=abc", "days=5", "kind=nope", "status=?", "sort=x", "tab=x", "page=-3", "page=x", "g=zz", "o=0", "source=x"],
)
def test_an_unknown_value_falls_back_to_its_default(address):
    assert parse_filters(QueryDict(address)) == DEFAULTS


def test_the_address_is_read_and_written_back_the_same():
    address = "days=30&kind=crash&source=http&app=gel_analyzer&q=crop&status=all&review=1&sort=count&tab=rows&page=2"
    f = parse_filters(QueryDict(address))
    assert f == Filters(
        days=30,
        kind="crash",
        source="http",
        app="gel_analyzer",
        q="crop",
        status="all",
        review=True,
        sort="count",
        tab="rows",
        page=2,
    )
    assert query(f) == address


def test_changing_a_filter_goes_back_to_page_one_with_nothing_selected():
    f = Filters(page=3, group="a" * 32, occurrence=7, q="crop")
    assert refilter(f, kind="crash") == "kind=crash&q=crop"


def test_narrowing_ignores_the_period_the_tab_and_the_selection():
    assert not Filters(days=30, tab="rows", sort="count", group="a" * 32).narrowing
    assert Filters(q="crop").narrowing
    assert Filters(status="all").narrowing


# ── the period ──────────────────────────────────────────────────────────────────────────


def test_seven_days_are_calendar_days_today_included():
    at = timezone.now()
    start, previous = window(7, at)
    assert timezone.localtime(start).date() == timezone.localtime(at).date() - timedelta(days=6)
    assert start - previous == timedelta(days=7)


def test_24_hours_start_on_the_hour():
    start, previous = window(1)
    assert (start.minute, start.second) == (0, 0)
    assert start - previous == timedelta(hours=24)


# ── kinds and groups ────────────────────────────────────────────────────────────────────


def test_the_three_kinds_are_counted_apart():
    _crash()
    _handled()
    _row(message="task failed", task_name="gel_analyzer.tasks.detect")
    page = dashboard(Filters())
    assert (page["crash_errors"], page["handled_errors"], page["logged_errors"]) == (1, 1, 1)
    assert page["total_errors"] == 3


def test_rows_sharing_a_signature_are_one_error():
    first, second = _crash(), _crash()
    _crash(error_signature=generate_error_signature("KeyError", "/app/x.py", "f", 3), exception_type="KeyError")
    counted = {g["key"]: g for g in groups(ErrorLog.objects.all())}
    assert len(counted) == 2
    assert counted[SIGNATURE]["n"] == 2
    assert counted[SIGNATURE]["kind"] == "crash"
    assert key_of(first.pk) == key_of(second.pk) == SIGNATURE


def test_a_row_without_a_signature_is_keyed_by_its_place():
    one = _row(pathname="/app/a.py", func_name="f", lineno=3)
    same = _row(pathname="/app/a.py", func_name="f", lineno=3, message="again")
    other = _row(pathname="/app/a.py", func_name="f", lineno=4)
    assert key_of(one.pk) == key_of(same.pk) == generate_error_signature("", "/app/a.py", "f", 3)
    assert key_of(other.pk) != key_of(one.pk)


def test_a_row_out_of_the_period_is_not_counted():
    _crash(timestamp=_ago(days=10))
    assert dashboard(Filters())["total_errors"] == 0
    assert dashboard(Filters(days=30))["total_errors"] == 1


def test_the_crash_trend_compares_with_the_period_before():
    _crash()
    _crash()
    _crash(timestamp=_ago(days=9))
    assert dashboard(Filters())["crash_trend"] == 1


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"kind": "crash"}, 1),
        ({"kind": "handled"}, 1),
        ({"source": "http"}, 1),
        ({"app": "gel_analyzer"}, 1),
        ({"app": "nope"}, 0),
        ({"q": "PHOR-2026"}, 1),
        ({"q": "nothing like it"}, 0),
    ],
)
def test_the_filters_narrow_the_list(changes, expected):
    _crash()
    _handled()
    assert dashboard(Filters(**changes))["group_count"] == expected


def test_the_most_frequent_sort_puts_the_bigger_error_first():
    _handled(timestamp=_ago(hours=3))
    _handled(timestamp=_ago(hours=2))
    _crash()
    latest = dashboard(Filters())["group_page"].object_list
    frequent = dashboard(Filters(sort="count"))["group_page"].object_list
    assert latest[0]["kind"] == "crash"
    assert frequent[0]["kind"] == "handled"


# ── the list, the panel ─────────────────────────────────────────────────────────────────


def test_the_first_error_is_selected_and_shown_in_the_panel():
    row = _crash(
        message="the crop failed", pathname="/app/src/gel_analyzer/views/api.py", func_name="api_crop", lineno=12
    )
    page = dashboard(Filters())
    assert page["selected_key"] == SIGNATURE
    assert page["panel"]["shown"].pk == row.pk
    assert page["panel"]["where"] == "views/api.py:12 · api_crop"
    assert page["group_page"].object_list[0]["sample"].pk == row.pk


def test_an_occurrence_asked_for_is_the_one_shown():
    older = _crash(timestamp=_ago(hours=5))
    _crash()
    page = dashboard(Filters(group=SIGNATURE, occurrence=older.pk))
    assert page["panel"]["shown"].pk == older.pk
    assert page["panel"]["n"] == 2


def test_every_occurrence_lists_rows_and_selects_the_first():
    _crash(timestamp=_ago(hours=5))
    latest = _crash()
    page = dashboard(Filters(tab="rows"))
    assert page["row_count"] == 2
    assert page["filters"].occurrence == latest.pk
    assert page["panel"]["shown"].pk == latest.pk


def test_an_empty_log_draws_an_empty_page():
    page = dashboard(Filters())
    assert page["panel"] is None
    assert page["chart"]["top"] == 0
    assert page["group_count"] == page["row_count"] == 0


def test_the_chart_has_one_bar_per_day_and_stacks_the_kinds():
    _crash()
    _handled()
    bars = dashboard(Filters())["chart"]["bars"]
    assert len(bars) == 7
    assert (bars[-1]["crash"], bars[-1]["handled"], bars[-1]["total"]) == (1, 1, 2)
    assert [kind for kind, _n, _pct in bars[-1]["parts"]] == ["crash", "handled"]
    assert len(dashboard(Filters(days=1))["chart"]["bars"]) == 24


# ── acknowledge, resolve, reopen ────────────────────────────────────────────────────────


def test_acknowledging_an_error_marks_every_row_of_it():
    user = UserFactory(username="root")
    _crash()
    _crash(timestamp=_ago(days=60))
    assert actions.acknowledge_error(SIGNATURE, user) == 2
    assert actions.acknowledge_error(SIGNATURE, user) == 0
    row = ErrorLog.objects.first()
    assert row.is_acknowledged and row.acknowledged_by == user and row.acknowledged_at


def test_a_resolved_error_leaves_the_open_list_and_its_rows_are_acknowledged():
    user = UserFactory(username="root")
    _crash()
    assert actions.resolve(SIGNATURE, user, "  fixed in v1.4.1  ").note == "fixed in v1.4.1"
    assert not group_rows(SIGNATURE).filter(is_acknowledged=False).exists()
    assert dashboard(Filters())["group_count"] == 0
    assert dashboard(Filters())["open_groups"] == 0
    resolved = dashboard(Filters(status="resolved"))
    assert resolved["group_count"] == 1
    assert resolved["panel"]["status"] == "resolved"


def test_a_resolved_error_that_occurs_again_came_back():
    user = UserFactory(username="root")
    _crash(timestamp=_ago(hours=2))
    actions.resolve(SIGNATURE, user, "")
    ErrorResolution.objects.update(resolved_at=_ago(hours=1))
    _crash()
    page = dashboard(Filters())
    assert page["came_back"] == 1
    assert page["group_page"].object_list[0]["status"] == "came_back"


def test_resolving_twice_keeps_one_resolution_and_reopening_removes_it():
    user = UserFactory(username="root")
    _crash()
    actions.resolve(SIGNATURE, user, "first")
    actions.resolve(SIGNATURE, user, "second")
    assert ErrorResolution.objects.get().note == "second"
    assert actions.reopen(SIGNATURE) == 1
    assert dashboard(Filters())["group_count"] == 1


def test_an_error_with_no_row_cannot_be_resolved():
    assert actions.resolve("a" * 32, UserFactory(username="root"), "") is None
    assert not ErrorResolution.objects.exists()


def test_to_review_only_keeps_the_errors_with_an_unacknowledged_row():
    user = UserFactory(username="root")
    _crash()
    _handled()
    actions.acknowledge_error(SIGNATURE, user)
    page = dashboard(Filters(review=True))
    assert page["group_count"] == 1
    assert page["group_page"].object_list[0]["kind"] == "handled"
