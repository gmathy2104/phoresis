"""Dashboard views."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from .services import get_kpis, get_media_storage, get_recent_gels
from .welcome import welcome_context


@require_GET
def welcome_view(request: HttpRequest) -> HttpResponse:
    """The front door, open without signing in (``dashboard.welcome``): what Phoresis does, read on a drawn gel.
    A signed-in account also gets the counts of this install and the links into the pages."""
    return render(request, "dashboard/welcome.html", welcome_context(request.user))


def home_view(request: HttpRequest) -> HttpResponse:
    """The dashboard. An anonymous visitor of the root address is sent to the welcome page rather than straight
    to the sign-in form; every other page still sends one to the sign-in form, with its ``next``."""
    if not request.user.is_authenticated:
        return redirect("dashboard:welcome")
    return render(
        request,
        "dashboard/home.html",
        {
            "kpis": get_kpis(),
            "recent_gels": get_recent_gels(),
            "media_storage": get_media_storage(request.user),
        },
    )
