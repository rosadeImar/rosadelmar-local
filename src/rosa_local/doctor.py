"""Where a person's computer stands, checked in order, and the one next step.

Each check stops the rest where it fails, saying its one action, and the program exits with its
code, so that an agent reads what to do next from the code alone:

- 11 ``addresses``: the website's document names this rosa-local outdated (``rosa_local.site``), or
  ``held``: the relay refuses it as outdated: update it (``host.UPDATE``, ``rosa-local update``),
  and where that says it cannot, reinstall the newest by the website's one line that keeps the
  computer's key (``host.updated_by``, ``site.reinstall``), never pair it again;
- 12 ``key``: the computer has no key (``rosa_local.pair``);
- 13 ``held``: the relay refuses the key, with its reason (``rosa_local.host.why``): pair again;
- 14 ``signed_in``: no program's login works (``rosa_local.setups.defaults``: one row a program, on
  its own folder): none's folder holds one, or each that does has ended
  by its own record (``Login.ends``: Claude's about 28 days after its sign-in), whose agents would
  rest not logged in: sign it in again, by its harness's own sign-in (``rosa-local setup`` says
  it); where none is installed, as on a clean computer, install one by its vendor's own installer
  (``Login.install``) and sign it in, each command on a line of its own. A login's end is read
  from what its program stored, with no network and no
  call of its program, whose own ``claude auth status`` and ``codex login status`` say signed in
  of a login that has ended;
- 15 ``service``: no service of the person's serves (``rosa_local.service``: systemd's on Linux,
  launchd's on a Mac);
- 16 ``held``: the relay is out of reach, or answered with an error of its own: try again later,
  never pair again for it;
- 17 ``setups``: a file of the person's own setups lies beside the key (``rosa_local.setups.at``),
  which is retired, since the run sets each agent's model and effort, and which the host ignores:
  delete it. It and the check after it are last of these, so that a version which adds one gets as
  far as the one before it did (``rosa_local.update``);
- 18 ``runnable``: a program is signed in, but the computer can run an agent on none of its setups,
  as where Claude Code's ACP adapter is missing: install what each signed-in program lacks.

All pass: it exits 0 and says each run the relay lists for the computer. Three checks more stop
nothing and set no code, and the doctor's text says each as ``warn`` where it is not ``ok``.
``offered``, once a program is signed in, so that a computer with none hears 14's step alone:
which setups the computer offers its runs and can run an agent on now, a row of each
lab model each program lists among them (``rosa_local.setups.rows``), why each it offers cannot
(``Setup.unready``: its folder holds no live login, or its program's own list does not run the
row's model at its version), as its host says to its runs, and why each other is not offered
(``Setup.unoffered``): its harness is none rosa-local runs, or is not on this computer.
``ended``, where one setup's login works and another's has ended, whose agents would rest: it says
which, and how to sign it in again, in ``signed_in``'s words. And ``awake``: whether this computer
is kept from sleeping while the host holds a session (``rosa_local.awake``), probed from the
doctor's own process, so that a doctor run over SSH may be refused what the service is given; it is
not ``ok`` where the computer can sleep and is kept from less than its system's best.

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

from rosa_local import adapter, awake, host, setups, site
from rosa_local.pair import KEY
from rosa_local.relay import Unpaired, runs
from rosa_local.setups import HOME
from runtime._json import json

ADDRESSES, KEY_MISSING, REFUSED, SIGNED_OUT, SERVICE_OFF, UNREACHED, RETIRED, UNRUNNABLE = range(
    11, 19
)
# The checks that stop the rest, in their order, and how far a computer that connected got.
CHECKS = ("addresses", "key", "held", "signed_in", "service", "setups", "runnable")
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
    rows = setups.defaults(home)
    # Each setup signed in, with its login's end where its record gives one, and each whose login
    # there has ended; with how each signs in again, its harness's own sign-in (`signing_in`).
    signed: list[tuple[str, float | None]] = []
    ended: list[tuple[str, str, float]] = []
    agains: dict[str, str] = {}
    for row in rows:
        program, folder = row.program, row.folder.absolute()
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
        else:
            report.fail("signed_in", SIGNED_OUT, *_unsigned(rows))
        return report
    report.passed(
        "signed_in",
        ", ".join(name if end is None else f"{name} until {_when(end)}" for name, end in signed),
    )
    if ended:
        report.noted("ended", False, f"{why}: {again}")
    offering = setups.rows(home)
    report.noted("offered", *_offered(offering))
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
    if (file := setups.at(key)).exists():
        report.fail(
            "setups",
            RETIRED,
            f"setups.toml is retired: the run sets each agent's model and effort; delete {file}",
        )
        return report
    if not any(row.unoffered(False) is None and row.unready(False) is None for row in offering):
        names = {name for name, _ in signed}
        lacking = [row for row in rows if row.name in names]
        report.fail("runnable", UNRUNNABLE, *_unrunnable(lacking))
        return report
    held, refused = awake.probe()
    if refused is None:
        report.noted("awake", True, f"it keeps this computer from {held} while agents work")
    elif (said := awake.wakeful(held)) is not None:
        report.noted("awake", True, said)
    else:
        report.noted(
            "awake",
            False,
            "this computer may go to sleep while agents work; turn off automatic suspend, or stay "
            "logged in on its own screen",
        )
    return report


def _unsigned(rows: tuple[setups.Setup, ...]) -> tuple[str, str]:
    """What to do where no program here holds a login, and why: where none is installed, install
    one, by its vendor's own installer, and sign it in; else sign in one that is, by its vendor's
    own sign-in; then set up again, which also adds rosadelmar to it. Each command on a line of
    its own, under the program it is for."""
    rows = tuple(row for row in rows if row.program is not None and row.program.login is not None)
    installed = tuple(row for row in rows if setups.lacks(row.program) is None)
    shown = installed or rows
    names = [row.program.name for row in shown]
    # Where there are several, each program's name beside its first command.
    width = max(len(name) for name in names) + 3 if len(shown) > 1 else 0
    lines = []
    for row in shown:
        steps = [setups.signing_in(row.program, row.folder)]
        if not installed:
            # What a lab of it here needs: its harness, and its ACP adapter where it runs on one.
            here = adapter.on(row.program, False)
            steps[:0] = [line for _, _, line in setups.needs(here) if line]
        label = f"{row.program.name}:" if width else ""
        lines += [f"  {(label if n == 0 else ''):<{width}}{step}" for n, step in enumerate(steps)]
    either = _either(names, "or")
    enough = " (one is enough)" if len(shown) > 1 else ""
    again = "then run `rosadelmar computer setup` again"
    if installed:
        are = "is" if len(installed) == 1 else "are"
        why = f"{_either(names, 'and')} {are} installed but not signed in"
        action = f"sign in to {either}{enough}, {again}:"
    else:
        why = f"no {either} is installed on this computer: your agents run on one of them"
        action = f"install {either}{enough} and sign in to it, {again}:"
    return "\n".join([action, *lines]), why


def _unrunnable(rows: list[setups.Setup]) -> tuple[str, str]:
    """What to do where no agent can run on any of the signed-in ``rows``, and why: install what
    each lacks to run one here, its harness's ACP adapter among it."""
    lines, why = [], []
    for row in rows:
        here = adapter.on(row.program, False)
        lines += [
            f"  {install}"
            for _, part, install in setups.needs(here)
            if install and adapter.found(part) is None
        ]
        why.append(f"{row.name}: {row.unoffered(False) or row.unready(False)}")
    action = "install what is missing, then run `rosadelmar computer setup` again:"
    return "\n".join([action, *lines]), "no agent can run here yet: " + "; ".join(why)


