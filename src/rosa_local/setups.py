"""A computer's setups: what its agents run on, each a row (``Setup``), whose readers are
``rosa_local.host``, ``rosa-local doctor`` and ``rosa-local status``.

A row is a ``name``; a ``harness``, the command of a program rosa-local runs (``codex``,
``claude``); the ``folder`` its login is in, which an agent's launch names to the harness by the
harness's own variable (``Login.variable``); and, where it names them, a ``model`` and an
``effort``. A row that names no folder runs its harness as a host with no labs home does, its model
the one the service's environment names.

A person's computer has one row for each program, named for its command, on the program's own
folder, where its person signed in (``Login.default``: ``~/.claude``, ``~/.codex``), naming no
model and no effort (``defaults``): an agent on that folder is started with its harness's switch
that keeps out what its person set up there and keeps the login (``Adapter.start``). A program with
no folder of its own runs on the labs' one, ``HOME/COMMAND``, ``HOME`` being the labs home,
``~/rosa-local/labs-home``. The run sets every agent's model and effort, which its host passes on
as given, and none where it gives none, so that its program runs at its own default: no row
overrides them. The file a person's computer kept rows of its own in, ``setups.toml`` beside its
key (``at``), is retired: its host ignores it and its doctor says to delete it. ``rosa-local
setup`` and ``rosa-local doctor`` say the vendor's own sign-in of a row that is signed out
(``signing_in``); neither signs in.

A computer offers a row (``offered``), which its host says to the relay as its name, harness, model
and effort and never its folder (``said``), where its harness is a program rosa-local runs and this
computer has what a lab of it starts as there (``lacks``: on a person's computer the harness and its
ACP adapter, ``adapter.on``; rosa-local lays none, so a person who has not installed them offers
none of it) and a model it names is one its harness runs (``adapter.of``). A row that names a model
and an effort, the machine's, offers that model at that effort alone, and one that names none, a
person's, every model its harness runs (``runs``), which its run deals among (``serving``). The
doctor says why a row is not offered (``Setup.unoffered``).

A person's computer says one row more for each lab model (``rosa_local.models``) of each program
it has whose own list it reads (``Adapter.listed``, with no model call), named by the model, on
that program's folder, naming no effort (``rows``): its run's agents of that model open on it
(``serving``), so that a model the program does not run is said before any agent is seated. Of a
program it lacks or is not signed in to, whose list it does not read, it says each lab model all
the same, which cannot run for the program's own reason, so that its person reads every lab model
and why, as a newcomer first is; of one whose list it could not read now, none.

Of the rows it offers, it can run an agent on one now where its folder holds a login that has not
ended by its own record (``Login.held``, ``Login.ends``), and, on a row of a lab model, the
program's list names that model and its version is not older than the one the model needs
(``Setup.why``): the test an agent's open makes (``rosa_local.host``), made before any agent is
seated, and why not for each other (``Setup.unready``), in words its person acts on and never its
folder. Its host says them beside its setups, with whether it holds its agents in a room of ours
(``word``): the run's machine's does, a person's computer none.

A run's own machine is a computer too: our end writes its rows for the host it starts there
(``rosa_local.carriage.Ours``), one for each model and effort the run's credential serves, each
named by its model and effort and naming no folder, in a file of this form (``write``), which that
host reads (``read``).
"""

from __future__ import annotations

import os
import shlex
import sys
import time
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rosa_local import adapter, models
from runtime._json import json

