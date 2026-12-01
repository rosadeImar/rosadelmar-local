"""What a session left, read as it lies: a file, or its ``.zst``, and a JSONL file's records."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from compression import zstd

from runtime._json import json


def physical_evidence_path(path: Path) -> Path:
    return path if path.exists() else path.with_suffix(path.suffix + ".zst")


@contextmanager
def open_logical(path: Path):
    """A file's bytes as written, read from the file, or its ``.zst``, with no cache kept. A
    broken encoding raises zstd's own error, which each reader names."""
    path = physical_evidence_path(path)
    with zstd.open(path, "rb") if path.suffix == ".zst" else path.open("rb") as stream:
        yield stream


def jsonl_records(
    path: Path, *, offset: int = 0, end: int | None = None, complete_only: bool = False
) -> Iterator[dict[str, Any]]:
    """Keep complete records before a malformed or interrupted record, with byte locations. A
    broken encoding is a ValueError."""
    try:
        with open_logical(path) as stream:
            stream.seek(offset)
            while raw := stream.readline(-1 if end is None else max(0, end - stream.tell())):
                position = stream.tell()
                location = {"start": position - len(raw), "end": position}
                if complete_only and not raw.endswith(b"\n"):
                    break
                try:
                    document = json.loads(raw)
                    if not isinstance(document, dict):
                        raise ValueError("record is not an object")
                except (ValueError, UnicodeDecodeError) as exc:
                    yield {**location, "diagnostic": str(exc), "terminated": raw.endswith(b"\n")}
                else:
                    yield {**location, "document": document}
    except (zstd.ZstdError, EOFError) as exc:
        raise ValueError(f"encoded evidence is corrupt: {physical_evidence_path(path)}") from exc


def jsonl_gained(path: Path, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
    """The whole records a JSONL file holds past ``offset``, its bytes as written, and the offset
    after them, from which a reader that keeps it reads on; none, at ``offset``, for a file that is
    not there yet. A line that holds no object is passed over."""
    found = []
    try:
        for record in jsonl_records(path, offset=offset, complete_only=True):
            offset = record["end"]
            if "document" in record:
                found.append(record["document"])
    except FileNotFoundError:
        pass
    return found, offset
