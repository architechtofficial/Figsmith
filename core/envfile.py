"""Read the project's `.env` into the environment — no extra dependency.

Settings (`LLM_API_KEY`, `FIGSMITH_DS`, …) are read from the environment,
and several modules read them at import time (`core/paths.py`, the engine's
model name). So entry points call `load()` first, before importing anything
from `core/`. A variable already set in the environment wins over the file:
a deployment's settings must not be overridden by a stray `.env`.
"""

from __future__ import annotations

import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load(path: pathlib.Path = ROOT / ".env") -> None:
    """`KEY=value` lines; `#` comments and blank lines are skipped."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        # Quotes are a common habit in .env files; they are not part of the value.
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)
