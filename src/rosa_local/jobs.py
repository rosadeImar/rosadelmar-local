"""A lab's work on its own computer: our end's hold of a session's jobs (``Jobs``) and the
computer's (``Runs``), over one kind of the session's frames, ``job``.

Our end decides a job, names it, keeps its record and reads its bytes; the computer runs it, as
the lab's own person's processes, and says how it went. A job is the cluster's: its ``argv`` runs,
from its ``source``, the job body a lab's helpers hold, which checks the commit out and runs the
command, so the command sees what it sees on our machines and the same files come back. What our
end sends a computer of it, and what comes up:

    down  {job, cores, bound, source, argv, environment, logs, large, trees, output, place, home}
                                                                          start it
          {job, fetch}                     send the file at ``fetch`` that a job left here
          {job, cancel}                                                   cancel it
          {job, taken}                     our end holds its end and every byte of it
    up    {job, running}                                                  it started
          {job, log, offset, data}          what a log of it gained, as it runs and at its end
          {job, file, offset, data}         each output that comes home, a file in pieces
          {job, ended}                      last: its status, its outputs' sizes, those it kept

``source`` is the folder, from the session's, whose files the job's source holds at its top;
``environment`` the variables a job of its cores has on our machines, but where its sandbox puts
its folders, which the computer gives its own; ``logs`` the names of its stdout and its stderr, as
compute names a job's; ``large`` each large file of its commit by path, whose bytes the computer
lays from the lab's own folder, by its SHA-256; ``trees`` the tree objects of the commit's tree that
its clone lacks
(``work --at`` over a commit holding what a hand-over leaves out); ``output`` the folder of the
job's output, which lands at ``place``, from the session's folder, where the lab's client lays it
from. ``bound`` is what its logs and outputs may hold together: past it, the job ends
``output_limit``. Each piece is masked (``rosa_local.mask``) and at most ``CHUNK`` bytes, so that
its frame is one of the relay's and neither end holds a file whole; a piece at offset 0 starts its
file again.

An output of at most ``home`` bytes comes home at the job's end: what a commit holds itself. A
larger one, which a commit names by its pointer, stays at its place on the computer, where its lab
works, named in the job's end by the SHA-256 the computer gave it (``on_computer``), and goes up
only when our end asks for it (``fetch``), as a grade does once a pointer names it: a fetch is
answered as a job's end is, the file its one output. A job sent with no ``home`` sends every output.

The computer runs its jobs one queue for all its sessions, each in its turn as its cores fit its
logical CPUs, and keeps each under its run's ``KEEP`` until our end says ``taken``: a computer that
starts again sends each job that had ended again, whole, and says each that had not ``lost``.
"""

from __future__ import annotations

import asyncio
import collections
import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rosa_local import mask as masks
from rosa_local.frames import decoded, encoded
from rosa_local.isolation import FIRST, SCORE
from rosa_local.session_program import Session, below
from runtime._json import json

KIND = "job"
# The SHA-256 a computer names an output it kept by.
_SHA256 = re.compile(r"[0-9a-f]{64}")
# The most bytes of one piece, whose frame, in base64 and JSON, is then one of the relay's
# (`relay.WHOLE`).
CHUNK = 2**19
# Where a computer keeps its jobs, under its run's folder: one folder for each, by its session's
# folder's name and its own, until our end has taken it.
KEEP = ".jobs"
JOB, END = "job.json", "end.json"
# How often what a running job's logs gained goes up, and how long a stopped job is given to end.
LIVE_SECONDS = 10.0
STOP_SECONDS = 10.0


def _iso(at: float) -> str:
    """A moment as compute writes it: in UTC, without saying so."""
    return datetime.fromtimestamp(at, timezone.utc).replace(tzinfo=None).isoformat()


