"""Where a person's computer stands, checked in order, and the one next step.

Each check stops the rest where it fails, saying its one action, and the program exits with its
code, so that an agent reads what to do next from the code alone:

- 11 ``addresses``: the website's document names this rosa-local outdated (``rosa_local.site``), or
  ``held``: the relay refuses it as outdated: update it (``host.UPDATE``, ``rosa-local update``),
  and where that says it cannot, reinstall the newest by the website's one line that keeps the
  computer's key (``host.updated_by``, ``site.reinstall``), never pair it again;
- 12 ``key``: the computer has no key (``rosa_local.pair``);
- 13 ``held``: the relay refuses the key, with its reason (``rosa_local.host.why``): pair again;
- 14 ``signed_in``: no setup's login works (``rosa_local.setups``: the file beside the key, else the
  default rows): none's folder holds one, or each that does has ended
  by its own record (``Login.ends``: Claude's about 28 days after its sign-in), whose labs would
  rest not logged in; or the file of setups cannot be read: sign that setup in again (``rosa-local
  setup`` for a default row, else its harness's own sign-in on its folder), or mend the file. A
  setup that names no folder, whose harness takes its model from the service's environment, holds
  no login to check. A login's end is read from what its program stored, with no network and no
  call of its program, whose own ``claude auth status`` and ``codex login status`` say signed in
  of a login that has ended;
- 15 ``service``: no service of the person's serves (``rosa_local.service``: systemd's on Linux,
  launchd's on a Mac);
- 16 ``held``: the relay is out of reach, or answered with an error of its own: try again later,
  never pair again for it.

All pass: it exits 0 and says each run the relay lists for the computer. Three checks more stop
nothing and set no code, and the doctor's text says each as ``warn`` where it is not ``ok``.
``offered``: which setups the computer offers its runs and can run a lab on now, why each it offers
cannot (``Setup.unready``: its harness is not on this computer, or its folder holds no login), as
its host says to its runs, and why each other is not offered (``Setup.unoffered``): its harness is
none rosa-local runs, or its model runs on another harness. ``ended``, where one setup's login works
and another's has ended, whose labs would rest: it says which, and how to sign it in again, in
``signed_in``'s words. And ``awake``: whether this computer is kept from sleeping while the host
holds a session (``rosa_local.awake``), probed from the doctor's own process, so that a doctor run
over SSH may be refused what the service is given; it is not ``ok`` where the computer is kept from
less than its system's best.

Run as ``rosa-local doctor [--token-file KEY] [--service] [--json]``: with ``--json``, one
object, ``{"ok", "failed": null | {"check", "code", "action", "reason"}, "checks": [{"check",
"ok", "detail"}], "runs"}``.
"""

from __future__ import annotations

import argparse
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rosa_local import awake, host, setups, site
from rosa_local.pair import KEY
from rosa_local.relay import Unpaired, runs
from rosa_local.setups import HOME
from runtime._json import json

ADDRESSES, KEY_MISSING, REFUSED, SIGNED_OUT, SERVICE_OFF, UNREACHED = 11, 12, 13, 14, 15, 16
# The checks that stop the rest, in their order, and how far a computer that connected got.
CHECKS = ("addresses", "key", "held", "signed_in", "service")
CONNECTED = CHECKS.index("held") + 1


