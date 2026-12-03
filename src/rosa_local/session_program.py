"""Sessions, whatever program carries them: what every session program shares.

A proposal is one session, started by the trusted supervisor and carried by a *session program*,
the program that holds the session's conversation with its model and runs the model's tool calls.
The two kinds of session differ only in equipment: a *single-shot* session has no tools, and a
*lab* is the program's own agent loop, its own sandbox off, inside a container of ours, the walled
room on our own machines, and as the person's own process on a person's computer, with MCP grading
tools and one recorded network setting.

This module holds what is the same for every program: a session and its equipment, its lab's
shell's environment (``shell``), its texts (``write_texts``), its turns (``turns``), and the
reading of what it left (``record``): a host runs the turns (``rosa_local.host``), and our end
writes the texts and reads what came up (``rosa_local.remote``). A walled lab's turn runs in a room
of its job and a container, the walled room on our own machines, which only a host there loads. A
program is a module beside it whose one record (``adapter.Adapter``) says what it provides, and
``adapter`` names the program that runs a model, the one a session ran and the one whose decoder
reads a file.
"""

from __future__ import annotations

import asyncio
import getpass
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Protocol

from rosa_local import adapter, lab_cli
from rosa_local.isolation import FIRST, SCORE, RunningIsolation, launch_process, stop_process
from rosa_local.reading import jsonl_gained, jsonl_records
from runtime._json import json

if TYPE_CHECKING:
    from rosa_local import harnesses
    from rosa_local.codex import Provider

HOST = re.compile(r"[A-Za-z0-9*][A-Za-z0-9*.-]*")
# Hosts a lab never names: an address (a name never ends in a number; a URL parser reads such a
# host as an IPv4 address) and localhost with its subdomains, which are the host itself.
LOCAL = re.compile(r"(?:.*\.)?(?:localhost|[0-9]+|0x[0-9a-f]*)", re.IGNORECASE)
# A lab resumes its thread after the provider's momentary refusal for as long as its clock lasts.
# It waits 15 s, twice as long each time after, doubling at most four times (to 4 minutes).
_REFUSED_DOUBLINGS = 4
_REFUSED_DELAY_SECONDS = 15.0
# What a lab's program is given to end by itself once its turn is stopped, before it is killed.
_GRACE_SECONDS = 5
# Each user turn after a lab's first, as it was sent: one line of its kind and its parts.
SENT = "sent.jsonl"
# Each turn's room, a line a turn: when it started, the limits it was given, what it used (its
# CPU, the CPU held back at its limit, its peak memory and its kills for memory) and its series.
ROOMS = "lab-series.jsonl"
# The turn's room's holder as the turn runs, its process and its unit, by which our end reads the
# room's memory.
SCOPE = "lab-scope.json"
_ROOM = ("cpu_seconds", "cpu_throttled_seconds", "peak_memory_bytes", "oom_kills")


@dataclass(frozen=True, slots=True)
class Network:
    """The hosts a lab may reach, ``("*",)`` for any and none for no network, and the hosts it
    never reaches. A task's ceiling and a lab's network are both one.

    The proxy of a lab's container (``rosa_local.proxy``) carries it to a host its network names,
    and only at a public address, so ``reach`` names hosts, never an address or ``localhost``."""

    reach: tuple[str, ...] = ("*",)
    denied: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for hosts in (self.reach, self.denied):
            if (
                not isinstance(hosts, tuple)
                or len(set(hosts)) != len(hosts)
                or any(not isinstance(host, str) or not HOST.fullmatch(host) for host in hosts)
            ):
                raise ValueError("a lab network names unique host names")
        if "*" in self.reach and self.reach != ("*",):
            raise ValueError("a lab network reaching any host names no other")
        if any(LOCAL.fullmatch(host.rstrip(".")) for host in self.reach):
            raise ValueError("a lab network names hosts, never addresses or localhost")

    @classmethod
    def of(cls, value: str | tuple[str, ...]) -> Network:
        """A researcher's network setting: "off", "open" or a nonempty list of hosts."""
        if value == "off":
            return cls(reach=())
        if value == "open":
            return cls()
        if isinstance(value, str) or not value:
            raise ValueError("lab network is off, open, or a list of hosts")
        return cls(reach=value)

    def within(self, ceiling: Network) -> Network:
        """This network bounded by ``ceiling``: hosts both may reach, and both one's denials.

        An open network takes the ceiling's hosts; listed hosts stay when the ceiling names
        them exactly."""
        if "*" in ceiling.reach:
            reach = self.reach
        elif "*" in self.reach:
            reach = ceiling.reach
        else:
            reach = tuple(host for host in self.reach if host in ceiling.reach)
        return Network(reach, tuple(dict.fromkeys((*self.denied, *ceiling.denied))))

    @property
    def document(self) -> dict[str, object]:
        reach = "off" if not self.reach else "open" if self.reach == ("*",) else list(self.reach)
        return {"reach": reach, "denied": list(self.denied)}


class Clock(Protocol):
    """What bounds a session, as its caller's clock does: the seconds it has left, and a check
    that raises once it has none."""

    @property
    def remaining(self) -> float: ...

    def check(self) -> None: ...


@dataclass(frozen=True, slots=True)
class Libraries:
    """A task's libraries as a lab interpreter on a person's computer takes them, paths of the
    lab's world: the folders it takes as site directories, in order (``site``), those of their
    scripts, which its shell's PATH puts after the interpreter's own (``scripts``), the Python they
    were built for, ``MAJOR.MINOR.MICRO`` (``python``), whose minor version that interpreter must
    be, and the file of the same libraries' wheels for each other platform, a Mac's among them,
    which a computer of such a platform installs its own from (``platforms``), or None."""

    site: tuple[str, ...]
    scripts: tuple[str, ...]
    python: str
    platforms: str | None = None


