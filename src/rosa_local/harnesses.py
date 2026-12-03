"""The harnesses a person's computer runs its labs on: any program that speaks the Agent Client
Protocol (ACP), added once by its person with ``rosadelmar computer harness add WORD``, or
``add WORD -- COMMAND...`` for one already on this computer.

Each is one file, ``ROOT/WORD/harness.json`` (``Harness``): the word it was added by, the name and
version it says of itself, the command that starts its ACP, every path whole, and the PATH of the
shell that added it. ``add`` alone writes it, once the harness has answered (``check``), and beside
it, for one it fetched, lays the files at ``ROOT/WORD/VERSION``. What it fetches is what ACP's
registry lists (``REGISTRY``), at the version it lists, when its person adds it and at no other
time; an npm package runs on the one Node of ``NODE``. A command of the person's own is started
where it is and renews itself.

What we know of a few of them is data, ``config/harnesses/WORD.toml`` (``Facts``), found by the name
a harness says of itself: above all what keeps its person's own settings and connected accounts
out of a lab, which is granted everything it asks. One with no facts is added only with ``--yes``.

``start`` is a lab's one launch on a person's computer (``session_program.one_launch``): the client
of a turn (``rosa_local.acp_client``) around the harness's command, with its facts.
"""

from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import functools
import hashlib
import io
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import tomllib
import urllib.request
import zipfile
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rosa_local import acp, acp_client, adapter, config, site
from runtime._json import json

ROOT = Path("~/.local/share/rosa-local/harnesses")
REGISTRY = "https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json"
FILE = "harness.json"
# The Node an npm package of the registry runs on, fetched the first time one needs it, by its
# platform in Node's own words: its archive's SHA-256.
NODE_VERSION = "v22.23.5"
NODE = {
    "darwin-arm64": "e7131995759b61a0170b646010d2ad35a5d37b4cb0d471f3e8317eac6f742f3d",
    "darwin-x64": "c53383238206b9ae4db23c5d8a63645e2e753bec8ab51a49cc81939aa64e9422",
    "linux-arm64": "8bd3dc69eee8f3f226315a80d7d1d4faccf217a4c8fae500168ac2e38f3bdba3",
    "linux-x64": "c54118104acc524633b5abe106bbf44a53126ec8b4e5fa105cb92b5d7de8a1a1",
}
# How long a check waits for a harness to open a session.
CHECK_SECONDS = 60
# The most models a computer says of a harness, and the longest name of one.
MODELS, MODEL_LENGTH = 200, 256
# A model's name as a run may give it, which a harness's own value may not be (Cursor's
# `claude-haiku-5-5[thinking=true]`), where the name beside it is.
_NAMED = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]*")
_WORD = re.compile(r"[a-z0-9][a-z0-9._-]*")
# The person's startup files, which a lab's home holds none of: its shell's profile is ours, and
# Git's own file is none (``session_program.shell``).
STARTUP = frozenset(
    (
        ".bash_login .bash_logout .bash_profile .bashrc .gitconfig .profile .zlogin .zlogout "
        ".zprofile .zshenv .zshrc"
    ).split()
)


class Refused(ValueError):
    """Why a harness is not added, in words its person acts on."""


@dataclass(frozen=True, slots=True)
class Facts:
    """What we hold of one harness, its file's words (``config/harnesses``): the ``word`` it is
    added by and the ``names`` it says of itself (ACP's ``agentInfo.name``), its ``ids`` in the
    registry, its own ``command`` with the arguments that start its ACP (``serve``), and the
    variable its own chat's shell holds (``chat``, by its name or, ending in ``*``, its prefix); the
    session ``mode`` with no approvals and no sandbox; what its session is opened with beside ACP's
    own (``meta``); its variables (``env``: a value may hold ``{model}`` and ``{effort}``, left out
    where the session names none, ``{session}``, the session's own folder, or ``~``, and a table is
    given as JSON); a program of the person's own a variable names to it (``runs``); a file of the
    person's whose table's every entry is switched off by its name in one of its variables
    (``off``); a folder of the session's own a variable names, which links the person's (``own``);
    the last words of a turn it ended as answered that failed (``fails``), or the update it sends as
    one does (``failing``); and whether the models
    it lists are all it takes (``whole``)."""

    word: str
    names: tuple[str, ...] = ()
    ids: tuple[str, ...] = ()
    command: str | None = None
    serve: tuple[str, ...] = ()
    chat: str | None = None
    mode: str | None = None
    meta: Mapping[str, Any] = field(default_factory=dict)
    env: Mapping[str, Any] = field(default_factory=dict)
    runs: Mapping[str, str] = field(default_factory=dict)
    off: Mapping[str, str] | None = None
    own: Mapping[str, Any] | None = None
    fails: str | None = None
    failing: Mapping[str, Any] | None = None
    whole: bool = True


