"""The models we price and run, one file each, `config/models/<state>/<provider>/<model>.toml`; this
module is the folder's one reader, standard library only.

The state is the folder, and moving a file (`git mv`) is a model's whole lifecycle:

- `labs/`: on the start form, run by its provider's session program. Each file is a verbatim copy of
  models.dev's (https://github.com/sst/models.dev), its first line the commit and path it was
  copied from.
- `priced/`: priced but never started: the models offered tasks' gradings call, copied the same
  way, and every model an earlier run names and no run starts, frozen at the prices they were read
  at.

A file says a model's efforts (`capabilities.reasoning.effort`) and its cost table (`[cost]`),
which our end's pricing interprets. `default.toml` names the team's default model and effort."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rosa_local import config

LABS = "labs"
PRICED = "priced"


@dataclass(frozen=True)
class Model:
    name: str
    provider: str
    state: str
    efforts: tuple[str, ...]
    cost: Mapping[str, Any]


def _read(path: Path) -> Model:
    document = tomllib.loads(path.read_text(encoding="utf-8"))
    reasoning = document.get("capabilities", {}).get("reasoning", {})
    return Model(
        name=path.stem,
        provider=path.parent.name,
        state=path.parent.parent.name,
        efforts=tuple(reasoning.get("effort", ())),
        cost=document["cost"],
    )


_FOLDER = config("models")
MODELS: Mapping[str, Model] = {
    model.name: model for model in map(_read, sorted(_FOLDER.glob("*/*/*.toml")))
}
_DEFAULT = tomllib.loads((_FOLDER / "default.toml").read_text(encoding="utf-8"))
DEFAULT_MODEL: str = _DEFAULT["model"]
DEFAULT_EFFORT: str = _DEFAULT["effort"]