@dataclass
class Report:
    """The checks made so far, the first that failed, and the runs the relay lists."""

    checks: list[dict[str, Any]] = field(default_factory=list)
    failed: dict[str, Any] | None = None
    runs: list[dict[str, Any]] = field(default_factory=list)

    def passed(self, check: str, detail: str) -> None:
        self.checks.append({"check": check, "ok": True, "detail": detail})

    def fail(self, check: str, code: int, action: str, reason: str | None = None) -> None:
        self.checks.append({"check": check, "ok": False, "detail": reason or action})
        self.failed = {"check": check, "code": code, "action": action, "reason": reason}

    def noted(self, check: str, ok: bool, detail: str) -> None:
        """A check that stops nothing and sets no code."""
        self.checks.append({"check": check, "ok": ok, "detail": detail})

    @property
    def code(self) -> int:
        return 0 if self.failed is None else int(self.failed["code"])

    @property
    def reach(self) -> int:
        """How many of the checks that stop the rest passed (``CHECKS``): how far a computer
        stands, which a version on trial must reach again (``rosa_local.update``)."""
        return len(CHECKS) if self.failed is None else CHECKS.index(self.failed["check"])

    def as_json(self) -> dict[str, Any]:
        return {
            "ok": self.failed is None,
            "failed": self.failed,
            "checks": self.checks,
            "runs": self.runs,
        }


def check(key: Path, home: Path, service: bool = False) -> Report:
    """Every check in order, up to the first that fails."""
    report = Report()
    said = site.read(path=key.parent / site.KEPT.name)
    document = said.document
    if document.outdated():
        report.fail(
            "addresses",
            ADDRESSES,
            f"update rosadelmar: {host.updated_by(document.site)}",
            f"rosadelmar {site.VERSION} is older than {document.min_version}, the oldest it serves",
        )
        return report
    where = {"site": "read now", "kept": "the last good copy", "built": "as this release was built"}
    report.passed(
        "addresses",
        f"relay {document.relay}, {where[said.source]}"
        + (f" ({said.failed})" if said.failed else ""),
    )
    if not key.is_file():
        report.fail("key", KEY_MISSING, "pair this computer: rosadelmar computer setup")
        return report
    report.passed("key", str(key))
    try:
        listed = runs(document.relay, key.read_text().strip())
    except Unpaired as refused:
        if host.reason(str(refused)) == "outdated":
            report.fail(
                "held",
                ADDRESSES,
                f"update rosadelmar: {host.updated_by(document.site)}",
                host.why(str(refused)),
            )
        else:
            report.fail("held", REFUSED, "pair this computer again", host.why(str(refused)))
        return report
    except Exception as error:  # noqa: BLE001 - out of reach, or the relay's own error
        report.fail(
            "held",
            UNREACHED,
            "try again later: the relay is out of reach (no new pairing)",
            str(error),
        )
        return report
    computer = listed.get("computer") or {}
    report.passed("held", f"the relay holds {computer.get('name', 'this computer')}")
    report.runs = list(listed.get("runs") or [])
    file = setups.at(key)
    try:
        rows = setups.read(file, home)
    except (OSError, ValueError) as error:
        report.fail("signed_in", SIGNED_OUT, f"mend {file}", str(error))
        return report
    report.noted("offered", *_offered(rows, file))
    # Each setup signed in, with its login's end where its record gives one, and each whose login
    # there has ended; with how each signs in again, its harness's own sign-in (`signing_in`).
    signed: list[tuple[str, float | None]] = []
    ended: list[tuple[str, str, float]] = []
    agains: dict[str, str] = {}
    for row in rows:
        program = row.program
        if row.folder is None:
            signed.append(
                (f"{row.name} (no folder: its model from the service's environment)", None)
            )
            continue
        folder = row.folder.absolute()
        if program is None or program.login is None or not program.login.held(folder):
            continue
        end = program.login.ends(folder)
        if end is not None and end <= time.time():
            ended.append((row.name, str(row.folder), end))
            agains[row.name] = f"`{setups.signing_in(program, folder)}`"
        else:
            signed.append((row.name, end))
    why = "; ".join(f"{name}'s login in {folder} ended {_when(end)}" for name, folder, end in ended)
    again = "; ".join(f"sign {name} in again: {agains[name]}" for name, _, _ in ended)
    if not signed:
        if ended:
            report.fail("signed_in", SIGNED_OUT, again, why)
        elif not file.exists():
            signing = "; ".join(
                f"`{setups.signing_in(row.program, row.folder)}`"
                for row in rows
                if row.program is not None and row.program.login is not None and row.folder
            )
            report.fail("signed_in", SIGNED_OUT, f"sign a harness in: {signing}")
        else:
            folders = ", ".join(str(row.folder) for row in rows)
            report.fail(
                "signed_in",
                SIGNED_OUT,
                f"sign a setup's folder in, as {file} names them",
                f"no setup's folder holds a login: {folders or 'it names none'}",
            )
        return report
    report.passed(
        "signed_in",
        ", ".join(name if end is None else f"{name} until {_when(end)}" for name, end in signed),
    )
    if ended:
        report.noted("ended", False, f"{why}: {again}")
    if service:
        from rosa_local import service as units

        name = units.LABEL if units.MAC else units.UNIT
        state = units.status()
        if not state["on"]:
            report.fail("service", SERVICE_OFF, "turn serving on: rosadelmar computer service on")
            return report
        if not state["active"]:
            report.fail(
                "service",
                SERVICE_OFF,
                "start serving again: rosadelmar computer service on",
                f"{name} is on but not running",
            )
            return report
        report.passed("service", f"{name} is active")
    held, refused = awake.probe()
    if held is None:
        said = f"nothing keeps this computer awake while it holds a session: {refused}"
    else:
        said = f"it keeps this computer from {held} while it holds a session"
        said += f", but not from {refused}" if refused else ""
    report.noted("awake", held is not None and refused is None, said)
    return report


