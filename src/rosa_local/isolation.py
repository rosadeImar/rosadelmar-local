"""A process in its own session, and its stop: what a session's turn runs, and any other process
its starter may stop early.

A process started ``tied`` ends with the process that started it, however that one ends: it runs
under this file as a program, its tether (``python -I isolation.py TIE -- COMMAND``), which holds
the read end of a pipe whose write end only its starter holds (``_tie``), and once the pipe ends,
its starter gone, stops its command as ``stop_process`` would and kills what is left of its
session. A session's program on a person's computer, in no container of ours, runs so, since a
``rosa_local.host`` killed alone would otherwise leave it calling its model on its person's plan:
its tether ends it within ``GRACE_SECONDS``, sooner than a service starts the host again, so a host
that starts again finds none from before beside it."""

from __future__ import annotations

import functools
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, NoReturn, Sequence

# How long a process stopped has between its SIGTERM and its SIGKILL.
GRACE_SECONDS = 5
# What Linux reads of a process to choose which it kills as memory runs out, and the score of one it
# kills first, which all that process starts has too.
SCORE, FIRST = "oom_score_adj", 1000


@dataclass(slots=True)
class RunningIsolation:
    process: subprocess.Popen[bytes]
    protocol: socket.socket | None = None
    completed_work_units: Callable[[], int] | None = None
    on_stop: Callable[[], None] | None = None
    process_group: int | None = None
    # Asks a running process to claim no further work; set by one that can stop early.
    request_stop: Callable[[], None] | None = None
    # Hands it what its run asks each time that changes: a pause, a drain or a stop, what it may
    # claim, and what a person asked of one lab.
    apply_asks: Callable[[Any], None] | None = None


def launch_process(
    command: Sequence[str],
    *,
    environment: Mapping[str, str] | None = None,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    cwd: Path | None = None,
    tied: bool = False,
) -> RunningIsolation:
    """Start a command in its own session, in ``cwd`` where given; it inherits this process's
    environment unless given. A ``tied`` one ends with this process, under its tether."""
    if tied:
        command = [sys.executable, "-I", __file__, str(_tie()), "--", *command]
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=stdout,
        stderr=stderr,
        close_fds=True,
        pass_fds=(_tie(),) if tied else (),
        start_new_session=True,
        env=None if environment is None else dict(environment),
        cwd=cwd,
    )
    return RunningIsolation(process=process, process_group=process.pid)


@functools.cache
def _tie() -> int:
    """The read end of this process's tie, a pipe its tethers hold; its write end, which no child
    inherits, is open until this process ends, however it ends."""
    read, _ = os.pipe()
    return read


def _tethered(tie: int, command: Sequence[str]) -> NoReturn:
    """Run ``command`` and end as it ends; but once ``tie`` ends, its starter gone, stop it and
    kill this session: what is left of it then has no one to stop it."""
    program = subprocess.Popen(command)
    for each in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(each, lambda number, _: program.send_signal(number))

    def untied() -> bool:
        # The starter never writes: the tie is readable only once it has ended.
        return bool(select.select([tie], [], [], 0)[0])

    def watch() -> None:
        select.select([tie], [], [])
        program.terminate()
        time.sleep(GRACE_SECONDS)
        os.killpg(0, signal.SIGKILL)

    threading.Thread(target=watch, daemon=True).start()
    code = program.wait()
    if untied():
        os.killpg(0, signal.SIGKILL)
    if code < 0:
        # Ended by a signal, as its program was, for its starter to read the same.
        signal.signal(-code, signal.SIG_DFL)
        os.kill(os.getpid(), -code)
    sys.exit(code)


def stop_process(running: RunningIsolation) -> None:
    try:
        if running.process.poll() is None:
            running.process.terminate()
            try:
                running.process.wait(timeout=GRACE_SECONDS)
            except subprocess.TimeoutExpired:
                running.process.kill()
                running.process.wait(timeout=GRACE_SECONDS)
    finally:
        try:
            group, running.process_group = running.process_group, None
            if group is not None:
                try:
                    os.killpg(group, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        finally:
            try:
                if running.protocol is not None:
                    running.protocol.close()
                    running.protocol = None
            finally:
                cleanup, running.on_stop = running.on_stop, None
                if cleanup is not None:
                    try:
                        if running.request_stop is not None:
                            running.request_stop()
                    finally:
                        cleanup()


if __name__ == "__main__":
    tie, separator, *command = sys.argv[1:]
    assert separator == "--"
    _tethered(int(tie), command)
