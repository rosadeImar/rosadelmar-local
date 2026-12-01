"""The lab's computer: a lab's boundary, its turns and their room, the session programs that carry
them and the bridge to their tools. It imports nothing of research."""

import sys
from pathlib import Path


def config(name: str) -> Path:
    """The folder ``config/NAME`` of the tree rosa-local lies in: beside its source, as a checkout
    and a campaign's code snapshot hold it; inside a run's code, beside its packages; an installed
    release, whose packages are in its environment, holds the same tree around that environment."""
    here = Path(__file__).resolve()
    for root in (here.parents[2], here.parents[1], Path(sys.prefix).parent):
        if (root / "config" / name).is_dir():
            return root / "config" / name
    raise FileNotFoundError(
        f"config/{name} is beside neither rosa-local's source nor its environment"
    )