# The name of a file of rows: the one our end writes for its run's machine, and the retired one
# of a person's own beside its computer's key (`at`); and the labs home of the default rows.
FILE = "setups.toml"
HOME = Path("~/rosa-local/labs-home")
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
    # Why its program's own list says it cannot run this row's model (``listing``), or None.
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
    def program(self) -> adapter.Adapter | None:
        """The program its harness names, or None where rosa-local runs none by that command."""
        return next((each for each in adapter.programs() if each.command == self.harness), None)

    def unoffered(self, room: bool) -> str | None:
        """Why its computer does not offer this row, in words its person acts on, or None: among
        them, that what a lab of its harness starts as there, in a ``room`` of ours or a person's
        computer's own (``adapter.on``), is not on this computer (``lacks``)."""
        words = (self.name, self.harness, self.model, self.effort)
        if any(word is not None and not 0 < len(word) <= WORD for word in words):
            return f"a word of it is empty or longer than {WORD} characters"
        if self.program is None:
            known = ", ".join(each.command for each in adapter.programs())
            return (
                f"its harness {self.harness} is no program this computer's service runs ({known})"
            )
        if (lacked := lacks(adapter.on(self.program, room))) is not None:
            return lacked
        if self.model is not None and (runs := adapter.of(self.model)) is not self.program:
            return f"{self.model} runs on {runs.command}, not {self.harness}"
        return None

    def unready(self, room: bool) -> str | None:
        """Why its computer cannot run a lab on this row it offers now, in words its person acts on
        and never its folder, or None where it can: its folder holds no live login of what a lab
        of its harness starts as there, in a ``room`` of ours or a person's computer's own
        (``adapter.on``, ``signed_out``), or its program's own list says it does not run its model
        (``why``). A row that names no folder runs on the model its service's environment names,
        and holds no login to check."""
        assert self.program is not None, "a row it offers is of a program rosa-local runs"
        program = adapter.on(self.program, room)
        return (None if self.folder is None else signed_out(program, self.folder)) or self.why


def lacks(program: adapter.Adapter) -> str | None:
    """Why this computer cannot run ``program`` as the one launch runs it, which rosa-local lays no
    copy of: of what it needs (``needs``), the first none of which is where rosa-local finds it
    (``adapter.found``), with the line that installs it where there is one; None where it has all.
    Its computer says it to the relay, which takes a why of 256 characters at most."""
    for name, part, install in needs(program):
        if adapter.found(part) is None:
            laid = None if part.login is None else part.login.laid
            where = "~/.local/bin" if laid is None else f"~/.local/bin and ~/{laid}"
            said = (
                f"{name} is not installed on this computer (its service looks on its PATH and in "
                f"{where})"
            )
            return f"{said}: install it with `{install}`" if install else said
    return None


def needs(program: adapter.Adapter) -> tuple[tuple[str, adapter.Adapter, str | None], ...]:
    """What a computer needs to run ``program``, each its name, its record and the line that
    installs it: for an ACP adapter of a harness (``adapter.harness_of``), the harness, by its
    vendor's own installer (``Login.install``), then the adapter (``Adapter.install``); else the
    program, by its vendor's own."""
    install = None if program.login is None else program.login.install
    harness = adapter.harness_of(program)
    if harness is None:
        return ((program.name, program, install),)
    return (
        (harness.name, harness, install),
        (f"{program.name}'s ACP adapter, {program.command},", program, program.install),
    )


def signed_out(program: adapter.Adapter, folder: Path) -> str | None:
    """Why ``program`` cannot run on ``folder``: it holds no login of it (``Login.held``), or the
    one it holds has ended by its own record (``Login.ends``), which the program's own status says
    signed in all the same; None where it holds a live one, or the program keeps none."""
    login = program.login
    if login is None:
        return None
    if not login.held(folder):
        return f"{program.name} is not signed in: its folder holds no login"
    if (end := login.ends(folder)) is not None and end <= time.time():
        return f"{program.name}'s login has ended: sign it in again"
    return None


def at(key: Path) -> Path:
    """The retired file of a person's own setups beside the computer's key ``key``, which its host
    ignores and its doctor says to delete."""
    return key.expanduser().parent / FILE


def defaults(home: Path) -> tuple[Setup, ...]:
    """One row for each program, named for its command, naming no model and no effort: on the
    program's own folder (``Login.default``), and on the labs' one in ``home`` for a program that
    has none."""
    home = home.expanduser()
    return tuple(
        Setup(each.command, each.command, _default(each, home)) for each in adapter.programs()
    )


def rows(home: Path) -> tuple[Setup, ...]:
    """A person's computer's rows: its default rows (``defaults``), then one for each lab model of
    each program it has whose own list it reads now, or that cannot run now (``listing``)."""
    plain = defaults(home)
    return plain + listing(plain, lists(plain))