@functools.cache
def known() -> tuple[Facts, ...]:
    """Every harness we hold facts of."""
    found = []
    for path in sorted(config("harnesses").glob("*.toml")):
        table = tomllib.loads(path.read_text(encoding="utf-8"))
        lists = {name: tuple(table[name]) for name in ("names", "ids", "serve") if name in table}
        found.append(Facts(**{**table, **lists}))
    return tuple(found)


def facts(word: str) -> Facts:
    """The facts of the harness we hold by ``word``."""
    return next(each for each in known() if each.word == word)


@dataclass(frozen=True, slots=True)
class Harness:
    """One harness of this computer, as ``harness.json`` holds it: the ``word`` it was added by, the
    ``name`` and ``version`` it says of itself, where it came from (``id``, the registry's, None for
    a command of the person's own), the command that starts its ACP (``start``) with the variables
    the registry gives it (``env``), and the ``path`` of the shell that added it."""

    word: str
    name: str
    version: str | None
    id: str | None
    start: tuple[str, ...]
    path: str
    env: Mapping[str, str] = field(default_factory=dict)

    @property
    def program(self) -> adapter.Adapter:
        """The record a lab on it is read by (``adapter.of``)."""
        return adapter.of(f"{self.word}:")

    @property
    def facts(self) -> Facts | None:
        """What we hold of it: by the name it says of itself, else, where it says none, by its
        command's."""
        commands = {Path(part).name for part in self.start}
        return next(
            (
                each
                for each in known()
                if self.name in each.names or (not each.names and each.command in commands)
            ),
            None,
        )


def added() -> tuple[Harness, ...]:
    """The harnesses of this computer, by their words."""
    found = []
    for path in sorted(ROOT.expanduser().glob(f"*/{FILE}")):
        held = json.loads(path.read_text(encoding="utf-8"))
        found.append(Harness(**{**held, "start": tuple(held["start"])}))
    return tuple(found)


def named(command: str) -> Harness | None:
    """The harness of this computer whose rows are named ``command`` (``Harness.program``)."""
    return next((each for each in added() if each.program.command == command), None)


# What a harness says as it starts.


@dataclass(frozen=True, slots=True)
class Checked:
    """What a harness said as it opened a session in an empty folder, with no model call: whether it
    can run a lab (``why`` not, in words its person acts on, None where it can), the name and
    version it says of itself, whether it is signed out (``signed_out``) and the ways it then signs
    in (``sign_in``, each its id and name), and the models it lists, as a run may name them."""

    why: str | None
    name: str | None = None
    version: str | None = None
    sign_in: tuple[tuple[str, str], ...] = ()
    models: tuple[str, ...] = ()
    signed_out: bool = False


def _environment(harness: Harness, held: Facts | None, **given: str | None) -> dict[str, str]:
    """The variables ``harness`` is started with beside its lab's shell's: the registry's and its
    facts'."""
    if held is None:
        return dict(harness.env)

    def filled(value: Any) -> Any:
        if isinstance(value, Mapping):
            parts = {name: filled(part) for name, part in value.items()}
            return {name: part for name, part in parts.items() if part is not None}
        if not isinstance(value, str):
            return value
        if value in ("{model}", "{effort}"):
            return given.get(value.strip("{}"))
        if value.startswith("~"):
            return str(Path(value).expanduser())
        return value.replace("{session}", given.get("session") or "")

    tables = {name: filled(value) for name, value in held.env.items()}
    if held.off is not None:
        path = Path(held.off["file"]).expanduser()
        theirs = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        off = {name: {"enabled": False} for name in theirs.get(held.off["table"], {})}
        tables[held.off["into"]] = {**tables.get(held.off["into"], {}), held.off["table"]: off}
    environment = dict(harness.env)
    for name, value in tables.items():
        environment[name] = value if isinstance(value, str) else json.dumps(value)
    for variable, command in held.runs.items():
        if (found := shutil.which(command, path=_path(harness))) is not None:
            environment[variable] = found
    return environment


