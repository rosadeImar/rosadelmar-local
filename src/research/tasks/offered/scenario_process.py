"""What a room that runs a person's code and a lab that plays a seed share: a scenario's program
process, and the task's grading.

`confine` takes the process's right to open a file for writing, to make or remove any file and to
start another process, thread included, so nothing a scenario does reaches the next. A task whose
rooms run tools (`tools` in task.toml's `[program]`) keeps the right to start processes and to
write beneath one scratch folder; `sweep` then ends every process of the room a scenario or a
build started, however it hid, before the next begins.
`task_data` is where the task's data rows are, when it has some: the folders `grading.py`'s
`run_scenario` is handed as a fourth argument, and that `program_call.py` may read.
`program_calls` is how the task loads its program and asks it for an answer: the task's
`program_call.py`, with its `load_program(path)` and `answer_request(program, request)`, or,
without one, the program file run as a module whose function `task.toml` names is called with each
request. A task that builds (its `program_call.py` defines `build_program`) builds the program into
a folder with its `build_program(path, built)` once, may then check what it built with
`check_program(path, built)`, and loads it with `load_program(path, built)`.
Requests and answers are plain values: None, booleans, numbers, strings, bytes, lists and dicts.
`stand_in_for_the_harness` gives the task's `grading.py` the `CandidateInvalid` it imports
from the harness, which neither a room nor a lab has, and `describe` is how a room says what an
exception was and where it left a file.

A thread is a process to the limit on processes, so a library that starts threads can hang
(OpenBLAS does, with two): a room runs one thread.
"""

import ctypes
import importlib.util
import os
import resource
import signal
import struct
import sys
import tempfile
import time
import tomllib
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

PROGRAM_CALL = "program_call.py"
TASK_TOML = "task.toml"
LIBC = ctypes.CDLL(None, use_errno=True)
# Landlock's rights that change a file: write (bit 1) and remove, make, refer and truncate (bits
# 4 to 14). Its syscall numbers are fixed.
WRITES = 0x7FF2
LANDLOCK_CREATE_RULESET, LANDLOCK_ADD_RULE, LANDLOCK_RESTRICT_SELF = 444, 445, 446
PR_SET_NO_NEW_PRIVS, LANDLOCK_RULE_PATH_BENEATH = 38, 1
# How long a sweep waits for the processes it killed to be gone.
SWEEP_SECONDS = 5


def _checked(result: int, step: str) -> int:
    if result < 0:
        raise OSError(ctypes.get_errno(), f"Landlock {step}")
    return result


def confine(scratch: Path | None = None) -> None:
    """From here on this process can open no file for writing, make or remove none and start no
    process, and reads what it could; a descriptor it already holds, its standard output and
    error, still takes writes. A ruleset that handles the rights to write and holds no rule allows
    none of them. A kernel that refuses raises.

    With a `scratch` folder, for a task whose rooms run tools, it may write beneath that folder
    alone, by one rule that grants the writes there, and start processes, which inherit all of
    this; what they leave running is `sweep`'s. The folder is then its temporary folder, for this
    process's own `tempfile` (which keeps the one it first found) and for every process it starts
    (`TMPDIR`)."""
    if scratch is not None:
        os.environ["TMPDIR"] = str(scratch)
        tempfile.tempdir = str(scratch)
    rights = struct.pack("Q", WRITES)
    ruleset = _checked(LIBC.syscall(LANDLOCK_CREATE_RULESET, rights, len(rights), 0), "ruleset")
    if scratch is not None:
        folder = os.open(scratch, os.O_PATH | os.O_DIRECTORY)
        try:
            rule = struct.pack("=Qi", WRITES, folder)
            _checked(
                LIBC.syscall(LANDLOCK_ADD_RULE, ruleset, LANDLOCK_RULE_PATH_BENEATH, rule, 0),
                "rule",
            )
        finally:
            os.close(folder)
    _checked(LIBC.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), "no_new_privs")
    _checked(LIBC.syscall(LANDLOCK_RESTRICT_SELF, ruleset, 0), "restriction")
    if scratch is None:
        resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))


def tools(folder: Path) -> bool:
    """Whether the task in `folder` runs tools in its rooms."""
    return tomllib.loads((folder / TASK_TOML).read_text()).get("program", {}).get("tools", False)