def listing(plain: Sequence[Setup], lists: Mapping[str, adapter.Listed]) -> tuple[Setup, ...]:
    """For each of the ``plain`` rows whose program's own list ``lists`` holds, by its command, one
    row for each lab model that program runs (``rosa_local.models``, ``adapter.of``), named by the
    model, on the plain row's folder, naming no effort; with why it cannot run there where the list
    names no such model, saying whose list it is (``Listed.scope``), or names an oldest version of
    the program that runs it that is newer than the program's own (``Setup.why``). A plain row that
    cannot run now (``Setup.unready``: its program not here, or not signed in) has its lab models'
    rows all the same, which say the same why; one that can but whose list ``lists`` lacks, read
    in vain, has none, so its agents run on the plain row as before any list was read. Each why
    names no model, since it is said beside its row's name."""
    found = []
    for row in plain:
        program, listed = row.program, lists.get(row.harness)
        if program is None or (listed is None and row.unready(False) is None):
            continue
        for model in models.MODELS.values():
            if model.state != models.LABS or adapter.of(model.name) is not program:
                continue
            why = None if listed is None else _unlisted(program, listed, model.name)
            found.append(Setup(model.name, row.harness, row.folder, model.name, None, why))
    return tuple(found)


def _unlisted(program: adapter.Adapter, listed: adapter.Listed, model: str) -> str | None:
    """Why ``program``'s own list ``listed`` says it cannot run ``model``, naming no model, or
    None where it can."""
    if model not in listed.models:
        return f"not among {listed.scope}"
    floor = listed.models[model]
    if floor is not None and adapter.older(listed.version, floor):
        return (
            f"needs {program.name} {floor} or newer, and this computer has {listed.version}: "
            f"update {program.name}"
        )
    return None


def lists(plain: Sequence[Setup]) -> dict[str, adapter.Listed]:
    """What each of the ``plain`` rows' programs this computer has and is signed in to says it runs
    on that row's folder (``Adapter.listed``), by its command; a program whose list cannot be read
    now is left out, and why goes to stderr."""
    lists = {}
    for row in plain:
        program = row.program
        path = None if program is None else adapter.found(program)
        if program is None or path is None or row.folder is None:
            continue
        if signed_out(program, row.folder) is not None:
            continue
        try:
            lists[row.harness] = program.listed(path, row.folder)
        except Exception as error:  # noqa: BLE001 - a list it cannot read is none, as before it
            said = getattr(error, "stderr", None) or ""
            print(f"rosa-local: {program.name}'s list of models: {error} {said}", file=sys.stderr)
    return lists


def _default(program: adapter.Adapter, home: Path) -> Path:
    labs, login = home / program.command, program.login
    if login is None or login.default is None:
        return labs
    return Path.home() / login.default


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


def offered(rows: Iterable[Setup], room: bool) -> tuple[Setup, ...]:
    """The rows a computer offers now, its labs in a ``room`` of ours or not: of those its launch
    can run, the first ``MOST``."""
    return tuple(row for row in rows if row.unoffered(room) is None)[:MOST]


def said(rows: Iterable[Setup], room: bool) -> list[dict[str, str | None]]:
    """What a computer says of its setups: each row it offers, as it says it."""
    return [row.said for row in offered(rows, room)]


def word(rows: Iterable[Setup], room: bool) -> dict[str, Any]:
    """What a computer says beside its presence, one message: each row it offers, as it says it
    (``setups``); of those, each it cannot run a lab on now, by its name, with why (``unready``);
    whether it holds its labs in a ``room`` of ours; and, where it holds them in none, as a
    person's does, its logical CPUs and memory (``size``), which its labs share with its person and
    are told of, since no room of ours divides it among them."""
    offering = offered(rows, room)
    return {
        "setups": [row.said for row in offering],
        "unready": {row.name: why for row in offering if (why := row.unready(room)) is not None},
        "room": room,
        **({} if room else {"size": size()}),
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
            if row.name == row.harness
            and row.program is not None
            and program in (row.program, row.program.acp)
        ),
        None,
    )


def signing_in(program: adapter.Adapter, folder: Path) -> str:
    """The command that signs ``program`` in to ``folder``: its vendor's own sign-in, as its person
    runs it on its own folder, and elsewhere with the folder named by its variable."""
    assert program.login is not None
    login = program.login
    named = () if login.own(folder) else (f"{login.variable}={folder}",)
    return shlex.join([*named, program.command, *login.sign_in])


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
    "HOME",
    "Setup",
    "at",
    "chosen",
    "defaults",
    "lacks",
    "listing",
    "needs",
    "lists",
    "offered",
    "read",
    "rows",
    "runs",
    "said",
    "serving",
    "signed_out",
    "signing_in",
    "size",
    "word",
    "write",
]
