"""A session program as the harness uses it: one record of what its module provides (``Adapter``),
which each program's module exports as its ``ADAPTER``, and the table of them: the program that
runs a model (``of``), the one a session ran (``at``) and the one whose decoder reads a file
(``reading``), and where a computer has a program (``found``) and what it says it runs there
(``Listed``). A record also holds what readers find of a program in what it wrote: its own words in
what a lab's model is sent (``Words``), and, for a program whose model calls its tools from
scripts, those scripts' names of its tools (``Script``); and a person's login to it, which a session
in a home shared with others runs on (``Login``). rosa-local lays no program: a computer runs the
one it has (``found``)."""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import time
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
    file in that home, which the program writes by a rename and of ours only ``ends`` reads, for
    the end it stores; the base URL of the model the program calls on it; the hosts, each
    ``host:port``, its sign-in and refresh reach beside the model's; the shape of each of its
    tokens, a regular expression, which what leaves a person's computer is masked by; the variable
    of the program's environment that names its home to it; the arguments of its vendor's own
    sign-in, which writes the file in the home that variable names and its person runs; for a
    program that keeps its login on a Mac in the Keychain in place of the file, the service it is
    kept under there (``keychain``), to which the program adds a hyphen and the first 8 hex digits
    of its home's path's SHA-256, and moves a file it finds into at its first refresh, removing the
    file; its program's reader of when a login it stored stops working (``lasts``): given the
    JSON its file or item holds, the time, in seconds since the epoch, or None where it stores no
    end or is not as the reader knows it; the folder it uses where its variable names none, under
    its person's home (``default``: its own, where its person signed in); and, for a program that
    keeps its own folder's login in the Keychain under the service with no suffix, the variable
    that, set empty, keeps it there when its variable names that folder (``unsuffixed``), as a
    lab's launch names it, whose ``HOME`` is its session's own; the line of its vendor's own
    installer, which lays its command in ``~/.local/bin``, where ``found`` looks, and which its
    person runs: rosa-local installs nothing (``install``); whether the program adds the suffix
    to its Keychain's service, false for one that keeps one login there whatever folder it is given
    (``suffixed``: Cursor's); and, for an installer that lays its command in a folder of its own
    under its person's home, that folder, where ``found`` looks too (``laid``: OpenCode's)."""

    file: str
    model: str
    hosts: tuple[str, ...]
    shapes: tuple[str, ...]
    variable: str
    sign_in: tuple[str, ...]
    keychain: str | None = None
    lasts: Callable[[Any], float | None] | None = None
    default: str | None = None
    unsuffixed: str | None = None
    install: str | None = None
    suffixed: bool = True
    laid: str | None = None

    def own(self, home: Path) -> bool:
        """Whether ``home`` is the program's own folder of its person (``default``)."""
        return self.default is not None and home == Path.home() / self.default

    def service(self, home: Path) -> str | None:
        """The Keychain's service the login of ``home`` is kept under here, or None where it is
        kept in its file alone: on any computer but a Mac, and for a program that keeps none. Its
        own folder's has no suffix, where its program keeps it so (``unsuffixed``)."""
        if self.keychain is None or KEYCHAIN is None:
            return None
        if not self.suffixed or (self.unsuffixed is not None and self.own(home)):
            return self.keychain
        return f"{self.keychain}-{hashlib.sha256(str(home).encode()).hexdigest()[:8]}"

    def named(self, home: Path) -> dict[str, str]:
        """The variables that name ``home`` to its program, so that it finds there the login
        ``held`` finds: its variable, and on its own folder the one that keeps its Keychain's
        service unsuffixed (``service``)."""
        if self.unsuffixed is not None and self.service(home) == self.keychain:
            return {self.variable: str(home), self.unsuffixed: ""}
        return {self.variable: str(home)}

    def live(self, home: Path) -> bool:
        """Whether ``home`` holds a login that has not ended as its record says (``ends``)."""
        return self.held(home) and ((end := self.ends(home)) is None or end > time.time())

    def held(self, home: Path) -> bool:
        """Whether ``home`` holds a login: its file, or its item in the Keychain."""
        if (home / self.file).is_file():
            return True
        service = self.service(home)
        if service is None:
            return False
        return keychain(["find-generic-password", "-s", service]).returncode == 0

    def ends(self, home: Path) -> float | None:
        """When the login ``home`` holds stops working, in seconds since the epoch, as its program
        stored it (``lasts``), read from its file, else its item in the Keychain, as ``held``
        finds it: None where it holds none, stores no end, or stores what the reader does not
        know, so that only a login whose own record has ended reads as ended. Its tokens are read
        in this process alone, never sent, and nothing of it is written."""
        if self.lasts is None:
            return None
        file, service = home / self.file, self.service(home)
        if file.is_file():
            stored = file.read_bytes()
        elif service is not None:
            found = keychain(["find-generic-password", "-s", service, "-w"])
            if found.returncode != 0:
                return None
            stored = found.stdout.encode()
        else:
            return None
        try:
            return self.lasts(json.loads(stored))
        except ValueError:
            return None


@dataclass(frozen=True, slots=True)
class Listed:
    """What a program says it runs, read with no model call: its own version, each model its
    own list names, with the oldest version of the program that runs that model (None where the
    list names none), and whose list it is, as the reason a model is missing from it says it
    (``scope``): Codex's is its login's, so a model a ChatGPT login is not offered reads as that
    and not as an old Codex; Claude Code's is Anthropic's catalog, the same for every login."""

    version: str
    models: Mapping[str, str | None]
    scope: str


