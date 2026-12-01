"""Where the website says all a computer reaches is: its document, ``/.well-known/rosa-local.json``.

A computer keeps one address of ours, the website's origin (``ORIGIN``), and reads the rest from the
document the website serves there:
``{"site", "relay", "relay_wire", "min_version", "releases"}``. The site is where a person pairs the
computer (``rosa_local.pair``), the relay is what ``rosa_local.host`` dials, ``relay_wire`` the
newest way of dialling it a computer may take (``rosa_local.relay.DIAL``; 1 where it names none,
which every relay serves), ``min_version`` the oldest rosa-local the relay still serves, and
``releases`` each platform's release, ``{"version", "url", "sha256", "bytes"}``.
So a move of the website or the relay changes no computer: the next read of the document names the
new place.

A read follows a redirect only to an origin of ours (``ALLOWED``) over HTTPS, or within the
computer's own loopback, and takes a document only where the site and the relay it names are such
origins too (``ours``, ``wss`` as ``https`` and ``ws`` as ``http``), so that no answer moves a
computer to someone else's relay; a website its person names, as a development website is, may name
any. A request that carries the computer's key, or a code that pairs it, follows no redirect at all
(``KEYED``), since urllib sends every header on to wherever one points, ``http://`` too. Each good
read is kept whole beside the computer's key (``KEPT``), by a rename, and a read that fails, the
website out of reach or its answer not a document, goes on with that copy; with none, with the
addresses the website held when this rosa-local was built (``RELAY``).
"""

from __future__ import annotations

import ipaddress
import os
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from runtime._json import json

# The website's origin, the one address of ours a computer keeps.
ORIGIN = "https://app.rosadelmar.com"
# The relay as the website named it when this rosa-local was built: used only until a document is
# read.
RELAY = "wss://relay.rosadelmar.com"
# This rosa-local, as the document's `min_version` is compared with, and the version of each package
# it is built into. A release is a version: a change a computer must take
# names a new one, and a build of the same version from a later commit is the same release to a
# computer that holds it, which its package's SHA-256 alone tells apart.
VERSION = "1.6.6"
# How rosa-local names itself to the website and the relay, which hold its version against
# `min_version` too: the relay refuses a computer below it as `outdated`.
USER_AGENT = f"rosa-local/{VERSION}"
# Where the document is, at the website's origin.
WELL_KNOWN = "/.well-known/rosa-local.json"
# The domains whose hosts a redirect of the document may lead to, each itself or a host under it.
ALLOWED = ("rosadelmar.com", "rosadelmar.org")
# Where the last good document is kept, beside the computer's key (`rosa_local.pair.KEY`).
KEPT = Path("~/.config/rosa-local/site.json")
_SECONDS = 15


class NotOurs(Exception):
    """A redirect of the document to an origin that is not ours."""


@dataclass(frozen=True)
class Document:
    """What the website says a computer reaches: its page, its relay, the oldest rosa-local the
    relay serves, each platform's release, and the newest wire a computer may dial the relay by."""

    site: str
    relay: str
    min_version: str = "0.0.0"
    releases: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    relay_wire: int = 1

    @classmethod
    def of(cls, said: Any) -> Document:
        """The document the website said, checked field by field; ``ValueError`` where it is not
        one."""
        if not isinstance(said, dict):
            raise ValueError("the document is not an object")
        site, relay = said.get("site"), said.get("relay")
        if not isinstance(site, str) or not site.startswith(("https://", "http://")):
            raise ValueError(f"the document's site is not an address: {site!r}")
        if not isinstance(relay, str) or not relay.startswith(("wss://", "ws://")):
            raise ValueError(f"the document's relay is not a relay's address: {relay!r}")
        least = said.get("min_version", "0.0.0")
        _parts(least)
        releases = said.get("releases") or {}
        if not isinstance(releases, dict):
            raise ValueError("the document's releases are not an object")
        for platform, release in releases.items():
            if not isinstance(release, dict):
                raise ValueError(f"the release for {platform} is not an object")
            missing = {"version", "url", "sha256", "bytes"} - set(release)
            if missing:
                raise ValueError(f"the release for {platform} lacks {sorted(missing)}")
        wire = said.get("relay_wire", 1)
        if not isinstance(wire, int) or wire < 1:
            raise ValueError(f"the document's relay_wire is not a wire's number: {wire!r}")
        return cls(site.rstrip("/"), relay.rstrip("/"), least, releases, wire)

    def as_json(self) -> dict[str, Any]:
        return {
            "site": self.site,
            "relay": self.relay,
            "min_version": self.min_version,
            "releases": dict(self.releases),
            "relay_wire": self.relay_wire,
        }

    def outdated(self, version: str = VERSION) -> bool:
        """Whether ``version`` is older than the oldest the relay serves."""
        return _parts(version) < _parts(self.min_version)


def reinstall(page: str = ORIGIN) -> str:
    """The one line that lays the newest rosadelmar on this computer from the website at ``page``
    and sets it up again, keeping the key it keeps and so its pairing (the website's install
    script, ``--update``): what puts right a rosa-local the relay refuses as outdated where its own
    update cannot, the release the website names being signed by no key it carries. It is the same
    line whatever the version, so an older rosa-local says it and the website shows it."""
    return f"curl -fsSL {page.rstrip('/')}/install.sh | sh -s -- --update"