@dataclass(frozen=True, slots=True)
class Lab:
    """A lab's equipment beyond its session program's own tools. A lab works in its session's
    ``lab``, which its caller makes before its first turn: a folder, or a link to the folder it
    works in, its program's and its shell's, which it writes."""

    network: Network
    readable: tuple[Path, ...]  # directories granted read-only
    environment: Mapping[str, str]  # extra variables for the lab's shell
    cpu_percent: int
    memory_bytes: int
    writable: tuple[Path, ...] = ()  # directories granted read-write, inside readable ones
    # The task's environment, which its shell reads and never writes, or None: /task, where the
    # machine of a run job bound it.
    task: Path | None = None
    # The folders of the lab interpreter its shell runs, which our end makes, first on its PATH, or
    # none for a lab whose run has no task, whose shell runs this process's. On a person's computer
    # it is made there from rosa-local's own interpreter (`rosa_local.host`).
    python: tuple[Path, ...] = ()
    # The folders the task's environment puts on its shell's PATH after the interpreter's, as its
    # caller read them from the task's `environment.json`, whose variables are in ``environment``.
    path: tuple[str, ...] = ()
    # The task's libraries a lab on a person's computer takes there (``rosa_local.host``), as its
    # caller read them from the task, or None: a lab on our machines takes them in its interpreter
    # (``python``).
    libraries: Libraries | None = None
    # The most cores the lab's work may hold at once (`rosa_local.lab_cli`'s ``work``), or None for
    # a lab that has no work.
    cores: int | None = None
    # The session's socket, which a lab's verbs (`rosa_local.lab_cli`) and its Git reach, or None.
    socket: Path | None = None
    # The argv of an MCP server of tools, for a session that is not a lab's and has no verbs of
    # its own on a socket (the oversight's look); a lab's program is given none.
    grader: tuple[str, ...] = ()
    # Whether its turns run in a container of ours, the walled room on our own machines, where a
    # lab shares its user with the run's other processes; our end sets it false for a lab on a
    # person's computer, whose program runs there as the person's own process (``rosa_local.host``).
    walled: bool = True

    def __post_init__(self) -> None:
        if type(self.network) is not Network:
            raise ValueError("a lab states its network")


@dataclass(frozen=True, slots=True)
class Message:
    """A user turn our code sends a lab after its first: its kind, as our end declares it, and its
    parts in order, each its kind's fixed words (``words``) or what it carries (``data``). What is
    sent is its parts joined."""

    kind: str
    parts: tuple[tuple[str, str], ...]

    @property
    def text(self) -> str:
        return "".join(text for _role, text in self.parts)


@dataclass(frozen=True, slots=True)
class Session:
    """One session with owned base instructions, task brief and assignment. A lab that is woken
    is sent ``retry`` after a turn the provider momentarily refused, and ``restart`` after one its
    person's computer cut by stopping (``rosa_local.host``). A lab starts the one way
    (``one_launch``): it runs its harness as its setup's folder sets it up, at the model and effort
    its run gives it, which no setup overrides (``model`` and ``effort``, each None where it gives
    none, its program then choosing, and ``harness`` naming the program), told its charter and
    brief as its first message. A session of the run's own (a single-shot one, the oversight's
    look) starts as its program's ``launch`` writes it."""

    directory: Path
    model: str | None
    effort: str | None
    prompt: str
    instructions: str | None = None
    lab: Lab | None = None
    clock: Clock | None = None
    provider: Provider | None = None
    task_brief: str | None = None
    # The thread this session goes on with, as its program named it (``thread_of``).
    thread: str | None = None
    # Set, the turn in progress ends at once and counts as one that exited (a lab's pause).
    cut: threading.Event | None = None
    retry: Message | None = None
    restart: Message | None = None
    # The program's home this session shares with the others of its computer, which holds its
    # login and their threads; None for a home of its own in its folder.
    home: Path | None = None
    # Whether it is a lab started the one way (``one_launch``), as every lab is, else a session of
    # the run's own, started as its program's ``launch`` writes it; and the command of the harness
    # its setup names, which carries it where set (``program_of``).
    one_launch: bool = False
    harness: str | None = None
    # The setup of its computer's it runs on, by its name (``rosa_local.setups``), which its
    # computer's host runs it on; None for the one named for its program, else none.
    setup: str | None = None

    def __post_init__(self) -> None:
        if self.lab is None and (self.instructions is None or self.task_brief is not None):
            raise ValueError("a single-shot session has instructions and no separate task brief")

    @property
    def signed_in(self) -> bool:
        """Whether this session runs on the login in its shared home: it has one and no
        provider."""
        return self.home is not None and self.provider is None

    def document(self, root: Path) -> dict[str, Any]:
        """This session as a JSON document, which another machine opens under a ``root`` of its
        own (``of``): every path under ``root`` relative to it, and every other as it is, a path of
        the lab's world, which each end lays alike (``/task``, the task's libraries). A variable
        whose value is a list of paths, one under ``root`` at least, is that list. The grader's
        command goes as it is, since the other end serves its own, as it does the lab's
        interpreter, which it makes from its own and the task's libraries. The callbacks
        (``clock``, ``cut``), the ``provider`` with its key and the ``home`` stay here."""
        lab = self.lab
        return {
            "directory": _relative(self.directory, root),
            "model": self.model,
            "effort": self.effort,
            # Said only where set: a session of the run's own names neither.
            **({"one_launch": True} if self.one_launch else {}),
            **({"harness": self.harness} if self.harness is not None else {}),
            "setup": self.setup,
            "prompt": self.prompt,
            "instructions": self.instructions,
            "task_brief": self.task_brief,
            "thread": self.thread,
            "retry": _message_document(self.retry),
            "restart": _message_document(self.restart),
            "lab": None
            if lab is None
            else {
                "network": lab.network.document,
                "grader": list(lab.grader),
                "socket": None if lab.socket is None else _relative(lab.socket, root),
                "readable": [_relative(path, root) for path in lab.readable],
                "environment": {
                    name: _paths(value, root) for name, value in lab.environment.items()
                },
                "cpu_percent": lab.cpu_percent,
                "memory_bytes": lab.memory_bytes,
                "writable": [_relative(path, root) for path in lab.writable],
                "task": None if lab.task is None else _relative(lab.task, root),
                "python": [_relative(path, root) for path in lab.python],
                "path": list(lab.path),
                "libraries": None
                if lab.libraries is None
                else {
                    "site": list(lab.libraries.site),
                    "scripts": list(lab.libraries.scripts),
                    "python": lab.libraries.python,
                    "platforms": lab.libraries.platforms,
                },
                "cores": lab.cores,
                "walled": lab.walled,
            },
        }

    @classmethod
    def of(
        cls,
        document: Mapping[str, Any],
        root: Path,
        *,
        clock: Clock | None = None,
        provider: Provider | None = None,
        home: Path | None = None,
    ) -> Session:
        """The session a ``document`` holds, its paths under ``root``, with this process's own
        clock, provider and home; its cut is its turns' (``turns``). Its folder is refused where it
        would leave ``root`` (``below``). A lab's other paths may be absolute: a walled lab's, on
        our own machines, are that machine's own (``/task``, its socket, the run's data where the
        run holds it), and an unwalled lab, on a person's computer, is given this computer's own in
        place of its task, its socket and its interpreter, and reads no other
        (``rosa_local.host``)."""
        lab = document["lab"]
        return cls(
            directory=root / below(document["directory"]),
            model=document["model"],
            effort=document["effort"],
            one_launch=document.get("one_launch", False),
            harness=document.get("harness"),
            setup=document["setup"],
            prompt=document["prompt"],
            instructions=document["instructions"],
            task_brief=document["task_brief"],
            thread=document["thread"],
            retry=_message(document["retry"]),
            restart=_message(document["restart"]),
            clock=clock,
            provider=provider,
            home=home,
            lab=None
            if lab is None
            else Lab(
                network=_network(lab["network"]),
                grader=tuple(lab["grader"]),
                socket=None if lab.get("socket") is None else root / lab["socket"],
                readable=tuple(root / path for path in lab["readable"]),
                environment={
                    name: value
                    if isinstance(value, str)
                    else os.pathsep.join(str(root / path) for path in value)
                    for name, value in lab["environment"].items()
                },
                cpu_percent=lab["cpu_percent"],
                memory_bytes=lab["memory_bytes"],
                writable=tuple(root / path for path in lab["writable"]),
                task=None if lab["task"] is None else root / lab["task"],
                python=tuple(root / path for path in lab["python"]),
                path=tuple(lab["path"]),
                libraries=None
                if lab.get("libraries") is None
                else Libraries(
                    tuple(lab["libraries"]["site"]),
                    tuple(lab["libraries"]["scripts"]),
                    lab["libraries"]["python"],
                    lab["libraries"].get("platforms"),
                ),
                cores=lab.get("cores"),
                walled=lab["walled"],
            ),
        )


