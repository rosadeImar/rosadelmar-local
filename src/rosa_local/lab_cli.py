"""A lab's verbs as commands of its shell: rosa-local's one command-line tool.

A lab's session answers each verb on its socket, and lists them with their schemas (``tools``).
Before a lab's turns, ``configure`` asks for that listing, keeps it in the session's client's
configuration (``LISTING``), which its shell's PATH holds, and writes there a command of each
verb's name that runs this file: ``PYTHON -I lab_cli.py CONFIG VERB ARGUMENT...``. A verb's schema
is its command (``parser``): its first required argument, or else the request_id it may take, is
positional (``grade COMMIT``, ``result REQUEST_ID``), every other a flag (``--why``), a yes-or-no
one taking no value and a list one given once for each item, its items separated by commas or both
(``--refs a,b`` is ``--refs a --refs b``), and ``--help`` says the verb's description. A request_id
it requires beside its first argument names the request it makes, and the tool names it (``named``)
and writes the name on stderr as its session accepts it, ``[grade] ID accepted`` or ``[work] ID
runs on …``, by which a reader of its program's record names the request (``requests``). A commit a
grade names, such as ``HEAD``, is its full hash in the lab's own clone, which the tool reads there.

It sends the request on the session's socket as ``session_mcp`` does and prints the reply, starting
with what waits for the lab that it has not read (``waiting``), so that a ``| head`` keeps it, in
the reply's own form: a board's text after its line, and the rest as JSON, its first key (a JSON
reader of the output reads it as the session's document), but a work job's result, which ends as an
attached work command ends (``_end``). A reply that accepts the request it named, pending, is
waited for: the tool asks ``result`` for it with ``wait``, which holds until its result is saved,
and prints that, unless ``--detach``, when the acceptance alone prints, its request_id read later
with ``result REQUEST_ID``, which ``--wait`` holds until it has its result. It exits 0 when the
answer is done, pending or read, and 1 when it is refused or failed. A reader of its stdout that
has gone, as ``| head`` goes, ends nothing: what is left to print goes nowhere, and the command
lays its files and ends with its own status. A program's call of its shell waits on it as long as
it waits (``rosa_local.claude_code.WAIT_MS``).

``work`` is the one verb the tool builds itself (``work``): ``work [--cores N] [--memory SIZE] [--at
COMMIT] [--with PATH]... [--detach] -- COMMAND`` runs COMMAND on a job of its own, over a commit:
the lab's folder as Git stages it, which the tool commits and pushes (``_committed``): every file
Git tracks or neither tracks nor ignores, each ``--with``, the one way an ignored file crosses, and
a repository of its own in the folder as its files, less what the verb's listing says a hand-over
leaves out; a file over the listing's line as the pointer that names its bytes. The tool stages into
an index of its own, kept in the clone's Git folder (``STAGED``), so that Git rereads only what
changed since the last command, and one command of the lab at a time stages there, under a lock
beside it; it commits on ``HEAD``, moving no branch, and pushes the commit to ``refs/work/COMMIT``,
so that the run's store holds it. With ``--at``, the commit is one of the lab's clone in place of
its folder, pushed as it is, or with ``--with`` a commit on it whose tree is its own with each path
over it as the folder holds it, staged in an index of its own: a job is a run of a commit, and the
folder is one way to make that commit. It names each link of the commit whose job will lack what it
leads to here (``_outside``). The request names that commit, the folder the command was typed in
from the lab's folder and its shell's variables but the room's own (``_variables``). Its session
asks on the same connection for the bytes of each large file the run holds nowhere, which it sends
only where the folder's file holds the bytes the commit's pointer names (``_sent``). Accepted, it
says what waits for the lab, as every reply does, and on how many cores, and stays on its
connection: each push of its job prints what the job printed since and lays the files it made or
changed in the lab's folder, and its result, after what waits for the lab, prints what is left, lays
what the job ended with, each a new file in place of what was there (a link there is replaced, never
written through), puts back as it was a file a push laid that the end does not hold, an ``--at``
job's alike, at their paths in the lab's folder, and ends with its end line (its exit, time, cores,
CPU, peak memory, files back, the cause of a job that ended before its command, and an attempt run
again) and the job's status; its result shown, it says so on its connection (``READ``), which its
session takes for the result's read, and a command that leaves before then leaves the result to its
lab's wake. With ``--detach`` it prints the acceptance and leaves; ``result
REQUEST_ID`` then reads it, and once its job has ended ends as the attached command would have, each
time it is read, ``--wait`` holding until then: what waits for the lab, the tail of what its job
printed, its files laid, its end line, its time its job's own, and its job's status.

``operations`` reads the verbs a shell command ran back from what a program recorded of it, for a
reader of transcripts: each verb with its arguments as the command typed them and the request it
made, by the line it wrote. It uses the standard library and the runtime's JSON shim alone.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import stat
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rosa_local.session_program import Lab

# A session's client's configuration, a folder of its session's: its settings, and Git's remote
# helper for a lab's island repository (the run's shared Git repository, of which each of its labs
# has a clone), which Git runs for the `origin` a lab's clone names.
CONFIG, SETTINGS, GIT = "client", "client.json", "git-remote-rosa-local"
ORIGIN = "rosa-local::island"
# Where a lab on a person's computer pushes its `HEAD` through its `ORIGIN` as it ends
# (`rosa_local.host`), in the island repository, which takes it once: by its session's folder's
# name, its proposal id, since a lab's own name may hold a space and no ref may.
ENDS = "refs/ends/"
# The listing a session's client's configuration keeps, beside its settings.
LISTING = "tools.json"
# What a shell keeps of its own among its variables, which a work command's job's shell sets again,
# and what this tool's Python sets as it starts where the locale is C (PEP 538).
_SHELLS_OWN = frozenset({"PWD", "OLDPWD", "SHLVL", "_", "LC_CTYPE"})
# The verbs a reader of a transcript knows by name, each by its positional argument, and those
# whose request the tool names (``named``).
POSITIONAL: Mapping[str, str | None] = {
    "grade": "commit",
    "work": None,
    "result": "request_id",
    "status": None,
    "cancel": "request_id",
    "post": "text",
    "board": None,
}
NAMES = frozenset({"grade", "work"})
# What a work command's client lays of what its job made, as its session's lines name it: each
# push's files under its place, and at its result the files of its output, beside their names. A
# place is a path, or one from the lab's folder where the lab's folder is on its person's computer,
# as our end (the run's server side) gives it.
PUSHED = ("path", "files")
ENDED = ("output_path", "output_digests")
# The line a work command's client writes back on its connection once it has shown its job's result
# to its lab (``_followed``): the one sign our end takes for the result's read. A client that goes
# without it leaves the result to its lab's wake.
READ = b'{"read": true}\n'
# Where a work command's client keeps its index and what it knows of its folder's large files, in
# its lab's clone's Git folder, so that Git's record of each file holds from command to command.
STAGED = "rosa-local"
# Where every job of the run sees its task, read-only, as a lab's room does: a link there leads
# where it led.
TASK = "/task"
# A verb's name as the session's listing gives it, which names a command of its shell.
_VERB = re.compile(r"[a-z][a-z0-9_-]*")
# The flags a reader knows take no value.
_SWITCHES = frozenset({"wait", "diff", "detach", "help"})
# Words before a command that leave it the command: a shell's reserved words and grouping.
_BEFORE = frozenset({"then", "do", "else", "elif", "if", "while", "until", "!", "{", "time"})
_PUNCTUATION = ";&|()\n"
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def config(directory: Path) -> Path:
    """The configuration of a session's client, which its shell's PATH holds: a folder of its
    session's, read-only in its lab's container."""
    return directory / CONFIG


def configure(directory: Path, lab: Lab, shell: Collection[str] = ()) -> Path:
    """A session's client before its turns, written by trusted code: its configuration
    (``config``). Its settings name the session's socket of a lab that has one and, for a lab that
    has work (``Lab.cores``), what its ``work`` command reads: the lab's folder, the names of the
    lab's own variables its shell is given, its PATH among them, which a work command's job takes
    as the shell has them, and of what else its shell holds, those its job is not given: what the
    room gives it, its proxy's whatever its network, and what its program sets there (``shell``,
    its record's, by name or by a prefix ending in ``*``). Beside them,
    for a lab with a socket, are ``GIT``, the program Git runs for the lab's clone's ``ORIGIN``,
    which frames Git on the session's socket (``session_mcp --git``), so that the lab pushes to and
    fetches from the island repository through its session; and a command of each verb its
    session lists on the socket (``tools``), with the listing, which run the lab's tool
    (``rosa_local.lab_cli``). It asks on the socket, so a caller that serves the socket's calls in
    its own loop runs it in a thread."""
    # Imported here: run as a file, this tool has its package on its path only once it starts.
    from rosa_local import session_mcp, session_program
    from runtime._json import json

    # A login shell, whose system's profile sets a PATH of its own, reads the lab's from its home.
    session_program.profile(lab, directory)

    document: dict[str, Any] = {}
    if lab.socket is not None:
        document["socket"] = str(lab.socket)
    if lab.cores is not None:
        own = {*lab.environment, "PATH"}
        document["work"] = {
            "folder": str((directory / "lab").resolve()),
            "variables": sorted(own),
            # What the room and its program give its shell beside the lab's own (``_variables``).
            "given": [
                *sorted(
                    {
                        *session_program.shell(lab, directory),
                        *session_program.proxy_environment(),
                    }
                    - own
                ),
                *shell,
            ],
        }
    folder = config(directory)
    folder.mkdir(exist_ok=True)
    (folder / SETTINGS).write_text(json.dumps(document) + "\n", encoding="utf-8")
    if lab.socket is None:
        return folder
    python = (sys.executable, "-I")
    framer = (*python, session_mcp.__file__, "--bridge", str(lab.socket), "--git")
    commands_ = {GIT: framer}
    listing = session_mcp._call(str(lab.socket), "tools", {})["tools"]
    (folder / LISTING).write_text(json.dumps(listing) + "\n", encoding="utf-8")
    tool_file = str(Path(__file__).resolve())
    for tool in listing:
        if not _VERB.fullmatch(str(tool["name"])):
            raise ValueError(f"the session lists a verb no command may be named: {tool['name']!r}")
        commands_[tool["name"]] = (*python, tool_file, str(folder), tool["name"])
    for name, words in commands_.items():
        (folder / name).write_text(f'#!/bin/sh\nexec {shlex.join(words)} "$@"\n')
        (folder / name).chmod(0o755)
    return folder


def named() -> str:
    """A request's name, its own: a stem no other request holds and its number, the first."""
    return f"{uuid.uuid4().hex[:16]}-1"


