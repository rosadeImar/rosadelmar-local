"""A session program as the harness uses it: one record of what its module provides (``Adapter``),
which each program's module exports as its ``ADAPTER``, and the table of them: the program that runs
a model (``of``), the one a session ran (``at``) and the one whose decoder reads a file
(``reading``), and where a computer has a program (``found``). A record also holds what readers find
of a program in what it wrote: its own words in what a lab's model is sent (``Words``), and, for a
program whose model calls its tools from scripts, those scripts' names of its tools (``Script``);
and a person's login to it, which a session in a home shared with others runs on (``Login``). What a
lab on a person's computer runs on is the harness its person added (``rosa_local.harnesses``)."""

from __future__ import annotations

import os
import platform
import re
import shutil
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from runtime._json import json

if TYPE_CHECKING:
    from rosa_local.session_program import Session


@dataclass(frozen=True, slots=True)
class Words:
    """Words of a program's own in what a lab's model is sent: the kind of message, where it is
    sent, and the words it opens with, which is how a reader knows it (none for a kind a reader
    knows by its place)."""

    kind: str
    sent: str
    opening: str | None = None


@dataclass(frozen=True, slots=True)
class Script:
    """A program whose model calls its tools from scripts it writes, by the names those scripts and
    their calls use: how a script calls a tool and the list of tools it reads; the call that runs a
    script, the one that waits on a running script and the one that sleeps; the tool that runs a
    shell command and the one that writes to a running command, and the program's shells from
    before its calls were scripts; and the tool that edits files by a patch."""

    call: str
    listing: str
    cell: str
    wait: str
    sleep: str
    command: str
    stdin: str
    shells: tuple[str, ...]
    patch: str


@dataclass(frozen=True, slots=True)
class Login:
    """A person's login to a program, which its sessions in one home share (``Session.home``): its
    file in that home, which the program writes by a rename; the base URL of the model the program
    calls on it; the hosts, each ``host:port``, its sign-in and refresh reach beside the model's;
    and the variable of the program's environment that names its home to it."""

    file: str
    model: str
    hosts: tuple[str, ...]
    variable: str

    def named(self, home: Path) -> dict[str, str]:
        """The variable that names ``home`` to its program."""
        return {self.variable: str(home)}