def _either(names: list[str], word: str) -> str:
    """``names`` as a person reads a list of them: ``A``, ``A or B``, ``A, B or C``."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {word} {names[-1]}"


def _offered(rows: tuple[setups.Setup, ...]) -> tuple[bool, str]:
    """Whether the computer offers every one of its setups and can run an agent on each now; those
    it can, why each other it offers cannot now, and why each other is not offered."""
    offered = setups.offered(rows, False)
    # The doctor runs on a person's computer, whose labs it holds in no room of ours.
    unready = {row.name: why for row in offered if (why := row.unready(False)) is not None}
    ready = [row.name for row in offered if row.name not in unready]
    said = [f"ready: {', '.join(ready) or 'none'}"]
    # The rows of one why together: a program not signed in, or not here, and each of its models.
    unoffered = {
        row.name: f"not offered: {row.unoffered(False)}" for row in rows if row not in offered
    }
    alike: dict[str, list[str]] = {}
    for name, why in {**unready, **unoffered}.items():
        alike.setdefault(why, []).append(name)
    said += [f"{', '.join(names)}: {why}" for why, names in alike.items()]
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


__all__ = ["CHECKS", "CONNECTED", "RETIRED", "Report", "check", "main", "measured", "printed"]


if __name__ == "__main__":
    main()