# A JWT's shape, which a program's tokens that are JWTs are masked by: its header and claims are
# each JSON, whose base64url begins `eyJ`, at the start of a run, so that neither words that hold
# `eyJ` (surveyJan.2026.csv) nor a long run's backtracking match; the literal first, so that
# Python's search for it stays fast.
JWT = r"eyJ(?<![A-Za-z0-9_-]eyJ)[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"


def version(text: str) -> str | None:
    """The version a program's ``--version`` says, its first dotted numbers, or None."""
    found = re.search(r"\d+(?:\.\d+)+", text)
    return None if found is None else found.group()


def older(version: str, floor: str) -> bool:
    """Whether ``version`` comes before ``floor``, each dotted numbers."""
    return tuple(map(int, version.split("."))) < tuple(map(int, floor.split(".")))


# The Keychain's command on a Mac, None elsewhere.
KEYCHAIN = "/usr/bin/security" if sys.platform == "darwin" else None


def keychain(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    """``security`` run with ``arguments``, its output kept. A secret comes out by stdout, never an
    argument."""
    assert KEYCHAIN is not None
    return subprocess.run(
        [KEYCHAIN, *arguments],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )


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
    # client of its turn starts (``rosa_local.acp``); and the variables its start sets. Given true
    # where its setup's folder is its own (``Login.own``), its person's everyday one, it holds the
    # program's own switch that keeps out what its person set up there (their connectors, memory,
    # instructions, hooks and plugins) and keeps the login; and given the session's folder, where
    # a client of ours keeps the session's record. And, for a setup that names no folder,
    # the folder of a session's own laid in its own way to call the provider this process's
    # environment names, its own web search on only where the lab's network reaches a host: given
    # the folder and the session, the variables its start then adds, a key among them, which no file
    # holds.
    start: Callable[[str | None, str | None, bool, Path], tuple[list[str], dict[str, str]]]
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
    # What it says it runs (``Listed``), read with no model call: given where this computer has it
    # and the folder of the login it runs on; None where that could not be read.
    listed: Callable[[str, Path], Listed | None]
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
    # For a record of an ACP adapter (``rosa_local.acp``), the line that installs it, which its
    # login's program's own (``Login.install``) does not, and the command of the harness it runs,
    # which a computer needs too; None for one that is its own program.
    install: str | None = None
    harness: str | None = None
    # The record its labs on a person's computer start as, unwalled, while our machines run its own
    # launch: its harness through its ACP adapter (``on``); None where it is the one.
    acp: Adapter | None = None


def found(program: Adapter) -> str | None:
    """Where this computer has ``program``: its command where this computer has it (``where``), or
    in the folder its vendor's installer lays it in (``Login.laid``); None where it has none.
    rosa-local lays none: on our machines a run's world holds it at the run's pin."""
    laid = None if program.login is None else program.login.laid
    return where(program.command, *(() if laid is None else (Path.home() / laid,)))


def where(command: str, *folders: Path) -> str | None:
    """Where this computer has ``command``: on this process's PATH, else in ``~/.local/bin``, where
    a vendor's installer and rosa-local's own launchers lay theirs, else in ``folders``; None where
    it has none."""
    looked = (
        os.environ.get("PATH", os.defpath),
        str(Path.home() / ".local/bin"),
        *map(str, folders),
    )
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


def on(program: Adapter, walled: bool) -> Adapter:
    """The record a lab of ``program`` starts as: on a person's computer, unwalled, its ACP record
    where it has one (``Adapter.acp``), else its own."""
    return program if walled or program.acp is None else program.acp


def every() -> tuple[Adapter, ...]:
    """Every record a session may run on: each program's, and the ACP record its labs on a
    person's computer start as (``on``)."""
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


def of(model: str | None) -> Adapter:
    """The session program that runs ``model``: the one whose prefix its name starts with, so
    Claude Code for every ``claude-`` model, listed under ``config/models/`` or not, else the one
    that runs every other model (Codex), which a lab given no model is told of too."""
    default, prefixed = _table()
    named = model or ""
    return next(
        (program for prefix, program in prefixed.items() if named.startswith(prefix)), default
    )


def rule() -> str:
    """The rule ``of`` keeps, in words a person reads: each program's word and the program its
    models run on, and the one that runs every other model."""
    default, prefixed = _table()
    named = [
        f"{'an' if prefix[0] in 'aeiou' else 'a'} {prefix} name on {program.name}"
        for prefix, program in prefixed.items()
    ]
    return f"{', '.join(named)}, any other on {default.name}"


def at(directory: Path) -> Adapter:
    """The session program a session ran: the one whose command is a word of its
    ``command.json``, which every session writes before it launches (its first, or the harness an
    ACP client starts), else Codex. A root sealed before Claude Code ran a lab names Codex there."""
    words = {Path(word).name for word in json.loads((directory / "command.json").read_text())}
    default, prefixed = _table()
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
    "JWT",
    "Adapter",
    "Listed",
    "Login",
    "Script",
    "Words",
    "at",
    "every",
    "found",
    "harness_file",
    "harness_home",
    "harness_of",
    "of",
    "on",
    "older",
    "programs",
    "reading",
    "rule",
    "version",
    "where",
]
