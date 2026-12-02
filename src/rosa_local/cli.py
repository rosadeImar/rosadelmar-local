"""``rosa-local``, the one command of a computer that serves its person's runs' labs, the same on a
Mac and on Linux:

- ``rosa-local setup [--code CODE] [--name NAME] [--wait SECONDS] [--json]``: pairs the computer
  where it keeps no key, by the setup ``CODE`` the website's line carries where it has one and that
  code may pair (``pair.redeem``, no approval), else by its person's one browser step (``rosa-local
  pair``); says the sign-in of each program whose own folder holds no login or one that has ended
  (``sign_in``: its harness's own, which its person runs);
  serves as its person's service from its folders (``rosa-local service on``); and reads the doctor
  while it fails on what passes by itself (the service starting, the relay out of reach) until
  ``--wait`` has gone, exiting with its code. It reads no stdin, which under ``curl | sh`` is the
  script, and says each step as it begins, a line, or with ``--json`` as ``{"event": "step", "step",
  "said"}``; a step that fails says why and that ``rosa-local setup`` run again goes on from there,
  with ``--json`` as ``{"event": "failed", "error"}``;
- ``rosa-local status [--json]``: the doctor's reading, its service's beside it;
- ``rosa-local update [--now] [on|off]``: the newer release the relay names to this computer's key,
  which a key rosa-local carries signed, laid, one set aside here tried again, and left for its
  host, which starts no new turn for a few minutes and tries it once no lab is mid-turn
  (``rosa_local.update``), keeping it once it has connected and its doctor gets as far as before; at
  once where its service is not running, as after an outdated rosa-local's end, or with ``--now``,
  which first says how many labs are mid-turn, each told its turn was cut as its service starts
  again to try it; where there is none it takes, why, and the website's one line that reinstalls
  the newest and keeps this computer's key (``site.reinstall``), for a rosa-local too old for the
  relay whose newest release is signed by no key it carries; ``on``
  and ``off`` turn the host's own updates on and off: off, its host neither asks for one nor tries
  one this command laid, which ``--now`` and a version on trial do whatever they say;
- ``rosa-local doctor``, ``rosa-local pair`` and ``rosa-local service on|off|status``: each its
  module's (``rosa_local.doctor``, ``rosa_local.pair``, ``rosa_local.service``), with its words.

Its folders are the service's unless named (``rosa_local.service.ROOT``, ``CACHE``), its setups
``rosa_local.setups.defaults``'s, and its key is ``rosa_local.pair.KEY``.
"""

from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import time
from pathlib import Path

from rosa_local import doctor, host, pair, release, service, setups, site, update
from rosa_local.relay import Unpaired
from runtime._json import json

# How often setup reads the doctor again while it waits for it to pass, and the checks it waits on:
# those that pass by themselves, a service that is starting and a relay out of reach a while. Any
# other asks the person for something.
POLL_SECONDS = 5.0
WAITED = (doctor.SERVICE_OFF, doctor.UNREACHED)
# How often a command run where no service serves asks whether a newer release is named to this
# computer, and the mark beside the releases of when it last asked.
NOTICE_SECONDS = 24 * 3600.0
ASKED = ".asked"
# What setup and status take of each verb's own: the verbs that are a module's.
VERBS = {"doctor": doctor.main, "pair": pair.main, "service": service.main}


def paired(name: str, code: str | None, as_json: bool) -> Path:
    """This computer paired where it keeps no key, by the setup ``code`` where one is given and it
    may pair (``pair.redeem``, no approval), else by its person's one browser step; its key's path.
    ``rosadelmar login`` is this alone, its service left as it is."""
    key = pair.KEY.expanduser()
    if not key.is_file():
        page = site.read(path=key.parent / site.KEPT.name).document.site.rstrip("/")
        answer = None
        if code:
            _step(as_json, "pair", f"pairing as {name} by its setup code")
            answer = pair.redeem(code, name, page, key)
            if answer is None:
                _step(
                    as_json,
                    "pair",
                    "the setup code carries no right to pair this computer: approve it at the page",
                )
        if answer is None:
            answer = pair.pair(name, page, key, lines=as_json)
        pair.said(answer, key, lines=as_json)
    elif code:
        _step(as_json, "pair", f"paired already, by the key in {key}: the code is not used")
    return key


def setup(arguments: argparse.Namespace) -> int:
    """Pair where no key is kept, by the setup code where one is given and it may pair, say the
    sign-in of the programs that need it, serve, and the doctor's code once it passes or the wait
    ends; each step said as it begins."""
    key = paired(arguments.name, arguments.code, arguments.json)
    folders = [Path(folder).expanduser().resolve() for folder in arguments.folders]
    for folder in folders:
        folder.mkdir(parents=True, exist_ok=True)
    home = setups.HOME.expanduser()
    for row in setups.defaults(home):
        sign_in(row)
    _step(arguments.json, "service", "turning this computer's service on")
    service.on(service.arguments(*folders, key.resolve()))
    _step(arguments.json, "doctor", f"reading the doctor, for up to {arguments.wait:g} seconds")
    deadline = time.monotonic() + arguments.wait
    while True:
        report = doctor.check(key, home, True)
        if report.code not in WAITED or time.monotonic() >= deadline:
            break
        time.sleep(POLL_SECONDS)
    _said(report, arguments.json)
    return report.code


