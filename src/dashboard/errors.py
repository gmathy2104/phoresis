"""The errors page (/errors/): what broke on this install, for its superusers.

Everything it shows is computed by ``phoresis_core.error_board``; this module is the two views. Superusers
only (same rule as the accounts pages, ``accounts.users``): a traceback names paths, request parameters and
people. The outcome of an action is carried in the address (``done``), like on the accounts pages.
"""

from __future__ import annotations

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from phoresis_core.error_board import actions
from phoresis_core.error_board.filters import clean_key, parse_filters, query, to_int
from phoresis_core.error_board.page import dashboard

NOTICES = {
    "acknowledged": "Acknowledged.",
    "resolved": "Marked resolved. It reads Came back if it occurs again.",
    "reopened": "Reopened.",
    "unknown": "That error is not known, or has no occurrence left.",
}


def superuser_required(view):
    """Signed in (else the login page) and a superuser (else 403)."""

    @wraps(view)
    @login_required
    def wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if not request.user.is_superuser:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return never_cache(wrapped)


@superuser_required
def errors_view(request: HttpRequest) -> HttpResponse:
    """One line per error, the selected one in a panel."""
    context = dashboard(parse_filters(request.GET))
    context["notice"] = NOTICES.get(request.GET.get("done", ""))
    return render(request, "dashboard/errors.html", context)


def _acknowledge_row(request: HttpRequest) -> str:
    done = actions.acknowledge_row(to_int(request.POST.get("row")), request.user)
    return "acknowledged" if done else "unknown"


def _acknowledge_error(request: HttpRequest, key: str) -> str:
    actions.acknowledge_error(key, request.user)
    return "acknowledged"


def _resolve(request: HttpRequest, key: str) -> str:
    done = actions.resolve(key, request.user, request.POST.get("note") or "")
    return "resolved" if done else "unknown"


def _reopen(request: HttpRequest, key: str) -> str:
    actions.reopen(key)
    return "reopened"


ON_AN_ERROR = {"ack_group": _acknowledge_error, "resolve": _resolve, "reopen": _reopen}


def _run(request: HttpRequest) -> str:
    """Do what the form asks and name the outcome (a key of NOTICES)."""
    action = request.POST.get("action")
    if action == "ack_row":
        return _acknowledge_row(request)
    key = clean_key(request.POST.get("key"))
    if not key or action not in ON_AN_ERROR:
        return "unknown"
    return ON_AN_ERROR[action](request, key)


@superuser_required
def errors_action_view(request: HttpRequest) -> HttpResponse:
    """Acknowledge an occurrence or an error, mark an error resolved or reopen it; back to the same view.

    The way back is rebuilt from the filters the form carries (``return_query``), never taken as a URL.
    A GET (the login page sending a timed-out session back here) does nothing and returns to the page.
    """
    back = query(parse_filters(QueryDict(request.POST.get("return_query", ""))))
    if request.method == "POST":
        back = "&".join(part for part in (back, f"done={_run(request)}") if part)
    url = reverse("dashboard:errors")
    return redirect(f"{url}?{back}#erd-detail" if back else f"{url}#erd-detail")
