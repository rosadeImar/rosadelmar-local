"""A computer's setups: what its agents run on, each a row (``Setup``), whose readers are
``rosa_local.host``, ``rosa-local doctor`` and ``rosa-local status``.

A row is a ``name``; a ``harness``, the command of the program it runs (``codex``, ``claude``,
``hermes``); and, where it names them, a ``model`` and an ``effort``; and, on a run's machine alone,
the ``folder`` its login is in. A row that names no folder there runs its harness on the model its
service's environment names.

A person's computer has one row for each harness its person added (``rosa_local.harnesses``), named
for its program's command, naming no model and no effort (``persons``): the run sets every agent's,
which its host passes on as given, and none where it gives none, so that its harness runs at its own
default. Beside its rows it says of each harness its name, its version and the models it lists
(``persons``), so that a run that names a model it does not have is refused before any agent is
seated (``word``).

A computer offers a row (``offered``), which its host says to the relay as its name, harness, model
and effort and never its folder (``said``), where a model it names is one its harness runs
(``adapter.of``). A row that names a model and an effort, the machine's, offers that model at that
effort alone, and one that names none, a person's, every model its harness runs (``runs``), which
its run deals among (``serving``). Of the rows it offers, it can run an agent on one now where its
harness opened a session as it was last started (``Setup.why``), and it says why not for each other
(``Setup.unready``), in words its person acts on, with whether it holds its agents in a room of
ours (``word``): the run's machine's does, a person's computer none.

A run's own machine is a computer too: our end writes its rows for the host it starts there
(``rosa_local.carriage.Ours``), one for each model and effort the run's credential serves, each
named by its model and effort and naming no folder, in a file of this form (``write``), which that
host reads (``read``).
"""

from __future__ import annotations

import os
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rosa_local import adapter, harnesses
from runtime._json import json

# The name of the file of rows our end writes for its run's machine.
FILE = "setups.toml"
# What a row may say.
_KEYS = ("name", "harness", "folder", "model", "effort")
# The most rows a computer says it offers, and the longest word of one, as the relay takes them:
# a word it refuses would close the connection each time the host dials.
MOST = 64
WORD = 256


@dataclass(frozen=True, slots=True)
class Setup:
    """One row of a computer's setups."""

    name: str
    harness: str
    folder: Path | None
    model: str | None = None
    effort: str | None = None
    # Why its computer cannot run a lab on it now, in words its person acts on, or None.
    why: str | None = None

    @property
    def said(self) -> dict[str, str | None]:
        """The row as its computer says it to the relay: never its folder, which is its person's."""
        return {
            "name": self.name,
            "harness": self.harness,
            "model": self.model,
            "effort": self.effort,
        }

    @property
    def program(self) -> adapter.Adapter:
        """The program its harness names (``adapter.harness``)."""
        return adapter.harness(self.harness)

    def unoffered(self) -> str | None:
        """Why its computer does not offer this row, in words its person acts on, or None."""
        words = (self.name, self.harness, self.model, self.effort)
        if any(word is not None and not 0 < len(word) <= WORD for word in words):
            return f"a word of it is empty or longer than {WORD} characters"
        if self.model is not None and (runs := adapter.of(self.model)) is not self.program:
            return f"{self.model} runs on {runs.command}, not {self.harness}"
        return None

    def unready(self) -> str | None:
        """Why its computer cannot run a lab on this row it offers now, or None where it can."""
        return self.why


def persons(
    checked: Iterable[tuple[harnesses.Harness, harnesses.Checked | None]],
) -> tuple[tuple[Setup, ...], list[dict[str, Any]]]:
    """A person's computer's rows, one for each harness its person added, with why it cannot run a
    lab now as it said when it was last started (``harnesses.check``; None before it was); and what
    the computer says of each it has started: its program's command, the name and version it says
    of itself, the models it lists, as a run names them after its word, and whether those are all it
    takes (``whole``)."""
    rows, said = [], []
    for harness, held in checked:
        command = harness.program.command
        rows.append(Setup(command, command, None, why=None if held is None else held.why))
        if held is not None:
            facts = harness.facts
            said.append(
                {
                    "harness": command,
                    "name": held.name or harness.name,
                    "version": held.version,
                    "models": list(held.models),
                    "whole": bool(held.models) and (facts is None or facts.whole),
                }
            )
    return tuple(rows), said