class Jobs:
    """Our end's hold of one session's jobs on its computer: ``run`` sends one and waits until its
    computer says it ended and its bytes have landed, its logs in ``logs`` and the outputs that come
    home in ``files``, each hashed as it lands; ``fetch`` brings one a job left on the computer. A
    session that ends here first ends each job it still waits on, ``lost``. Our end's session's
    loop gives it the way down (``bind``) and each frame of a job that comes up
    (``received``)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, _Landing] = {}
        self._down: Callable[[Mapping[str, Any]], object] | None = None
        self._bound = threading.Event()
        self._closed: str | None = None

    def bind(self, down: Callable[[Mapping[str, Any]], object]) -> None:
        """How a frame goes down from any thread, once the session's loop runs."""
        self._down = down
        self._bound.set()

    def run(self, job: Mapping[str, Any], *, logs: Path, files: Path) -> dict[str, Any]:
        """Run ``job`` on the computer and wait for it: ``{status, outputs, on_computer, error,
        landed}``, its outputs by name with the SHA-256 this end gave each that came home as it
        landed, and the computer's of each it kept (``home``), whose sizes ``on_computer`` gives,
        and how many bytes of it landed in all."""
        landing = _Landing(job, logs, files)
        with self._lock:
            if self._closed is not None:
                return _lost(self._closed)
            self._jobs[job["job"]] = landing
        try:
            self._bound.wait()
            assert self._down is not None
            self._down({"kind": KIND, **job})
            landing.done.wait()
            assert landing.result is not None
            return landing.result
        finally:
            with self._lock:
                self._jobs.pop(job["job"], None)

    def fetch(self, place: str, files: Path, size: int) -> dict[str, Any]:
        """Have the computer send the file at ``place``, from the session's folder, that a job of
        its run left there (``home``), and wait for it to land in ``files`` under its own name: as
        ``run`` returns, the SHA-256 this end gave it as it landed its one output."""
        name = f"fetch-{os.urandom(6).hex()}"
        return self.run(
            {"job": name, "fetch": place, "bound": size, "logs": []}, logs=files, files=files
        )

    def cancel(self, name: str, why: str) -> None:
        """Ask the computer to end the job ``name``, which still says how it ended."""
        with self._lock:
            waiting = name in self._jobs and self._down is not None
        if waiting:
            assert self._down is not None
            self._down({"kind": KIND, "job": name, "cancel": why})

    def received(self, frame: Mapping[str, Any]) -> list[dict[str, Any]]:
        """A frame of a job from the computer, acted on; what goes down in answer: ``taken`` once a
        job has ended, even one this end waits on no more (a computer that started again sends it
        again)."""
        name = frame["job"]
        with self._lock:
            landing = self._jobs.get(name)
        if "ended" in frame:
            if landing is not None:
                landing.end(frame["ended"])
            return [{"kind": KIND, "job": name, "taken": True}]
        if landing is not None:
            if "running" in frame:
                landing.running = time.time()
            elif "log" in frame or "file" in frame:
                landing.write(frame)
        return []

    def reading(self, name: str) -> dict[str, Any] | None:
        """Where a job this end waits on stands, ``{where, since}``: queued, running, or copying its
        outputs home; None for one it waits on no more."""
        with self._lock:
            landing = self._jobs.get(name)
        if landing is None:
            return None
        if landing.copying is not None:
            return {"where": "copying", "since": landing.copying}
        if landing.running is not None:
            return {"where": "running", "since": landing.running}
        return {"where": "queued", "since": landing.asked}

    def logged(self, name: str) -> int | None:
        """How many bytes of a waiting job's logs have landed, None for one this end waits on no
        more: what changes as they grow."""
        with self._lock:
            landing = self._jobs.get(name)
        return None if landing is None else landing.logged

    def close(self, why: str) -> None:
        """The session has ended here: each job still waited on ends ``lost``, with ``why``."""
        with self._lock:
            self._closed = why
            waiting = list(self._jobs.values())
        for landing in waiting:
            landing.lose(why)


def _lost(why: str) -> dict[str, Any]:
    return {
        "status": {"state": "lost"},
        "outputs": {},
        "on_computer": {},
        "error": why,
        "landed": 0,
    }


