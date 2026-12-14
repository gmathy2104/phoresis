"""The errors page (dashboard/errors.py): who gets in, what it draws, what its buttons do."""

from __future__ import annotations

import pytest

from django.contrib.auth.models import Group
from django.urls import reverse

from accounts.permissions import GROUP_ADMIN
from accounts.tests.factories import UserFactory
from phoresis_core.error_handling.utils import generate_error_signature
from phoresis_core.models import ErrorLog, ErrorResolution

pytestmark = pytest.mark.django_db

PAGE = reverse("dashboard:errors")
ACTION = reverse("dashboard:errors_action")
SIGNATURE = generate_error_signature("ValueError", "/app/src/gel_analyzer/views/api.py", "api_crop", 12)


def _crash(**fields) -> ErrorLog:
    defaults = {
        "level": "ERROR",
        "message": "the crop <b>failed</b>",
        "source_type": ErrorLog.SOURCE_TYPE_HTTP,
        "error_id": f"PHOR-20261214-{ErrorLog.objects.count():06d}",
        "exception_type": "ValueError",
        "exception_text": "Traceback (most recent call last):\n  ...\nValueError: bad crop",
        "error_signature": SIGNATURE,
        "app_label": "gel_analyzer",
        "view_name": "gel_analyzer:api_crop",
        "http_method": "POST",
        "request_path": "/api/crop/",
        "request_data": {"GET": {"x": ["1"]}},
    }
    return ErrorLog.objects.create(**{**defaults, **fields})


@pytest.fixture
def root(client):
    user = UserFactory(username="root", is_staff=True, is_superuser=True)
    client.force_login(user)
    return user


# ── who gets in ─────────────────────────────────────────────────────────────────────────


def test_anonymous_is_sent_to_the_login_page(client):
    for response in (client.get(PAGE), client.post(ACTION, {"action": "reopen"})):
        assert response.status_code == 302
        assert reverse("accounts:login") in response.url


@pytest.mark.parametrize("staff", [False, True])
def test_only_a_superuser_gets_in(client, staff):
    """Not the Admin group, not staff: a traceback names paths, parameters and people."""
    user = UserFactory(username="adm", is_staff=staff)
    user.groups.add(Group.objects.get(name=GROUP_ADMIN))
    client.force_login(user)
    row = _crash()

    assert client.get(PAGE).status_code == 403
    assert client.post(ACTION, {"action": "ack_row", "row": row.pk}).status_code == 403
    assert client.post(ACTION, {"action": "resolve", "key": SIGNATURE}).status_code == 403
    row.refresh_from_db()
    assert not row.is_acknowledged
    assert not ErrorResolution.objects.exists()


def test_the_menu_shows_the_link_to_superusers_only(client):
    client.force_login(UserFactory(username="lab"))
    assert PAGE.encode() not in client.get(reverse("dashboard:home")).content
    client.force_login(UserFactory(username="root", is_superuser=True))
    assert f'href="{PAGE}"'.encode() in client.get(reverse("dashboard:home")).content


# ── what it draws ───────────────────────────────────────────────────────────────────────


def test_an_empty_log_is_a_page_not_an_error(client, root):
    response = client.get(PAGE)
    assert response.status_code == 200
    assert b"No error in this period." in response.content
    assert b"Pick an error" in response.content


@pytest.mark.parametrize("address", ["", "?tab=rows", "?days=1", "?days=90&kind=crash&status=all&sort=count"])
def test_the_page_draws_an_error_in_every_view(client, root, address):
    row = _crash(user=root)
    content = client.get(PAGE + address).content.decode()
    assert "ValueError" in content
    assert row.error_id in content
    assert "the crop &lt;b&gt;failed&lt;/b&gt;" in content  # the message is text, never markup
    assert "ValueError: bad crop" in content
    assert "gel_analyzer:api_crop" in content


def test_a_broken_address_is_still_a_page(client, root):
    _crash()
    assert client.get(PAGE + "?days=abc&page=999&o=-1&g=nope&kind=%00").status_code == 200


def test_the_search_finds_a_reference(client, root):
    row = _crash()
    assert client.get(PAGE, {"q": row.error_id}).context["group_count"] == 1
    assert client.get(PAGE, {"q": "PHOR-none"}).context["group_count"] == 0


# ── what its buttons do ─────────────────────────────────────────────────────────────────


def test_acknowledging_a_row_comes_back_to_the_same_view(client, root):
    row = _crash()
    response = client.post(ACTION, {"action": "ack_row", "row": row.pk, "return_query": "days=30&tab=rows"})
    assert response.url == f"{PAGE}?days=30&tab=rows&done=acknowledged#erd-detail"
    row.refresh_from_db()
    assert row.is_acknowledged and row.acknowledged_by == root
    assert b"Acknowledged." in client.get(response.url).content


def test_resolve_then_reopen(client, root):
    _crash()
    response = client.post(ACTION, {"action": "resolve", "key": SIGNATURE, "note": "fixed in v1.4.1"})
    assert response.url == f"{PAGE}?done=resolved#erd-detail"
    resolution = ErrorResolution.objects.get()
    assert (resolution.error_key, resolution.resolved_by, resolution.note) == (SIGNATURE, root, "fixed in v1.4.1")
    assert b"fixed in v1.4.1" in client.get(PAGE + "?status=resolved").content

    assert client.post(ACTION, {"action": "reopen", "key": SIGNATURE}).url == f"{PAGE}?done=reopened#erd-detail"
    assert not ErrorResolution.objects.exists()


def test_acknowledging_an_error_marks_its_rows(client, root):
    _crash()
    _crash()
    assert "done=acknowledged" in client.post(ACTION, {"action": "ack_group", "key": SIGNATURE}).url
    assert not ErrorLog.objects.filter(is_acknowledged=False).exists()


@pytest.mark.parametrize(
    "form",
    [
        {"action": "resolve", "key": "not-a-key"},
        {"action": "resolve", "key": "a" * 32},
        {"action": "nope", "key": SIGNATURE},
        {"action": "ack_row", "row": "x"},
        {},
    ],
)
def test_an_unknown_action_or_error_changes_nothing(client, root, form):
    row = _crash()
    assert client.post(ACTION, form).url == f"{PAGE}?done=unknown#erd-detail"
    row.refresh_from_db()
    assert not row.is_acknowledged
    assert not ErrorResolution.objects.exists()


def test_the_way_back_is_rebuilt_never_taken_as_an_address(client, root):
    response = client.post(
        ACTION, {"action": "reopen", "key": SIGNATURE, "return_query": "next=//evil.example&days=30"}
    )
    assert response.url == f"{PAGE}?days=30&done=reopened#erd-detail"


def test_a_get_on_the_action_does_nothing(client, root):
    assert client.get(ACTION).url == f"{PAGE}#erd-detail"
