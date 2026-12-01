"""The public site of the Mac install (scripts/mac/phoresis.sh, docs/INSTALL-MAC.md).

Phoresis reached from the Internet under a public name: a tunnel that runs on the Mac calls the
socle's Caddy on a local port. The script is run for real, against a stand-in for the socle that
records its calls, with launchd and curl replaced: nothing of the Mac is touched.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from django.test import RequestFactory

from accounts.security import client_ip
from phoresis_core.error_handling.utils import get_client_ip

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "mac" / "phoresis.sh"
PUBLIC = "phoresis.example.org"
APP = "phoresis-trial"

# The script is the macOS install: it is not meant to run anywhere else.
mac_only = pytest.mark.skipif(sys.platform != "darwin", reason="scripts/mac/phoresis.sh is the macOS install")

FAKE_SOCLE = """#!/bin/bash
here="$(cd "$(dirname "$0")/.." && pwd -P)"
printf '%s\\n' "$*" >>"$here/calls"
case "$1" in
  active) exit 0 ;;
  paths)
    printf 'sites=%s\\nnames=%s\\npki=%s\\n' "$here/var/sites" "$here/var/names" "$here/var/pki"
    [ -f "$here/old" ] || echo "public_port=8480"
    ;;
  add)
    if [ -f "$here/refuse" ]; then echo "socle: refused" >&2; exit 1; fi
    cp "$4" "$here/var/sites/$2.caddy"
    ;;
  remove) rm -f "$here/var/sites/$2.caddy" ;;