class _Landing:
    """What of one job has landed at our end: each log and output by its size, and each output's
    hash as it lands."""

    def __init__(self, job: Mapping[str, Any], logs: Path, files: Path) -> None:
        self.bound, self.logs, self.files = job["bound"], logs, files
        self.named = tuple(job["logs"])
        self.asked, self.running, self.copying = time.time(), None, None
        self.sizes: dict[tuple[str, str], int] = {}
        self.hashes: dict[str, Any] = {}
        # Why what came cannot be kept, a piece that does not go on from what landed, and whether
        # it passed its bound.
        self.broken: str | None = None
        self.over = False
        self.result: dict[str, Any] | None = None
        self.done = threading.Event()

    @property
    def logged(self) -> int:
        return sum(size for (kind, _), size in self.sizes.items() if kind == "log")

    def write(self, frame: Mapping[str, Any]) -> None:
        if self.over or self.broken is not None:
            return
        try:
            if "log" in frame:
                if frame["log"] not in self.named:
                    raise ValueError(f"{frame['log']!r} is no log of a job")
                key, path = ("log", frame["log"]), self.logs / frame["log"]
            else:
                name = below(frame["file"])
                key, path = ("file", name), self.files / name
                self.copying = self.copying or time.time()
            offset, data = frame["offset"], decoded(frame["data"])
        except (KeyError, ValueError) as error:
            self.broken = str(error)
            return
        if offset != 0 and offset != self.sizes.get(key):
            self.broken = f"{key[1]} goes on at {offset}, not at {self.sizes.get(key, 0)}"
            return
        others = sum(size for each, size in self.sizes.items() if each != key)
        if others + offset + len(data) > self.bound:
            self.over = True
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb" if offset == 0 else "ab") as stream:
            stream.write(data)
        if key[0] == "file":
            if offset == 0:
                self.hashes[key[1]] = hashlib.sha256()
            self.hashes[key[1]].update(data)
        self.sizes[key] = offset + len(data)

    def end(self, ended: Mapping[str, Any]) -> None:
        status = dict(ended.get("status") or {})
        outputs: Mapping[str, int] = ended.get("outputs") or {}
        # Each output the computer kept, by the SHA-256 it gave it.
        there: Mapping[str, str] = ended.get("on_computer") or {}
        error = ended.get("error")
        landed = {name: size for (kind, name), size in self.sizes.items() if kind == "file"}
        if self.over or status.get("state") == "output_limit":
            # Past its bound nothing of its outputs is kept: its logs to the bound are.
            status["state"] = "output_limit"
            shutil.rmtree(self.files, ignore_errors=True)
            self.files.mkdir(parents=True, exist_ok=True)
            digests, there = {}, {}
        elif (
            self.broken is not None
            or any(landed.get(n) != s for n, s in outputs.items() if n not in there)
            or any(n not in outputs or not _SHA256.fullmatch(str(d)) for n, d in there.items())
        ):
            status["state"] = "failed"
            error = self.broken or "its outputs did not land whole"
            digests, there = {}, {}
        else:
            digests = {
                name: there.get(name) or self.hashes[name].hexdigest() for name in sorted(outputs)
            }
        self.result = {
            "status": status,
            "outputs": digests,
            "on_computer": {name: outputs[name] for name in sorted(there)},
            "error": error,
            "landed": sum(self.sizes.values()),
        }
        self.done.set()

    def lose(self, why: str) -> None:
        if not self.done.is_set():
            self.result = _lost(why)
            self.done.set()


class _Queue:
    """This computer's one queue: a job starts in its turn once its cores fit the computer's
    logical CPUs beside those its jobs hold; one that asks more than it has runs alone."""

    def __init__(self) -> None:
        self.total = os.cpu_count() or 1
        self.held = 0
        self.turns: collections.deque[object] = collections.deque()
        self.changed = asyncio.Condition()

    async def take(self, cores: int) -> int:
        cores = max(1, min(cores, self.total))
        turn = object()
        async with self.changed:
            self.turns.append(turn)
            try:
                await self.changed.wait_for(
                    lambda: self.turns[0] is turn and self.held + cores <= self.total
                )
            finally:
                self.turns.remove(turn)
                self.changed.notify_all()
            self.held += cores
        return cores

    async def give(self, cores: int) -> None:
        async with self.changed:
            self.held -= cores
            self.changed.notify_all()