def _message_document(message: Message | None) -> dict[str, Any] | None:
    """A message as a session's document carries it, or None."""
    if message is None:
        return None
    return {"kind": message.kind, "parts": [list(part) for part in message.parts]}


def _message(document: Mapping[str, Any] | None) -> Message | None:
    """The message a session's document carries, or None."""
    if document is None:
        return None
    return Message(document["kind"], tuple(tuple(part) for part in document["parts"]))


def below(name: object) -> str:
    """A path our end names below a folder of this computer's, as it names it: refused, with
    ``ValueError``, where it would leave that folder (absolute, empty, or with a ``.`` or ``..``
    part). Every path a frame or an ``open`` names is checked by it before it is used."""
    path = PurePosixPath(str(name))
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"{name!r} is no path below its folder")
    return path.as_posix()


def _relative(path: Path, root: Path) -> str:
    """``path`` as a session's document holds it: relative to ``root`` when under it, else as it
    is. ``root / text`` reads it back either way, since joining an absolute path keeps it."""
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def _paths(value: str, root: Path) -> str | list[str]:
    """A lab's variable as a session's document holds it: a list of its paths when it is a list
    of absolute paths, one under ``root`` at least, else as it is."""
    parts = [Path(part) for part in value.split(os.pathsep)]
    if all(part.is_absolute() for part in parts) and any(
        part.is_relative_to(root) for part in parts
    ):
        return [_relative(part, root) for part in parts]
    return value


def _network(document: Mapping[str, Any]) -> Network:
    """The network a ``Network.document`` describes."""
    reach = document["reach"]
    return Network(
        Network.of(reach if isinstance(reach, str) else tuple(reach)).reach,
        tuple(document["denied"]),
    )


@dataclass(frozen=True, slots=True)
class Ended:
    """How a session's turns ended, which a computer says to our end (``ended``)."""

    ended: str  # "exit" or "expired"
    exit_code: int | None
    error: str | None  # the terminal error when its program exited unsuccessfully


@dataclass(frozen=True, slots=True)
class Record:
    """What a session left behind: how it ended, what it said, and its evidence."""

    ended: str  # "exit" or "expired"
    exit_code: int | None
    error: str | None  # the terminal error when its program exited unsuccessfully
    text: str  # the assistant's messages, joined
    evidence: Mapping[str, Any]
    evidence_error: str | None


def write_texts(session: Session) -> None:
    """The texts our side sends a session, in its folder: its prompt, and a lab's charter and task
    brief beside an empty ``SENT``, or a single-shot session's instructions. Our end writes them,
    and a computer reads them where our end laid them (``rosa_local.remote``); a program's launch
    reads them where they lie and writes none; a lab is told the three as its first message
    (``first_message``), and a brief that changes in the message that wakes it."""
    directory = session.directory
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "prompt.txt").write_text(session.prompt, encoding="utf-8")
    if session.lab is None:
        (directory / "instructions.txt").write_text(session.instructions or "", encoding="utf-8")
        return
    (directory / "charter.txt").write_text(session.instructions or "", encoding="utf-8")
    (directory / "task-brief.txt").write_text(session.task_brief or "", encoding="utf-8")
    # Empty until a message after the first is sent, so a reader knows it records them.
    (directory / SENT).touch()


