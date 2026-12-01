"""What both ends of a session's frames share, our end's session and the computer's
(``rosa_local.host``): the carriage of frames between them (``Frames``), how a frame carries bytes
(``encoded``, ``decoded``), and which of a session's files come up from the computer (``up_files``:
those of its folder that ``comes_up`` names, and its lab's reflogs)."""

from __future__ import annotations

import base64
import os
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path
from typing import Any, Protocol

from rosa_local import adapter, mask
from rosa_local.session_program import ROOMS, SCOPE, SENT, Session, program_of

# The texts our side sends a session, which our end writes and the computer never sends back.
OURS = ("prompt.txt", "charter.txt", "task-brief.txt", "instructions.txt")
# What an end took of a session's folder before its ``open`` said which it takes (``up``) beside its
# program's inputs and what its seal keeps of its home: its program's stream and errors, its
# retries, its rooms and what they used, its command, and each message sent after the first, which
# our end checks is one it sent. A host sends that end no other, since its boundary refuses one it
# does not know and ends the session.
BEFORE_UP = (
    "events.jsonl",
    "stderr.log",
    "lab-retries.jsonl",
    ROOMS,
    "lab-resources.json",
    "command.json",
    SENT,
)
# What comes up of it to our end: those, its lab's reads of its groupmates' files, as our end's
# trace reads them, of a walled lab alone, its room's holder as the turn runs, which our end reads
# the room's memory by, and what its computer masked (`rosa_local.mask`).
UP = (*BEFORE_UP, "tmp/peer-reads.jsonl", SCOPE, mask.MASKED)


class Frames(Protocol):
    """One carriage of frames between our end and a computer, each frame a JSON document."""

    @property
    def there(self) -> bool:
        """Whether the computer is connected now, as the relay last said to our end."""

    async def send(self, frame: Mapping[str, Any]) -> None: ...

    async def receive(self) -> dict[str, Any]: ...

    async def close(self) -> None:
        """No more frames of the session: what it took is had (``rosa_local.relay``)."""


def encoded(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def decoded(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def comes_up(name: str, program: adapter.Adapter, up: Collection[str] = UP) -> bool:
    """Whether a file of a session's folder, by its path in it, comes up from the computer: a name
    of ``up``, the names of ``UP`` its end takes, or of its program's inputs, or what its seal keeps
    of its home, and never one of ``OURS``."""
    if name in OURS:
        return False
    return (
        name in up
        or name in program.inputs
        or any(
            name.startswith(entry) if entry.endswith("/") else name == entry
            for entry in program.kept
        )
    )


def lab_git(session: Session) -> Path | None:
    """The ``.git`` of a lab's folder, of which its reflogs come up (``reflog``), or None for a
    single-shot session."""
    return None if session.lab is None else (session.directory / "lab").resolve() / ".git"


def reflog(name: str) -> bool:
    """Whether a file of a lab's ``.git``, by its path in it, comes up from its computer: its
    ``HEAD``'s reflog and each branch's, which our end's trace, its run's repository and its archive
    read. The rest stays there: its commits reach the island's repository by its pushes."""
    return name == "logs/HEAD" or name.startswith("logs/refs/heads/")


def up_files(session: Session, root: Path, up: Collection[str] = UP) -> Iterator[tuple[str, Path]]:
    """The files of a session that come up from its computer, as an end holds them under its
    ``root``, each by its path under it: those of the session's folder that come up to an end that
    takes ``up`` (``comes_up``), and its lab's reflogs (``reflog``)."""
    program = program_of(session)
    directory = session.directory
    for path in _files(directory):
        if comes_up(path.relative_to(directory).as_posix(), program, up):
            yield path.relative_to(root).as_posix(), path
    git = lab_git(session)
    if git is not None and (git / "logs").is_dir():
        for path in _files(git / "logs"):
            if reflog(path.relative_to(git).as_posix()):
                yield path.relative_to(root).as_posix(), path


def _files(top: Path) -> Iterator[Path]:
    """The regular files under ``top``, no link followed."""
    for folder, _names, files in os.walk(top):
        for name in files:
            path = Path(folder) / name
            if not path.is_symlink() and path.is_file():
                yield path


__all__ = [
    "BEFORE_UP",
    "OURS",
    "UP",
    "Frames",
    "comes_up",
    "decoded",
    "encoded",
    "lab_git",
    "reflog",
    "up_files",
]
