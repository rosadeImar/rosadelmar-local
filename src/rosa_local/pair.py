"""A computer paired through the website, with a key of its own that opens the relay alone.

The website gives the key by the device flow of RFC 8628 once the computer's person approves it, or
at once for a setup code the website made for its signed-in person (``redeem``), which the line it
shows them carries (the website's install script, ``--setup``), so that pairing needs no approval.
It opens nothing of the site, and lasts until its person revokes it on the website's Settings,
Connections.

Run as ``rosa-local pair --name NAME [--site SITE] [--key-file FILE]`` (``rosa_local.cli``), it asks
the website's page at ``SITE`` (``rosa_local.relay.SITE`` unless named) to pair this computer as
``NAME``, and prints where its person approves it and the code they type there: the page takes no
code from its address (RFC 8628 §5.4), so that a link someone else sends cannot pair their computer.
Where a graphical session is at hand, it opens that address in the person's browser by
``webbrowser``; on a terminal alone it does not, since ``webbrowser`` would start a text browser
there that holds the terminal while the pairing waits. It then asks for the key every ``interval``
seconds the website names, five more from each ``slow_down`` on, until the website gives it, once
its person approves, or says they declined it (``access_denied``) or its code expired
(``expired_token``), which end it with why and write nothing. It writes the key once, whole or not
at all, by a rename: to ``FILE``, ``~/.config/rosa-local/computer-key`` unless named, readable by
its user alone, in a folder only its user may enter when it makes that folder. It prints the
computer's name as the website keeps it and whose it became, the email of the person who approved it
and the organisation they approved it in, as the website gives them with the key, so that a code
someone else approved first is seen; and never the key, which the host dials the relay with
(``python -m rosa_local.host --token-file FILE``).
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rosa_local import site
from rosa_local.relay import SITE
from rosa_local.site import KEYED
from runtime._json import json

# Where the key is kept unless named.
KEY = Path("~/.config/rosa-local/computer-key")
# How long the website may take to answer one request.
_SECONDS = 30
# What a setup code the website will not redeem leaves: the device flow.
_WITHOUT = " (without it, setup pairs this computer by a code you approve at {site}/computer)"
# What RFC 8628 adds to the interval at each ``slow_down``.
_SLOWER = 5


class Ended(Exception):
    """A pairing that ended with no key, and why."""


def _post(site: str, route: str, body: Mapping[str, Any]) -> tuple[int, bytes]:
    """The website's status and answer to ``body`` at its computers' ``route``, following no
    redirect (``KEYED``): each carries a code, or answers with one or with the key."""
    request = urllib.request.Request(
        f"{site}/api/v1/computers/{route}",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "rosa-local-pair"},
        method="POST",
    )
    try:
        with KEYED.open(request, timeout=_SECONDS) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read()


def _answer(route: str, status: int, answer: bytes) -> dict[str, Any]:
    """The website's document, from a 200 or a device flow's 400; any other answer ends it."""
    if status in (200, 400):
        try:
            return json.loads(answer)
        except ValueError:
            pass
    raise Ended(f"the website answered {route} with {status}: {answer.decode(errors='replace')}")


def _keep(key: str, path: Path) -> None:
    """``key`` at ``path``, whole or not at all, readable by its user alone."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(f"{key}\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _event(**said: Any) -> None:
    """One JSON line of a pairing, for an agent to read (``--json``)."""
    print(json.dumps(said), flush=True)