def record(session: Session, ended: Ended) -> Record:
    """What ``session`` left in its folder, read by its program's own readers, as it ``ended``: the
    one reading of a session, at our end of a computer's (``rosa_local.remote``) as of one here."""
    program = program_of(session)
    directory = session.directory
    try:
        evidence, evidence_error = program.read_evidence(directory), None
    except Exception as exc:  # noqa: BLE001 - the caller records unavailable evidence as such
        evidence, evidence_error = {}, f"{type(exc).__name__}: {exc}"
    return Record(
        ended=ended.ended,
        exit_code=ended.exit_code,
        error=ended.error,
        text=program.assistant_text(directory),
        evidence=evidence,
        evidence_error=evidence_error,
    )


def program_of(session: Session) -> adapter.Adapter:
    """The program that carries ``session``: the harness its setup names, else the one that runs its
    model (``adapter.of``). A lab starts through its ACP adapter where its program has one
    (``adapter.on``), walled or not; the run's own sessions, one with no lab and the look (a lab
    with a grader), start as its program's own launch writes them until the ACP plan's phase 4."""
    if session.harness is not None:
        program = adapter.harness(session.harness)
    else:
        program = adapter.of(session.model or "")
    return program if session.lab is None or session.lab.grader else adapter.on(program)


def first_message(charter: str, brief: str, prompt: str) -> str:
    """A lab's first message on the one launch: its charter, its brief and its prompt, each that it
    has, in that order."""
    return "\n\n".join(part for part in (charter, brief, prompt) if part)


# The system's programs, last on a lab's shell's PATH: a container's world's, and on a person's
# computer the ones its person installed too, Homebrew's on a Mac and /usr/local's.
_WORLD_PATH = "/usr/bin:/bin"
_PERSON_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
# Where a lab's container, the walled room on our own machines, listens for its proxy.
PROXY = ("127.0.0.1", 3128)


def identity() -> dict[str, str]:
    """Who a program in a container is, which an image's passwd does not say: the user that runs
    its turn."""
    name = getpass.getuser()
    return {"USER": name, "LOGNAME": name}


def system_path(lab: Lab | None) -> str:
    """The system's programs a lab's shell finds last on its PATH, in its container or not, and a
    session's with no lab, which runs in none (``rosa_local.acp``'s single-shot session)."""
    return _WORLD_PATH if lab is not None and lab.walled else _PERSON_PATH


def shell(lab: Lab, directory: Path) -> dict[str, str]:
    """The environment of a lab's shell, as its session's program gives it, Codex to its shell and
    Claude Code to itself, whose shell shares it: the lab's variables; its PATH, its lab
    interpreter's folders first where it has one, else this process's Python's, then its task's
    folders, the commands of its verbs (its client's configuration) and the system's programs; its
    home and its temporary folder in the session's own ``tmp``; who it is; on a person's Linux
    computer, the shell its program runs each command in (``profile``); and, where its network
    reaches a host from its container, its proxy. A work command's job takes it as the shell has
    it, but what is the room's own (``rosa_local.lab_cli``), and puts its own interpreter first."""
    python = tuple(str(path) for path in lab.python)
    fallback = () if python else (str(Path(sys.executable).parent),)
    private = directory / "tmp"
    return {
        **lab.environment,
        **(proxy_environment() if lab.network.reach and lab.walled else {}),
        # On a person's computer a lab's home shows its person's, and their Git's own settings (a
        # signing key, a helper) are none of its commits'.
        **({} if lab.walled else {"GIT_CONFIG_GLOBAL": os.devnull}),
        **identity(),
        "PATH": ":".join(
            (*python, *lab.path, *fallback, str(lab_cli.config(directory)), system_path(lab))
        ),
        "HOME": str(private / "home"),
        **({"SHELL": str(private / "home" / "bash")} if _first(lab) else {}),
        **dict.fromkeys(("TMPDIR", "TMP", "TEMP"), str(private)),
    }


def _first(lab: Lab) -> bool:
    """Whether a lab's shells mark themselves (``profile``): on a person's Linux computer. A
    container's are marked by its own (``rosa_local.wall``), and a Mac kills by no score."""
    return not lab.walled and sys.platform == "linux"


def profile(lab: Lab, directory: Path) -> None:
    """The lab's shell's home with its profile, which a login shell reads after the system's,
    whose own PATH it sets in place of the one the shell was given (Debian's /etc/profile, and so a
    run's machine's): it gives it the lab's again, since a login shell resets PATH. On a Mac, where
    a lab runs as its person's own process, the home links its person's keychains, which the
    Keychain finds by the home a program is run with, so that a harness whose login is the
    Keychain's finds it from this home as from its person's. On a person's Linux computer, a
    shell marks itself, and so all it starts, as what Linux kills first as memory runs out
    (``isolation.FIRST``), so that a command that takes it all ends and its lab's program goes on:
    the one its ``SHELL`` names, as Claude Code and OpenCode run theirs, as it starts bash, and a
    login shell, as Codex runs its person's, by the profile."""
    environment = shell(lab, directory)
    home = Path(environment["HOME"])
    home.mkdir(parents=True, exist_ok=True)
    first = f"echo {FIRST} >| /proc/self/{SCORE}\n" if _first(lab) else ""
    (home / ".profile").write_text(f"{first}export PATH={shlex.quote(environment['PATH'])}\n")
    if first:
        bash = Path(environment["SHELL"])
        bash.write_text(f'#!/bin/sh\n{first}exec bash "$@"\n')
        bash.chmod(0o755)
    if not lab.walled:
        keychains(home)


def keychains(home: Path) -> None:
    """On a Mac, a link in ``home`` to its person's keychains, which the Keychain finds by the home
    a program is run with, so that a harness whose login is the Keychain's finds it from ``home``
    as from its person's; nothing elsewhere."""
    link = home / "Library" / "Keychains"
    if sys.platform == "darwin" and not link.is_symlink():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(Path.home() / "Library" / "Keychains")