def _path(harness: Harness) -> str:
    """Where ``harness`` finds programs: as the shell that added it did, then ``~/.local/bin``."""
    return os.pathsep.join((harness.path, str(Path.home() / ".local/bin")))


def check(harness: Harness) -> Checked:
    """Start ``harness`` in an empty folder, as a lab of it starts but in its person's own home, and
    open a session, with no model call."""
    held = harness.facts
    with tempfile.TemporaryDirectory(prefix="rosa-local-harness-") as folder:
        empty = Path(folder) / "empty"
        empty.mkdir()
        environment = {
            **os.environ,
            "PATH": _path(harness),
            # A temporary folder of its own, as a lab has (``session_program.shell``).
            **dict.fromkeys(("TMPDIR", "TMP", "TEMP"), folder),
            **_environment(harness, held, session=folder),
        }
        try:
            process = subprocess.Popen(
                harness.start,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=empty,
                env=environment,
            )
        except OSError as error:
            return Checked(f"it does not start: {error}")
        late = threading.Timer(CHECK_SECONDS, process.kill)
        late.start()
        connection = acp_client._Connection(process, quiet=True)
        said: dict[str, Any] = {}
        try:
            said = dict(connection.call("initialize", acp_client.initialize(site.VERSION)))
            return _opened(connection, said, empty)
        except acp_client._Refused as refused:
            return _answered(said, f"it refuses: {refused}", refused.error.get("code") == -32000)
        except acp_client._Ended:
            printed = connection.last_printed()
            why = "it ended, or did not answer, before it opened a session"
            return _answered(said, f"{why}: {printed}" if printed else why)
        finally:
            late.cancel()
            acp_client._end(process)


def _opened(connection: Any, said: Mapping[str, Any], folder: Path) -> Checked:
    """A session opened on ``connection``, whose harness answered ``said`` as it began."""
    capabilities = said.get("agentCapabilities") or {}
    sessions = capabilities.get("sessionCapabilities") or {}
    if sessions.get("resume") is None and not capabilities.get("loadSession"):
        return _answered(said, "it cannot go on with a session, which a lab does after each rest")
    opened = connection.call("session/new", {"cwd": str(folder), "mcpServers": []})
    # Asked once a session is open: Codex does not know before.
    if (capabilities.get("auth") or {}).get("status") is not None:
        if connection.call("auth/status", {}).get("state") == "unauthenticated":
            return _answered(said, "it is not signed in", True)
    return dataclasses.replace(_answered(said, None), models=_models(opened))


def _answered(said: Mapping[str, Any], why: str | None, signed_out: bool = False) -> Checked:
    info = said.get("agentInfo") or {}
    listed = said.get("authMethods") or () if signed_out else ()
    ways = tuple((str(way["id"]), str(way.get("name") or way["id"])) for way in listed)
    return Checked(why, info.get("name"), info.get("version"), ways, signed_out=signed_out)


def _models(opened: Mapping[str, Any]) -> tuple[str, ...]:
    """The models a session's options offer, each as a run may name it."""
    option = acp_client._option(list(opened.get("configOptions") or ()), acp_client._MODEL)
    if option is not None:
        choices = acp_client._choices(option)
    else:
        listed = (opened.get("models") or {}).get("availableModels") or ()
        choices = [(each["modelId"], each.get("name")) for each in listed]
    names = [value if _NAMED.fullmatch(value) else name for value, name in choices]
    kept = [name for name in names if name and len(name) <= MODEL_LENGTH and _NAMED.fullmatch(name)]
    return tuple(dict.fromkeys(kept))[:MODELS]


# Where one comes from: ACP's registry, or its person's own command.


def _fetched(url: str) -> bytes:
    """What ``url`` holds. The registry answers no client that does not say its name."""
    request = urllib.request.Request(url, headers={"User-Agent": site.USER_AGENT})
    with urllib.request.urlopen(request, timeout=300) as answer:
        return answer.read()


def registry() -> list[dict[str, Any]]:
    """The agents ACP's registry lists, read now."""
    return json.loads(_fetched(REGISTRY))["agents"]


