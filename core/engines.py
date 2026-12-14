"""Which engines exist, and how to run one.

Every engine implements the same contract:

    async def generate(
        prompt: str, *, timeout: float, emit: events.Emit, parent: str | None = None
    ) -> int

and emits the `core/events.py` vocabulary. Nothing above this line — the studio
UI, the benchmark runner — knows which engine ran. That is what makes the
comparison fair and lets the picker in the UI be a one-line change.

`parent` is the slug of a screen being iterated on. It stays a slug rather than
a path or a session handle because the artifact on disk is the state: an engine
that crashed mid-session, a studio that restarted, or a different engine picked
for the second turn all still find the same folder and the same screen. Passing
a live session object instead would tie the follow-up to the process that
started it, and the product's whole shape is that the artifact outlives the run.

Engines are declared here rather than discovered, so an engine that is planned
but not written still appears in the interface as unavailable. Hiding it would
make the roadmap invisible; listing it as broken would be a lie.
"""

from __future__ import annotations

import importlib
import os
import pathlib
from dataclasses import dataclass
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Engine:
    id: str
    label: str
    note: str
    module: str
    path: pathlib.Path

    @property
    def available(self) -> bool:
        return (self.path / "generate.py").exists()

    def load(self) -> Any:
        """Import this engine's module: `engines.<id>.generate`.

        Every engine's entry point is called `generate.py`. Imported by bare
        name, `import_module("generate")` returned whichever one was imported
        first, for every engine after it: selecting the second engine silently
        ran the first again. As a package path each engine has a name only it
        can have.
        """
        return importlib.import_module(self.qualified)

    @property
    def qualified(self) -> str:
        return f"engines.{self.id.replace('-', '_')}.{self.module}"

    def models(self) -> list[dict]:
        """`[{id, label}]` this engine can be asked for, straight from itself.

        Each engine declares its own list next to its `MODEL` constant, so
        changing an engine's model is an edit in that engine alone. Today each
        declare a single model and the picker hides itself. An engine that
        cannot answer gets an empty list and the picker falls back to its default.
        """
        try:
            return self.load().models()
        except Exception:
            return []

    def default_model(self) -> str | None:
        """Which of them runs when nobody chooses.

        Read from the engine rather than assumed to be the first entry: the
        model pool can come back in the provider's own order and start with
        `auto`, so a picker that preselected the head of the list would quietly
        run something other than the engine's documented default.
        """
        try:
            return getattr(self.load(), "MODEL", None)
        except Exception:
            return None

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "note": self.note,
            "available": self.available,
        }


ENGINES: list[Engine] = [
    Engine(
        id="maf",
        label="Agent Framework",
        note="Microsoft Agent Framework · any OpenAI-compatible endpoint",
        module="generate",
        path=ROOT / "engines" / "maf",
    ),
    Engine(
        id="copilot",
        label="GitHub Copilot",
        note="your own Copilot subscription, through the Copilot CLI login",
        module="generate",
        path=ROOT / "engines" / "copilot",
    ),
]

# Which engines are enabled in an install: `FIGSMITH_ENGINES=maf`.
# An engine that is not written yet showing up as "not installed" is right for
# the roadmap, but not for an engine that was switched off: it would be a trap
# for it to stay selectable in the UI. So a filtered-out engine also leaves the
# list, and `get` does not know it at all.
_ALLOWED = {
    name.strip()
    for name in os.environ.get("FIGSMITH_ENGINES", "").split(",")
    if name.strip()
}
ACTIVE: list[Engine] = [
    engine for engine in ENGINES if not _ALLOWED or engine.id in _ALLOWED
]

BY_ID = {engine.id: engine for engine in ACTIVE}


def _default() -> str:
    """The engine a request runs on when it names none.

    `FIGSMITH_ENGINE` decides when set. Otherwise a model key in the settings
    means the person brought their own endpoint (`maf`); without one, the
    Copilot engine runs on the Copilot CLI login — so someone with a Copilot
    subscription needs no settings at all, only `copilot login`. A switched-off
    choice falls back to the first enabled engine: a request that names no
    engine must not get a 400.
    """
    wanted = os.environ.get("FIGSMITH_ENGINE", "").strip()
    if not wanted:
        wanted = "maf" if os.environ.get("LLM_API_KEY", "").strip() else "copilot"
    if wanted in BY_ID:
        return wanted
    return ACTIVE[0].id if ACTIVE else "maf"


DEFAULT = _default()


class EngineNotFound(KeyError):
    """A `KeyError`, because callers catch it; but `str()` has no quotes.

    The message goes straight to the UI in the 400 response, and `KeyError`'s
    own `str()` printed it in quotes.
    """

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else ""


def get(engine_id: str | None) -> Engine:
    engine = BY_ID.get(engine_id or DEFAULT)
    if engine is None:
        if any(e.id == engine_id for e in ENGINES):
            raise EngineNotFound(f"engine disabled in this install: {engine_id}")
        raise EngineNotFound(f"unknown engine: {engine_id}")
    if not engine.available:
        raise RuntimeError(f"{engine.label} is not installed yet")
    return engine


def listing() -> list[dict]:
    return [engine.as_dict() for engine in ACTIVE]
