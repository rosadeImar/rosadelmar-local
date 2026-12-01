"""Payload-agnostic JSON parser shim.

The runtime uses one JSON entry point for every wire and on-disk
encoding/decoding. ``runtime._json`` is the package; the public surface
lives in :mod:`runtime._json.json` (so callers write
``from runtime._json import json as _json`` or
``from runtime._json.json import loads, dumps, ...``).

The shim is implemented in a sibling module rather than directly on the
package so the ``import json`` migration is a one-line change at each
call site (``import json`` -> ``from runtime._json import json``),
keeping every ``json.dumps(...)`` / ``json.loads(...)`` call intact.
"""
