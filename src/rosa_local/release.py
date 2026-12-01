"""A release of rosa-local: the statement its signature makes, whether a key rosa-local carries
signed it, where releases lie on a computer, side by side, and the one launcher its service runs,
which tries a version once before it is used.

A release is one tar for each platform, which the release job builds and signs, whose one folder is
``rosa-local/``, named by its SHA-256. The release key signs, with Ed25519, the statement of its
version, platform and SHA-256 (``statement``), and the website names the release to a computer with
that signature (``signature``, base64). A computer lays a release by itself only where its signature
verifies under a key of ``KEYS`` (``signed``), so that whoever takes the web host can offer it
nothing it will run (``rosa_local.update``). The check is RFC 8032's, written here in the standard
library, as the rest of the computer's part is. ``KEYS`` holds the release key's public half; its
private half is the release job's alone.

Releases lie side by side under ``ROOT``, each in its version's folder, ``current`` a link to the
one the person's launchers run, and each launcher of the person's ``~/.local/bin`` a link through it
(``lay``, ``use``). The website's install script extracts a release beside ``ROOT``, on its
filesystem, and runs its own interpreter on this module (``--lay``), which lays and uses the release
it is of.

Beside them lies the service's launcher (``LAUNCHER``), which serves with the version ``current``
names, but for a version on trial (``TRYING``, ``begin``): that one it serves once, marking it tried
(``TRIED``), and a version that ended before it kept itself (``keep``, which uses it) it sets aside
(``ASIDE``), serving ``current`` again. So a version that cannot even start costs one start of the
service. Laying is additive: only a version that keeps itself removes what it leaves behind, every
version but itself and the one before it (``keep``). The launcher is outside every version, so no
version that keeps itself writes it: ``--lay`` alone does (``launcher``), which a person runs as
they install.

It imports the standard library alone as it loads, since the builder reads its ``PLATFORMS``.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import platform as machine
import re
import shutil
import sys
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Any

# The Ed25519 public keys, raw and in base64, whose signature a computer takes: the release key's,
# which the release job holds.
KEYS: tuple[str, ...] = ("elt6crmEI2ykQ1gbMBMWclGU1K+I800VoLDqk1sct0o=",)
# Each platform a release is built for, by its system and machine, as the website's document names
# it, and this computer's (None where none is built).
PLATFORMS = {
    ("linux", "x86_64"): "linux-amd64",
    ("linux", "aarch64"): "linux-arm64",
    ("darwin", "arm64"): "mac",
}
PLATFORM = PLATFORMS.get((sys.platform, machine.machine()))
# Where releases lie, each in its version's folder, and the link to the one this computer runs.
ROOT = Path.home() / ".local/share/rosa-local"
CURRENT = "current"
# Where the person's launchers are linked from, and a release's launchers that its service alone
# runs, through ``LAUNCHER``, and that are linked from there for no one: the person's command is
# ``rosadelmar``, whose ``computer`` verbs are rosa-local's.
BIN = Path.home() / ".local/bin"
SERVICES = frozenset({"rosa-local"})
# Beside the releases: the service's launcher; the version on trial and how far the doctor got
# before it, one line; the mark that the launcher served it; and the versions set aside.
LAUNCHER, TRYING, TRIED, ASIDE = "rosa-local", "trying", "tried", "aside"
# What the launcher names the folder of the releases it serves from, to the rosa-local it starts
# (`rosa_local.update`): a rosa-local started otherwise updates nothing.
RELEASES = "ROSA_LOCAL_RELEASES"
_LAUNCHER = f"""#!/bin/sh
# rosa-local's service (rosa_local.release): the version on trial once, else the one in use.
root=$(dirname "$0")
export {RELEASES}="$root"
if [ -f "$root/{TRYING}" ]; then
  read -r version before < "$root/{TRYING}"
  if [ -e "$root/{TRIED}" ]; then
    mkdir -p "$root/{ASIDE}" && : > "$root/{ASIDE}/$version"
    rm -f "$root/{TRIED}" "$root/{TRYING}"
  else
    : > "$root/{TRIED}"
    exec "$root/$version/bin/rosa-local" service serve "$@"
  fi
fi
exec "$root/{CURRENT}/bin/rosa-local" service serve "$@"
"""

_VERSION = re.compile(r"[0-9]{1,6}(\.[0-9]{1,6}){0,3}")
_PLATFORM = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def statement(version: str, platform: str, sha256: str) -> bytes:
    """What a release's signature signs: one line of its version, platform and SHA-256, each held to
    its shape, so that no two releases make the same line."""
    for value, shape in ((version, _VERSION), (platform, _PLATFORM), (sha256, _SHA256)):
        if not isinstance(value, str) or not shape.fullmatch(value):
            raise ValueError(f"a release is not named by {value!r}")
    return f"rosa-local release {version} {platform} {sha256}\n".encode()


def signed(entry: Mapping[str, Any], platform: str, keys: Collection[str] = KEYS) -> bool:
    """Whether ``entry``, a release of the website's document for ``platform``, carries a signature
    that one of ``keys`` made of its statement."""
    try:
        message = statement(entry["version"], platform, entry["sha256"])
        signature = base64.b64decode(entry["signature"], validate=True)
    except (KeyError, TypeError, ValueError):
        return False
    return any(_verified(base64.b64decode(key, validate=True), message, signature) for key in keys)


# RFC 8032's Ed25519 verification (section 5.1.7), on its curve's points in extended coordinates.
_P = 2**255 - 19
_L = 2**252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_ROOT_OF_MINUS_ONE = pow(2, (_P - 1) // 4, _P)


def _x(y: int, sign: int) -> int | None:
    """The point's x of ``y``, whose low bit is ``sign``, or None where there is none."""
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P:
        x = x * _ROOT_OF_MINUS_ONE % _P
    if (x * x - xx) % _P or (x == 0 and sign):
        return None
    return _P - x if x & 1 != sign else x


