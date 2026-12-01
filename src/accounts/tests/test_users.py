"""The accounts pages (accounts/users.py): a superuser creates and updates the accounts of the install."""

from __future__ import annotations

import pytest
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from django.contrib.auth.models import Group
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.permissions import GROUP_ADMIN, GROUP_LAB_USER, GROUP_REVIEWER, is_reviewer
from accounts.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

LIST = reverse("accounts:user_list")
NEW = reverse("accounts:user_create")
PASSWORD = "plum-Cobalt-harbour-41"  # passes AUTH_PASSWORD_VALIDATORS


def _edit(user) -> str:
    return reverse("accounts:user_edit", args=[user.pk])


def _fields(**changes) -> dict:
    """A filled account form, as the browser posts it (a box left unticked is not sent)."""
    data = {
        "username": "marie",
        "email": "marie@example.com",
        "first_name": "Marie",
        "last_name": "Curie",
        "role": GROUP_LAB_USER,
        "is_active": "on",
    }
    data.update(changes)
    return {key: value for key, value in data.items() if value is not None}


def _errors(response) -> dict:
    return response.context["form"].errors


@pytest.fixture
def root(client):
    user = UserFactory(username="root", is_staff=True, is_superuser=True)
    client.force_login(user)
    return user


# ── who gets in ─────────────────────────────────────────────────────────────────────────


def test_anonymous_is_sent_to_the_login_page(client):
    response = client.get(LIST)
    assert response.status_code == 302
    assert reverse("accounts:login") in response.url


@pytest.mark.parametrize("staff", [False, True])
def test_only_a_superuser_gets_in(client, staff):
    """Not the Admin group, not staff: these pages hand out superuser rights."""
    user = UserFactory(username="adm", is_staff=staff)
    user.groups.add(Group.objects.get(name=GROUP_ADMIN))
    client.force_login(user)
    other = UserFactory(username="other")

    assert client.get(LIST).status_code == 403
    assert client.get(NEW).status_code == 403
    assert client.post(NEW, _fields(password1=PASSWORD, password2=PASSWORD)).status_code == 403
    assert client.post(_edit(other), _fields(username="other", is_superuser="on")).status_code == 403
    assert client.post(reverse("accounts:user_password", args=[other.pk]), {}).status_code == 403
    assert client.post(reverse("accounts:user_two_factor_reset", args=[other.pk])).status_code == 403
    assert not User.objects.filter(username="marie").exists()
    other.refresh_from_db()
    assert not other.is_superuser


def test_the_menu_shows_users_to_a_superuser_only(client, root):
    assert LIST.encode() in client.get(reverse("accounts:profile")).content
    client.force_login(UserFactory(username="plain"))
    assert LIST.encode() not in client.get(reverse("accounts:profile")).content


# ── list ────────────────────────────────────────────────────────────────────────────────


def test_list_shows_every_account(client, root):
    barred = UserFactory(username="gone", is_active=False)
    barred.groups.add(*barred.groups.model.objects.filter(name__in=[GROUP_LAB_USER, GROUP_REVIEWER]))
    response = client.get(LIST)
    assert response.status_code == 200
    by_name = {user.username: user for user in response.context["users"]}
    assert set(by_name) == {"root", "gone"}
    assert by_name["gone"].role == GROUP_REVIEWER  # the highest role held
    assert b"Barred" in response.content


# ── create ──────────────────────────────────────────────────────────────────────────────


def test_create_an_account_that_can_sign_in(client, root):
    assert client.get(NEW).status_code == 200
    response = client.post(NEW, _fields(password1=PASSWORD, password2=PASSWORD, role=GROUP_REVIEWER))
    user = User.objects.get(username="marie")
    assert response.status_code == 302
    assert response.url == f"{_edit(user)}?done=created"
    assert (user.email, user.first_name, user.last_name) == ("marie@example.com", "Marie", "Curie")
    assert user.is_active and not user.is_superuser and not user.is_staff
    assert [group.name for group in user.groups.all()] == [GROUP_REVIEWER]
    assert is_reviewer(user)
    assert user.profile  # the signal made it

    # The new owner signs in with the email and that password.
    theirs = Client()
    signed_in = theirs.post(reverse("accounts:login"), {"username": "Marie@Example.com", "password": PASSWORD})
    assert signed_in.status_code == 302
    assert theirs.get(reverse("accounts:profile")).status_code == 200


def test_create_a_superuser(client, root):
    client.post(NEW, _fields(password1=PASSWORD, password2=PASSWORD, role="", is_superuser="on"))
    user = User.objects.get(username="marie")
    assert user.is_superuser and user.is_staff  # staff opens the Django admin
    assert not user.groups.exists()


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"password2": "something-else-entirely"}, "password2"),
        ({"password1": "short", "password2": "short"}, "password1"),
        ({"password1": "marie-curie-marie", "password2": "marie-curie-marie", "username": "marie-curie"}, "password1"),
        ({"email": ""}, "email"),
        ({"email": "ROOT@example.com"}, "email"),  # root's, in another case
        ({"username": "root"}, "username"),
        ({"username": "two words"}, "username"),
        ({"role": "Owner"}, "role"),
    ],
)
def test_create_refuses(client, root, changes, field):
    response = client.post(NEW, _fields(**{"password1": PASSWORD, "password2": PASSWORD, **changes}))
    assert response.status_code == 200
    assert field in _errors(response)
    assert User.objects.count() == 1


