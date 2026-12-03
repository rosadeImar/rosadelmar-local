"""Serving as a service of the person's, not a process of a terminal.

Serving is no background process of the agent that set it up, whose labs would end with that agent's
session: it is the person's own service, started at their login, which runs this rosa-local's
``rosa_local.host`` with the arguments its ``on`` was given and is started again ten seconds after
it ends, but for the two ends that ask the person for something: a refused key (``UNPAIRED``), which
pairs again, and an outdated rosa-local (``OUTDATED``), which updates. A rosa-local laid among the
releases (``rosa_local.release.laid``) serves through their launcher (``program``), which serves a
version on trial once, so that it updates itself (``rosa_local.update``).

- On Linux, a systemd user unit, ``rosa-local.service``, kept while they are logged out where they
  allow it (lingering), its arguments kept in ``~/.config/rosa-local/host.env``. What it runs, its
  agents and all they start, holds at most ``MEMORY`` of the computer's memory together, and what is
  killed at that ends alone, the service and its agents going on: an agent's commands and jobs are
  killed before it (``rosa_local.isolation.FIRST``). An update's first start writes the unit as it
  is now (``serve``).
- On a Mac, a LaunchAgent, ``com.rosadelmar.rosa-local`` in ``~/Library/LaunchAgents``, its
  arguments in its file, which launchd starts again after any end in error: so it runs the
  package's ``rosa-local service serve``, which ends with 0 at the host's two ends that ask the
  person (``agent``, ``serve``). It logs to ``~/Library/Logs``. macOS says so in a notification,
  Background Items Added, and lists it in its Login Items by its program's name, ``rosa-local``.

Run as ``rosa-local service on [--root ROOT] [--cache CACHE] [--token-file KEY]``, its folders
``ROOT`` and ``CACHE`` unless named, ``rosa-local service off`` and ``rosa-local service status``
(JSON: ``{"on", "active", "launched"}``). It names no labs home: its agents run on its setups,
one for each program on its own login folder (``rosa_local.setups.defaults``).
"""

from __future__ import annotations

import argparse
import os
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

from rosa_local import host, release
from rosa_local.pair import KEY
from runtime._json import json

UNIT = "rosa-local.service"
UNITS = Path("~/.config/systemd/user")
ENVIRONMENT = Path("~/.config/rosa-local/host.env")
LABEL = "com.rosadelmar.rosa-local"
AGENT = Path(f"~/Library/LaunchAgents/{LABEL}.plist")
LOG = Path("~/Library/Logs/rosa-local.log")
# Where a computer serves from unless its person names other folders: its runs' sessions, and the
# cache of what it fetches.
ROOT = Path("~/rosa-local/runs")
CACHE = Path("~/rosa-local/cache")
# What a Mac's agent finds its programs on, which launchd gives none of the person's: those its
# person installed, Homebrew's and /usr/local's, before the system's, as a lab's shell has them.
_MAC_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
MAC = sys.platform == "darwin"
# The most of the computer's memory that what a Linux service runs holds, the rest its person's.
MEMORY = "80%"
# What `launchctl bootstrap` ended with when the service was turned on from an agent's sandboxed
# shell, where a terminal's worked.
_SANDBOXED = 5


def program() -> list[str]:
    """What serves: the releases' launcher where this rosa-local is one of them, else this
    rosa-local's host, on a Mac by its package's ``rosa-local`` (``launcher``)."""
    if release.laid():
        return [str(release.ROOT / release.LAUNCHER)]
    return (
        [str(launcher()), "service", "serve"] if MAC else [sys.executable, "-m", "rosa_local.host"]
    )


def launched() -> bool:
    """Whether the service, as it is written, serves through the releases' launcher, which serves a
    version on trial at its next start."""
    start = str(release.ROOT / release.LAUNCHER)
    try:
        if MAC:
            return plistlib.loads(AGENT.expanduser().read_bytes())["ProgramArguments"][0] == start
        return f"ExecStart={start} " in (UNITS.expanduser() / UNIT).read_text()
    except (OSError, ValueError, KeyError, IndexError):
        return False