# One queue for each loop that serves sessions: a host's process has one.
_QUEUES: dict[asyncio.AbstractEventLoop, _Queue] = {}
# How many jobs this computer holds, queued, running or going up: a host holds its update for them.
_HELD = 0


def busy() -> bool:
    """Whether this computer holds a job, which its update waits for as for a turn."""
    return _HELD > 0


def _queue() -> _Queue:
    loop = asyncio.get_running_loop()
    if loop not in _QUEUES:
        _QUEUES[loop] = _Queue()
    return _QUEUES[loop]


class Runs:
    """A session's jobs on this computer: each it is sent, run in its turn of the computer's queue,
    and each file a job left here that our end asks for, sent (``handle``); those it kept when its
    computer last stopped, sent again (``resume``); and, as the session ends, each it holds ended
    and sent (``close``)."""

    def __init__(
        self,
        session: Session,
        root: Path,
        send: Callable[[Mapping[str, Any]], Awaitable[None]],
        mask: masks.Mask,
    ) -> None:
        self.directory, self.send, self.mask = session.directory, send, mask
        self.clone = (session.directory / "lab").resolve()
        # The folders of the interpreter its lab's shell runs (`host._lab_python`), whose ``python``
        # runs each job's body.
        self.python = session.lab.python
        # The run's folder, which holds what a fetch may send.
        self.root = root.resolve()
        self.keep = root / KEEP / session.directory.name
        self.tasks: dict[str, asyncio.Task[None]] = {}
        # Why each job asked to end does, each running one's process group, and how far each of
        # its logs has gone up.
        self.stopping: dict[str, str] = {}
        self.groups: dict[str, int] = {}
        self.sent: dict[str, dict[str, int]] = {}

    async def handle(self, frame: Mapping[str, Any]) -> None:
        name = below(frame["job"])
        if "cancel" in frame:
            self._stop(name, "cancelled")
        elif frame.get("taken"):
            await asyncio.to_thread(shutil.rmtree, self.keep / name, True)
        elif name not in self.tasks and not (self.keep / name).exists():
            if "fetch" not in frame:
                self._within(frame)
            self.tasks[name] = asyncio.ensure_future(self._job(frame))

    def _within(self, frame: Mapping[str, Any]) -> None:
        """A job's names, refused, with ``ValueError``, where one leaves what it is joined to: its
        logs and output below its folder (``below``), and its source and place, from the session's
        folder, in the run's."""
        for name in (frame["output"], *frame["logs"]):
            below(name)
        for name in (frame["source"], frame["place"]):
            if not (self.directory / name).resolve().is_relative_to(self.root):
                raise ValueError(f"{name!r} is no folder of this run")

    async def resume(self) -> None:
        """After this computer started again: each job it kept goes up again as it first went, a
        fetch among them, one that had not ended as ``lost``, its process group ended first where
        it outlived its host."""
        for kept in sorted(self.keep.glob(f"*/{JOB}")) if self.keep.is_dir() else ():
            folder, name = kept.parent, kept.parent.name
            ended = _read(folder / END)
            if ended is None:
                job = _read(kept) or {}
                if job.get("group") is not None:
                    _signal(job["group"], signal.SIGKILL)
                ended = {
                    "status": {"state": "lost"},
                    "outputs": {},
                    "logs": job["logs"],
                    "place": job["place"],
                    "error": "its computer's rosa-local started again while it ran",
                }
                _write(folder / END, ended)
            self.tasks[name] = asyncio.ensure_future(self._held(self._up(name, folder, ended)))

    async def close(self) -> None:
        """The session ends: each job it holds is ended, and its end goes up."""
        for name in list(self.tasks):
            self._stop(name, "cancelled")
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    def abandon(self) -> None:
        """The session ended here by a failure: each job's process group ends, and nothing goes."""
        for name in list(self.groups):
            _signal(self.groups[name], signal.SIGKILL)
        for task in self.tasks.values():
            task.cancel()

    def _stop(self, name: str, why: str) -> None:
        self.stopping.setdefault(name, why)
        group = self.groups.get(name)
        if group is None:
            return
        _signal(group, signal.SIGTERM)
        asyncio.get_running_loop().call_later(STOP_SECONDS, _signal, group, signal.SIGKILL)

    async def _held(self, work: Awaitable[None]) -> None:
        global _HELD
        _HELD += 1
        try:
            await work
        finally:
            _HELD -= 1

    def _job(self, frame: Mapping[str, Any]) -> Awaitable[None]:
        return self._held(self._fetch(frame) if "fetch" in frame else self._run(frame))

    async def _fetch(self, frame: Mapping[str, Any]) -> None:
        """The file at ``fetch``, from the session's folder, that a job of the run left on this
        computer (``home``), sent as a job's output goes, from its place, and kept as an ended job
        is until our end has taken it; or, where no file of the run is there, an end saying so."""
        name, asked = frame["job"], str(frame["fetch"])
        folder = self.keep / name
        folder.mkdir(parents=True)
        _write(folder / JOB, {"fetch": asked, "logs": [], "place": ""})
        path = (self.directory / asked).resolve()
        if path.is_relative_to(self.root) and path.is_file():
            ended = {
                "status": {"state": "succeeded"},
                "outputs": {path.name: path.stat().st_size},
                "logs": [],
                "place": os.path.relpath(path.parent, self.directory),
            }
        else:
            ended = {
                "status": {"state": "failed"},
                "outputs": {},
                "logs": [],
                "place": "",
                "error": f"{asked} is no file of this run on its computer",
            }
        _write(folder / END, ended)
        await self._up(name, folder, ended)

    async def _run(self, frame: Mapping[str, Any]) -> None:
        name = frame["job"]
        folder = self.keep / name
        folder.mkdir(parents=True)
        asked = time.time()
        _write(
            folder / JOB,
            {
                "asked": asked,
                "cores": frame["cores"],
                "logs": frame["logs"],
                "place": frame["place"],
            },
        )
        status: dict[str, Any] = {"submitted_at": _iso(asked), "allocated_cpus": frame["cores"]}
        error = None
        queue = _queue()
        held = await queue.take(frame["cores"])
        try:
            if name in self.stopping:
                status["state"] = self.stopping[name]
            else:
                started = time.time()
                await self.send({"kind": KIND, "job": name, "running": started})
                status |= {"started_at": _iso(started), "queue_wait_seconds": started - asked}
                ran, error = await self._ran(frame, folder, started)
                status |= ran
        except Exception as exc:  # noqa: BLE001 - how it failed is its end, which goes up
            status["state"], error = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            await queue.give(held)
        ended = await asyncio.to_thread(self._ended, frame, folder, status, error)
        await self._up(name, folder, ended)

    async def _ran(
        self, frame: Mapping[str, Any], folder: Path, started: float
    ) -> tuple[dict[str, Any], str | None]:
        """Prepare its source, run it to its end, its logs going up as they grow, and say how it
        ended: its status words and facts, and why it could not run, where it could not."""
        name = frame["job"]
        refused = await asyncio.to_thread(self._prepared, frame, folder)
        if refused is not None:
            return {"state": "failed", "finished_at": _iso(time.time())}, refused
        process = await asyncio.to_thread(self._started, frame, folder)
        self.groups[name] = process.pid
        _write(folder / JOB, {**(_read(folder / JOB) or {}), "group": process.pid})
        if name in self.stopping:
            self._stop(name, self.stopping[name])
        live = asyncio.ensure_future(self._live(frame, folder))
        try:
            _, waited, usage = await asyncio.to_thread(os.wait4, process.pid, 0)
        finally:
            live.cancel()
            self.groups.pop(name, None)
        process.returncode = code = os.waitstatus_to_exitcode(waited)
        finished = time.time()
        peak = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
        state = self.stopping.get(name) or ("succeeded" if code == 0 else "failed")
        return {
            "state": state,
            "returncode": code,
            "finished_at": _iso(finished),
            "cpu_seconds": usage.ru_utime + usage.ru_stime,
            "peak_memory_bytes": peak,
            "allocated_seconds": finished - started,
            "core_seconds": 0,
            "collector": "rusage",
            "charge_basis": "computer",
            "attempt": 1,
            "attempts": 1,
            "restarts": 0,
        }, None

    async def _live(self, frame: Mapping[str, Any], folder: Path) -> None:
        """Every ``LIVE_SECONDS`` while it runs, what its logs gained goes up; a job whose logs and
        output pass its bound is ended."""
        name = frame["job"]
        sent = self.sent.setdefault(name, {})
        while True:
            await asyncio.sleep(LIVE_SECONDS)
            for log in frame["logs"]:
                sent[log] = await self._piece(name, folder / log, "log", log, sent.get(log, 0))
            size = await asyncio.to_thread(_size, folder, frame["logs"])
            if size > frame["bound"]:
                self._stop(name, "output_limit")

    def _prepared(self, frame: Mapping[str, Any], folder: Path) -> str | None:
        """Its source, as a job's on our machines holds it: the files of its ``source`` folder at
        its top, the objects of the lab's clone with the trees it lacks, and each large file's
        bytes by SHA-256 from the lab's own folder; None, or why it cannot run."""
        source = folder / "source"
        shutil.rmtree(source, ignore_errors=True)
        source.mkdir()
        for entry in sorted((self.directory / frame["source"]).iterdir()):
            if entry.is_file():
                (source / entry.name).symlink_to(entry.resolve())
        objects = source / "git" / "objects"
        (objects / "info").mkdir(parents=True)
        clone = self.clone / ".git" / "objects"
        (objects / "info" / "alternates").write_text(f"{clone}\n", encoding="utf-8")
        for tree in frame.get("trees") or ():
            made = subprocess.run(
                ["git", "--git-dir", str(self.clone / ".git"), "hash-object", "-t", "tree"]
                + ["-w", "--stdin"],
                input=decoded(tree["data"]),
                env={**os.environ, "GIT_OBJECT_DIRECTORY": str(objects)},
                capture_output=True,
                check=True,
            )
            if made.stdout.decode().strip() != tree["id"]:
                return f"the tree {tree['id']} its run sent is not what its id names"
        large = source / "large"
        large.mkdir()
        for name, sha in sorted(frame.get("large", {}).items()):
            path = self.clone / below(name)
            said = (
                f"your folder's {name} is not the bytes (sha256:{sha}) its commit names: run the "
                "command again"
            )
            if path.is_symlink() or not path.is_file():
                return said
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
                    return said
            if not (large / sha).exists():
                try:
                    os.link(path, large / sha)
                except OSError:
                    shutil.copyfile(path, large / sha)
        for each in ("tmp", "output"):
            (folder / each).mkdir(exist_ok=True)
        return None

    def _started(self, frame: Mapping[str, Any], folder: Path) -> subprocess.Popen[bytes]:
        """Its process, in a group of its own: its ``argv``'s program from its source, by the
        interpreter its lab's shell runs, which the job body puts first on its command's PATH, so
        that the command's ``python`` is its shell's, with its task's libraries; with its
        ``environment`` and this computer's folders where a sandbox puts its own; the lab's own
        inputs are where its command's variables name them. On Linux it and all it starts are
        killed first as memory runs out (``isolation.FIRST``), before its lab."""
        environment = {
            **frame["environment"],
            "PATH": os.environ.get("PATH", os.defpath),
            "HOME": str(folder / "tmp"),
            "TMPDIR": str(folder / "tmp"),
            "COMPUTE_OUTPUT": str(folder / "output"),
            "COMPUTE_PLACE": "computer",
        }
        program, *words = frame["argv"]
        source = folder / "source"
        stdout, stderr = frame["logs"]
        with (folder / stdout).open("wb") as out, (folder / stderr).open("wb") as err:
            process = subprocess.Popen(
                [str(self.python[0] / "python"), "-I", str(source / program), *words],
                cwd=source,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                start_new_session=True,
            )
        if sys.platform == "linux":
            Path(f"/proc/{process.pid}/{SCORE}").write_text(str(FIRST))
        return process

    def _ended(
        self,
        frame: Mapping[str, Any],
        folder: Path,
        status: Mapping[str, Any],
        error: str | None,
    ) -> dict[str, Any]:
        """How it ended, kept before it goes up: its output moved to its ``place``, where the
        lab's client lays it from, each file by its size, each over ``home`` by its SHA-256 too,
        and its scratch gone. Its logs and outputs past its ``bound`` end it ``output_limit``,
        though it ran to its end."""
        place = self.directory / frame["place"]
        made = folder / "output" / frame["output"]
        if made.is_dir() and not place.exists():
            place.parent.mkdir(parents=True, exist_ok=True)
            made.rename(place)
        outputs = (
            {
                path.relative_to(place).as_posix(): path.stat().st_size
                for path in sorted(place.rglob("*"))
                if path.is_file() and not path.is_symlink()
            }
            if place.is_dir()
            else {}
        )
        for each in ("source", "tmp", "output"):
            shutil.rmtree(folder / each, ignore_errors=True)
        status = dict(status)
        if _size(folder, frame["logs"]) + sum(outputs.values()) > frame["bound"]:
            status["state"] = "output_limit"
        if status.get("state") == "output_limit":
            outputs = {}
        there = {}
        if (home := frame.get("home")) is not None:
            for name, size in outputs.items():
                if size > home:
                    with (place / name).open("rb") as stream:
                        there[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        ended = {
            "status": status,
            "outputs": outputs,
            **({"on_computer": there} if there else {}),
            "logs": frame["logs"],
            "place": frame["place"],
            **({"error": error} if error else {}),
        }
        _write(folder / END, ended)
        return ended

    async def _up(self, name: str, folder: Path, ended: Mapping[str, Any]) -> None:
        """Its logs from where they last went up (from their start after a restart), its
        outputs but those it keeps, then how it ended."""
        sent = self.sent.pop(name, {})
        for log in ended["logs"]:
            await self._piece(name, folder / log, "log", log, sent.get(log, 0), final=True)
        place = self.directory / str(ended.get("place", ""))
        kept = ended.get("on_computer") or {}
        for output in ended.get("outputs") or {}:
            if output not in kept:
                await self._piece(name, place / output, "file", output, 0, final=True, empty=True)
        await self.send({"kind": KIND, "job": name, "ended": dict(ended)})

    async def _piece(
        self,
        name: str,
        path: Path,
        kind: str,
        said: str,
        offset: int,
        *,
        final: bool = False,
        empty: bool = False,
    ) -> int:
        """What ``path`` holds from ``offset`` up, in pieces of at most ``CHUNK``, each masked: but,
        unless it is ``final``, its trailing run of a token's characters, held for the next; an
        ``empty`` file as one piece of nothing. Returns how far it went."""
        try:
            stream = path.open("rb")
        except FileNotFoundError:
            return offset
        with stream:
            first = True
            while True:
                stream.seek(offset)
                block = await asyncio.to_thread(stream.read, CHUNK)
                last = len(block) < CHUNK
                # A token's run is at most `mask.TOKEN_MOST`, far less than a piece, so a full
                # piece always goes on.
                cut = len(block) if final and last else len(block) - masks.held(block)
                if cut or (empty and first):
                    data = self.mask.bytes(block[:cut], f"{kind} {said} of job {name}")
                    await self.send(
                        {
                            "kind": KIND,
                            "job": name,
                            kind: said,
                            "offset": offset,
                            "data": encoded(data),
                        }
                    )
                offset += cut
                first = False
                if last:
                    return offset


def _size(folder: Path, logs: tuple[str, ...] | list[str]) -> int:
    """What a running job's logs and output hold."""
    total = sum((folder / log).stat().st_size for log in logs if (folder / log).is_file())
    output = folder / "output"
    for top, _, files in os.walk(output):
        for each in files:
            try:
                total += os.lstat(os.path.join(top, each)).st_size
            except FileNotFoundError:
                pass
    return total


def _signal(group: int, number: int) -> None:
    try:
        os.killpg(group, number)
    except (ProcessLookupError, PermissionError):
        pass  # it has ended


def _read(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _write(path: Path, document: Mapping[str, Any]) -> None:
    beside = path.with_name(f".{path.name}.new")
    beside.write_text(json.dumps(document), encoding="utf-8")
    beside.replace(path)