def proxy_environment() -> dict[str, str]:
    """What points a program at its container's proxy: the standard variables, in both spellings,
    with the container's own loopback left to itself."""
    url = "http://{}:{}".format(*PROXY)
    return {
        **dict.fromkeys(("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"), url),
        **dict.fromkeys(("NO_PROXY", "no_proxy"), "localhost,127.0.0.1,127.0.0.0/8,0.0.0.0,::1"),
    }


def one_launch(session: Session, program: adapter.Adapter) -> tuple[list[str], dict[str, str]]:
    """The one launch of a lab's ``program``: the command its record starts it with, headless and
    with no approval prompts, at the model and effort its session names where it names them, the
    harness this computer has (``adapter.found``) where its command stands in it, its first word
    or the one an ACP client starts (``rosa_local.acp``); and the environment it starts
    with, its lab's shell's (``shell``: its commands on its PATH, its task's variables, the
    home whose profile keeps them), its setup's folder named by the harness's own variable
    (``Login.named``), and the variables its start sets; on a person's computer, the harness its
    person added there (``_persons_launch``). Its working folder is its
    lab's folder (``_turn``) and its charter and brief are its first message (``turns``): nothing
    else of ours. A setup that names no folder runs on a folder of the session's own that its
    record lays to call the provider this process's environment names (``provided``), as a
    computer with no labs home has, the run's machine's among them."""
    lab, login = session.lab, program.login
    assert lab is not None and login is not None
    if not lab.walled and session.harness is not None:
        from rosa_local import harnesses

        if (harness := harnesses.named(session.harness)) is not None:
            return _persons_launch(session, lab, harness)
    found = adapter.found(program)
    if found is None:
        raise RuntimeError(f"{program.name} ({program.command}) is not on this computer")
    folder, provided = session.home, {}
    command, own = program.start(session.model, session.effort, session.directory)
    command = [found if word == program.command else word for word in command]
    if folder is None:
        folder = session.directory / program.home
        folder.mkdir(parents=True, exist_ok=True)
        provided = program.provided(folder, session)
    (session.directory / "command.json").write_text(
        json.dumps(command, indent=2) + "\n", encoding="utf-8"
    )
    # What the record lays names the folder it laid, where that is one of its own within it (an ACP
    # adapter's harness's, ``rosa_local.acp``).
    environment = {
        **shell(lab, session.directory),
        **login.named(folder),
        **provided,
        **own,
    }
    return command, environment


def _persons_launch(
    session: Session, lab: Lab, harness: harnesses.Harness
) -> tuple[list[str], dict[str, str]]:
    """A lab's one launch on a person's computer: the ``harness`` its person added there
    (``rosa_local.harnesses``), with its facts, in a home that shows its person's, its programs'
    folders last on the lab's PATH."""
    from rosa_local import harnesses

    command, own, path = harnesses.start(harness, session.model, session.effort, session.directory)
    (session.directory / "command.json").write_text(
        json.dumps(command, indent=2) + "\n", encoding="utf-8"
    )
    environment = {**shell(lab, session.directory), **own}
    harnesses.home(Path(environment["HOME"]))
    return command, {**environment, "PATH": f"{environment['PATH']}:{path}"}


async def turns(
    session: Session,
    *,
    cut: Callable[[], Awaitable[object]] | None = None,
    wake: Callable[[str | None], Awaitable[Message | None]] | None = None,
    again: Message | None = None,
) -> Ended:
    """Run one session's turns to their end or its deadline, and say how they ended. Its texts are
    in its folder (``write_texts``), and what it left is read by whoever runs it (``record``).

    A lab's session is one thread of turns, each a process of its program in a room of its own. A
    turn's end ends the session, unless ``wake`` is given: it waits, with no model call, for what
    wakes the lab and returns the message that resumes the thread, or None when the session is
    over. The session's clock bounds the wait. A turn ends at once once ``cut()`` returns, and
    counts as one that exited, its partial items kept in the thread. With ``wake`` given, no
    failed turn ends a lab. One that
    stopped on the provider's momentary refusal, a 429 or a 5xx, goes on after a pause with the
    session's ``retry`` (or, before its thread is named, from its start), each pause in
    ``lab-retries.jsonl``. Any other failed turn is given to ``wake`` as why it failed, in its
    program's words: its lab rests until a person brings it back. A provider's flag of what it was
    sent is such a failure: nothing here sends a flagged request again, nor rewords it to get past
    the provider's check, and only a person decides whether its lab goes on.

    The first message is the session's ``prompt.txt``, or a lab's (``one_launch``) charter, brief
    and prompt joined (``first_message``); each message after it is a line of ``SENT`` as it is
    sent, with its time, kind and parts. A lab is told a new brief in what wakes it, and its first
    message is never rewritten. With ``again``, the session's turns went on before
    in a process that has gone (a person's computer that started again, ``rosa_local.host``), and
    its first turn here goes on with its ``thread``, sending ``again`` as a message after the
    first."""
    program = program_of(session)
    if session.lab is not None:
        # The commands of its verbs, on its shell's PATH: they ask the session's socket, which a
        # person's computer serves in this loop.
        await asyncio.to_thread(lab_cli.configure, session.directory, session.lab, program.shell)
    one = session.one_launch and session.lab is not None
    if one:
        command, environment = one_launch(session, program)
    else:
        command, environment = program.launch(session)
    directory = session.directory
    if session.clock is not None:
        session.clock.check()
    # The message a turn sends after the first, None while it is the first.
    message: Message | None = again
    turn, refused = 0, 0
    resumed = session.thread is not None
    if resumed:
        command = program.resume(command, session.thread)
    while True:
        turn += 1
        report = directory / f".lab-resources-{turn}.json"
        if message is not None:
            with (directory / SENT).open("a", encoding="utf-8") as sent:
                document = {"at": time.time(), "kind": message.kind, "parts": message.parts}
                sent.write(json.dumps(document, ensure_ascii=False) + "\n")
        if message is not None:
            prompt = message.text
        elif one:
            prompt = first_message(
                session.instructions or "", session.task_brief or "", session.prompt
            )
        else:
            prompt = session.prompt
        try:
            ended, outcome, unstarted = await _turn(
                session, program, command, environment, prompt, report, cut
            )
        finally:
            if session.lab is not None:
                _add_resources(directory, report, session.lab)
        hold_thread(session, program)
        # A turn whose container never started its program ends the session with why.
        if wake is None or ended != "exit" or unstarted is not None:
            break
        if not resumed:
            # The same command resumes the thread its first turn names; stdin gives the prompt.
            thread = program.thread_of(directory)
            if thread is not None:
                command, resumed = program.resume(command, thread), True
        failed = None
        if outcome != 0:
            error = program.refusal(directory)
            delay = _REFUSED_DELAY_SECONDS * 2 ** min(refused, _REFUSED_DOUBLINGS)
            if error is not None and (session.clock is None or delay < session.clock.remaining):
                refused += 1
                with (directory / "lab-retries.jsonl").open("a", encoding="utf-8") as retries:
                    retries.write(
                        json.dumps(
                            {
                                "at": time.time(),
                                "turn": turn,
                                "attempt": refused,
                                "delay_seconds": delay,
                                "error": error,
                            }
                        )
                        + "\n"
                    )
                await asyncio.sleep(delay)
                # A first turn refused before its program named its thread is asked again.
                message = session.retry if resumed else message
                continue
            failed = program.failure(directory) or f"{program.name} exited with {outcome}"
        refused = 0
        try:
            woken = await asyncio.wait_for(
                wake(failed), None if session.clock is None else session.clock.remaining
            )
        except TimeoutError:
            ended = "expired"
            break
        if woken is None:
            break
        # A first turn cut, or failed, before its program named its thread is asked again from
        # its start.
        message = woken if resumed else message
    return Ended(
        ended=ended,
        exit_code=outcome,
        error=unstarted or (None if outcome == 0 else program.failure(directory)),
    )