def unit(start: list[str]) -> str:
    """The unit's text: ``start`` (``program``), with the arguments ``host.env`` keeps."""
    return f"""[Unit]
Description=rosa-local: serve this computer's runs
Wants=network-online.target
After=network-online.target

[Service]
EnvironmentFile=%h/.config/rosa-local/host.env
ExecStart={" ".join(start)} $ROSA_LOCAL_ARGUMENTS
Restart=on-failure
RestartSec=10
RestartPreventExitStatus={host.UNPAIRED} {host.OUTDATED}
MemoryMax={MEMORY}
OOMPolicy=continue

[Install]
WantedBy=default.target
"""


def arguments(root: Path, cache: Path, key: Path = KEY) -> list[str]:
    """``rosa_local.host``'s arguments for the service: its root, key and cache."""
    return [str(root), "--token-file", str(key), "--cache", str(cache)]


def _written() -> list[str]:
    """The arguments the service as written serves with, none where it is not written."""
    try:
        if MAC:
            return plistlib.loads(AGENT.expanduser().read_bytes())["ProgramArguments"]
        return shlex.split(ENVIRONMENT.expanduser().read_text().strip().partition("=")[2])
    except (FileNotFoundError, KeyError, ValueError):
        return []


def served() -> Path:
    """The root the service as written serves its runs' sessions from, the one before its key
    (``arguments``), else ``ROOT``."""
    argv = _written()
    return Path(argv[argv.index("--token-file") - 1]) if "--token-file" in argv[1:] else ROOT


def launcher(python: str = sys.executable) -> Path:
    """The package's ``rosa-local`` beside this rosa-local's interpreter (``python/bin/``), which a
    Mac's agent runs, so that macOS names its item in Login Items ``rosa-local``, not ``sh``."""
    return Path(python).resolve().parents[2] / "bin" / "rosa-local"


def agent(argv: list[str], start: list[str]) -> dict[str, Any]:
    """A Mac's LaunchAgent: ``start`` (``program``), which serves with ``argv`` through ``rosa-local
    service serve`` (``serve``), so that launchd starts it again only after an end in error; and
    Standard, not Background, which launchd would slow."""
    return {
        "Label": LABEL,
        "ProgramArguments": [*start, *argv],
        "EnvironmentVariables": {"PATH": _MAC_PATH},
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 10,
        "ProcessType": "Standard",
        "StandardOutPath": str(LOG.expanduser()),
        "StandardErrorPath": str(LOG.expanduser()),
    }


def serve(argv: list[str]) -> None:
    """The host with ``argv``, as a Mac's agent and the releases' launcher run it: ending 0 where it
    ended asking its person for something (a refused key, an outdated rosa-local), since launchd
    starts an agent again after any end in error and cannot be told which. The unit the launcher
    runs it in, where an older rosa-local wrote it, is first written as this one writes it, and
    holds from then on."""
    unit_file = UNITS.expanduser() / UNIT
    if not MAC and launched() and unit_file.read_text() != (text := unit(program())):
        unit_file.write_text(text)
        _systemctl("daemon-reload", check=False)
        # A reload holds a running unit to no limit of memory it did not start with.
        _systemctl("set-property", "--runtime", UNIT, f"MemoryMax={MEMORY}", check=False)
    try:
        host.main(argv)
    except SystemExit as end:
        if end.code in (host.UNPAIRED, host.OUTDATED):
            sys.exit(0)
        raise


def _launchctl(*words: str) -> int:
    return subprocess.run(["/bin/launchctl", *words], capture_output=True).returncode


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _systemctl(*words: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["systemctl", "--user", *words], check=check, capture_output=True, text=True
    )