# ── edit ────────────────────────────────────────────────────────────────────────────────


def test_edit_an_account(client, root):
    user = UserFactory(username="marie", email="old@example.com")
    user.groups.add(user.groups.model.objects.get(name=GROUP_LAB_USER))
    assert client.get(_edit(user)).status_code == 200

    response = client.post(_edit(user), _fields(username="marie.c", role=GROUP_ADMIN, is_superuser="on"))
    assert response.url == f"{_edit(user)}?done=saved"
    user.refresh_from_db()
    assert (user.username, user.email, user.first_name) == ("marie.c", "marie@example.com", "Marie")
    assert user.is_superuser and user.is_staff
    assert [group.name for group in user.groups.all()] == [GROUP_ADMIN]
    assert user.check_password("test-pwd")  # the password is not touched

    # Back to a plain account without a role; a group that is not a role is left alone.
    extra = user.groups.model.objects.create(name="Something else")
    user.groups.add(extra)
    client.post(_edit(user), _fields(username="marie.c", role=""))
    user.refresh_from_db()
    assert not user.is_superuser and not user.is_staff
    assert [group.name for group in user.groups.all()] == ["Something else"]


def test_staff_who_is_not_a_superuser_stays_staff(client, root):
    user = UserFactory(username="marie", is_staff=True)
    client.post(_edit(user), _fields())
    user.refresh_from_db()
    assert user.is_staff and not user.is_superuser


def test_barring_an_account_ends_its_session(client, root):
    user = UserFactory(username="marie")
    theirs = Client()
    theirs.force_login(user)
    assert theirs.get(reverse("accounts:profile")).status_code == 200

    client.post(_edit(user), _fields(is_active=None))
    user.refresh_from_db()
    assert not user.is_active
    assert theirs.get(reverse("accounts:profile")).status_code == 302
    assert Client().post(reverse("accounts:login"), {"username": "marie", "password": "test-pwd"}).status_code == 200


def test_edit_keeps_an_email_unique(client, root):
    user = UserFactory(username="marie")
    response = client.post(_edit(user), _fields(email="Root@Example.com"))
    assert "email" in _errors(response)
    # Its own email, in another case, is not a clash.
    assert client.post(_edit(user), _fields(email="MARIE@example.com")).status_code == 302


def test_a_superuser_cannot_shut_themselves_out(client, root):
    """Unticking the two boxes on one's own account changes nothing: a superuser is always left."""
    response = client.post(_edit(root), _fields(username="root", email="root@example.com", is_active=None))
    assert response.status_code == 302
    root.refresh_from_db()
    assert root.is_active and root.is_superuser and root.is_staff
    assert b"another superuser can change this" in client.get(_edit(root)).content


def test_unknown_account_is_404(client, root):
    assert client.get(reverse("accounts:user_edit", args=[987654])).status_code == 404


# ── password and two-factor of someone else ─────────────────────────────────────────────


def test_set_a_password_signs_the_account_out(client, root):
    user = UserFactory(username="marie")
    theirs = Client()
    theirs.force_login(user)
    url = reverse("accounts:user_password", args=[user.pk])

    response = client.post(url, {"new_password1": PASSWORD, "new_password2": PASSWORD})
    assert response.url == f"{_edit(user)}?done=password"
    user.refresh_from_db()
    assert user.check_password(PASSWORD)
    assert theirs.get(reverse("accounts:profile")).status_code == 302
    assert client.get(LIST).status_code == 200  # the superuser's own session is untouched


def test_set_a_password_applies_the_rules(client, root):
    user = UserFactory(username="marie")
    url = reverse("accounts:user_password", args=[user.pk])
    response = client.post(url, {"new_password1": "12345678", "new_password2": "12345678"})
    assert response.status_code == 200
    assert response.context["password_form"].errors
    user.refresh_from_db()
    assert user.check_password("test-pwd")
    assert client.get(url).status_code == 405


def test_remove_two_factor(client, root):
    user = UserFactory(username="marie")
    TOTPDevice.objects.create(user=user, name="Authenticator", confirmed=True)
    StaticDevice.objects.create(user=user, name="Backup codes", confirmed=True)
    assert b"Remove two-factor" in client.get(_edit(user)).content

    response = client.post(reverse("accounts:user_two_factor_reset", args=[user.pk]))
    assert response.url == f"{_edit(user)}?done=two-factor"
    assert not TOTPDevice.objects.filter(user=user).exists()
    assert not StaticDevice.objects.filter(user=user).exists()
    assert b"Remove two-factor" not in client.get(_edit(user)).content


def test_own_password_and_two_factor_go_through_the_profile(client, root):
    """They ask for the current password there; here an open session would be enough."""
    password = reverse("accounts:user_password", args=[root.pk])
    assert client.post(password, {"new_password1": PASSWORD, "new_password2": PASSWORD}).status_code == 403
    assert client.post(reverse("accounts:user_two_factor_reset", args=[root.pk])).status_code == 403
    root.refresh_from_db()
    assert root.check_password("test-pwd")
