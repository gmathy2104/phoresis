"""The card that sends a new device to the page where it trusts this Mac (accounts/device_trust.py)."""

import hashlib
import ssl

import pytest

from django.urls import reverse

from accounts.device_trust import device_page
from accounts.tests.factories import UserFactory

URL = "http://some-mac.local/socle/"
DER = b"not a real certificate, the fingerprint is of these bytes"


@pytest.fixture
def shared_caddy(tmp_path, settings):
    """A shared Caddy's folder: sites/, and next to it the two files of its device page."""
    sites = tmp_path / "sites"
    sites.mkdir()
    (tmp_path / "www").mkdir()
    (tmp_path / "www" / "ca.crt").write_text(ssl.DER_cert_to_PEM_cert(DER), encoding="ascii")
    (tmp_path / "welcome.url").write_text(URL + "\n", encoding="utf-8")
    settings.PHORESIS_SHARED_CADDY_DIR = str(sites)
    return tmp_path


def test_no_shared_caddy_no_page(settings) -> None:
    settings.PHORESIS_SHARED_CADDY_DIR = ""
    assert device_page() is None


def test_page_gives_the_address_and_the_fingerprint(shared_caddy) -> None:
    page = device_page()
    assert page is not None
    assert page.url == URL
    digest = hashlib.sha256(DER).hexdigest().upper()
    assert page.fingerprint.replace(":", "") == digest
    assert page.fingerprint.count(":") == 31


def test_shared_caddy_without_a_device_page(shared_caddy) -> None:
    (shared_caddy / "welcome.url").unlink()
    assert device_page() is None


def test_unreadable_authority_is_no_page(shared_caddy) -> None:
    (shared_caddy / "www" / "ca.crt").write_text("garbage", encoding="ascii")
    assert device_page() is None


@pytest.mark.parametrize(
    "address",
    [
        "https://some-mac.local/socle/",
        "javascript:alert(1)",
        "http://a.local/ http://b.local/",
        'http://a.local/"><b>',
        "",
    ],
)
def test_only_one_plain_http_address_is_shown(shared_caddy, address) -> None:
    (shared_caddy / "welcome.url").write_text(address, encoding="utf-8")
    assert device_page() is None


@pytest.mark.django_db
def test_profile_shows_the_card(client, shared_caddy) -> None:
    client.force_login(UserFactory())
    response = client.get(reverse("accounts:profile"))
    body = response.content.decode()
    assert "Trust this Mac on a new device" in body
    assert f'href="{URL}"' in body
    assert device_page().fingerprint in body
    assert "<svg" in body


@pytest.mark.django_db
def test_profile_without_a_shared_caddy_has_no_card(client, settings) -> None:
    settings.PHORESIS_SHARED_CADDY_DIR = ""
    client.force_login(UserFactory())
    response = client.get(reverse("accounts:profile"))
    assert response.status_code == 200
    assert "Trust this Mac on a new device" not in response.content.decode()
