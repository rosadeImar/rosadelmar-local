"""A person's login kept from us by its shape, at the one door out of their computer
(``rosa_local.host``).

Every program's tokens have a shape (``adapter.Login.shapes``), and what leaves the computer of a
session is masked by every program's, since a computer may hold both logins and either lab may
print the other's: each match is written as ``*`` to its length, so that a file's offsets at our end
stay the computer's, and each is a line of ``MASKED`` in the session's folder, which comes up,
naming where it was, the program whose shape it was and its length, never what it was. Our code
never reads a token. A token deliberately encoded passes; the threat is a lab that prints or
commits its login by accident.

Every shape matches a run of ``CHARS`` alone. So a stream sent in pieces holds back its
trailing run (``held``), at most ``TOKEN_MOST`` bytes of it, and a token that a piece would cut goes
whole in a later one. Two cases are left: a token inside a run longer than ``TOKEN_MOST`` that the
cut at its last ``TOKEN_MOST`` falls within, and one a piece sent as the files stand still (a rest,
an end) cuts while something still writes it.
"""

from __future__ import annotations

import itertools
import re
import time
from collections.abc import Iterable
from pathlib import Path

from rosa_local import adapter
from runtime._json import json

# The line each mask leaves in the session's folder.
MASKED = "masked.jsonl"
# The characters every shape is made of, and the most of a trailing run a piece holds back: a token
# is shorter (a ChatGPT login's JWTs are about 1,660 characters).
CHARS = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
TOKEN_MOST = 4096


def shapes() -> tuple[tuple[str, re.Pattern[bytes]], ...]:
    """Each program's shapes, by the program's command."""
    return tuple(
        (program.command, re.compile(shape.encode()))
        for program in adapter.programs()
        if program.login is not None
        for shape in program.login.shapes
    )


def held(data: bytes) -> int:
    """How many of ``data``'s last bytes a piece holds back: its trailing run, at most
    ``TOKEN_MOST``, read from its end alone."""
    tail = data[-TOKEN_MOST:]
    return len(tail) - len(tail.rstrip(CHARS))


def masked(data: bytes, found: tuple[tuple[str, re.Pattern[bytes]], ...]) -> bytes:
    """``data`` as a mask by the shapes ``found`` writes it, logging nothing: as our end checks
    what it sent, and a computer what it sent, against a copy a mask wrote."""
    for _, shape in found:
        data = shape.sub(lambda match: b"*" * len(match.group()), data)
    return data


class Mask:
    """The masks of one session, logged in its ``folder``."""

    def __init__(self, folder: Path) -> None:
        self.log = folder / MASKED
        self.shapes = shapes()

    def bytes(self, data: bytes, where: str) -> bytes:
        """``data`` with each match of a shape written as ``*`` to its length, each logged."""
        for program, shape in self.shapes:
            data = shape.sub(lambda found: self._masked(found, where, program), data)
        return data

    def holds(self, chunks: Iterable[bytes], where: str) -> bool:
        """Whether a stream, in ``chunks``, holds a match of a shape, each logged as a mask is: a
        token two chunks cut is found whole, since each holds back its trailing run for the next."""
        found, carried = False, b""
        for chunk in itertools.chain(chunks, (None,)):
            data = carried + (chunk or b"")
            keep = 0 if chunk is None else held(data)
            for program, shape in self.shapes:
                for match in shape.finditer(data[: len(data) - keep]):
                    self._masked(match, where, program)
                    found = True
            carried = data[len(data) - keep :]
        return found

    def text(self, text: str, where: str) -> str:
        """``text`` masked as its UTF-8 is, a mask keeping each character of it, which is ASCII."""
        return self.bytes(text.encode(), where).decode()

    def _masked(self, found: re.Match[bytes], where: str, program: str) -> bytes:
        line = {"at": time.time(), "where": where, "shape": program, "length": len(found.group())}
        with self.log.open("a") as file:
            file.write(json.dumps(line) + "\n")
        return b"*" * len(found.group())


__all__ = ["CHARS", "MASKED", "Mask", "TOKEN_MOST", "held", "masked", "shapes"]