def find(word: str, agents: Sequence[Mapping[str, Any]]) -> Mapping[str, Any]:
    """The one of ``agents`` that ``word`` means: the one our facts name by it, else by its id, else
    by its name, else by a whole word of either. None, or several, is refused, naming them."""
    said = word.casefold()
    ids = next((each.ids for each in known() if each.word == said), ())

    def words(agent: Mapping[str, Any]) -> list[str]:
        return re.split(r"[^a-z0-9]+", f"{agent['id']} {agent['name']}".casefold())

    for meant in (
        lambda agent: agent["id"] in ids,
        lambda agent: agent["id"].casefold() == said,
        lambda agent: agent["name"].casefold() == said,
        lambda agent: said in words(agent),
    ):
        found = [agent for agent in agents if meant(agent)]
        if len(found) == 1:
            return found[0]
        if found:
            named = ", ".join(f"{agent['id']} ({agent['name']})" for agent in found)
            raise Refused(f"{word} means several: {named}. Add one by its id")
    raise Refused(
        f"ACP's registry lists no {word}. Where it is installed here, give its own command: "
        f"rosadelmar computer harness add {said} -- COMMAND"
    )


def _platform() -> tuple[str, str]:
    """This computer, as the registry says it and as Node does."""
    arm = platform.machine() in ("arm64", "aarch64")
    system = "darwin" if sys.platform == "darwin" else "linux"
    return (
        f"{system}-{'aarch64' if arm else 'x86_64'}",
        f"{system}-{'arm64' if arm else 'x64'}",
    )


@contextlib.contextmanager
def _making(root: Path) -> Iterator[None]:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / ".making").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _extracted(data: bytes, folder: Path, command: str) -> None:
    """An archive in ``folder``, or the one program it is, named ``command``."""
    folder.mkdir(parents=True)
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.extractall(folder)
            for each in archive.infolist():
                # A zip's programs keep their right to run in its own words for a Unix file.
                if (each.external_attr >> 16) & 0o111 and not each.is_dir():
                    (folder / each.filename).chmod(0o755)
        return
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            archive.extractall(folder, filter="data")
    except tarfile.ReadError:
        (folder / Path(command).name).write_bytes(data)


def _node(root: Path) -> Path:
    """The one Node's folder, fetched once."""
    _, name = _platform()
    folder = root / f".node-{NODE_VERSION}"
    if folder.is_dir():
        return folder
    archive = f"node-{NODE_VERSION}-{name}"
    data = _fetched(f"https://nodejs.org/dist/{NODE_VERSION}/{archive}.tar.gz")
    if hashlib.sha256(data).hexdigest() != NODE[name]:
        raise Refused("what arrived as Node is another file")
    with tempfile.TemporaryDirectory(prefix=".incoming-", dir=root) as incoming:
        _extracted(data, Path(incoming) / "node", "node")
        os.replace(Path(incoming) / "node" / archive, folder)
    return folder


def lay(
    agent: Mapping[str, Any], folder: Path, root: Path
) -> tuple[tuple[str, ...], dict[str, str]]:
    """The registry's ``agent`` laid whole at ``folder``, which is not there before, and the command
    that starts its ACP with its variables: its program for this computer where the registry has
    one, checked by the SHA-256 it lists, else its npm package at the version it lists, on the one
    Node."""
    listed, (system, _) = agent["distribution"], _platform()
    with _making(root), tempfile.TemporaryDirectory(prefix=".incoming-", dir=root) as incoming:
        landing = Path(incoming) / "laid"
        if binary := (listed.get("binary") or {}).get(system):
            data = _fetched(binary["archive"])
            if binary.get("sha256") not in (None, hashlib.sha256(data).hexdigest()):
                raise Refused(f"what arrived as {agent['name']} is another file")
            _extracted(data, landing, binary["cmd"])
            command = Path(binary["cmd"])
            (landing / command).chmod(0o755)
            listing, start = binary, (str(folder / command),)
        elif package := listed.get("npx"):
            node = _node(root)
            landing.mkdir()
            npm = node / "lib/node_modules/npm/bin/npm-cli.js"
            install = [node / "bin/node", npm, "install", "--ignore-scripts", "--no-audit"]
            environment = {**os.environ, "PATH": f"{node / 'bin'}:{os.environ.get('PATH', '')}"}
            done = subprocess.run(
                [*install, "--no-fund", "--prefix", landing, package["package"]],
                capture_output=True,
                text=True,
                env=environment,
            )
            if done.returncode:
                why = done.stderr.strip()[-400:]
                raise Refused(f"npm did not install {package['package']}: {why}")
            name = package["package"].rpartition("@")[0]
            held = json.loads((landing / "node_modules" / name / "package.json").read_text())
            programs = held["bin"]
            if not isinstance(programs, str):
                programs = programs.get(name.rpartition("/")[2]) or next(iter(programs.values()))
            program = folder / "node_modules" / name / programs
            listing, start = package, (str(node / "bin/node"), str(program))
        else:
            kinds = ", ".join(listed)
            raise Refused(f"{agent['name']} comes only as {kinds}, which is not supported yet")
        folder.parent.mkdir(parents=True, exist_ok=True)
        os.replace(landing, folder)
    return (*start, *listing.get("args", ())), dict(listing.get("env", {}))