def _offered(rows: tuple[setups.Setup, ...], file: Path) -> tuple[bool, str]:
    """Whether the computer offers every one of its setups and can run a lab on each now; which it
    offers, why each of those cannot run now, and why each other is not offered."""
    if not rows:
        return False, f"it offers no setup: {file} names none"
    offered = setups.offered(rows)
    unready = {row.name: why for row in offered if (why := row.unready()) is not None}
    said = [f"it offers {', '.join(row.name for row in offered) or 'none of its setups'}"]
    said += [f"{name} cannot run now: {why}" for name, why in unready.items()]
    said += [f"not {row.name}: {row.unoffered()}" for row in rows if row not in offered]
    return len(offered) == len(rows) and not unready, "; ".join(said)


def measured(key: Path, home: Path) -> int | None:
    """How far this computer stands as its service (``Report.reach``), which a version on trial
    reaches again (``rosa_local.update``); none while the relay is out of reach, or where the doctor
    itself failed, which says nothing of a version."""
    try:
        report = check(key, home, True)
    except Exception:  # noqa: BLE001 - a doctor that fails measures nothing, and stops nothing
        traceback.print_exc()
        return None
    return None if report.code == UNREACHED else report.reach


def _when(end: float) -> str:
    """A login's end as its person reads it."""
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(end))


def printed(report: Report) -> None:
    """The report as its person reads it: each check, and what to do next or each run."""
    failed = report.failed and report.failed["check"]
    for each in report.checks:
        mark = "ok  " if each["ok"] else "FAIL" if each["check"] == failed else "warn"
        print(f"{mark} {each['check']}: {each['detail']}")
    if report.failed is not None:
        print(f"next: {report.failed['action']}")
    else:
        for run in report.runs:
            print(f"run {run.get('label', run.get('id'))}: {run.get('standing', '')}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="rosa-local doctor", description=__doc__.split("\n")[0])
    parser.add_argument("--token-file", type=Path, default=KEY, help=f"the key, {KEY} unless named")
    parser.add_argument("--service", action="store_true", help="check serving's service too")
    parser.add_argument("--json", action="store_true", help="one JSON object, for an agent")
    arguments = parser.parse_args(argv)
    report = check(arguments.token_file.expanduser(), HOME.expanduser(), arguments.service)
    if arguments.json:
        print(json.dumps(report.as_json()), flush=True)
    else:
        printed(report)
    sys.exit(report.code)


__all__ = ["CHECKS", "CONNECTED", "Report", "check", "main", "measured", "printed"]


if __name__ == "__main__":
    main()