def parser(tool: Mapping[str, Any]):
    """A verb's command, from its listing: the parser, and the request_id the tool names, if the
    verb makes a request. A refusal that names a flag, one left out say, says what it is for, as
    the verb's listing does."""
    import argparse

    schema = tool["inputSchema"]
    properties, required = schema["properties"], list(schema.get("required", ()))
    first = required[0] if required else "request_id" if "request_id" in properties else None
    names = "request_id" if "request_id" in required and first != "request_id" else None
    # What each flag is for, by its spellings as a refusal names it.
    meant: dict[str, str] = {}

    class Command(argparse.ArgumentParser):
        def error(self, message: str):
            said = [f"{flag}: {words}" for flag, words in meant.items() if flag in message]
            super().error("\n".join([message, *said]))

    command = Command(prog=tool["name"], description=tool.get("description"))
    for name, value in properties.items():
        kind, words = value.get("type"), value.get("description")
        typed = int if kind == "integer" else str
        if name == names:
            continue
        if name == first:
            command.add_argument(
                name, nargs=None if name in required else "?", type=typed, help=words
            )
            continue
        flags = dict.fromkeys((f"--{name}", f"--{name.replace('_', '-')}"))
        if words:
            meant["/".join(flags)] = words
        if kind == "boolean":
            command.add_argument(*flags, dest=name, action="store_true", default=None, help=words)
        elif kind == "array":
            command.add_argument(
                *flags,
                dest=name,
                action="extend",
                type=_items,
                help=f"{words} Given once for each item, or as items separated by commas.",
            )
        else:
            command.add_argument(
                *flags, dest=name, type=typed, required=name in required, help=words
            )
    if names is not None:
        command.add_argument(
            "--detach",
            action="store_true",
            help="Print the request's acceptance, with its request_id, and leave it to run: "
            "result REQUEST_ID --wait waits for its result later.",
        )
    return command, names