esac
"""


class Sandbox:
    def __init__(self, tmp: Path):
        self.home = tmp / "home"
        self.socle = tmp / "socle"
        self.sites = self.socle / "var" / "sites"
        self.other_sites = tmp / "other caddy" / "sites"
        self.env_file = tmp / "phoresis.env"
        bin_dir = tmp / "bin"
        for folder in (self.home, self.sites, self.other_sites, self.socle / "bin", bin_dir):
            folder.mkdir(parents=True)
        fake = self.socle / "bin" / "socle"
        fake.write_text(FAKE_SOCLE)
        fake.chmod(0o755)
        # No service of this Mac is ever seen as loaded, nothing is asked over HTTP.
        for tool in ("launchctl", "curl"):
            stub = bin_dir / tool
            stub.write_text("#!/bin/bash\nexit 1\n")
            stub.chmod(0o755)
        self.path = f"{bin_dir}:/usr/bin:/bin:/usr/sbin:/sbin"
        self.write_env(PHORESIS_SHARED_CADDY_DIR=str(self.sites.resolve()))

    def write_env(self, **values: str) -> None:
        lines = {
            "PHORESIS_HOSTNAME": "phoresis.local",
            "PHORESIS_HTTPS_PORT": "443",
            "PHORESIS_WEB_PORT": "28710",
            "PHORESIS_SOCLE_DIR": str(self.socle),
        } | values
        self.env_file.write_text("".join(f"{key}={value}\n" for key, value in lines.items()))

    def run(self, *args: str) -> subprocess.CompletedProcess:
        env = {
            "HOME": str(self.home),
            "PATH": self.path,
            "PHORESIS_ENV_FILE": str(self.env_file),
            "PHORESIS_LABEL_PREFIX": f"local.{APP}",
        }
        return subprocess.run(  # noqa: S603
            ["/bin/bash", str(SCRIPT), *args], env=env, capture_output=True, text=True, check=False
        )

    def republish(self) -> subprocess.CompletedProcess:
        """What `install` and `restart` do with the site, without their services."""
        return self.run("shared-caddy", "use", str(self.sites))

    def env(self, key: str) -> str:
        found = [line.split("=", 1)[1] for line in self.env_file.read_text().splitlines() if line.startswith(f"{key}=")]
        return found[-1] if found else ""

    @property
    def site(self) -> str:
        return (self.sites / f"{APP}.caddy").read_text()

    @property
    def calls(self) -> list[str]:
        return (self.socle / "calls").read_text().splitlines()


@pytest.fixture
def sandbox(tmp_path) -> Sandbox:
    return Sandbox(tmp_path)


def blocks(site: str) -> list[str]:
    """The site blocks of a file: each from its address line to its closing brace."""
    return re.findall(r"^[^\s#][^\n]* \{\n.*?^\}$", site, flags=re.M | re.S)


def without_visitor_lines(block: str) -> str:
    """A block with nothing but the rules: no address, no first directive, no line about the visitor."""
    lines = block.splitlines()[2:]
    kept = [line for line in lines if not re.match(r"\t+header_up X-(Forwarded-For|Forwarded-Proto|Real-IP) ", line)]
    # A proxy that only held such lines is the bare proxy of the local site.
    return re.sub(r" \{\n\t+\}", "", "\n".join(kept))


@mac_only
def test_without_a_public_name_the_site_is_the_local_one_alone(sandbox):
    result = sandbox.republish()
    assert result.returncode == 0, result.stdout + result.stderr
    (local,) = blocks(sandbox.site)
    assert local.startswith("https://phoresis.local {\n\timport shared_tls\n")
    assert "CF-Connecting-IP" not in sandbox.site and "public_site" not in sandbox.site
    assert "X-Forwarded" not in sandbox.site, "Caddy writes them itself, from the connection"
    assert "PUBLIC" not in result.stdout + result.stderr
    assert sandbox.env("DJANGO_ALLOWED_HOSTS") == "phoresis.local,127.0.0.1"
    assert sandbox.env("DJANGO_CSRF_TRUSTED_ORIGINS") == "https://phoresis.local"
    assert not [call for call in sandbox.calls if call.startswith("paths")], "the socle is not even asked"


@mac_only
@pytest.mark.parametrize("archive", ["", "/Volumes/Disk/Phoresis/media"])
def test_a_public_name_adds_a_second_site_with_the_same_rules(sandbox, archive):
    sandbox.write_env(PHORESIS_SHARED_CADDY_DIR=str(sandbox.sites.resolve()), PHORESIS_MEDIA_ARCHIVE_ROOT=archive)
    sandbox.republish()
    alone = sandbox.site

    result = sandbox.run("public-host", "set", PUBLIC)
    assert result.returncode == 0, result.stdout + result.stderr
    local, public = blocks(sandbox.site)
    assert local == blocks(alone)[0], "the local site does not change"
    assert public.startswith(f"http://{PUBLIC}:8480 {{\n\timport public_site\n")
    assert "shared_tls" not in public and "tls " not in public, "no certificate of the socle: its CA is local"
    assert without_visitor_lines(public) == "\n".join(local.splitlines()[2:]).replace(
        "\n\t\theader_up X-Real-IP {remote_host}", ""
    ), "the same rules, in the same order"

    # Every request handed to Django says who the visitor is: the proxy, the media check, the archive.
    upstreams = public.count("127.0.0.1:28710")
    assert upstreams == (3 if archive else 2)
    assert public.count("header_up X-Forwarded-For {http.request.header.CF-Connecting-IP}") == upstreams
    assert public.count("header_up X-Real-IP {http.request.header.CF-Connecting-IP}") == upstreams
    assert public.count("header_up X-Forwarded-Proto https") == upstreams
    assert "{remote_host}" not in public, "the connection is the tunnel's"
    forward_auth = public.split("forward_auth 127.0.0.1:28710 {", 1)[1].split("}", 1)[0]
    assert "uri /api/auth/media/" in forward_auth and "CF-Connecting-IP" in forward_auth
    assert "CF-Connecting-IP" not in local, "any device of the network could write that header"

    add = [call for call in sandbox.calls if call.startswith("add ")][-1]
    assert add.endswith(" --names phoresis.local"), "the public name does not go into the certificate"
    assert sandbox.env("PHORESIS_PUBLIC_HOSTNAME") == PUBLIC
    assert sandbox.env("DJANGO_ALLOWED_HOSTS") == f"phoresis.local,{PUBLIC},127.0.0.1"
    assert sandbox.env("DJANGO_CSRF_TRUSTED_ORIGINS") == f"https://phoresis.local,https://{PUBLIC}"
    assert f"https://{PUBLIC}" in result.stdout and "Access" in result.stdout


@mac_only
def test_public_host_off_puts_everything_back(sandbox):
    sandbox.republish()
    alone = sandbox.site
    sandbox.run("public-host", "set", PUBLIC)
    result = sandbox.run("public-host", "off")
    assert result.returncode == 0, result.stdout + result.stderr
    assert sandbox.site == alone
    assert sandbox.env("PHORESIS_PUBLIC_HOSTNAME") == ""
    assert sandbox.env("DJANGO_ALLOWED_HOSTS") == "phoresis.local,127.0.0.1"
    assert sandbox.env("DJANGO_CSRF_TRUSTED_ORIGINS") == "https://phoresis.local"


@mac_only
def test_the_name_written_in_the_env_file_is_read_in_lower_case(sandbox):
    sandbox.write_env(
        PHORESIS_SHARED_CADDY_DIR=str(sandbox.sites.resolve()), PHORESIS_PUBLIC_HOSTNAME="Phoresis.Example.org"
    )
    result = sandbox.republish()
    assert result.returncode == 0, result.stdout + result.stderr
    assert blocks(sandbox.site)[1].startswith(f"http://{PUBLIC}:8480 {{")
    assert PUBLIC in sandbox.env("DJANGO_ALLOWED_HOSTS").split(",")
    status = sandbox.run("public-host", "status")
    assert f"Public name: {PUBLIC}" in status.stdout


BAD_NAMES = [
    "https://phoresis.example.org",
    "phoresis.example.org:8480",
    "phoresis.example.org/path",
    "phoresis.local",
    "phoresis",
    "203.0.113.7",
    ".example.org",
    "phoresis..example.org",
    "phoresis.example.org.",
    "phoresis_app.example.org",
    "a.example.org,b.example.org",
]


@mac_only
@pytest.mark.parametrize("name", BAD_NAMES)
def test_a_name_that_is_not_a_plain_public_name_is_refused_and_the_local_site_served(sandbox, name):
    sandbox.write_env(PHORESIS_SHARED_CADDY_DIR=str(sandbox.sites.resolve()), PHORESIS_PUBLIC_HOSTNAME=name)
    result = sandbox.republish()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PHORESIS_PUBLIC_HOSTNAME refused" in result.stdout
    (local,) = blocks(sandbox.site)
    assert local.startswith("https://phoresis.local {")
    assert sandbox.env("DJANGO_ALLOWED_HOSTS") == "phoresis.local,127.0.0.1"

    sandbox.write_env(PHORESIS_SHARED_CADDY_DIR=str(sandbox.sites.resolve()))
    refused = sandbox.run("public-host", "set", name)
    assert refused.returncode != 0 and "plain public name" in refused.stdout + refused.stderr
    assert sandbox.env("PHORESIS_PUBLIC_HOSTNAME") == ""


@mac_only
def test_a_socle_too_old_for_public_sites_still_serves_the_local_one(sandbox):
    (sandbox.socle / "old").touch()
    sandbox.write_env(PHORESIS_SHARED_CADDY_DIR=str(sandbox.sites.resolve()), PHORESIS_PUBLIC_HOSTNAME=PUBLIC)
    result = sandbox.republish()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "no port for public sites" in result.stdout
    assert len(blocks(sandbox.site)) == 1

    sandbox.write_env(PHORESIS_SHARED_CADDY_DIR=str(sandbox.sites.resolve()))
    refused = sandbox.run("public-host", "set", PUBLIC)
    assert refused.returncode != 0
    assert sandbox.env("PHORESIS_PUBLIC_HOSTNAME") == ""


@mac_only
def test_without_the_socle_a_public_name_is_said_to_be_ignored(sandbox):
    # A shared Caddy that is not the socle's: the file is written there, without a public site.
    other = str(sandbox.other_sites.resolve())
    sandbox.write_env(PHORESIS_SHARED_CADDY_DIR=other, PHORESIS_PUBLIC_HOSTNAME=PUBLIC)
    result = sandbox.run("shared-caddy", "use", other)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "needs the socle" in result.stdout
    site = (sandbox.other_sites / f"{APP}.caddy").read_text()
    assert len(blocks(site)) == 1 and PUBLIC not in site
    assert PUBLIC not in sandbox.env("DJANGO_ALLOWED_HOSTS")

    refused = sandbox.run("public-host", "set", PUBLIC)
    assert refused.returncode != 0 and "needs the socle" in refused.stdout + refused.stderr


@mac_only
def test_a_site_the_socle_refuses_leaves_the_env_file_as_it_was(sandbox):
    sandbox.republish()
    (sandbox.socle / "refuse").touch()
    result = sandbox.run("public-host", "set", PUBLIC)
    assert result.returncode != 0
    assert sandbox.env("PHORESIS_PUBLIC_HOSTNAME") == ""
    assert sandbox.env("DJANGO_ALLOWED_HOSTS") == "phoresis.local,127.0.0.1"
    assert len(blocks(sandbox.site)) == 1


@mac_only
def test_an_extra_name_keeps_the_public_site(sandbox):
    sandbox.run("public-host", "set", PUBLIC)
    result = sandbox.run("extra-host", "add", "lab.local")
    assert result.returncode == 0, result.stdout + result.stderr
    local, public = blocks(sandbox.site)
    assert local.startswith("https://phoresis.local, https://lab.local {")
    assert public.startswith(f"http://{PUBLIC}:8480 {{")
    assert sandbox.env("DJANGO_ALLOWED_HOSTS") == f"phoresis.local,lab.local,{PUBLIC},127.0.0.1"
    assert [call for call in sandbox.calls if call.startswith("add ")][-1].endswith(" --names phoresis.local,lab.local")


# ── what Django makes of it ─────────────────────────────────────────────────────────────

PROD_PROBE = """
import json
from django.conf import settings
print(json.dumps({"hosts": settings.ALLOWED_HOSTS, "origins": settings.CSRF_TRUSTED_ORIGINS,
                  "proxy": settings.SECURE_PROXY_SSL_HEADER}))