def on(argv: list[str]) -> None:
    """The service written with ``argv`` as the host's, and started, again where it ran: on a Mac
    its agent, loaded; on Linux its unit, enabled, and lingering asked for with no password prompt,
    so that it serves while its person is logged out, where they may. The rosa-local that wrote it
    is the one that serves."""
    start = program()
    if MAC:
        if not Path(start[0]).is_file():
            raise OSError(f"serve from rosa-local's package: no rosa-local at {start[0]}")
        path = AGENT.expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        LOG.expanduser().parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(plistlib.dumps(agent(argv, start)))
        _launchctl("bootout", f"{_domain()}/{LABEL}")
        if (code := _launchctl("bootstrap", _domain(), str(path))) != 0:
            # A file launchd did not take would read as on.
            path.unlink()
            if code == _SANDBOXED:
                raise OSError(
                    f"launchctl bootstrap ended {code}, as it does when the service is turned on "
                    "from an agent's sandboxed shell: run `rosadelmar computer setup` in a "
                    "terminal of yours"
                )
            raise OSError(f"launchctl bootstrap ended {code}")
        return
    units = UNITS.expanduser()
    units.mkdir(parents=True, exist_ok=True)
    (units / UNIT).write_text(unit(start))
    environment = ENVIRONMENT.expanduser()
    environment.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    environment.write_text(f"ROSA_LOCAL_ARGUMENTS={shlex.join(argv)}\n")
    _systemctl("daemon-reload")
    _systemctl("enable", UNIT)
    # Started again where it runs, so that the rosa-local that wrote it is the one that serves.
    _systemctl("restart", UNIT)
    subprocess.run(
        ["loginctl", "--no-ask-password", "enable-linger"], check=False, capture_output=True
    )


def off() -> None:
    """The service stopped and its agent or unit gone, so that nothing is left to start it."""
    if MAC:
        _launchctl("bootout", f"{_domain()}/{LABEL}")
        AGENT.expanduser().unlink(missing_ok=True)
        return
    _systemctl("disable", "--now", UNIT, check=False)
    (UNITS.expanduser() / UNIT).unlink(missing_ok=True)
    _systemctl("daemon-reload", check=False)


def status() -> dict[str, Any]:
    """Whether the service is on (``on``: its agent's file, its unit enabled), running
    (``active``), and serving through the releases' launcher (``launched``), which a service a
    checkout wrote does not, so that whoever installed a release beside it knows to turn it on
    again."""
    if MAC:
        on = AGENT.expanduser().is_file()
        if not on:
            return {"on": False, "active": False, "launched": False}
        said = subprocess.run(
            ["/bin/launchctl", "print", f"{_domain()}/{LABEL}"], capture_output=True, text=True
        )
        running = said.returncode == 0 and "state = running" in said.stdout
        return {"on": True, "active": running, "launched": launched()}
    try:
        enabled = _systemctl("is-enabled", UNIT, check=False).stdout.strip() == "enabled"
        active = _systemctl("is-active", UNIT, check=False).stdout.strip() == "active"
    except OSError:
        return {"on": False, "active": False, "launched": False}
    return {"on": enabled, "active": active, "launched": launched()}


def again() -> None:
    """The service started again where it is on: after a new pairing, which a refused key's end
    (``UNPAIRED``, which the service does not restart on) waits for. Nothing where it is not on."""
    if MAC:
        if AGENT.expanduser().is_file():
            _launchctl("kickstart", "-k", f"{_domain()}/{LABEL}")
        return
    try:
        if status()["on"]:
            _systemctl("restart", UNIT, check=False)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> None:
    given = sys.argv[1:] if argv is None else argv
    if given[:1] == ["serve"]:
        serve(given[1:])
        return
    parser = argparse.ArgumentParser(prog="rosa-local service", description=__doc__.split("\n")[0])
    verbs = parser.add_subparsers(dest="verb", required=True)
    start = verbs.add_parser("on", help="serve as a service of yours, from now and at each login")
    start.add_argument("--root", type=Path, default=ROOT, help=f"{ROOT} unless named")
    start.add_argument("--cache", type=Path, default=CACHE, help=f"{CACHE} unless named")
    start.add_argument("--token-file", type=Path, default=KEY)
    verbs.add_parser("off", help="serve no more")
    verbs.add_parser("status", help="whether it serves (JSON)")
    said = parser.parse_args(argv)
    try:
        if said.verb == "on":
            on(
                arguments(
                    said.root.expanduser().resolve(),
                    said.cache.expanduser().resolve(),
                    said.token_file.expanduser().resolve(),
                )
            )
        elif said.verb == "off":
            off()
        print(json.dumps(status()))
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"rosa-local service: {getattr(error, 'stderr', None) or error}")


__all__ = [
    "AGENT",
    "CACHE",
    "ENVIRONMENT",
    "LABEL",
    "UNIT",
    "agent",
    "again",
    "arguments",
    "launched",
    "launcher",
    "main",
    "off",
    "on",
    "program",
    "ROOT",
    "serve",
    "status",
    "unit",
]


if __name__ == "__main__":
    main()
