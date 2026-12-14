"""Start the studio: `python -m studio` (http://127.0.0.1:8081).

In a container the environment supplies `FIGSMITH_HOST` / `FIGSMITH_PORT`
(listen address), `FIGSMITH_DATA` (root of everything written, see
`core/paths.py`), `FIGSMITH_ENGINES` (enabled engines, see `core/engines.py`)
and `FIGSMITH_MAX_CONCURRENT_RUNS` (how many runs execute at once, default 3).
With none of them set, local use works as before.
"""

from __future__ import annotations

import os
import threading

from core import engines as engine_registry
from core import paths
from core.screen import SKILLS_DIR
from studio.backend import logs, maintenance
from studio.backend.server import Handler, Server

OUT = paths.OUT
HOST = "127.0.0.1"
PORT = 8081


def main() -> None:
    host = os.environ.get("FIGSMITH_HOST") or HOST
    port = int(os.environ.get("FIGSMITH_PORT") or PORT)
    try:
        maintenance.prepare_data_root()
    except OSError as error:
        # Opening with an unwritable data root should fail here, not on the
        # first request: the error shows in the logs as one line, with its
        # cause.
        logs.log("startup.error", data=str(paths.DATA or OUT),
            error=f"{type(error).__name__}: {error}")
        raise SystemExit(1)
    server = Server((host, port), Handler)
    threading.Thread(target=maintenance.repair, name="repair", daemon=True).start()
    ready = [e["label"] for e in engine_registry.listing() if e["available"]]
    logs.log("startup", address=f"http://{host}:{port}", engines=ready,
        skills=str(SKILLS_DIR), output=str(OUT),
        data=str(paths.DATA) if paths.DATA else None)
    server.serve_forever()

