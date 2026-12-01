"""JSON shim: msgspec-backed JSON with the standard library's output.

A single import surface for every site in the runtime that used to call
``import json``. Exposes ``loads``, ``dumps``, ``dumps_bytes``,
``dumps_canonical``, and :class:`JSONDecodeError` so call sites can do
``from runtime._json import json as _json`` and behave like stdlib while the
hot paths use the faster msgspec backend.

Backend selection
-----------------

The backend is **msgspec**, a base dependency, which decodes and encodes
faster than the standard library. This is a code-level choice, not an ambient
shell override; if msgspec is unavailable the import fails loudly.

Byte stability
--------------

The output is the standard library's. msgspec is intentionally *not* used for
sorted output: all ``sort_keys=True`` encodes and ``dumps_canonical`` calls use
the standard library, so fingerprints, evidence hashes and persisted canonical
bytes are its bytes. Unsorted ``dumps_bytes`` uses msgspec where its bytes are
the standard library's, and the standard library where they would differ.
"""

from __future__ import annotations

import json as _stdlib_json
import math
from json import JSONDecodeError
from typing import Any, Callable

import msgspec
import msgspec.json as _msgspec_json

__all__ = [
    "JSONDecodeError",
    "backend_name",
    "dumps",
    "dumps_bytes",
    "dumps_canonical",
    "loads",
]

_BACKEND = "msgspec"


def _stdlib_type_error(obj: object) -> TypeError:
    return TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _reject_stdlib_incompatible(obj: object) -> None:
    raise _stdlib_type_error(obj)


_MSGSPEC_ENCODER = _msgspec_json.Encoder(enc_hook=_reject_stdlib_incompatible)


def backend_name() -> str:
    """Return the active JSON backend name (always ``'msgspec'``)."""
    return _BACKEND


def _decode_error_doc(s: str | bytes | bytearray | memoryview) -> str:
    if isinstance(s, str):
        return s
    if isinstance(s, memoryview):
        s = s.tobytes()
    return bytes(s).decode("utf-8", errors="replace")


def loads(s: str | bytes | bytearray | memoryview) -> Any:
    try:
        return _msgspec_json.decode(s)
    except msgspec.DecodeError as exc:
        raise JSONDecodeError(str(exc), _decode_error_doc(s), 0) from exc


def dumps(
    obj: Any,
    *,
    sort_keys: bool = False,
    indent: int | None = None,
    separators: tuple[str, str] | None = None,
    default: Callable[[Any], Any] | None = None,
    ensure_ascii: bool = True,
) -> str:
    """Serialise ``obj`` to a JSON ``str`` with stdlib-compatible output."""
    kwargs: dict[str, Any] = {
        "sort_keys": sort_keys,
        "ensure_ascii": ensure_ascii,
        "allow_nan": False,
    }
    if indent is not None:
        kwargs["indent"] = indent
    if separators is not None:
        kwargs["separators"] = separators
    if default is not None:
        kwargs["default"] = default
    return _stdlib_json.dumps(obj, **kwargs)


def dumps_bytes(
    obj: Any,
    *,
    sort_keys: bool = False,
    default: Callable[[Any], Any] | None = None,
) -> bytes:
    """Serialise ``obj`` to compact UTF-8 JSON bytes.

    ``sort_keys=True`` is deliberately stdlib-only for byte stability.
    ``sort_keys=False`` takes the msgspec bytes-out path.
    """
    if not sort_keys and default is None:
        if _validate_msgspec_fast_value(obj):
            return _MSGSPEC_ENCODER.encode(obj)
    kwargs: dict[str, Any] = {
        "sort_keys": sort_keys,
        "separators": (",", ":"),
        "ensure_ascii": False,
        "allow_nan": False,
    }
    if default is not None:
        kwargs["default"] = default
    return _stdlib_json.dumps(obj, **kwargs).encode("utf-8")


def _validate_msgspec_fast_value(obj: object) -> bool:
    """Reject shapes where msgspec JSON would diverge from stdlib ``json``."""
    stack = [obj]
    fast_safe = True
    while stack:
        item = stack.pop()
        if item is None or isinstance(item, (str, bool, int)):
            continue
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ValueError("Out of range float values are not JSON compliant")
            fast_safe = False
            continue
        if isinstance(item, (list, tuple)):
            stack.extend(item)
            continue
        if isinstance(item, dict):
            for key, value in item.items():
                if not _validate_msgspec_fast_key(key):
                    fast_safe = False
                stack.append(value)
            continue
        raise _stdlib_type_error(item)
    return fast_safe


def _validate_msgspec_fast_key(key: object) -> bool:
    if isinstance(key, str):
        return True
    if isinstance(key, bool) or key is None:
        raise TypeError("msgspec fast JSON path requires str, int, or finite float keys")
    if isinstance(key, int):
        return True
    if isinstance(key, float):
        if math.isfinite(key):
            return False
        raise ValueError("Out of range float keys are not JSON compliant")
    raise TypeError(f"keys must be str, int, float, bool or None, not {type(key).__name__}")


def dumps_canonical(
    obj: Any,
    *,
    ensure_ascii: bool = True,
    default: Callable[[Any], Any] | None = None,
) -> str:
    """Canonical-form JSON: sorted keys, compact separators."""
    kwargs: dict[str, Any] = {
        "sort_keys": True,
        "separators": (",", ":"),
        "ensure_ascii": ensure_ascii,
        "allow_nan": False,
    }
    if default is not None:
        kwargs["default"] = default
    return _stdlib_json.dumps(obj, **kwargs)
