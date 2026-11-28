"""The page a new device opens to trust this Mac's certificate authority.

Behind a shared Caddy (PHORESIS_SHARED_CADDY_DIR, docs/INSTALL-MAC.md), the certificate is signed by
the authority of the app that holds port 443. That app may publish a plain-HTTP page from which a
phone or a computer installs the authority, and say so in two files next to its sites folder:

    <sites folder>/../welcome.url    the address of that page (http://<this Mac>.local/...)
    <sites folder>/../www/ca.crt     the authority, as PEM

Phoresis only reads them, to show the address, its QR code and the fingerprint to compare. Without a
shared Caddy, or with one that publishes no such page, there is nothing to show.
"""

from __future__ import annotations

import hashlib
import ssl
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings


@dataclass(frozen=True)
class DevicePage:
    url: str
    fingerprint: str  # SHA-256 of the authority, AA:BB:... as browsers and `security` print it


def device_page() -> DevicePage | None:
    """The page to open on a new device, or None when no shared Caddy publishes one."""
    sites = (getattr(settings, "PHORESIS_SHARED_CADDY_DIR", "") or "").strip()
    if not sites:
        return None
    base = Path(sites).expanduser().parent
    try:
        url = (base / "welcome.url").read_text(encoding="utf-8").strip()
        pem = (base / "www" / "ca.crt").read_text(encoding="ascii")
        der = ssl.PEM_cert_to_DER_cert(pem.strip())
    except (OSError, ValueError):
        return None
    # The page is plain HTTP on purpose (the device does not trust the authority yet), and the file
    # is another program's: anything else than one http:// address is not shown as a link.
    if not url.startswith("http://") or any(c.isspace() or c in "\"'<>" for c in url):
        return None
    digest = hashlib.sha256(der).hexdigest().upper()
    return DevicePage(url=url, fingerprint=":".join(digest[i : i + 2] for i in range(0, len(digest), 2)))