def _point(encoded: bytes) -> tuple[int, int, int, int] | None:
    """The point 32 bytes encode, or None where they encode none."""
    y = int.from_bytes(encoded, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = None if y >= _P else _x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def _add(one: tuple[int, ...], other: tuple[int, ...]) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = one
    x2, y2, z2, t2 = other
    a, b = (y1 - x1) * (y2 - x2) % _P, (y1 + x1) * (y2 + x2) % _P
    c, d = 2 * t1 * t2 * _D % _P, 2 * z1 * z2 % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _times(scalar: int, point: tuple[int, ...]) -> tuple[int, ...]:
    total: tuple[int, ...] = (0, 1, 1, 0)
    while scalar:
        if scalar & 1:
            total = _add(total, point)
        point, scalar = _add(point, point), scalar >> 1
    return total


def _same(one: tuple[int, ...], other: tuple[int, ...]) -> bool:
    x1, y1, z1, _ = one
    x2, y2, z2, _ = other
    return (x1 * z2 - x2 * z1) % _P == 0 and (y1 * z2 - y2 * z1) % _P == 0


_GY = 4 * pow(5, _P - 2, _P) % _P
_G = (_x(_GY, 0), _GY, 1, _x(_GY, 0) * _GY % _P)


def _verified(public: bytes, message: bytes, signature: bytes) -> bool:
    """Whether ``signature`` is the Ed25519 signature of ``message`` by the key ``public``."""
    if len(public) != 32 or len(signature) != 64:
        return False
    key, r = _point(public), _point(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if key is None or r is None or s >= _L:
        return False
    k = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % _L
    return _same(_times(s, _G), _add(r, _times(k, key)))


def lay(tree: Path, version: str, root: Path = ROOT) -> Path:
    """The release folder ``tree``, extracted beside ``root``, on its filesystem, moved to
    ``version``'s folder under it: the release as it lies. A version already there stays as it is,
    and ``tree`` goes, since a version is one release to a computer that holds it; a release laid
    already, run on itself, stays where it lies."""
    target = root / version
    root.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.resolve() == tree.resolve():
        return target
    if target.exists():
        shutil.rmtree(tree)
    else:
        tree.rename(target)
    return target


def use(version: str, root: Path = ROOT, bin: Path = BIN) -> list[str]:
    """The person's launchers to run ``version``: ``current`` linked to its folder, by a rename, and
    each of its launchers linked from ``bin`` through ``current``, a link of ours to a launcher it
    lacks, which a version before it had, removed, and none to one its service alone runs
    (``SERVICES``). What is the person's own at a launcher's name, a file or a link to anywhere but
    ``root``, is left as it is, and their names are returned."""
    _link(root / CURRENT, version)
    bin.mkdir(parents=True, exist_ok=True)
    left = []
    for launcher in sorted((root / version / "bin").iterdir()):
        named = bin / launcher.name
        if launcher.name in SERVICES:
            continue
        if (named.exists() or named.is_symlink()) and not _ours(named, root):
            left.append(launcher.name)
            continue
        _link(named, root / CURRENT / "bin" / launcher.name)
    _swept(bin, root)
    return left


def links(bin: Path = BIN, root: Path = ROOT) -> list[Path]:
    """The links of ours in ``bin``, each to a release under ``root``: what an uninstall removes."""
    return [named for named in bin.glob("*") if _ours(named, root)]


def _swept(bin: Path, root: Path) -> None:
    """Each link of ours in ``bin`` that leads to nothing now, gone."""
    for named in bin.iterdir():
        if _ours(named, root) and not named.exists():
            named.unlink()


def launcher(root: Path = ROOT) -> None:
    """The service's launcher written beside the releases under ``root``, whole."""
    _written(root / LAUNCHER, _LAUNCHER, 0o755)


def begin(version: str, before: int, root: Path = ROOT) -> None:
    """``version``, laid, on trial: the launcher serves it once, at its next start, and it keeps
    itself only where its doctor gets as far as ``before``, how far it got before it
    (``rosa_local.doctor.Report.reach``, ``rosa_local.host``); one set aside before is so no
    more."""
    (root / TRIED).unlink(missing_ok=True)
    (root / ASIDE / version).unlink(missing_ok=True)
    _written(root / TRYING, f"{version} {before}\n", 0o644)


def trial(root: Path = ROOT) -> tuple[str, int] | None:
    """The version on trial and how far the doctor got before it, where one is."""
    try:
        version, before = (root / TRYING).read_text().split()
    except (OSError, ValueError):
        return None
    return version, int(before)


def keep(version: str, root: Path = ROOT, bin: Path = BIN) -> list[str]:
    """``version``, which was on trial, kept: used, and on trial no more; then what it leaves behind
    gone (``_pruned``), and each link of ours from ``bin`` that led into it."""
    before = os.readlink(root / CURRENT) if (root / CURRENT).is_symlink() else None
    left = use(version, root, bin)
    (root / TRYING).unlink(missing_ok=True)
    (root / TRIED).unlink(missing_ok=True)
    _pruned(version, before, root)
    _swept(bin, root)
    return left


def versions(root: Path = ROOT) -> list[str]:
    """The versions laid under ``root``, each its folder."""
    if not root.is_dir():
        return []
    return [
        path.name
        for path in root.iterdir()
        if _VERSION.fullmatch(path.name) and path.is_dir() and not path.is_symlink()
    ]


def _pruned(kept: str, before: str | None, root: Path) -> None:
    """What ``kept``, now in use, leaves behind under ``root``: every version's folder but its own,
    the one in use before it (``before``, to go back to) and one newer laid since and not set aside,
    which waits to be tried (``rosa_local.update.waiting``); the marks of the versions set aside
    that are not newer than it, which nothing offers again. A version set aside that is newer keeps
    its mark, so that it is not offered again, and loses its folder."""
    # Here alone, so that the builder, which runs with no library of the lock, reads `PLATFORMS`.
    from rosa_local.site import newer

    set_aside = aside(root)
    for version in versions(root):
        if version in (kept, before) or (newer(version, kept) and version not in set_aside):
            continue
        shutil.rmtree(root / version)
    for version in set_aside:
        if not newer(version, kept):
            (root / ASIDE / version).unlink()


def aside(root: Path = ROOT) -> set[str]:
    """The versions tried here that ended before they kept themselves."""
    folder = root / ASIDE
    return {path.name for path in folder.iterdir()} if folder.is_dir() else set()


def laid(root: Path = ROOT) -> bool:
    """Whether this rosa-local is a release laid under ``root``: its interpreter is the release's
    own, at ``ROOT/VERSION/python/bin/``."""
    return Path(sys.executable).resolve().parents[2].parent == root.resolve()


def _written(path: Path, text: str, mode: int) -> None:
    """``path`` holding ``text`` with ``mode``, put in place by one rename."""
    fresh = path.with_name(f".{path.name}.new")
    fresh.write_text(text)
    fresh.chmod(mode)
    fresh.replace(path)


def _ours(named: Path, root: Path) -> bool:
    """Whether a launcher's name is a link of ours, to a release under ``root``."""
    return named.is_symlink() and Path(os.readlink(named)).is_relative_to(root)


def _link(path: Path, target: Path | str) -> None:
    """``path`` a link to ``target``, put in place by one rename."""
    fresh = path.with_name(f".{path.name}.new")
    fresh.unlink(missing_ok=True)
    fresh.symlink_to(target)
    fresh.replace(path)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Lay the release this interpreter is of, and use it."
    )
    parser.add_argument("--lay", action="store_true", required=True, help="lay it and use it")
    parser.parse_args(argv)
    # Here alone, so that the builder, which runs with no library of the lock, reads `PLATFORMS`.
    from rosa_local.site import VERSION

    # This interpreter is the release's own, at TREE/python/bin/.
    tree = Path(sys.executable).resolve().parents[2]
    laid = lay(tree, VERSION)
    launcher()
    # A trial an update left pending goes: the person laid this one, which a pending trial of an
    # older version would otherwise replace at the service's next start. So does each newer version
    # laid here, set aside, since a host tries one that waits (`rosa_local.update.waiting`): a
    # person who goes back to this one by hand stays on it.
    (ROOT / TRYING).unlink(missing_ok=True)
    (ROOT / TRIED).unlink(missing_ok=True)
    from rosa_local.site import newer

    for version in versions():
        if newer(version, VERSION):
            (ROOT / ASIDE).mkdir(exist_ok=True)
            (ROOT / ASIDE / version).touch()
    for name in use(VERSION):
        print(f"rosadelmar: {BIN / name} is a file of yours, left as it is", file=sys.stderr)
    print(f"rosadelmar {VERSION} is laid at {laid} and is the one this computer runs")


if __name__ == "__main__":
    main()


__all__ = [
    "ASIDE",
    "BIN",
    "CURRENT",
    "KEYS",
    "LAUNCHER",
    "PLATFORM",
    "PLATFORMS",
    "RELEASES",
    "ROOT",
    "SERVICES",
    "TRIED",
    "TRYING",
    "aside",
    "begin",
    "keep",
    "laid",
    "launcher",
    "lay",
    "links",
    "main",
    "signed",
    "statement",
    "trial",
    "use",
    "versions",
]