def _step(as_json: bool, step: str, words: str) -> None:
    """One step of setup as it begins: a plain line, or with ``as_json`` one an agent reads."""
    if as_json:
        print(json.dumps({"event": "step", "step": step, "said": words}), flush=True)
    else:
        print(f"rosadelmar: {words}", flush=True)


def sign_in(row: setups.Setup) -> None:
    """Where this computer has ``row``'s harness (``setups.lacks``) and its folder holds no login,
    or one that has ended (``Login.live``), its harness's own sign-in said
    (``setups.signing_in``), which its person runs: rosa-local signs nothing in. Of a harness it
    lacks it says nothing: the doctor says to install one where none is."""
    program = row.program
    if program is None or program.login is None or row.folder is None:
        return
    if setups.lacks(program) is not None or program.login.live(row.folder.absolute()):
        return
    print(
        f"rosadelmar: {program.name} is installed but not signed in: sign in with "
        f"`{setups.signing_in(program, row.folder)}`",
        file=sys.stderr,
        flush=True,
    )


def status(arguments: argparse.Namespace) -> int:
    """The doctor's reading and the service's, and the doctor's code."""
    report = doctor.check(pair.KEY.expanduser(), setups.HOME.expanduser(), True)
    _said(report, arguments.json, service=service.status())
    return report.code


def updated(arguments: argparse.Namespace) -> int:
    """The host's own updates turned on or off; else the newer release this computer takes laid,
    for its running host to try once no lab is mid-turn, or, with ``--now`` or where its service is
    not running, on trial at once, its service started again to try it; where no service serves
    through the releases, as on a computer whose service was never turned on, used at once."""
    key = pair.KEY.expanduser()
    if arguments.switch is not None:
        update.turn(key, arguments.switch == "on")
        print(f"rosadelmar: this computer's service updates itself: {arguments.switch}")
        return 0
    document = site.read(path=key.parent / site.KEPT.name).document
    if not key.is_file():
        print(
            "rosadelmar update: this computer keeps no key, which names the release it takes: "
            "`rosadelmar computer setup` pairs it",
            file=sys.stderr,
        )
        return 1
    if not release.laid():
        print(
            "rosadelmar update: this rosadelmar is not one of the releases under "
            f"{release.ROOT}: install by the one line ({document.site}/computer)",
            file=sys.stderr,
        )
        return 1
    entry, said = update.offered(document.relay, key.read_text().strip(), release.ROOT, again=True)
    if entry is None:
        # Not every reason is the computer's to mend, and one is no fault at all (it is the newest):
        # where the doctor says it is too old for the relay, the website's line reinstalls the
        # newest, whatever key signed it, and keeps this computer's key.
        print(
            f"rosadelmar update: {said}. Where `rosadelmar computer doctor` says this rosadelmar "
            "is older than the relay serves (11), reinstall the newest by the website's line, "
            f"which keeps this computer's key: `{site.reinstall(document.site)}`",
            file=sys.stderr,
        )
        return 1
    update.lay(entry, release.ROOT)
    # Tried again, as its person asks by hand: one set aside is no more.
    (release.ROOT / release.ASIDE / entry["version"]).unlink(missing_ok=True)
    if not service.launched() or not service.status()["on"]:
        # No service serves here, so nothing is cut and nothing tries it: it is kept at once.
        release.keep(entry["version"])
        print(f"rosadelmar: {said} is laid and in use: no service serves here, so none was cut")
        return 0
    running = service.status()["active"]
    if running and not arguments.now:
        if update.off(key):
            print(
                f"rosadelmar: {said} is laid, but this computer's service updates itself: off, so "
                "it does not try it: `rosadelmar update on` lets it, once no agent is mid-turn, or "
                "`rosadelmar update --now` tries it now"
            )
            return 0
        print(
            f"rosadelmar: {said} is laid: this computer's service starts no new turn for up to "
            f"{update.HOLD_SECONDS / 60:g} minutes and tries it once no agent is mid-turn, keeping "
            "it once it has connected and its doctor gets as far as before (`rosadelmar update "
            "--now` tries it now, cutting the turns under way)"
        )
        return 0
    mid = host.turning(service.served().expanduser() / host.SERVING) if running else 0
    if mid:
        print(f"rosadelmar update: {mid} agent(s) mid-turn here, each told its turn was cut")
    if (reach := doctor.measured(key, setups.HOME.expanduser())) is None:
        print(
            "rosadelmar update: the doctor could not read this computer now (the relay out of "
            "reach, or its own failure above): try again later",
            file=sys.stderr,
        )
        return 1
    release.begin(entry["version"], reach, release.ROOT)
    service.again()
    print(
        f"rosadelmar: {said} is laid and on trial: the service serves it now and keeps it once "
        "it has connected and its doctor gets as far as before"
    )
    return 0