def _stat(pid: int) -> tuple[str, int] | None:
    """A process's state letter and its parent, or None once it is gone."""
    try:
        text = Path(f"/proc/{pid}/stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return None
    # The name is in parentheses and may hold anything; the fields after its last one are fixed.
    state, parent = text[text.rindex(")") + 2 :].split()[:2]
    return state, int(parent)


def sweep() -> None:
    """End every process of this room but this one and those it runs under. A room has a pid
    namespace of its own, so they are every process a scenario or a build started, a daemon that
    left its session included; the room's own init reaps them. Never call it outside a room."""
    keep, pid = set(), os.getpid()
    while pid > 0 and (found := _stat(pid)) is not None:
        keep.add(pid)
        pid = found[1]
    deadline = time.monotonic() + SWEEP_SECONDS
    while True:
        alive = [
            pid
            for name in os.listdir("/proc")
            if name.isdigit()
            and (pid := int(name)) not in keep
            and (found := _stat(pid)) is not None
            and found[0] != "Z"
        ]
        if not alive:
            return
        for pid in alive:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        while True:
            try:
                if os.waitpid(-1, os.WNOHANG)[0] == 0:
                    break
            except ChildProcessError:
                break
        if time.monotonic() > deadline:
            raise RuntimeError(f"processes {sorted(alive)} outlived {SWEEP_SECONDS} s of SIGKILL")
        time.sleep(0.01)


class CandidateInvalid(Exception):
    """The harness's `CandidateInvalid`, which a task's `grading.py` raises for an answer it cannot
    use, and the kind it gives."""

    def __init__(self, message: str, *, kind: str = "CANDIDATE_EXCEPTION", public=None) -> None:
        super().__init__(message)
        self.kind, self.public = kind, dict(public or {})


def stand_in_for_the_harness() -> None:
    """Make `from research.harness.candidate import CandidateInvalid` find ours."""
    candidate = types.ModuleType("research.harness.candidate")
    candidate.CandidateInvalid = CandidateInvalid
    sys.modules.update(
        {
            "research": types.ModuleType("research"),
            "research.harness": types.ModuleType("research.harness"),
            "research.harness.candidate": candidate,
        }
    )


def describe(exc: BaseException, file: Path) -> str:
    """The exception as a line, and where it left `file` last."""
    found = None
    trace = exc.__traceback__
    while trace is not None:
        if trace.tb_frame.f_code.co_filename == str(file):
            found = trace
        trace = trace.tb_next
    where = ""
    if found is not None:
        where = f" ({file.name} line {found.tb_lineno}, in {found.tb_frame.f_code.co_name})"
    return f"{type(exc).__name__}: {exc}{where}"


class Data(NamedTuple):
    """A task's data as its grading is handed it: the folder of its public rows and that of its
    private rows, read-only, each None where there are none or where they cannot be seen, and the
    part the scenario is of, `feedback` or `holdout`, so that a holdout can play private cases."""

    public: Path | None
    private: Path | None
    part: str = "feedback"


def task_data(folder: Path) -> Data | None:
    """The data of the task in `folder`, or None when it has no [[data]] rows and reads no runs.
    A room holds the public rows beside the task's files, `data/`, and the task's own room the
    private rows too, `private/`; a lab's shell and its compute jobs read the public rows under
    their inputs, and never a private one. A task that reads runs finds those it was lent under
    `runs/` of each (`snapshot.data_views`)."""
    if not {"data", "reads"} & tomllib.loads((folder / TASK_TOML).read_text()).keys():
        return None
    inputs = os.environ.get("COMPUTE_INPUTS")
    public = next(
        (
            path
            for path in (folder / "data", *(() if inputs is None else (Path(inputs) / "data",)))
            if path.is_dir()
        ),
        None,
    )
    private = folder / "private"
    return Data(public, private if private.is_dir() else None)


def has_model(folder: Path) -> bool:
    """Whether the task in `folder` calls a model: its grading is then handed `ask_model`, which a
    grade's trusted process answers and nothing else can."""
    return "model" in tomllib.loads((folder / TASK_TOML).read_text())


class ProgramCalls(NamedTuple):
    load: Callable[[Path], Any]
    answer: Callable[[Any, Any], Any]
    # The task's build of a program into its folder, for a task that builds.
    build: Callable[[Path], None] | None = None
    # The task's check of what it built, run after the build's every process has ended.
    check: Callable[[Path], None] | None = None


def _module(path: Path) -> types.ModuleType:
    """The program, as the package `program` of its folder, as `program_tree.load_program` loads
    a candidate: its files import each other relatively, and never by a name the process may have
    imported already."""
    spec = importlib.util.spec_from_file_location(
        "program", path, submodule_search_locations=[str(path.parent)]
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["program"] = module
    spec.loader.exec_module(module)
    return module


def program_calls(folder: Path, built: Path) -> ProgramCalls:
    """How the task in `folder` loads and asks a program, and builds it into `built` when the task
    builds. Its `program_call.py` is imported here, once, so whatever it imports comes ahead of
    every scenario."""
    path = folder / PROGRAM_CALL
    settings = tomllib.loads((folder / TASK_TOML).read_text()).get("program", {})
    if path.exists():
        spec = importlib.util.spec_from_file_location("program_call", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        if hasattr(module, "build_program"):
            check = getattr(module, "check_program", None)
            return ProgramCalls(
                lambda program: module.load_program(program, built),
                module.answer_request,
                lambda program: module.build_program(program, built),
                None if check is None else lambda program: check(program, built),
            )
        return ProgramCalls(module.load_program, module.answer_request)
    name = settings["call"]

    def load(program: Path) -> types.ModuleType:
        module = _module(program)
        if not callable(getattr(module, name, None)):
            raise TypeError(f"the program defines no function {name}(request)")
        return module

    return ProgramCalls(load, lambda module, request: getattr(module, name)(request))