"""


def test_prod_settings_accept_the_public_name_the_script_wrote():
    """The two lines `write_host_settings` writes, read by phoresis.settings.prod (a fresh process:
    settings are computed at import)."""
    env = os.environ | {
        "DJANGO_SETTINGS_MODULE": "phoresis.settings.prod",
        "DJANGO_SECRET_KEY": "not-a-secret",
        "DJANGO_ALLOWED_HOSTS": f"phoresis.local,127.0.0.1,{PUBLIC}",
        "DJANGO_CSRF_TRUSTED_ORIGINS": f"https://phoresis.local,https://{PUBLIC}",
        "PYTHONPATH": str(ROOT / "src"),
    }
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", PROD_PROBE], cwd=ROOT, env=env, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    seen = json.loads(result.stdout.splitlines()[-1])
    assert PUBLIC in seen["hosts"] and "phoresis.local" in seen["hosts"]
    assert seen["origins"] == ["https://phoresis.local", f"https://{PUBLIC}"]
    assert seen["proxy"] == ["HTTP_X_FORWARDED_PROTO", "https"], "the public site says https itself"


def test_both_readers_of_the_address_take_the_one_the_public_site_writes():
    """The public site replaces X-Forwarded-For by one address, Cloudflare's CF-Connecting-IP: the
    lockout (last entry) and the error log (first entry) then read the same visitor."""
    request = RequestFactory().get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.7")
    assert client_ip(request) == "203.0.113.7"
    assert get_client_ip(request) == "203.0.113.7"
    # Nothing in the header (a call that did not come through Cloudflare): the tunnel's own address.
    direct = RequestFactory().get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="")
    assert client_ip(direct) == "127.0.0.1"
    assert get_client_ip(direct) == "127.0.0.1"