def newer(version: str, than: str = VERSION) -> bool:
    """Whether ``version`` is a later rosa-local than ``than``, this one unless named."""
    return _parts(version) > _parts(than)


def _parts(version: Any) -> tuple[int, ...]:
    if not isinstance(version, str):
        raise ValueError(f"a version is not text: {version!r}")
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:
        raise ValueError(f"a version is not dotted numbers: {version!r}") from None


def ours(address: str) -> bool:
    """Whether ``address`` is an origin a computer may be sent to: HTTPS on a host of ``ALLOWED``,
    or the computer's own loopback."""
    parts = urllib.parse.urlsplit(address)
    host = (parts.hostname or "").lower()
    if parts.scheme in ("http", "https") and _loopback(host):
        return True
    return parts.scheme == "https" and any(
        host == domain or host.endswith(f".{domain}") for domain in ALLOWED
    )


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _Ours(urllib.request.HTTPRedirectHandler):
    """Follows a redirect of the document only to an origin of ours."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        if not ours(newurl):
            raise NotOurs(f"the website sent the document to {newurl}, which is not ours")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Redirected(OSError):
    """A redirect of a request that carries the computer's key or a code that pairs it, which
    follows none."""


class _Stays(urllib.request.HTTPRedirectHandler):
    """Follows no redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise Redirected(f"{req.full_url} was sent to {newurl}, and a key follows no redirect")


# What opens every request that carries the computer's key, or a code that pairs it.
KEYED = urllib.request.build_opener(_Stays)


def fetch(origin: str = ORIGIN, *, named: bool = False) -> Document:
    """The document at ``origin``, read now: ``OSError`` where it is out of reach, ``ValueError``
    where its answer is not a document, ``NotOurs`` where it was sent elsewhere or names a site or
    a relay not ours. An origin its person ``named`` (a development website) need not be one of
    ours, nor the addresses its document names; its redirects must."""
    if not named and not ours(origin):
        raise NotOurs(f"{origin} is not an origin of ours")
    request = urllib.request.Request(
        f"{origin.rstrip('/')}{WELL_KNOWN}", headers={"User-Agent": USER_AGENT}
    )
    opener = urllib.request.build_opener(_Ours)
    with opener.open(request, timeout=_SECONDS) as response:
        document = Document.of(json.loads(response.read()))
    # The relay's address by HTTP: wss://… is https://…, and ws://… http://….
    relay = f"http{document.relay.removeprefix('ws')}"
    if not named and not (ours(document.site) and ours(relay)):
        raise NotOurs(f"the document names {document.site} and {document.relay}, not both ours")
    return document


def kept(path: Path = KEPT) -> Document | None:
    """The last good document, where one is kept and still reads as one."""
    try:
        return Document.of(json.loads(path.expanduser().read_bytes()))
    except (OSError, ValueError):
        return None


def keep(document: Document, path: Path = KEPT) -> None:
    """``document`` kept whole at ``path``, by a rename, in a folder only its user may enter when it
    makes that folder."""
    path = path.expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, scratch = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as file:
            file.write(json.dumps(document.as_json()))
        os.replace(scratch, path)
    except BaseException:
        Path(scratch).unlink(missing_ok=True)
        raise


@dataclass(frozen=True)
class Read:
    """A document and where it came from: ``site`` (read now), ``kept`` (the last good copy, the
    website out of reach) or ``built`` (neither: the addresses this rosa-local was built with); and
    why a read now failed, where it did."""

    document: Document
    source: str
    failed: str | None = None


def read(origin: str | None = None, path: Path = KEPT) -> Read:
    """The document now, else the last good copy, else the addresses this rosa-local was built with.
    A document read now is kept. An origin its person names (``origin``, or ``ROSA_LOCAL_SITE``), as
    a development website is, is read even where it is not one of ours; a redirect of it is still
    followed only to one of ours. Any answer that is not a document goes on with the copy."""
    named = origin or os.environ.get("ROSA_LOCAL_SITE")
    origin = (named or ORIGIN).rstrip("/")
    try:
        document = fetch(origin, named=named is not None)
    except Exception as error:  # noqa: BLE001 - whatever the website answered, the copy stands
        failed = f"{type(error).__name__}: {error}"
        copy = kept(path)
        if copy is not None:
            return Read(copy, "kept", failed)
        return Read(Document(origin, RELAY), "built", failed)
    try:
        keep(document, path)
    except OSError:
        pass
    return Read(document, "site")


__all__ = [
    "ALLOWED",
    "KEPT",
    "KEYED",
    "ORIGIN",
    "RELAY",
    "USER_AGENT",
    "VERSION",
    "WELL_KNOWN",
    "Document",
    "NotOurs",
    "Read",
    "Redirected",
    "fetch",
    "keep",
    "kept",
    "ours",
    "read",
    "reinstall",
]
