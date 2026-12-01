"""The environment trusted Git runs in (`ENVIRONMENT`), on a lab's clone and on research's island
repositories alike."""

from __future__ import annotations

import os

# Trusted Git runs with no system or global config and no prompt.
ENVIRONMENT = {
    "PATH": "/usr/bin:/bin",
    "LC_ALL": "C",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_OPTIONAL_LOCKS": "0",
}


__all__ = ["ENVIRONMENT"]