def notice() -> str | None:
    """Once a day, where this is a release and no service serves here to update itself, nor has its
    person turned updates off: the newer release the relay names to this computer's key, in one
    line that says ``rosadelmar update`` lays it; else None. It asks only once a day whatever the
    answer, and a relay out of reach, or one that refuses the key, is asked again the next day."""
    key, asked = pair.KEY.expanduser(), release.ROOT / ASKED
    if not release.laid() or not key.is_file() or update.off(key):
        return None
    try:
        if time.time() - asked.stat().st_mtime < NOTICE_SECONDS:
            return None
    except FileNotFoundError:
        pass
    if service.launched() and service.status()["on"]:
        return None
    asked.touch()
    document = site.read(path=key.parent / site.KEPT.name).document
    try:
        entry, said = update.offered(document.relay, key.read_text().strip(), release.ROOT)
    except (Unpaired, OSError, ValueError):
        # A key the relay refuses, or a relay out of reach, is the doctor's to say, not this line's.
        return None
    if entry is None:
        return None
    return f"{said} is out: `rosadelmar update` lays it (`rosadelmar update off` stops this line)"


def _said(report: doctor.Report, as_json: bool, **more) -> None:
    if as_json:
        print(json.dumps({**report.as_json(), **more}), flush=True)
        return
    doctor.printed(report)
    for name, value in more.items():
        print(f"{name}: {json.dumps(value)}")


def main(argv: list[str] | None = None, prog: str = "rosa-local") -> None:
    """The command, as ``prog`` names it: ``rosa-local``, or ``rosadelmar computer`` for the command
    that holds it (``rosadelmar.cli``)."""
    given = sys.argv[1:] if argv is None else argv
    if given[:1] and given[0] in VERBS:
        VERBS[given[0]](given[1:])
        return
    parser = argparse.ArgumentParser(
        prog=prog, description="One command for a computer that serves its runs' agents."
    )
    verbs = parser.add_subparsers(dest="verb", required=True, metavar="VERB")
    made = verbs.add_parser("setup", help="pair this computer, serve, and wait for the doctor")
    made.add_argument(
        "--name",
        default=socket.gethostname().split(".")[0],
        help="this computer's name, as its person sees it: its host name unless named",
    )
    made.add_argument(
        "--wait", type=float, default=120.0, help="how long to wait for the doctor, in seconds"
    )
    made.add_argument(
        "--code",
        help="the setup code the website's line carries, which pairs with no approval",
    )
    made.add_argument("--json", action="store_true", help="JSON lines for an agent")
    made.set_defaults(folders=(service.ROOT, service.CACHE))
    stands = verbs.add_parser("status", help="where this computer stands")
    stands.add_argument("--json", action="store_true", help="one JSON object, for an agent")
    updating = verbs.add_parser(
        "update",
        help="lay the newer release, for the host to try once no agent is mid-turn, or turn the "
        "host's own updates on|off",
        description="Lay the newer release this computer takes, for its host to try once no agent "
        "is mid-turn, starting no new turn meanwhile; or at once with --now, or where its service "
        "is stopped. on|off turns the host's own updates on or off.",
    )
    updating.add_argument("switch", nargs="?", choices=["on", "off"])
    updating.add_argument(
        "--now",
        action="store_true",
        help="try it now, cutting every turn under way, whose agent is told so",
    )
    updating.set_defaults(json=False)
    for name in VERBS:
        verbs.add_parser(name, help=f"rosa-local {name} --help says")
    arguments = parser.parse_args(given)
    run = {"setup": setup, "status": status, "update": updated}[arguments.verb]
    try:
        code = run(arguments)
    except (pair.Ended, Unpaired, OSError, ValueError, subprocess.CalledProcessError) as error:
        why = getattr(error, "stderr", None) or str(error)
        if arguments.verb == "setup":
            # What it did stays done (a code once redeemed is spent), so setup again goes on.
            why = f"{why}; what setup did stays done, so `{prog} setup` run again goes on from it"
        if arguments.json:
            print(json.dumps({"event": "failed", "error": why}), flush=True)
            sys.exit(1)
        sys.exit(f"{prog} {arguments.verb}: {why}")
    sys.exit(code)


__all__ = ["main", "notice", "paired", "setup", "sign_in", "status", "updated"]


if __name__ == "__main__":
    main()