@dataclass(frozen=True, slots=True, eq=False)
class Adapter:
    """What a session program provides, each field its module's own. A program is one record, so
    a record is compared by identity."""

    # Its name in the charter, and the name of its executable, the first word of a session's
    # command.json.
    name: str
    command: str
    # How the name of every model it runs starts (Claude Code's `claude-`), or None for the
    # program that runs every other model (Codex); and the refusal of a model and effort it does
    # not run.
    prefix: str | None
    require_model: Callable[[str, str], None]
    # A turn: the first one's command and environment, written with the session's inputs, for a
    # session of the run's own (a single-shot one, and the oversight's look), which a lab never
    # takes; a later one's command, which goes on with a thread; the thread a first turn named; and
    # what ended the last turn, the provider's momentary refusal or the error it failed with. A
    # command's first word is a program, never a shell's script: in a room, what a shell starts is
    # the kernel's first choice at its memory limit (the shims of the walled room on our own
    # machines), and the program must outlive it.
    launch: Callable[[Session], tuple[list[str], dict[str, str]]]
    # A lab's one launch (`session_program.one_launch`): given the model and the effort its session
    # names, None where it names none, the command that starts it headless, with no approval prompts
    # and its own sandbox off, reading its first message on stdin, a word of it its command, which
    # a computer finds as it has it (``found``): its first, or for an ACP harness the one the
    # client of its turn starts (``rosa_local.acp``); and the variables its start sets; given the
    # session's folder, where a client of ours keeps the session's record. And, for a setup that
    # names no folder,
    # the folder of a session's own laid in its own way to call the provider this process's
    # environment names, its own web search on only where the lab's network reaches a host: given
    # the folder and the session, the variables its start then adds, a key among them, which no file
    # holds.
    start: Callable[[str | None, str | None, Path], tuple[list[str], dict[str, str]]]
    provided: Callable[[Path, Session], dict[str, str]]
    resume: Callable[[list[str], str], list[str]]
    thread_of: Callable[[Path], str | None]
    refusal: Callable[[Path], str | None]
    failure: Callable[[Path], str | None]
    # What a lab's turn is given in its container, the walled room on our own machines: the base
    # URL of the model it calls, behind the model door; the flags of its command that switch its
    # own sandbox off, since the container is the one wall; its home in the session's folder, which
    # it writes; and the files of that folder it reads, our texts (`session_program.write_texts`)
    # and what its launch writes.
    model: Callable[[Session], str]
    sandbox_off: tuple[str, ...]
    home: str
    inputs: tuple[str, ...]
    # The variables it sets in its lab's shell beside what the room gives it, each by its name or,
    # ending in `*`, by its prefix, which a work command's job is not given (`lab_cli.configure`):
    # its own words to itself (a session's id, a socket's token), never the lab's. The kit holds it
    # to what its program sets.
    shell: tuple[str, ...]
    # The check that its single-shot session sends the plain request, or for a program that never
    # sends one (Claude Code) ours with its own words beside them; and the models such a session
    # can run that this process reaches, in its order, each at its default effort. Each is None for
    # a program that runs no single-shot session, and the models also for one whose single-shot
    # models nothing chooses among (Claude Code's, for an overseer on a person's login).
    single_shot: Callable[[str, str], None] | None
    reachable: Callable[[], Iterator[tuple[str, str]]] | None
    # Where its thread lives in its home, what of its home a seal keeps (a folder by its prefix, a
    # file by its name), and the removal of what it kept only as a cache, once the evidence is read.
    thread: str
    kept: tuple[str, ...]
    clear_caches: Callable[[Path], None]
    # The files of a thread in a home, relative to it, which a session in a shared home holds in
    # its own at the same paths; and a person's login, or None for a program that runs on none.
    thread_files: Callable[[Path, str], list[Path]]
    login: Login | None
    # The reader of its transcript: its decoder of a file's records into the common events, its
    # thread files and whether a name is one, the model instructions as it frames a lab's, what
    # its model said, the session's evidence, and what a call typed, ran and posted and what a
    # part of a reply is. Its thread files and evidence are read in its home, or for a harness an
    # ACP adapter runs, given the folder of its own the adapter lays it in a session's home
    # (``harness_home``), in that.
    decode: Callable[..., Iterator[dict[str, Any]]]
    rollouts: Callable[..., list[Path]]
    thread_file: Callable[[str], bool]
    instructions: Callable[[str, str], str]
    assistant_text: Callable[[Path], str]
    read_evidence: Callable[..., dict[str, Any]]
    typed_text: Callable[[Mapping[str, Any]], str]
    typed_commands: Callable[[Mapping[str, Any]], list[str]]
    typed_posts: Callable[[Mapping[str, Any]], list[str]]
    reply_part: Callable[[str, Mapping[str, Any]], tuple[str, str]]
    # The text of a command its decoder gives, as its shell was given it.
    command_line: Callable[[Any], str]
    # Its tools by what a reader makes of them, by the names its decoder gives their calls: the
    # shells, those that write a lab's files and those that wait; and, for a program whose calls
    # are scripts, their names of its tools, or None.
    shells: frozenset[str]
    writers: frozenset[str]
    waits: frozenset[str]
    script: Script | None
    # The provider whose own key a run of its labs is given beside the team's credentials, or None
    # for a program whose models those serve.
    provider: str | None
    # Its own words in what a lab's model is sent, as our end's read-back of what a lab is told
    # knows them.
    words: tuple[Words, ...]
    # For a record of an ACP adapter (``rosa_local.acp``), the command of the harness it runs, which
    # a computer needs too; None for one that is its own program.
    harness: str | None = None
    # The record its labs start as, on our machines and a person's computer alike, while the run's
    # own sessions run its own launch: its harness through its ACP adapter (``on``); None where it
    # is the one.
    acp: Adapter | None = None


def found(program: Adapter) -> str | None:
    """Where this computer has ``program``: its command where this computer has it (``where``); None
    where it has none: on our machines a run's world holds it at the run's pin."""
    return where(program.command)


def where(command: str) -> str | None:
    """Where this computer has ``command``: on this process's PATH, else in ``~/.local/bin``, where
    a vendor's installer and rosa-local's own launchers lay theirs; None where it has none."""
    looked = (os.environ.get("PATH", os.defpath), str(Path.home() / ".local/bin"))
    return shutil.which(command, path=os.pathsep.join(looked))


def harness_of(program: Adapter) -> Adapter | None:
    """The program an ACP adapter's record runs (``Adapter.harness``), whose command a computer
    needs beside the adapter's; None for a record that is its own program."""
    if program.harness is None:
        return None
    return next((each for each in programs() if each.command == program.harness), None)


def harness_home(program: Adapter) -> str | None:
    """Where an ACP adapter's record lays its harness a folder of its own, in a session's folder:
    its home's folder of the harness's name (``rosa_local.acp``); None for a record that is its own
    program."""
    return None if program.harness is None else f"{program.home}/{program.harness}"


def harness_file(name: str) -> Adapter | None:
    """The harness whose folder of its own in a session's home (``harness_home``) holds a session's
    file of this name, by its path in that folder or in one that holds it (``acp.thread_file``), or
    None. What a harness keeps there is its own, read for its usage alone
    (``session_program.priced``), and no thread of the session's."""
    return next(
        (
            harness_of(record)
            for record in every()
            if (home := harness_home(record)) is not None and f"/{home}/" in f"/{name}"
        ),
        None,
    )


