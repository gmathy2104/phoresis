"""The accounts of this install, managed by a superuser: list, create, edit, new password, two-factor reset.

In the app rather than in the Django admin: nothing in the interface leads to /admin/, and its user
form speaks of permissions and groups nobody here uses. Superusers only. An account is never deleted
from here (its gels and analyses would go with it or lose their author): it is barred from signing in.

The outcome of an action is carried in the query string, like on the profile (no flash messages).
"""

from __future__ import annotations

from functools import wraps

from django_otp.plugins.otp_totp.models import TOTPDevice

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .forms import AccountCreateForm, AccountEditForm, AccountPasswordForm
from .models import User
from .permissions import ALL_GROUPS
from .security import has_two_factor
from .two_factor import remove_two_factor

NOTICES = {
    "created": "Account created. Give its owner the password: they can change it from their profile.",
    "saved": "Changes saved.",
    "password": "Password changed. This account was signed out everywhere.",
    "two-factor": "Two-factor removed. The next sign-in asks for the password only, then for a new setup if it is required.",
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


def _edit_url(user: User, notice: str) -> str:
    return f"{reverse('accounts:user_edit', args=[user.pk])}?done={notice}"


@superuser_required
def user_list_view(request: HttpRequest) -> HttpResponse:
    users = list(User.objects.prefetch_related("groups"))
    with_two_factor = set(TOTPDevice.objects.filter(confirmed=True).values_list("user_id", flat=True))
    for user in users:
        held = {group.name for group in user.groups.all()}
        user.role = next((name for name in reversed(ALL_GROUPS) if name in held), "")
        user.two_factor_on = user.pk in with_two_factor
    return render(request, "accounts/user_list.html", {"users": users})


@superuser_required
def user_create_view(request: HttpRequest) -> HttpResponse:
    form = AccountCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        return redirect(_edit_url(form.save(), "created"))
    return render(request, "accounts/user_form.html", {"form": form, "account": None})


@superuser_required
def user_edit_view(request: HttpRequest, pk: int) -> HttpResponse:
    account = get_object_or_404(User, pk=pk)
    form = AccountEditForm(request.POST or None, instance=account, acting_user=request.user)
    if request.method == "POST" and form.is_valid():
        return redirect(_edit_url(form.save(), "saved"))
    return _edit_page(request, account, form, AccountPasswordForm(account))


def _edit_page(request, account, form, password_form) -> HttpResponse:
    return render(
        request,
        "accounts/user_form.html",
        {
            "form": form,
            "password_form": password_form,
            "account": account,
            "own": account.pk == request.user.pk,
            "two_factor_on": has_two_factor(account),
            "notice": NOTICES.get(request.GET.get("done", ""), ""),
        },
    )


def _someone_else(request: HttpRequest, pk: int) -> User:
    """The account a password or two-factor action is for. One's own goes through the profile, which
    asks for the current password: a session left open must not be enough to take the account over."""
    account = get_object_or_404(User, pk=pk)
    if account.pk == request.user.pk:
        raise PermissionDenied
    return account


@require_POST
@superuser_required
def user_password_view(request: HttpRequest, pk: int) -> HttpResponse:
    account = _someone_else(request, pk)
    password_form = AccountPasswordForm(account, request.POST)
    if password_form.is_valid():
        password_form.save()
        return redirect(_edit_url(account, "password"))
    form = AccountEditForm(instance=account, acting_user=request.user)
    return _edit_page(request, account, form, password_form)


@require_POST
@superuser_required
def user_two_factor_reset_view(request: HttpRequest, pk: int) -> HttpResponse:
    account = _someone_else(request, pk)
    remove_two_factor(account)
    return redirect(_edit_url(account, "two-factor"))