def read(path: Path) -> tuple[Setup, ...]:
    """The rows the file at ``path`` holds, as our end writes them for its run's machine
    (``write``). A file that is no list of rows raises ``ValueError``, saying why."""
    text = path.read_text(encoding="utf-8")
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{path}: {error}") from None
    tables = document.pop("setup", [])
    if document or not isinstance(tables, list):
        raise ValueError(f"{path}: it holds [[setup]] tables alone")
    rows: list[Setup] = []
    for table in tables:
        if not isinstance(table, dict) or set(table) - set(_KEYS):
            raise ValueError(f"{path}: a [[setup]] says {', '.join(_KEYS)} alone")
        words = {key: table.get(key) for key in _KEYS}
        if not all(isinstance(words[key], str) and words[key] for key in ("name", "harness")):
            raise ValueError(f"{path}: each [[setup]] names its name and its harness")
        if not all(
            isinstance(value, str) and value for value in words.values() if value is not None
        ):
            raise ValueError(f"{path}: {words['name']}'s folder, model and effort are words")
        folder = None if words["folder"] is None else Path(words["folder"]).expanduser()
        if folder is not None and not folder.is_absolute():
            raise ValueError(f"{path}: {words['name']}'s folder is absolute, or starts with ~")
        if any(row.name == words["name"] for row in rows):
            raise ValueError(f"{path}: two setups are named {words['name']}")
        rows.append(Setup(words["name"], words["harness"], folder, words["model"], words["effort"]))
    return tuple(rows)


def offered(rows: Iterable[Setup]) -> tuple[Setup, ...]:
    """The rows a computer offers now: of those its launch can run, the first ``MOST``."""
    return tuple(row for row in rows if row.unoffered() is None)[:MOST]


def said(rows: Iterable[Setup]) -> list[dict[str, str | None]]:
    """What a computer says of its setups: each row it offers, as it says it."""
    return [row.said for row in offered(rows)]


def word(
    rows: Iterable[Setup], room: bool, harnesses: Sequence[Mapping[str, Any]] = ()
) -> dict[str, Any]:
    """What a computer says beside its presence, one message: each row it offers, as it says it
    (``setups``); of those, each it cannot run a lab on now, by its name, with why (``unready``);
    whether it holds its labs in a ``room`` of ours; and, where it holds them in none, as a
    person's does, its logical CPUs and memory (``size``), which its labs share with its person and
    are told of, since no room of ours divides it among them, and what it says of each harness its
    person added (``harnesses``, ``persons``)."""
    offering = offered(rows)
    return {
        "setups": [row.said for row in offering],
        "unready": {row.name: why for row in offering if (why := row.unready()) is not None},
        "room": room,
        **({} if room else {"size": size(), "harnesses": list(harnesses)}),
    }


def size() -> dict[str, int]:
    """This computer's logical CPUs, those its job queue shares out (``rosa_local.jobs``), and its
    memory, in bytes."""
    return {
        "cores": os.cpu_count() or 1,
        "memory_bytes": os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"),
    }


def runs(
    row: Mapping[str, str | None], model: str | None, effort: str | None
) -> tuple[str | None, str | None]:
    """The model and effort ``row`` offers a lab given ``model`` and ``effort``, as its computer
    says it (``said``): those the row names, the machine's, and where it names none, a person's,
    those the lab is given, its run's choice; None where neither names one, its harness's own
    default."""
    return row["model"] or model, row["effort"] or effort


def serving(
    rows: Iterable[Mapping[str, str | None]], model: str, effort: str
) -> Mapping[str, str | None] | None:
    """The row of ``rows``, as a computer says them (``said``), that a lab of ``model`` at
    ``effort`` runs on: of the rows of the program that runs ``model`` (``adapter.of``) that run it
    at both (``runs``), the one that names the most of the two, the first in the computer's order
    among those; None where none does. A row that names another model serves none of it."""
    harness = adapter.of(model).command
    fits = [
        row
        for row in rows
        if row["harness"] == harness and runs(row, model, effort) == (model, effort)
    ]
    return min(fits, key=lambda row: (row["model"] is None, row["effort"] is None), default=None)


def chosen(rows: Sequence[Setup], named: str | None, program: adapter.Adapter) -> Setup | None:
    """The row a session runs on: the one it names; where it names none (an older end's, or a
    run's own session), the one named for its program that runs it; else None."""
    if named is not None:
        return next((row for row in rows if row.name == named), None)
    return next(
        (
            row
            for row in rows
            if row.name == row.harness and program in (row.program, row.program.acp)
        ),
        None,
    )


def write(path: Path, rows: Sequence[Setup], written: str) -> None:
    """``rows`` as the file at ``path``, in its place whole, its first lines saying what it is and
    ``written``, how it was written."""
    lines = [
        "# This computer's setups, which its labs run on. Each",
        "# [[setup]] is a name, a harness (codex, claude), the folder its login is in, and a model",
        f"# and an effort. {written}",
    ]
    for row in rows:
        lines += ["", "[[setup]]"]
        for key in _KEYS:
            value = getattr(row, key)
            if value is not None:
                lines.append(f"{key} = {json.dumps(str(value))}")
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(temporary, path)


__all__ = [
    "FILE",
    "Setup",
    "chosen",
    "offered",
    "persons",
    "read",
    "runs",
    "said",
    "serving",
    "size",
    "word",
    "write",
]