def _items(word: str) -> list[str]:
    """The items one word of a list flag gives: those it holds separated by commas."""
    return [item.strip() for item in word.split(",") if item.strip()]


def _commit(name: str) -> str | None:
    """A commit's full hash in the lab's own clone, where the command runs; None where the clone
    holds no such commit."""
    found = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    return found.stdout.strip() if found.returncode == 0 else None


def _out(text: str) -> None:
    """``text`` on stdout. A reader that has gone, as ``| head`` goes, ends nothing: stdout points
    at /dev/null from then on (Python's own recipe for a closed pipe), so the command goes on to
    lay its files and ends with its own status."""
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def _printed(reply: Mapping[str, Any]) -> None:
    """A reply as the lab reads it, starting with what waits for it, in the reply's own form: a
    board's reply, which is text, with its line, and a reply that is JSON with its first key."""
    rest = {key: value for key, value in reply.items() if key not in {"call_id", "board"}}
    if isinstance(reply.get("board"), str):
        _out(f"{_waiting(reply)}{reply['board']}\n")
        rest.pop("waiting", None)
    elif "waiting" in rest:
        rest = {"waiting": rest.pop("waiting"), **rest}
    _out(f"{json.dumps(rest, ensure_ascii=False, indent=2)}\n")


def _waiting(reply: Mapping[str, Any]) -> str:
    """The line of what waits for the lab, when anything does."""
    return f"waiting: {reply['waiting']}\n" if isinstance(reply.get("waiting"), str) else ""


def _failed(reply: Mapping[str, Any]) -> bool:
    return "error" in reply or reply.get("state") in {"failed", "unknown"}