def add(
    word: str,
    command: Sequence[str] = (),
    *,
    yes: bool = False,
    agents: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[Harness, Checked]:
    """The harness ``word`` added, or renewed, with what it said as it started (``check``): by its
    person's own ``command``, else as ACP's registry lists it. One that cannot run a lab is refused,
    and so is one we hold no facts of without ``yes``; the one added before stays where it is not
    replaced. One that is only signed out is kept, saying so."""
    root = ROOT.expanduser()
    path = os.environ.get("PATH", os.defpath)
    identity, laid, environment = None, None, {}
    before = named_by(word)
    if command:
        if not _WORD.fullmatch(word):
            raise Refused(f"{word!r} is no word: give one of small letters, digits, - and .")
        program = shutil.which(command[0], path=path)
        if program is None:
            raise Refused(f"{command[0]} is not on this shell's PATH")
        start = (os.path.abspath(program), *command[1:])
    else:
        agent = find(word, registry() if agents is None else agents)
        identity = agent["id"]
        word = next((each.word for each in known() if identity in each.ids), identity)
        before = named_by(word)
        laid = root / word / str(agent["version"])
        if before is not None and _under(before, laid):
            start, environment = before.start, dict(before.env)
        else:
            shutil.rmtree(laid, ignore_errors=True)
            start, environment = lay(agent, laid, root)
    harness = Harness(word, word, None, identity, start, path, environment)
    said = check(harness)
    harness = dataclasses.replace(harness, name=said.name or word, version=said.version)
    try:
        if said.why is not None and not said.signed_out:
            raise Refused(f"{word} cannot run an agent here: {said.why}")
        if harness.facts is None and not yes:
            raise Refused(UNKNOWN.format(word=word))
    except Refused:
        if laid is not None and (before is None or not _under(before, laid)):
            shutil.rmtree(laid)
        raise
    file = root / word / FILE
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = file.with_name(f".{FILE}.{os.getpid()}")
    document = {**dataclasses.asdict(harness), "start": list(harness.start)}
    temporary.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, file)
    # What ran before stays for the labs open on it, until the next is added.
    for old in file.parent.iterdir():
        if old.is_dir() and old != laid and (before is None or not _under(before, old)):
            shutil.rmtree(old)
    return harness, said


def _under(harness: Harness, folder: Path) -> bool:
    """Whether ``harness`` starts from a file in ``folder``."""
    return any(Path(part).is_relative_to(folder) for part in harness.start if part.startswith("/"))


# What its person is told of a harness we hold no facts of, before it is added.
UNKNOWN = (
    "{word} is new to rosadelmar. Its agents run with your own settings and connected accounts, "
    "everything they ask is allowed, and a key they print may be of a shape we do not hide. If "
    "that is fine, add it with --yes"
)


def sign_in(word: str, way: str) -> None:
    """The harness ``word`` signed in by one of its own ways (``Checked.sign_in``), as ACP has it:
    asked of it, which opens its person's browser, or, for a way of its terminal's, run in this
    one."""
    harness = named_by(word)
    if harness is None:
        raise Refused(f"no harness {word} is added here: add it first")
    environment = {**os.environ, "PATH": _path(harness), **_environment(harness, harness.facts)}
    process = subprocess.Popen(
        harness.start,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=environment,
    )
    connection = acp_client._Connection(process)
    try:
        said = connection.call("initialize", acp_client.initialize(site.VERSION))
        ways = {each["id"]: each for each in said.get("authMethods") or ()}
        if way not in ways:
            raise Refused(f"{word} signs in by {', '.join(ways) or 'its own command alone'}")
        if ways[way].get("type") != "terminal":
            connection.call("authenticate", {"methodId": way})
            return
    except acp_client._Refused as refused:
        raise Refused(f"{word} is not signed in: {refused}") from None
    except acp_client._Ended:
        raise Refused(f"{word} ended before it signed in") from None
    finally:
        acp_client._end(process)
    given = {**environment, **(ways[way].get("env") or {})}
    subprocess.run([*harness.start, *(ways[way].get("args") or ())], env=given, check=True)


