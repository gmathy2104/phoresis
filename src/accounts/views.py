"""Views for the accounts app."""

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.http import HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import reverse_lazy
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from .device_trust import device_page
from .forms import PhoresisLoginForm
from .security import has_two_factor, requires_two_factor
from .two_factor import backup_codes_left, qr_svg


class PhoresisLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = PhoresisLoginForm
    redirect_authenticated_user = True


@login_required
def profile_view(request: HttpRequest) -> HttpResponse:
    user = request.user
    enrolled = has_two_factor(user)
    page = device_page()
    return render(
        request,
        "accounts/profile.html",
        {
            "two_factor_on": enrolled,
            "two_factor_required": requires_two_factor(user),
            "backup_codes_left": backup_codes_left(user) if enrolled else 0,
            # Outcome of the last action, carried in the query string (the pages show no flash messages).
            "two_factor_notice": request.GET.get("two_factor", ""),
            "password_changed": request.GET.get("password") == "changed",
            # Behind a shared Caddy that publishes one: the page a new device opens to trust this Mac.
            "device_page": page,
            "device_page_qr": mark_safe(qr_svg(page.url)) if page else "",  # noqa: S308 - drawn here
        },
    )


class PhoresisPasswordChangeView(PasswordChangeView):
    """Change one's own password; the new one goes through AUTH_PASSWORD_VALIDATORS.

    Django keeps this session signed in and signs out every other session of the user.
    """

    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:profile")

    def get_success_url(self) -> str:
        return f"{super().get_success_url()}?password=changed"


def media_auth_view(request: HttpRequest) -> HttpResponse:
    """Asked by the web server before it serves a file under /media/ (Caddy `forward_auth`).

    204 lets the file through, 401 stops it. A session that owes its second factor never gets here:
    `TwoFactorMiddleware` answers 403 on /api/ first. Gel images are the lab's data: without this
    check, anyone who could reach the server and knew a file's URL could read it.
    """
    return HttpResponse(status=204 if request.user.is_authenticated else 401)


@require_POST
@login_required
def theme_set_view(request: HttpRequest) -> HttpResponse:
    """Persist the user's theme preference (auto / light / dark)."""
    value = request.POST.get("theme", "").strip()
    if value not in ("auto", "light", "dark"):
        return HttpResponseBadRequest("invalid theme")
    profile = request.user.profile
    profile.theme = value
    profile.save(update_fields=["theme", "updated_at"])
    return HttpResponse(status=204)
