"""A person's login kept from us by its shape, at the one door out of their computer
(``rosa_local.host``).

A token has a shape (``SHAPES``), and what leaves the computer of a session is masked by every one,
whatever program runs there, since a computer holds its person's other logins and keys too, and any
lab may print one: each match is written as ``*`` to its length, so that a file's offsets at our end
stay the computer's, and each is a line of ``MASKED`` in the session's folder, which comes up,
naming where it was, whose shape it was and its length, never what it was. Our code never reads a
token. A token deliberately encoded passes, and so does one of no shape listed here; the threat is a
lab that prints or commits a login by accident.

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

from runtime._json import json

# The line each mask leaves in the session's folder.
MASKED = "masked.jsonl"
# The characters every shape is made of, and the most of a trailing run a piece holds back: a token
# is shorter (a ChatGPT login's JWTs are about 1,660 characters).
CHARS = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
TOKEN_MOST = 4096


# Where a word starts, for a shape whose fixed letters, `{}`, a longer word may end in (a branch
# `task-scheduler-for-jobs` holds `sk-`): after a character of no word, or after what a record
# writes in place of one, a line's end or a tab as JSON escapes it and a terminal's colour's end.
_WORD = r"(?:(?<![A-Za-z0-9_-]{0})|(?<=\\[nrtbf]{0})|(?<=[0-9;\[]m{0}))"
# The shapes, each with whose it is, its fixed letters, which come first so that Python's search
# stays fast, whether those may be the end of a longer word, and the rest: every program's login,
# and the keys of the providers and services a person's computer often holds, as each publishes its
# own. A JWT's header and claims are each JSON, whose base64url begins `eyJ`. A key of `sk-` has one
# run of 20 characters with no hyphen, which no name of words has; AWS's own printed example ends
# `EXAMPLE`.
_SHAPES = (
    ("jwt", "eyJ", True, r"[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    ("codex", r"rt\.1\.", False, r"[A-Za-z0-9_-]{150,}"),
    ("anthropic", "sk-ant-", False, r"[A-Za-z0-9_-]{20,}"),
    ("openai", "sk-", True, r"[A-Za-z0-9_-]*[A-Za-z0-9_]{20}[A-Za-z0-9_-]*"),
    ("google", "AIza", True, r"[A-Za-z0-9_-]{35}"),
    ("google", r"ya29\.", False, r"[A-Za-z0-9_-]{20,}"),
    ("github", "gh[pousr]_", False, r"[A-Za-z0-9]{36,}"),
    ("github", "github_pat_", False, r"[A-Za-z0-9_]{22,}"),
    ("aws", "A[KS]IA", True, r"(?![A-Z0-9]{9}EXAMPLE)[A-Z0-9]{16}(?![A-Za-z0-9_-])"),
    ("slack", "x(?:ox[abeoprs]|app)-", False, r"[A-Za-z0-9-]{20,}"),
    ("stripe", "[sr]k_(?:live|test)_", False, r"[A-Za-z0-9]{16,}"),
    ("npm", "npm_", False, r"[A-Za-z0-9]{36}"),
    ("huggingface", "hf_", False, r"[A-Za-z0-9]{30,}"),
    ("groq", "gsk_", False, r"[A-Za-z0-9]{40,}"),
    ("xai", "xai-", False, r"[A-Za-z0-9]{60,}"),
    ("rosadelmar", "rdm[a-z]_", False, r"[A-Za-z0-9_-]{40,}"),
)
SHAPES = tuple(
    (whose, re.compile(f"{start}{_WORD.format(start) if word else ''}{rest}".encode()))
    for whose, start, word, rest in _SHAPES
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
        self.shapes = SHAPES

    def bytes(self, data: bytes, where: str) -> bytes:
        """``data`` with each match of a shape written as ``*`` to its length, each logged."""
        for whose, shape in self.shapes:
            data = shape.sub(lambda found: self._masked(found, where, whose), data)
        return data

    def holds(self, chunks: Iterable[bytes], where: str) -> bool:
        """Whether a stream, in ``chunks``, holds a match of a shape, each logged as a mask is: a
        token two chunks cut is found whole, since each holds back its trailing run for the next."""
        found, carried = False, b""
        for chunk in itertools.chain(chunks, (None,)):
            data = carried + (chunk or b"")
            keep = 0 if chunk is None else held(data)
            for whose, shape in self.shapes:
                for match in shape.finditer(data[: len(data) - keep]):
                    self._masked(match, where, whose)
                    found = True
            carried = data[len(data) - keep :]
        return found

    def text(self, text: str, where: str) -> str:
        """``text`` masked as its UTF-8 is, a mask keeping each character of it, which is ASCII."""
        return self.bytes(text.encode(), where).decode()

    def _masked(self, found: re.Match[bytes], where: str, whose: str) -> bytes:
        line = {"at": time.time(), "where": where, "shape": whose, "length": len(found.group())}
        with self.log.open("a") as file:
            file.write(json.dumps(line) + "\n")
        return b"*" * len(found.group())


__all__ = ["CHARS", "MASKED", "SHAPES", "Mask", "TOKEN_MOST", "held", "masked"]