def named_by(word: str) -> Harness | None:
    """The harness of this computer added by ``word``."""
    return next((each for each in added() if each.word == word), None)


def remove(word: str) -> None:
    """The harness ``word`` gone from this computer; one of its person's own stays installed."""
    folder = ROOT.expanduser() / word
    if not (folder / FILE).is_file():
        raise Refused(f"no harness {word} is added here")
    shutil.rmtree(folder)


def installed() -> list[Harness]:
    """Every harness we hold facts of that is on this computer already, its ACP's own command on the
    PATH of this process or in ``~/.local/bin``, and was never added: added as its person's own
    command, so that what ran here before harnesses were added runs on. Nothing is fetched."""
    found = []
    here = {each.word for each in added()}
    for held in known():
        where = None if held.command is None else adapter.where(held.command)
        if held.word in here or where is None:
            continue
        with contextlib.suppress(Refused):
            found.append(add(held.word, (where, *held.serve))[0])
    return found


def chat(environ: Mapping[str, str]) -> str | None:
    """The word of the harness whose chat runs this process, by the variable its shell holds."""
    for held in known():
        if held.chat is None:
            continue
        prefix, star = held.chat.removesuffix("*"), held.chat.endswith("*")
        if any(name.startswith(prefix) if star else name == prefix for name in environ):
            return held.word
    return None


# A lab's one launch.


def home(directory: Path) -> None:
    """The lab's home at ``directory`` shows its person's: a link to each entry of theirs it does
    not hold itself, but their shell's startup files, so that a harness finds its login where its
    person signed in. On a Mac, its ``Library`` is a folder whose entries are links, since the
    keychains are one already (``session_program.keychains``)."""

    def shown(theirs: Path, ours: Path) -> None:
        for entry in theirs.iterdir():
            here = ours / entry.name
            if entry.name in STARTUP and theirs == Path.home():
                continue
            if entry.name == "Library" and sys.platform == "darwin" and theirs == Path.home():
                here.mkdir(exist_ok=True)
                shown(entry, here)
            elif not here.exists() and not here.is_symlink():
                here.symlink_to(entry)

    shown(Path.home(), directory)


def start(
    harness: Harness, model: str | None, effort: str | None, directory: Path
) -> tuple[list[str], dict[str, str], str]:
    """A lab's one launch of ``harness``: the client of a turn around its command, given where the
    session's record lies in its ``directory`` and the ``model`` (its harness's word off) and
    ``effort`` its session names; the variables its facts set; and where else its programs are, the
    PATH of the shell that added it, which comes last on the lab's."""
    held, record = harness.facts, adapter.on(harness.program)
    named, word = adapter.unworded(model), record.prefix or ""
    meta = {} if held is None else dict(held.meta)
    command = [
        sys.executable,
        "-I",
        str(acp.CLIENT),
        "--record",
        str(directory / acp.THREAD),
        "--client-version",
        site.VERSION,
        "--harness",
        record.command,
        "--word",
        word,
        *(("--model", f"{word}{named}") if named is not None else ()),
        *(("--effort", effort) if effort is not None else ()),
        *(("--mode", held.mode) if held is not None and held.mode is not None else ()),
        *(("--meta", json.dumps(meta)) if meta else ()),
        *(("--fails", held.fails) if held is not None and held.fails is not None else ()),
        *(("--failing", json.dumps(held.failing)) if held is not None and held.failing else ()),
        "--",
        *harness.start,
    ]
    environment = _environment(
        harness, held, model=named, effort=effort, session=str(directory / acp.HOME)
    )
    if held is not None and held.own is not None:
        folder, theirs = directory / acp.HOME / "own", Path(held.own["from"]).expanduser()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for name in held.own["link"]:
            if (theirs / name).exists() and not (folder / name).is_symlink():
                (folder / name).symlink_to(theirs / name)
        environment[held.own["variable"]] = str(folder)
    return command, environment, _path(harness)