def main(argv: Sequence[str]) -> int:
    from rosa_local import session_mcp

    configuration, verb, words = Path(argv[1]), argv[2], list(argv[3:])
    listing = json.loads((configuration / LISTING).read_text(encoding="utf-8"))
    settings = json.loads((configuration / SETTINGS).read_text(encoding="utf-8"))
    tool = next(tool for tool in listing if tool["name"] == verb)
    if verb == "work":
        return work(settings, tool, words)
    command, names = parser(tool)
    given = vars(command.parse_args(words))
    detach = given.pop("detach", False)
    arguments = {key: value for key, value in given.items() if value is not None}
    if names is not None:
        arguments[names] = named()
    if isinstance(arguments.get("commit"), str):
        # A name the clone does not know goes as it is, for its session to refuse in its words.
        arguments["commit"] = _commit(arguments["commit"]) or arguments["commit"]
    socket = settings["socket"]
    try:
        reply = session_mcp._call(socket, verb, arguments)
        if names is not None and isinstance(reply.get("request_id"), str) and "error" not in reply:
            sys.stderr.write(f"[{verb}] {reply['request_id']} accepted\n")
            sys.stderr.flush()
        if (
            names is not None
            and not detach
            and reply.get("state") == "pending"
            and isinstance(reply.get("request_id"), str)
        ):
            _printed(reply)
            reply = session_mcp._call(
                socket, "result", {"request_id": reply["request_id"], "wait": True}
            )
    except (OSError, ValueError) as error:
        print(f"{verb}: the session's socket: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    # A work job's result, once its job has ended, ends as an attached work command does: what it
    # printed, the tail of its logs here, its files laid, its end line and its job's status; a
    # pending one names no output, and prints as any reply.
    if verb == "result" and "work" in settings and ENDED[1] in reply:
        log = reply.get("log_tail") or ""
        seconds = (reply.get("usage") or {}).get("allocated_seconds")
        return _end(settings["work"], {**reply, "stdout": log if log.strip() else ""}, seconds)
    _printed(reply)
    return 1 if _failed(reply) else 0


# The usage of the work verb, which the tool builds itself rather than from its schema.
WORK_USAGE = "work [--cores N] [--memory SIZE] [--at COMMIT] [--with PATH]... [--detach] -- COMMAND"
_SIZES = {"": 1, "K": 2**10, "M": 2**20, "G": 2**30, "T": 2**40}


def _size(text: str) -> int:
    """A size as a lab types it: bytes, or a number with K, M, G or T (binary, ``iB`` or ``B``
    after it allowed), ``8G`` or ``512MiB``."""
    import argparse

    found = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([KMGT]?)(?:i?B)?", text.strip(), re.IGNORECASE)
    if found is None:
        raise argparse.ArgumentTypeError(f"{text!r} is no size: write it as 8G or 512M")
    return int(float(found[1]) * _SIZES[found[2].upper()])


def _work_parser(tool: Mapping[str, Any]):
    import argparse

    command = argparse.ArgumentParser(
        prog="work", usage=WORK_USAGE, description=tool.get("description")
    )
    command.add_argument("--cores", type=int, help="The cores its job holds: 1 unless given.")
    command.add_argument(
        "--memory",
        type=_size,
        help="The memory its job may hold, 8G say: your work's most unless given.",
    )
    command.add_argument(
        "--at",
        metavar="COMMIT",
        help="Run it over this commit of your clone (a hash, a branch, a tag) instead of your "
        "folder: its job has the commit's files, each --with as it stands here over them, and "
        "what it makes or changes comes back here, at its path in your folder.",
    )
    command.add_argument(
        "--with",
        dest="with_",
        action="append",
        default=[],
        metavar="PATH",
        help="A path its job has as it stands here whatever Git says of it: an ignored file "
        "crosses only so. Given once for each path.",
    )
    command.add_argument(
        "--detach",
        action="store_true",
        help="Print the request's acceptance, with its request_id, and leave it to run: result "
        "REQUEST_ID reads its result later and, once it has ended, lays its files; --wait waits "
        "for that.",
    )
    command.add_argument("COMMAND", nargs="?", help="After --: the command, as its shell runs it.")
    return command


def _git(folder: str, *words: str, data: bytes = b"", index: str | None = None) -> bytes:
    return subprocess.run(
        ["git", *words],
        cwd=folder,
        input=data,
        capture_output=True,
        check=True,
        env={**os.environ, **({"GIT_INDEX_FILE": index} if index else {})},
    ).stdout


def _names(listed: bytes) -> list[str]:
    return [os.fsdecode(name) for name in listed.split(b"\0") if name]


def _under(name: str, paths: Iterable[str]) -> bool:
    return any(name == each or name.startswith(f"{each}/") for each in paths)


def _committed(
    folder: str, given: Sequence[str], line: str, staging: Mapping[str, Any], at: str | None = None
) -> str:
    """The commit of the lab's folder as it stands (the module's docstring), its message the command
    ``line``: staged into the index kept at ``STAGED``, from what Git says changed since that index
    recorded it, by ``staging``, the verb's listing's: its pathspecs that leave out what a hand-over
    leaves out, the size over which a file is its pointer and the pointer's form. One command of
    the lab at a time stages there: two at once meet on Git's lock of the index, and one is
    refused. With ``at``, a commit of the clone (``work --at``), it
    is that commit's tree with each of ``given`` over it as the folder holds it, on that commit,
    staged in an index of its own that starts from the commit's tree."""
    import fcntl

    clone = _git(folder, "rev-parse", "--absolute-git-dir").decode().strip()
    kept = os.path.join(clone, STAGED)
    os.makedirs(kept, exist_ok=True)
    with open(os.path.join(kept, "lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _staged(folder, clone, given, line, staging, at)


def _staged(
    folder: str,
    clone: str,
    given: Sequence[str],
    line: str,
    staging: Mapping[str, Any],
    at: str | None,
) -> str:
    """``_committed``'s commit, staged in an index kept in the ``clone``'s Git folder and with the
    record of its large files kept there, under its lock."""
    import hashlib

    kept = os.path.join(clone, STAGED)
    if at is None:
        index = os.path.join(kept, "index")
        if not os.path.exists(index) and os.path.exists(os.path.join(clone, "index")):
            # The clone's own index records each file Git checked out: its first command rereads
            # none.
            with open(os.path.join(clone, "index"), "rb") as source, open(index, "wb") as copy:
                copy.write(source.read())
        asked = ["git", "rev-parse", "--verify", "--quiet", "HEAD"]
        head = subprocess.run(asked, cwd=folder, capture_output=True, text=True).stdout.strip()
    else:
        index, head = os.path.join(kept, "index-at"), at
        _git(folder, "read-tree", at, index=index)
    leave_out = list(staging["leave_out"])

    def listed(*paths: str, ignored: bool = False) -> list[str]:
        """What changed under ``paths`` since the index recorded it, and what it does not hold, an
        ignored file only when asked; a repository of its own as one name ending in a slash."""
        standard = () if ignored else ("--exclude-standard",)
        words = ("ls-files", "-z", "-m", "-o", *standard, "--", *paths, *leave_out)
        return _names(_git(folder, *words, index=index))

    def staged(*words: str, specs: Iterable[str]) -> None:
        listing = "".join(f"{spec}\0" for spec in specs).encode()
        words = (*words, "--pathspec-from-file=-", "--pathspec-file-nul")
        _git(folder, *words, data=listing, index=index)

    # The folder as it stands, but under --at, where only the --with paths are its.
    changed = listed(".") if at is None else []
    # An ignored file an earlier --with sent is in the index, a large one as its pointer, so Git
    # lists it as changed once its bytes are not the index's. It leaves the index here, before
    # --with's paths are listed, which stages it again below if it is still there: named among
    # those to leave out, Git would refuse it as ignored.
    kept_ignored = set(
        _names(_git(folder, "ls-files", "-z", "-c", "-i", "--exclude-standard", index=index))
    )
    if kept_ignored and head:
        # One the lab committed itself stays: Git stages it as any file it tracks.
        kept_ignored -= set(_names(_git(folder, "ls-tree", "-r", "-z", "--name-only", head)))
    again = [name for name in changed if name in kept_ignored]
    if again:
        staged("rm", "--cached", "-f", "-q", specs=[f":(literal){name}" for name in again])
        changed = [name for name in changed if name not in kept_ignored]
    named = listed(*given, ignored=True) if given else []
    # A repository of its own in the folder is one entry to Git, which takes none of its files: the
    # tool stages them itself, each time, as that repository lists them.
    nested = sorted({name[:-1] for name in (*changed, *named) if name.endswith("/")})
    inside = [
        f"{each}/{name}"
        for each in nested
        for name in _names(
            _git(
                os.path.join(folder, each),
                "ls-files",
                "-z",
                "-c",
                "-o",
                "--exclude-standard",
                "--",
                ".",
                *leave_out,
            )
        )
    ]
    large = {}
    for name in dict.fromkeys((*changed, *named, *inside)):
        try:
            status = os.lstat(os.path.join(folder, name))
        except FileNotFoundError:
            continue
        if stat.S_ISREG(status.st_mode) and status.st_size > staging["over"]:
            large[name] = status

    # What Git would stage itself, but the tool stages otherwise: an ignored path it never stages,
    # and naming one, even to leave it out, Git refuses.
    shut = [
        f":(exclude,literal){name.rstrip('/')}"
        for name in changed
        if name.endswith("/") or name in large
    ]
    if at is None:
        staged("add", "-A", specs=[".", *leave_out, *shut])
    # A --with path crosses whatever Git says of it: its files as they changed, each by its name.
    forced = [name for name in named if not name.endswith("/") and name not in large]
    if forced:
        staged("add", "-A", "-f", specs=[f":(literal){name}" for name in forced])
    # An ignored file an earlier command sent with --with goes only with --with.
    ignored = _names(_git(folder, "ls-files", "-z", "-c", "-i", "--exclude-standard", index=index))
    if ignored:
        tracked = _git(folder, "ls-tree", "-r", "-z", "--name-only", head) if head else b""
        held = set(_names(tracked))
        stale = [name for name in ignored if name not in held and not _under(name, given)]
        if stale:
            staged("rm", "--cached", "-f", "-q", specs=[f":(literal){name}" for name in stale])
    if nested:
        specs = [f":(literal){each}" for each in nested]
        staged("rm", "--cached", "-f", "-r", "-q", "--ignore-unmatch", specs=specs)
        small = "".join(f"{name}\0" for name in inside if name not in large).encode()
        if small:
            _git(folder, "update-index", "--add", "-z", "--stdin", data=small, index=index)
    memory = os.path.join(kept, "large.json")
    try:
        with open(memory, encoding="utf-8") as stream:
            known = json.load(stream)
    except (OSError, ValueError):
        known = {}
    lines, now = [], {}
    for name, status in large.items():
        record = [status.st_size, status.st_mtime_ns, status.st_ino]
        if known.get(name, [])[:3] == record:
            record = known[name]
        else:
            with open(os.path.join(folder, name), "rb") as stream:
                record.append(hashlib.file_digest(stream, "sha256").hexdigest())
        now[name] = record
        text = staging["pointer"].format(sha256=record[3], size=status.st_size).encode()
        blob = _git(folder, "hash-object", "-w", "--stdin", data=text).decode().strip()
        mode = "100755" if status.st_mode & stat.S_IXUSR else "100644"
        lines.append(f"{mode} {blob}\t{name}\0")
    if lines:
        _git(
            folder, "update-index", "-z", "--index-info", data="".join(lines).encode(), index=index
        )
    with open(memory, "w", encoding="utf-8") as stream:
        json.dump({**known, **now}, stream)
    tree = _git(folder, "write-tree", index=index).decode().strip()
    parents = ("-p", head) if head else ()
    # The lab's shell names its author to Git; a shell that does not still commits.
    named = ("-c", "user.name=lab", "-c", "user.email=lab@lab")
    return _git(folder, *named, "commit-tree", tree, *parents, data=line.encode()).decode().strip()


def _outside(folder: str, commit: str) -> list[str]:
    """What the tool says of each link of the commit whose job will lack what it leads to here: one
    that leads, from where it sits in the lab's folder, to something that is here, outside the
    folder and outside the task (``TASK``), which its job has as the room does. A link to nothing
    here is no loss, and is not named: a dead link, said at every command, would fill what the lab
    reads."""
    top, said = os.path.realpath(folder), []
    links = [
        (head.split()[2], name)
        for head, _, name in (
            entry.partition("\t") for entry in _names(_git(folder, "ls-tree", "-r", "-z", commit))
        )
        if head.startswith("120000 ")
    ]
    if not links:
        return said
    # Each link as the commit holds it, which its job checks out.
    texts = _git(
        folder, "cat-file", "--batch", data="".join(f"{blob}\n" for blob, _ in links).encode()
    )
    for _, name in links:
        header, _, texts = texts.partition(b"\n")
        size = int(header.split()[2])
        text, texts = os.fsdecode(texts[:size]), texts[size + 1 :]
        target = os.path.realpath(os.path.join(top, os.path.dirname(name), text))
        if (
            os.path.exists(target)
            and os.path.commonpath([top, target]) != top
            and os.path.commonpath([TASK, target]) != TASK
        ):
            said.append(f"{name} -> {text} leads out of your folder: in its job it leads nowhere")
    return said


def work(settings: Mapping[str, Any], tool: Mapping[str, Any], words: Sequence[str]) -> int:
    """``work``: the command after ``--`` on a job of its own (the module's docstring)."""
    import socket as sockets

    command = _work_parser(tool)
    if "--" in words:
        split = words.index("--")
        given, typed = list(words[:split]), list(words[split + 1 :])
    else:
        given, typed = list(words), []
    asked = command.parse_args(given)
    if asked.COMMAND is not None or not typed:
        command.error("give the command after --: " + WORK_USAGE)
    # One word is a shell's line as it is; more are words, quoted for it.
    line = typed[0] if len(typed) == 1 else shlex.join(typed)
    if "work" not in settings:
        print("work: this lab runs no work", file=sys.stderr)
        return 1
    place = settings["work"]
    folder, here = place["folder"], os.getcwd()
    below = os.path.relpath(here, folder)
    if below == ".." or below.startswith("../"):
        print(f"work: run it in your folder or one below it, not {here}", file=sys.stderr)
        return 1
    try:
        with_ = []
        for path in asked.with_:
            relative = os.path.relpath(os.path.join(here, path), folder)
            if relative == ".." or relative.startswith("../"):
                raise ValueError(f"--with {path} is outside your folder")
            with_.append(relative)
        if asked.at is None:
            commit = _committed(folder, with_, line, tool["staging"])
        else:
            base = _commit(asked.at)
            if base is None:
                raise ValueError(
                    f"--at {asked.at}: your clone holds no such commit; fetch it first "
                    "(git fetch origin)"
                )
            commit = _committed(folder, with_, line, tool["staging"], base) if with_ else base
        # A commit the run's store holds already moves nothing.
        _git(folder, "push", "-q", "origin", f"{commit}:refs/work/{commit}")
        for said in _outside(folder, commit):
            print(f"work: {said}", file=sys.stderr)
    except subprocess.CalledProcessError as error:
        words_ = error.stderr.decode(errors="replace").strip()
        print(f"work: git: {words_}", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"work: {error}", file=sys.stderr)
        return 1
    request = {
        "operation": "work",
        "call_id": uuid.uuid4().hex,
        "request_id": named(),
        "command": line,
        "folder": below,
        "variables": _variables(place),
        "commit": commit,
        **({} if asked.cores is None else {"cores": asked.cores}),
        **({} if asked.memory is None else {"memory_bytes": asked.memory}),
    }
    started = time.time()
    try:
        connection = sockets.socket(sockets.AF_UNIX, sockets.SOCK_STREAM)
        connection.connect(settings["socket"])
        connection.sendall(json.dumps(request).encode() + b"\n")
        stream = connection.makefile("rb")
        accepted = json.loads(stream.readline())
        # The session asks for the bytes of each large file of the commit the run holds nowhere.
        while isinstance(accepted, dict) and "send" in accepted:
            _sent(connection, folder, commit, tool["staging"]["pointer"], accepted["send"])
            accepted = json.loads(stream.readline())
    except (OSError, ValueError) as error:
        accepted = {"error": f"{type(error).__name__}: {error}"}
    if not isinstance(accepted, dict) or "request_id" not in accepted:
        words_ = accepted.get("error") if isinstance(accepted, dict) else None
        print(f"work: {words_ or 'the session refused it'}", file=sys.stderr)
        return 1
    identity = accepted["request_id"]
    if asked.detach:
        connection.close()
        sys.stderr.write(
            f"[work] {identity} runs on {accepted.get('cores')} cores, detached: result {identity} "
            "reads it and lays its files once it has ended (--wait waits for that).\n"
        )
        _printed(accepted)
        return 0
    sys.stderr.write(_waiting(accepted))
    sys.stderr.write(
        f"[work] {identity} runs on {accepted.get('cores')} cores; what it prints and the files it "
        f"makes follow here. Ending this command leaves it running: result {identity} reads it "
        f"and lays its files once it has ended (--wait waits for that), cancel {identity} --why "
        "WHY stops it.\n"
    )
    sys.stderr.flush()
    with connection, stream:
        return _followed(place, stream, connection, started)


def _variables(place: Mapping[str, Any]) -> dict[str, str]:
    """The variables a work command's job is given, since it runs the command as typed: every one
    its shell has, one it exported or its command line set among them, but those the room and its
    program gave the shell (``place["given"]``: its home, its temporary folder, its proxy, who it
    is, its program's own words), other than the lab's own (``place["variables"]``, its PATH among
    them), and what a shell or this tool keeps of its own (``_SHELLS_OWN``)."""
    lab = set(place["variables"])
    return {
        name: value
        for name, value in os.environ.items()
        if name in lab or not given(name, (*place["given"], *_SHELLS_OWN))
    }


def given(name: str, names: Collection[str]) -> bool:
    """Whether a variable is one of ``names``, each a name or a prefix ending in ``*``."""
    return any(name.startswith(each[:-1]) if each.endswith("*") else name == each for each in names)


def _followed(place: Mapping[str, Any], stream, connection, started: float) -> int:
    """What a work command's job printed and made, as each push of it lands and at its result, and
    its end line, after which it says it read the result (``READ``); the command's status, its
    job's."""
    import tempfile

    attempt, said = None, None
    with tempfile.TemporaryDirectory(prefix="work-") as before:
        pushes = _Pushed(Path(place["folder"]), Path(before))
        while True:
            try:
                result = json.loads(stream.readline())
            except (OSError, ValueError):
                result = None
            if not isinstance(result, dict):
                break
            said = result.get("pushed", result)
            if attempt is not None and said.get("attempt") not in (None, attempt):
                sys.stderr.write(_AGAIN.format(attempt=said["attempt"]))
            attempt = said.get("attempt") or attempt
            if said is result:
                break
            # A file a push holds that does not come back now comes with a later push or at the
            # end.
            pushes.lay(_at(place, said[PUSHED[0]]), said[PUSHED[1]])
            _shown(said)
        if not isinstance(result, dict):
            sys.stderr.write("work: the session closed before its job ended\n")
            return 1
        # A file a push laid that the job's end does not hold, as it ended, is as it was.
        pushes.undo(result.get(ENDED[1]) or {})
    status = _end(place, result, time.time() - started)
    try:
        connection.sendall(READ)
    except OSError:
        pass  # A session that has gone hears nothing.
    return status


def _end(place: Mapping[str, Any], result: Mapping[str, Any], seconds: float | None) -> int:
    """A work job's end, as the client shows it whether its command waited for it or ``result``
    read it later: what waits for the lab first, as every reply starts, the files it ended with
    laid in the lab's folder, what it printed, its end line after ``seconds`` (``_ended``), the
    reply's note, which its session says once (the run's last hour among them), and the status the
    command ends with, its job's."""
    sys.stderr.write(_waiting(result))
    sys.stderr.flush()
    back = _laid(
        place["folder"], _at(place, result.get(ENDED[0])), result.get(ENDED[1]) or (), said=True
    )
    _shown(result)
    status = result.get("returncode")
    sys.stderr.write(_ended(result, seconds, back))
    if isinstance(result.get("note"), str):
        sys.stderr.write(f"note: {result['note']}\n")
    sys.stderr.flush()
    if type(status) is not int:
        return 1
    return status if status >= 0 else 128 - status


_AGAIN = "[work] Its job began again (attempt {attempt}); what it prints follows from its start.\n"


def sent_back(said: Any) -> list[tuple[dict[str, Any], str, Iterable[str]]]:
    """What a line of a work command's call, or a reply, names of what its job made (``PUSHED``,
    ``ENDED``): each place it gives, as the document that holds it, the key that names the place
    there and the names of the files under it."""
    if not isinstance(said, dict):
        return []
    pushed = said.get("pushed")
    if isinstance(pushed, dict):
        place, names = PUSHED
        return [(pushed, place, pushed.get(names) or ())] if pushed.get(place) else []
    place, names = ENDED
    return [(said, place, said.get(names) or ())] if said.get(place) else []


def _sent(connection, folder: str, commit: str, form: str, asked: Iterable[str]) -> None:
    """The bytes of each file of the lab's folder the session asks for, by its path, as it is now,
    when they are the bytes the pointer at that path of ``commit`` names (the pointer's ``form``):
    a line of their size, then the bytes; a line of null size for a file it cannot read or whose
    bytes are others, as a folder's may be under ``work --at``."""
    import hashlib

    for name in asked:
        try:
            with open(Path(folder) / name, "rb", opener=_unlinked) as stream:
                data = stream.read()
            named = _git(folder, "cat-file", "blob", f"{commit}:{name}")
        except (OSError, subprocess.CalledProcessError):
            named, data = b"", b""
        digest = hashlib.sha256(data).hexdigest()
        if named != form.format(sha256=digest, size=len(data)).encode():
            connection.sendall(b'{"size": null}\n')
            continue
        connection.sendall(json.dumps({"size": len(data)}).encode() + b"\n" + data)


def _at(place: Mapping[str, Any], kept: str | None) -> str | None:
    """A place a line of a work command's call gives: a path, or one from the lab's folder."""
    return None if kept is None else os.path.join(place["folder"], kept)


def _inside(folder: str | Path, name: object) -> Path:
    """Where a file a work command's job made goes in the lab's ``folder``, by the ``name`` the
    session gives: refused, with ``ValueError``, where it would leave the folder, a name that is
    absolute, empty, or has a ``.`` or ``..`` part (``rosa_local.session_program.below``'s rule,
    which this tool, of the standard library alone, does not import), or a folder of it a link out
    of the lab's folder."""
    path = PurePosixPath(str(name))
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"{name!r} is no path below the lab's folder")
    target, top = Path(folder) / path, os.path.realpath(folder)
    if os.path.commonpath([top, os.path.realpath(target.parent)]) != top:
        raise ValueError(f"{name} leads out of the lab's folder")
    return target


def _unlinked(path: str, flags: int) -> int:
    """A file opened as it is, never through a link, and never waiting on a pipe."""
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


class _Pushed:
    """What a work command's client laid in the lab's ``folder`` from its job's pushes, and what
    each such file was before, a copy of it kept in ``before``, so that its end leaves the folder
    as the job ended it: a file the job made, changed, then removed, renamed or put back is as it
    was before the push laid it."""

    def __init__(self, folder: Path, before: Path) -> None:
        self.folder, self.before = folder, before
        # Each file a push laid, by its name in the folder: whether it was there before, and the
        # folders laying it made.
        self.laid: dict[str, bool] = {}
        self.made: set[Path] = set()

    def lay(self, path: str | None, names: Iterable[str]) -> None:
        """Lay ``names`` from a push's copy at ``path``, keeping first what each was before."""
        import shutil

        taken = []
        for name in names:
            if name not in self.laid:
                try:
                    target = _inside(self.folder, name)
                    there = os.path.lexists(target)
                    if there:
                        (self.before / name).parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(target, self.before / name, follow_symlinks=False)
                except (OSError, ValueError):
                    # Refused, or what it was cannot be kept: the end brings it if it changed.
                    continue
                self.laid[name] = there
                self.made.update(
                    each
                    for each in target.parents
                    if each.is_relative_to(self.folder) and not each.exists()
                )
            taken.append(name)
        _laid(str(self.folder), path, taken, said=False)

    def undo(self, back: Iterable[str]) -> None:
        """Put each file a push laid that the end does not bring back, ``back``, as it was before:
        its copy back in its place, or none where there was none, and the folders laying made
        removed while empty."""
        import shutil

        ended = set(back)
        for name, there in self.laid.items():
            if name in ended:
                continue
            try:
                target = _inside(self.folder, name)
            except ValueError as error:
                sys.stderr.write(f"{name} is as its job last pushed it: {error}\n")
                continue
            beside = target.with_name(f".{target.name}.{uuid.uuid4().hex}")
            try:
                if not there:
                    target.unlink(missing_ok=True)
                    continue
                shutil.copy2(self.before / name, beside, follow_symlinks=False)
                os.replace(beside, target)
            except OSError as error:
                beside.unlink(missing_ok=True)
                sys.stderr.write(f"{name} is as its job last pushed it: {error}\n")
        for each in sorted(self.made, key=lambda folder: len(folder.parts), reverse=True):
            try:
                each.rmdir()
            except OSError:
                pass  # it holds a file


def _ended(result: Mapping[str, Any], seconds: float | None, back: int) -> str:
    """The end line of a work command: its exit, its time (since it was asked, or its job's own
    for a result read later, where it is known), its job's cores, CPU and peak memory, the files
    that came back, the attempt it ended in where its job ran again, and, for a job that ended
    before its command did, the cause in words."""
    usage, status = result.get("usage") or {}, result.get("returncode")
    exit_status = status if type(status) is int else 1
    facts = [f"exit {exit_status}", *(() if seconds is None else (f"{seconds:.0f} s",))]
    if (cores := (result.get("profile") or {}).get("cores")) is not None:
        facts.append(f"{cores} cores")
    if (cpu := usage.get("cpu_seconds")) is not None:
        facts.append(f"{cpu:.0f} CPU-seconds")
    if (peak := usage.get("step_peak_memory_gib")) is not None:
        facts.append(f"peak memory {peak:g} GiB")
    facts.append(f"{back} file{'' if back == 1 else 's'} back")
    if type(attempt := result.get("attempt")) is int and attempt > 1:
        facts.append(f"run again: attempt {attempt}")
    cause = ""
    if type(status) is not int:
        # The job ended before its command did, or never ran it.
        words = result.get("cause") or result.get("error") or result.get("status")
        cause = f" Its job ended before the command did: {words}."
    return f"[work] Its job ended: {', '.join(facts)}.{cause}\n"


def _shown(said: Mapping[str, Any]) -> None:
    """Print what a work command's job printed, as the command's own."""
    _out(said.get("stdout", ""))
    sys.stderr.write(said.get("stderr", ""))
    sys.stderr.flush()


def _laid(place: str, kept: str | None, names: Iterable[str], *, said: bool) -> int:
    """Put each of ``names`` from ``kept`` in its place below ``place``, each a new file in place
    of what was there: a link there, to an earlier job's output say, is replaced and never written
    through. Returns how many came back; one that did not is ``said`` on stderr, or left for a
    later push. A push's copy is replaced by the next, so a file of it may be gone."""
    import shutil

    back = 0
    for name in names:
        try:
            target = _inside(place, name)
        except ValueError as error:
            if said:
                sys.stderr.write(f"{name} did not come back: {error}\n")
            continue
        beside = target.with_name(f".{target.name}.{uuid.uuid4().hex}")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(Path(str(kept)) / name, "rb") as made, open(beside, "xb") as copy:
                shutil.copyfileobj(made, copy)
                # A job's output keeps no mode: what it built, or a script, runs here as there.
                made.seek(0)
                start = made.read(4)
                if start == b"\x7fELF" or start[:2] == b"#!":
                    os.fchmod(copy.fileno(), 0o755)
            os.replace(beside, target)
            back += 1
        except OSError as error:
            beside.unlink(missing_ok=True)
            if said:
                sys.stderr.write(f"{name} did not come back: {error}\n")
    return back


# A here-document's start, and the word that ends it.
_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def _unwritten(command: str) -> str:
    """A shell command less the bodies of its here-documents, which are text it writes and runs
    no verb of: code in one that calls a function `work` is no work command."""
    kept, ends = [], []
    for line in command.split("\n"):
        if ends:
            if line.strip() == ends[0]:
                ends.pop(0)
            continue
        kept.append(line)
        ends = [found[2] for found in _HEREDOC.finditer(line)]
    return "\n".join(kept)


def invocations(command: str, names: Collection[str] = POSITIONAL) -> list[tuple[str, list[str]]]:
    """The verbs a shell command runs, in the order it names them, each with the words it was
    given: a simple command whose first word, past assignments and a shell's reserved words, is
    one of ``names`` (a verb's, ``POSITIONAL``), outside any here-document's body. A command its
    shell could not split names none."""
    try:
        lexer = shlex.shlex(_unwritten(command), posix=True, punctuation_chars=_PUNCTUATION)
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return []
    found: list[tuple[str, list[str]]] = []
    current: list[str] | None = None
    start = True
    for token in tokens:
        if not token.strip(_PUNCTUATION):
            current, start = None, True
            continue
        if current is not None:
            current.append(token)
        elif start and (token in _BEFORE or _ASSIGNMENT.match(token)):
            continue
        elif start and token in names:
            current = []
            found.append((token, current))
        start = False
    return found


def arguments(verb: str, words: Sequence[str]) -> dict[str, Any]:
    """A verb's arguments as its words typed them, for a reader: its positional argument by its
    name, each flag by its name, its value the word after it (a list flag's last) or true where
    none follows or it takes none."""
    found: dict[str, Any] = {}
    positional = POSITIONAL.get(verb)
    rest = list(words)
    while rest:
        word = rest.pop(0)
        if word == "--":
            break  # the words of a command work runs
        if word.startswith("--") and len(word) > 2:
            name, _, value = word[2:].partition("=")
            name = name.replace("-", "_")
            if value or "=" in word:
                found[name] = value
            elif name in _SWITCHES or not rest or rest[0].startswith("--"):
                found[name] = True
            else:
                found[name] = rest.pop(0)
        elif positional is not None and positional not in found:
            found[positional] = word
    return found


def posted(command: str) -> list[str]:
    """What a shell command posted on its lab's board: the text of each ``post`` it runs."""
    return [
        str(arguments(verb, words).get("text") or "")
        for verb, words in invocations(command)
        if verb == "post"
    ]


# The line ``grade`` and ``work`` each write on stderr as their session accepts the request they
# make (``main``, ``work``), by which a reader names the request of a command.
_ACCEPTED = re.compile(r"^\[(grade|work)\] (\S+) (?:accepted$|runs on )", re.MULTILINE)


def requests(output: str) -> dict[str, list[str]]:
    """The requests a command's ``grade`` and ``work`` verbs made, by verb, in the order its output
    holds the line each wrote as its session accepted it, each by the name its tool gave it
    (``named``), its session's scope left out. A verb its session refused writes none."""
    found: dict[str, list[str]] = {}
    for verb, name in _ACCEPTED.findall(output):
        found.setdefault(verb, []).append(name.rpartition(":")[2])
    return found


def operations(command: str, output: str, failed: bool) -> list[dict[str, Any]]:
    """The verbs a shell call ran, as a reader of transcripts takes a grade tool's call: each
    one's ``tool``, its ``arguments`` as typed with, for a ``grade`` or a ``work``, the request
    it made, its ``result`` the call's whole output, and its ``error`` that output where the call
    failed. Each request is named by the lines its verbs wrote as their session accepted them
    (``requests``), a verb's in their order where its output holds one for each of its kind, and
    else none, since a wrong name would join it to another's job."""
    found = []
    accepted, kinds = requests(output), Counter(verb for verb, _ in invocations(command))
    taken: Counter[str] = Counter()
    for verb, words in invocations(command):
        typed = arguments(verb, words)
        if verb in NAMES:
            if len(accepted.get(verb, ())) == kinds[verb]:
                typed["request_id"] = accepted[verb][taken[verb]]
            taken[verb] += 1
        found.append(
            {
                "tool": verb,
                "arguments": typed,
                "result": {"content": [{"type": "text", "text": output}]},
                "error": output if failed else None,
            }
        )
    return found


if __name__ == "__main__":
    # Run as a file with -I, the tool finds its package from its own place.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.exit(main(sys.argv))