def on(program: Adapter) -> Adapter:
    """The record a lab of ``program`` starts as, walled on our machines or on a person's computer:
    its ACP record where it has one (``Adapter.acp``), else its own."""
    return program if program.acp is None else program.acp


def every() -> tuple[Adapter, ...]:
    """Every record a session may run on: each program's, and the ACP record its labs start as
    (``on``)."""
    return tuple(
        dict.fromkeys(
            record
            for program in programs()
            for record in (program, program.acp)
            if record is not None
        )
    )


# A Mac's platform as a task's image names the wheels it holds for one (``rosa_local.host._laid``):
# ``macos-arm64`` on Apple silicon; None on Linux, whose libraries are the image's own.
PLATFORM = f"macos-{platform.machine()}" if sys.platform == "darwin" else None


def programs() -> tuple[Adapter, ...]:
    """Every session program: Codex, which runs every model no other lists, Claude Code, and each
    harness that speaks ACP, one row each (``rosa_local.acp``). The rest of the table reads this
    list alone, so a test that replaces it stands another program beside them."""
    from rosa_local import acp, claude_code, codex

    return codex.ADAPTER, claude_code.ADAPTER, *acp.ADAPTERS


def _table() -> tuple[Adapter, dict[str, Adapter]]:
    """The program that runs every model no other's prefix starts, and the others by their
    prefixes."""
    every = programs()
    [default] = [program for program in every if program.prefix is None]
    return default, {program.prefix: program for program in every if program.prefix is not None}


# The word a model's name starts with where it names its harness (``WORD:MODEL``, ``WORD:`` for the
# harness's own default model).
WORD = re.compile(r"([a-z0-9][a-z0-9._-]*):")


def of(model: str | None) -> Adapter:
    """The session program that runs ``model``: the one whose prefix its name starts with, so
    Claude Code for every ``claude-`` model, listed under ``config/models/`` or not; the one its
    harness's word names (``WORD``), a program of the table by its command (``claude:``,
    ``codex:``), else any harness that speaks ACP, which its computer's person added by that word
    (``rosa_local.acp.named``); else the one that runs every other model (Codex), which a lab given
    no model is told of too."""
    default, prefixed = _table()
    named = model or ""
    for prefix, program in prefixed.items():
        if named.startswith(prefix):
            return program
    word = WORD.match(named)
    return default if word is None else harness(word[1])


def harness(command: str) -> Adapter:
    """The session program a computer's row names by its harness's ``command``: a program of the
    table, else the record of any harness that speaks ACP (``rosa_local.acp.named``)."""
    from rosa_local import acp

    return next(
        (program for program in programs() if program.command == command), None
    ) or acp.named(command)


def unworded(model: str | None) -> str | None:
    """``model`` as its harness knows it, its harness's word off (``WORD``); None for a name that is
    the word alone, its harness's own default."""
    if model is None or (word := WORD.match(model)) is None:
        return model
    return model[word.end() :] or None


def rule() -> str:
    """The rule ``of`` keeps, in words a person reads: each program's word and the program its
    models run on, any other harness's word, and the one that runs every other model."""
    default, prefixed = _table()
    named = [
        f"{'an' if prefix[0] in 'aeiou' else 'a'} {prefix} name on {program.name}"
        for prefix, program in prefixed.items()
    ]
    any_ = "WORD:MODEL on the harness added as WORD"
    return f"{', '.join(named)}, {any_}, any other on {default.name}"


def at(directory: Path) -> Adapter:
    """The session program a session ran: the one whose command is a word of its
    ``command.json``, which every session writes before it launches (its first, or the harness an
    ACP client starts); else the harness the client was told of by its word (``--word``); else
    Codex. A root sealed before Claude Code ran a lab names Codex there."""
    command = json.loads((directory / "command.json").read_text())
    words = {Path(word).name for word in command}
    default, prefixed = _table()
    if "--word" in command and WORD.fullmatch(told := command[command.index("--word") + 1]):
        if told not in prefixed:
            return of(told)
    return next(
        (
            record
            for program in (*prefixed.values(), default)
            for record in (program.acp, program)
            if record is not None and record.command in words
        ),
        default,
    )


def reading(name: str) -> Adapter:
    """The program whose decoder reads a session's file of this name: the harness whose own folder
    holds it (``harness_file``), else the one whose thread file it is, else Codex's (its rollouts,
    and the stream of either program, which says nothing to another's decoder)."""
    default = _table()[0]
    return harness_file(name) or next(
        (record for record in every() if record is not default and record.thread_file(name)),
        default,
    )


__all__ = [
    "Adapter",
    "Login",
    "Script",
    "Words",
    "at",
    "every",
    "found",
    "harness",
    "harness_file",
    "harness_home",
    "harness_of",
    "of",
    "on",
    "programs",
    "reading",
    "rule",
    "unworded",
    "where",
]