def pair(name: str, site: str, path: Path, *, lines: bool = False) -> dict[str, Any]:
    """This computer paired as ``name`` by its person at ``site``, its key kept at ``path``: the
    website's answer less the key, the computer's name as it keeps it and whose it became
    (``email``, and ``org``, ``{id, name}``, the organisation it was approved in). With ``lines``,
    the code goes as one JSON line, ``{"event": "code", "verification_uri", "user_code",
    "expires_in"}``, so that an agent can send it to the website's ``computer`` tool, and no
    browser opens."""
    status, answer = _post(site, "pair", {"name": name})
    asked = _answer("pair", status, answer)
    if status != 200:
        raise Ended(f"the website would not pair {name}: {asked}")
    code, page = asked["user_code"], asked["verification_uri"]
    if lines:
        _event(
            event="code",
            verification_uri=page,
            user_code=code,
            expires_in=asked.get("expires_in"),
            name=name,
        )
    else:
        print(
            f"To pair this computer as {name}, open\n  {page}\nand type the code {code} there.",
            flush=True,
        )
        if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            webbrowser.open(page)
    interval = asked["interval"]
    while True:
        time.sleep(interval)
        status, answer = _post(site, "token", {"device_code": asked["device_code"]})
        given = _answer("token", status, answer)
        if status == 200:
            _keep(given.pop("key"), path)
            return given
        error = given.get("error")
        if error == "slow_down":
            interval += _SLOWER
        elif error == "access_denied":
            raise Ended(f"{name} was declined at {site}")
        elif error == "expired_token":
            raise Ended(f"the code {code} expired before {name} was approved: pair it again")
        elif error != "authorization_pending":
            raise Ended(f"the website ended the pairing of {name}: {given}")


def redeem(code: str, name: str, site: str, path: Path) -> dict[str, Any] | None:
    """This computer paired as ``name`` by a setup ``code`` the website made for its signed-in
    person, with no approval, its key kept at ``path`` as ``pair`` keeps it: the website's answer
    less the key, as ``pair`` returns it. None where the code names a release alone and carries no
    right to pair (403), so that its person approves it by ``pair``; ``Ended`` where the website
    knows no such code (404), or it is spent or has expired (410)."""
    status, answer = _post(site, "redeem", {"code": code, "name": name})
    if status == 403:
        return None
    if status == 404:
        raise Ended(f"{site} knows no setup code {code}{_WITHOUT.format(site=site)}")
    if status == 410:
        raise Ended(f"the setup code {code} is spent or has expired{_WITHOUT.format(site=site)}")
    if status != 200:
        raise Ended(f"the website answered redeem with {status}: {answer.decode(errors='replace')}")
    given = _answer("redeem", status, answer)
    _keep(given.pop("key"), path)
    return given


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="rosa-local pair", description=__doc__.split("\n")[0])
    parser.add_argument("--name", required=True, help="this computer's name, as its person sees it")
    parser.add_argument(
        "--site",
        help=f"the website's page; unless named, the one its document at {SITE} names",
    )
    parser.add_argument(
        "--key-file",
        type=Path,
        default=KEY,
        metavar="FILE",
        help=f"where the computer's key is kept, {KEY} unless named",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help='JSON lines for an agent: {"event": "code", …}, then "paired" or "failed"',
    )
    arguments = parser.parse_args(argv)
    path = arguments.key_file.expanduser()
    page = arguments.site or site.read(path=path.parent / site.KEPT.name).document.site
    try:
        paired = pair(arguments.name, page.rstrip("/"), path, lines=arguments.json)
    except (Ended, OSError) as error:
        if arguments.json:
            _event(event="failed", error=str(error))
            sys.exit(1)
        sys.exit(f"rosa-local pair: {error}")
    # A service that ended on the refused key serves again on the new one.
    from rosa_local import service

    service.again()
    said(paired, path, lines=arguments.json)


def said(paired: Mapping[str, Any], path: Path, *, lines: bool = False) -> None:
    """Whose the computer became, as its person reads it or, with ``lines``, as one JSON line."""
    org = paired["org"]["name"] or paired["org"]["id"]
    if lines:
        _event(event="paired", name=paired["name"], email=paired["email"], org=org)
        return
    whose = f"the computer of {paired['email']} in {org}"
    print(f"Paired as {paired['name']}, {whose}: its key is in {path}.")


__all__ = ["KEY", "Ended", "main", "pair", "redeem", "said"]


if __name__ == "__main__":
    main()
