"""Where a person's computer stands, checked in order, and the one next step.

Each check stops the rest where it fails, saying its one action, and the program exits with its
code, so that an agent reads what to do next from the code alone:

- 11 ``addresses``: the website's document names this rosa-local outdated (``rosa_local.site``), or
  ``held``: the relay refuses it as outdated: update it (``host.UPDATE``, ``rosa-local update``),
  and where that says it cannot, reinstall the newest by the website's one line that keeps the
  computer's key (``host.updated_by``, ``site.reinstall``), never pair it again;
- 12 ``key``: the computer has no key (``rosa_local.pair``);
- 13 ``held``: the relay refuses the key, with its reason (``rosa_local.host.why``): pair again;
- 15 ``service``: no service of the person's serves (``rosa_local.service``: systemd's on Linux,
  launchd's on a Mac);
- 16 ``held``: the relay is out of reach, or answered with an error of its own: try again later,
  never pair again for it;
- 18 ``runnable``: no harness its person added can run an agent now (``rosa_local.harnesses``), or
  none is added: add one, by its one command.

All pass: it exits 0 and says each run the relay lists for the computer. A check that stops nothing
sets no code, and the doctor's text says it as ``warn`` where it is not ``ok``: a line for each
harness its person added, started with no model call (``harnesses.check``), that says whether it
works or is blocked, why, and the models it lists; and ``awake``: whether this computer
is kept from sleeping while the host holds a session (``rosa_local.awake``), probed from the
doctor's own process, so that a doctor run over SSH may be refused what the service is given; it is
not ``ok`` where the computer can sleep and is kept from less than its system's best.

Run as ``rosa-local doctor [--token-file KEY] [--service] [--json]``: with ``--json``, one
object, ``{"ok", "failed": null | {"check", "code", "action", "reason"}, "checks": [{"check",
"ok", "stops", "detail"}], "harnesses": [{"word", "works", "why", "name", "version", "models"}],
"runs"}``, a check that ``stops`` the rest where it fails saying so.
"""

from __future__ import annotations

import argparse
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rosa_local import awake, harnesses, host, site
from rosa_local.pair import KEY
from rosa_local.relay import Unpaired, runs
from runtime._json import json

ADDRESSES, KEY_MISSING, REFUSED, SERVICE_OFF, UNREACHED, UNRUNNABLE = 11, 12, 13, 15, 16, 18
# The checks that stop the rest, in their order, and how far a computer that connected got. Two of
# 1.7's are none any more, and keep their places, so that a version on trial gets as far as it did.
CHECKS = ("addresses", "key", "held", "signed_in", "service", "setups", "runnable")
CONNECTED = CHECKS.index("held") + 1


@dataclass
class Report:
    """The checks made so far, the first that failed, and the runs the relay lists."""

    checks: list[dict[str, Any]] = field(default_factory=list)
    failed: dict[str, Any] | None = None
    runs: list[dict[str, Any]] = field(default_factory=list)
    harnesses: list[dict[str, Any]] = field(default_factory=list)

    def passed(self, check: str, detail: str) -> None:
        self.checks.append({"check": check, "ok": True, "stops": True, "detail": detail})

    def fail(self, check: str, code: int, action: str, reason: str | None = None) -> None:
        detail = reason or action
        self.checks.append({"check": check, "ok": False, "stops": True, "detail": detail})
        self.failed = {"check": check, "code": code, "action": action, "reason": reason}

    def noted(self, check: str, ok: bool, detail: str) -> None:
        """A check that stops nothing and sets no code."""
        self.checks.append({"check": check, "ok": ok, "stops": False, "detail": detail})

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
            "harnesses": self.harnesses,
            "runs": self.runs,
        }


def check(key: Path, service: bool = False) -> Report:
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
    for harness in harnesses.added():
        said = harnesses.check(harness)
        report.harnesses.append(
            {
                "word": harness.word,
                "works": said.why is None,
                "why": said.why,
                "name": said.name or harness.name,
                "version": said.version,
                "models": list(said.models),
            }
        )
        report.noted(f"harness {harness.word}", said.why is None, stood(harness, said))
    if not any(each["works"] for each in report.harnesses):
        words = [each["word"] for each in report.harnesses]
        why = "no harness is added on this computer: an agent runs on one"
        if words:
            why = f"no agent can run here yet: {', '.join(words)} blocked"
        report.fail("runnable", UNRUNNABLE, ADD, why)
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


# What its person does where no harness works.
ADD = (
    "add the program you use, or add it again once it is fixed: "
    "rosadelmar computer harness add claude (or codex, cursor, opencode, any other)"
)


def stood(harness: harnesses.Harness, said: harnesses.Checked) -> str:
    """How ``harness`` stands as it ``said`` when it was started, as its person reads it."""
    name = " ".join(part for part in (said.name or harness.name, said.version) if part)
    if said.why is not None:
        lines = [f"blocked: {said.why} ({name})"]
        lines += [
            f"sign in: rosadelmar computer harness add {harness.word} --sign-in {way} ({words})"
            for way, words in said.sign_in
        ]
        return "\n".join(lines)
    models = ", ".join(said.models) or "its own default"
    return f"works: {name}\nmodels: {models}"


def measured(key: Path) -> int | None:
    """How far this computer stands as its service (``Report.reach``), which a version on trial
    reaches again (``rosa_local.update``); none while the relay is out of reach, or where the doctor
    itself failed, which says nothing of a version."""
    try:
        report = check(key, True)
    except Exception:  # noqa: BLE001 - a doctor that fails measures nothing, and stops nothing
        traceback.print_exc()
        return None
    return None if report.code == UNREACHED else report.reach


def printed(report: Report) -> None:
    """The report as its person reads it: each check, and what to do next or each run."""
    failed = report.failed and report.failed["check"]
    for each in report.checks:
        mark = "ok  " if each["ok"] else "FAIL" if each["check"] == failed else "warn"
        # A line after a check's first beneath its words.
        print(f"{mark} {each['check']}: " + each["detail"].replace("\n", "\n     "))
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
    report = check(arguments.token_file.expanduser(), arguments.service)
    if arguments.json:
        print(json.dumps(report.as_json()), flush=True)
    else:
        printed(report)
    sys.exit(report.code)


__all__ = ["CHECKS", "CONNECTED", "Report", "check", "main", "measured", "printed", "stood"]


if __name__ == "__main__":
    main()