def hold_thread(session: Session, program: adapter.Adapter) -> None:
    """In a shared home, the files of the session's thread, each a hard link at its own path in
    the session's own home, where a reader of a session's folder finds its thread: the shared home
    holds the rest, its login among it. After each turn, and on a person's computer before each
    time what changed goes up (``rosa_local.host``), so that a turn's thread comes up as it runs.
    An ACP adapter's harness's own thread, under the session's id, is held too, in the harness's
    folder of the session's home (``adapter.harness_home``): its usage, a request a line, is what
    prices the session and draws its responses (``priced``)."""
    thread = program.thread_of(session.directory) or session.thread
    if session.home is None or thread is None:
        return
    held = [(program.home, program)]
    if (harness := adapter.harness_of(program)) is not None:
        held.append((adapter.harness_home(program), harness))
    for home, holder in held:
        own = session.directory / home
        for path in holder.thread_files(session.home, thread):
            kept = own / path
            if not kept.exists():
                kept.parent.mkdir(parents=True, exist_ok=True)
                os.link(session.home / path, kept)


async def _turn(
    session: Session,
    program: adapter.Adapter,
    command: list[str],
    environment: Mapping[str, str],
    prompt: str,
    report: Path,
    cut: Callable[[], Awaitable[object]] | None,
) -> tuple[str, int, str | None]:
    """One process of the session's program from its launch to its end: how it ended, its exit
    code, and for a lab's container that never started its program, what it said of why (its
    ``stderr``: Bubblewrap's refusal, or its first process's). What it prints is added to the
    session's events and stderr. A lab's program runs in its container, in a room that reports its
    use to ``report`` and is named in ``SCOPE`` by its holder, which is in it while the
    turn runs, as ``isolation.scope_memory`` reads it; on a person's computer (``Lab.walled``
    false) it runs in its folder as the person's own process, with no room and no report, and, as
    a program with no lab does, under a tether that ends it with this process (``isolation``). A
    turn that ``cut()`` ends, once it returns, is stopped as an expired one is, and exited, with
    0."""
    directory = session.directory
    stderr = directory / "stderr.log"
    # Where this turn's own lines of its stderr begin.
    before = stderr.stat().st_size if stderr.exists() else 0
    started = True
    if session.lab is None:
        # In its own folder, which a program that names where it runs (Claude Code) names, ending
        # with this process as a program in no container must, as who it runs as, as a lab's
        # program is: on a Mac Claude Code finds its person's login in the Keychain by their user
        # name, and with none it answers "Not logged in".
        running = launch_process(
            command, environment={**environment, **identity()}, cwd=directory, tied=True
        )
        stop = stop_process
    elif not session.lab.walled:
        # A person's computer: the program as the person's own process, in the lab's folder, with
        # the session's environment alone and nothing of ours around it but its tether, which ends
        # it with this process, a host killed alone too, so that it spends nothing of its
        # person's plan once our end counts its computer away.
        running = launch_process(
            command,
            environment={**environment, **identity()},
            cwd=(directory / "lab").resolve(),
            tied=True,
        )
        stop = stop_process
    else:
        # The walled room on our own machines, which a host there alone loads, so a person's
        # release holds none of it.
        from rosa_local import wall

        login = program.login if session.signed_in else None
        doors = wall.Doors(
            program.model(session), session.lab.network, () if login is None else login.hosts
        )
        try:
            running, room = wall.room(
                lambda control: wall.wall(session, program, command, doors, control),
                {**environment, **doors.environment, **identity()},
                session.lab,
                report,
            )
        except BaseException:
            doors.close()
            raise
        (directory / SCOPE).write_text(
            json.dumps({"pid": running.process.pid, "unit": room.name}), encoding="utf-8"
        )

        def stop(running: RunningIsolation) -> None:
            nonlocal started
            # Its container sends the program SIGTERM once its control closes, as a program is
            # stopped, and what is left after the grace is killed with its room.
            assert running.protocol is not None
            started = wall.started(running.protocol)
            running.protocol.close()
            running.protocol = None
            try:
                running.process.wait(timeout=_GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                pass
            try:
                stop_process(running)
            finally:
                doors.close()

    def communicate() -> int:
        process = running.process
        assert process.stdin and process.stdout and process.stderr
        failures: list[Exception] = []

        def copy(stream: Any, path: Path) -> None:
            try:
                with path.open("ab") as output:
                    while chunk := stream.read1(64 * 1024):
                        output.write(chunk)
                        output.flush()
                    os.fsync(output.fileno())
            except Exception as exc:  # noqa: BLE001 - a dead pump must not leave a program blocked
                failures.append(exc)
                process.terminate()

        pumps = [
            threading.Thread(target=copy, args=(stream, directory / name))
            for stream, name in ((process.stdout, "events.jsonl"), (process.stderr, "stderr.log"))
        ]
        for pump in pumps:
            pump.start()
        try:
            process.stdin.write(prompt.encode())
            process.stdin.close()
        except BrokenPipeError:
            pass  # the exit code and stderr describe this failed launch
        code = process.wait()
        for pump in pumps:
            pump.join()
        if failures:
            raise RuntimeError("session artifact capture failed") from failures[0]
        return code

    communication = asyncio.create_task(asyncio.to_thread(communicate))
    cutting = asyncio.create_task(_never() if cut is None else cut())
    try:
        done, _ = await asyncio.wait(
            (communication, cutting),
            return_when=asyncio.FIRST_COMPLETED,
            timeout=None if session.clock is None else session.clock.remaining,
        )
        was_cut = cutting in done and communication not in done
        ended = "exit" if done else "expired"
    finally:
        cutting.cancel()
        await asyncio.to_thread(stop, running)
        outcome = (await asyncio.gather(communication, return_exceptions=True))[0]
    if isinstance(outcome, BaseException):
        raise outcome
    if not started:
        with stderr.open("rb") as said:
            said.seek(before)
            why = said.read().decode(errors="replace").strip()
        return ended, outcome, why or f"the lab's container ended with {outcome} before it started"
    return ended, 0 if was_cut else outcome, None


async def _never() -> None:
    await asyncio.get_running_loop().create_future()


# How a lab's turns add up. Each turn's scope reports on its own: these add, a peak is the largest,
# a flag holds if any turn's does, and the last turn's exit is the session's. The machine's busy
# CPUs and the 32 slices of a scope's life describe one scope and have no sum.
_ADDED = (
    "cpu_seconds",
    "oom_kills",
    "memory_limit_events",
    "cpu_throttled_seconds",
    "cpu_pressure_seconds",
    "memory_pressure_seconds",
    "io_pressure_seconds",
    "io_read_bytes",
    "io_write_bytes",
    "elapsed_seconds",
)


def _add_resources(directory: Path, report: Path, lab: Lab) -> None:
    """Add a turn's report to ``lab-resources.json``, where every reader finds what the lab used
    in all its turns, and keep its room's series, with the time its room started, the limits it
    was given and what it used, as one line of ``ROOMS``. A turn whose scope left no report adds
    nothing."""
    try:
        turn = json.loads(report.read_text())
    except (FileNotFoundError, ValueError):
        turn = None
    report.unlink(missing_ok=True)
    if turn is None:
        return
    # A holder stopped before its room started reports no series.
    series = turn.pop("series", None)
    if series is not None:
        room = {"started_at": turn["started_at"], "cpu_percent": lab.cpu_percent}
        room |= {"memory_bytes": lab.memory_bytes, **{key: turn.get(key) for key in _ROOM}}
        room["series"] = series
        with (directory / ROOMS).open("a", encoding="utf-8") as kept:
            kept.write(json.dumps(room) + "\n")
    path = directory / "lab-resources.json"
    try:
        earlier = json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        path.write_text(json.dumps(turn) + "\n")
        return
    reports = [earlier, turn]

    def added(key: str) -> object:
        values = [each.get(key) for each in reports]
        return None if None in values else sum(values)

    peaks = [
        each["peak_memory_bytes"] for each in reports if each.get("peak_memory_bytes") is not None
    ]
    path.write_text(
        json.dumps(
            {
                **{key: added(key) for key in _ADDED},
                "peak_memory_bytes": max(peaks, default=None),
                "cpu_hit": any(each.get("cpu_hit") for each in reports),
                "exit_status": turn.get("exit_status"),
                "settled": all(each.get("settled") for each in reports),
                "stopped": any(each.get("stopped") for each in reports),
            }
        )
        + "\n"
    )


def rooms(directory: Path, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
    """The turns' rooms a session's ``ROOMS`` holds past ``offset``, each when it started
    (``started_at``), its ``cpu_percent`` and ``memory_bytes``, what it used and its ``series``,
    and the offset after them."""
    return jsonl_gained(directory / ROOMS, offset)


def decode(records, *, source, state=None):
    """A session file's records decoded by the program that wrote it (``adapter.reading``), given
    ``state`` where an earlier read of the same file left one: the decoder a reader of events uses
    unless it names another."""
    return adapter.reading(source).decode(records, source=source, state=state)


def common_events(artifacts, *, coverage=None, active=False, decode=decode):
    """Merge visible native streams, preserving record order and captured source prefixes."""
    from heapq import merge

    def source_events(name, path):
        stat = path.stat()
        facts = {
            "records": 0,
            "invalid": 0,
            "end": 0,
            "physical_bytes": stat.st_size,
            "record_types": {},
        }
        if coverage is not None:
            coverage[name] = facts

        def records(selected):
            for record in jsonl_records(
                selected,
                end=stat.st_size if active and path.suffix != ".zst" else None,
                complete_only=active,
            ):
                facts["records"] += 1
                facts["invalid"] += "diagnostic" in record
                facts["end"] = record["end"]
                kind = record.get("document", {}).get("type", "invalid")
                facts["record_types"][kind] = facts["record_types"].get(kind, 0) + 1
                yield record

        yield from _common_events([(name, path)], records=records, decode=decode)

    yield from merge(
        *(source_events(name, path) for name, path in artifacts),
        key=lambda event: event.get("timestamp") or "",
    )


def _common_events(artifacts, *, records=jsonl_records, state=None, decode=decode):
    """The decoder over files: each artifact's records, read by ``records`` and decoded by
    ``decode``, given ``state`` where an earlier read of the same file left one."""
    for name, path in artifacts:
        yield from decode(records(path), source=name, state=state)


def rollouts(directory: Path) -> list[Path]:
    """A session's thread files, whichever program wrote them, in order: each program's under its
    own home, once though several programs read one record (every ACP harness's)."""
    return list(
        dict.fromkeys(path for program in adapter.every() for path in program.rollouts(directory))
    )


def priced(directory: Path) -> list[Path]:
    """The files whose usage prices a session: its threads (``rollouts``), but where an ACP
    adapter's harness keeps its own thread in its folder of the session's home, as on a run's
    machine, that thread, a request a line, in their place: the record says each turn's usage alone,
    short of its provider's count. Beside a seal's evidence (``Adapter.read_evidence``), the one
    reader of that thread, until the adapters say each request's usage (the ACP plan's
    Decision 17)."""
    own = [
        path
        for program in adapter.every()
        if (harness := adapter.harness_of(program)) is not None
        for path in harness.rollouts(directory, adapter.harness_home(program))
    ]
    return own or rollouts(directory)


def thread_file(name: str) -> bool:
    """Whether a session's file of this name is a thread file of its program: none that a harness
    keeps in an ACP adapter's folder of its own (``priced``)."""
    return adapter.harness_file(name) is None and any(
        program.thread_file(name) for program in adapter.every()
    )


def tools(kind: str) -> frozenset[str]:
    """Every program's tools of a kind, ``shells``, ``writers`` or ``waits``, by the names its
    decoder gives their calls."""
    return frozenset().union(*(getattr(program, kind) for program in adapter.every()))


def kept(name: str) -> bool:
    """Whether a seal keeps a file of a session's home of this name: what any program's ``kept``
    names, a folder by its prefix and a file by its name."""
    return any(
        name.startswith(entry) if entry.endswith("/") else name == entry
        for program in adapter.every()
        for entry in program.kept
    )


def words(event: Mapping[str, Any]) -> str:
    """What a decoded event says, whichever its kind: a message's or summary's text, a call's
    code or arguments, a result's output, an error's message. Empty where it says none."""
    for key in ("text", "arguments", "output", "message"):
        if isinstance(event.get(key), str):
            return event[key]
    return ""


class EventCursor:
    """Read complete append prefixes through one decoder (``decode``, the program's own unless a
    reader names another); no transcript cache."""

    def __init__(self, decode=decode):
        self.decode = decode
        self.sources = {}
        self.records_read = 0
        self.bytes_read = 0

    def events(self, artifacts, *, active, coverage=None):
        if set(self.sources) - {name for name, _ in artifacts}:
            raise ValueError("native evidence source disappeared; rebuild selection")
        for name, path in artifacts:
            try:
                stat = path.stat()
            except FileNotFoundError:
                # A live lab's file the listing named is gone: compressed where it lay, which
                # is the same source, or moved by its session's close, which is not there yet.
                if not active:
                    raise
                path = path.with_suffix(path.suffix + ".zst")
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    continue
            identity = (str(path), stat.st_dev, stat.st_ino)
            previous = self.sources.get(name)
            # A finished lab's file compressed where it lies holds the same bytes, so it is the
            # same source and its reading goes on from the same place.
            if previous and str(path) != previous["identity"][0] + ".zst":
                if (
                    previous["identity"] != identity
                    or stat.st_size < previous["size"]
                    or (stat.st_size == previous["size"] and stat.st_mtime_ns != previous["mtime"])
                    or (path.suffix == ".zst" and stat.st_size != previous["size"])
                ):
                    raise ValueError("native evidence source replaced or shrank; rebuild selection")
                if stat.st_size == previous["size"] and stat.st_mtime_ns == previous["mtime"]:
                    if coverage is not None:
                        coverage[name] = self._coverage(previous)
                    continue
            offset = 0 if previous is None else previous["end"]
            source = {
                "identity": identity,
                "size": stat.st_size,
                "mtime": stat.st_mtime_ns,
                "end": offset,
                "records": 0 if previous is None else previous["records"],
                "invalid": 0 if previous is None else previous["invalid"],
                "record_types": {} if previous is None else dict(previous["record_types"]),
                # What the file's decoder keeps between reads of it as it grows.
                "state": {} if previous is None else previous["state"],
            }
            self.sources[name] = source

            def records(selected):
                for record in jsonl_records(
                    selected,
                    offset=offset,
                    end=stat.st_size if active and path.suffix != ".zst" else None,
                    complete_only=active,
                ):
                    self.records_read += 1
                    self.bytes_read += record["end"] - record["start"]
                    source["records"] += 1
                    source["invalid"] += "diagnostic" in record
                    source["end"] = record["end"]
                    kind = record.get("document", {}).get("type", "invalid")
                    source["record_types"][kind] = source["record_types"].get(kind, 0) + 1
                    yield record

            yield from _common_events(
                [(name, path)], records=records, state=source["state"], decode=self.decode
            )
            if coverage is not None:
                coverage[name] = self._coverage(source)

    @staticmethod
    def _coverage(source):
        return {
            **{key: source[key] for key in ("end", "records", "invalid", "record_types")},
            "physical_bytes": source["size"],
        }


__all__ = [
    "Clock",
    "below",
    "Ended",
    "EventCursor",
    "HOST",
    "Lab",
    "Libraries",
    "Message",
    "Network",
    "PROXY",
    "ROOMS",
    "Record",
    "SENT",
    "Session",
    "common_events",
    "decode",
    "first_message",
    "hold_thread",
    "identity",
    "kept",
    "profile",
    "program_of",
    "proxy_environment",
    "record",
    "rollouts",
    "one_launch",
    "priced",
    "rooms",
    "shell",
    "system_path",
    "thread_file",
    "tools",
    "turns",
    "words",
    "write_texts",
]
