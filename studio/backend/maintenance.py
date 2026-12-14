"""Startup chores: prepare the data root and put half-finished screens back."""

from __future__ import annotations

import json
import os
import pathlib
import time

from core import fileio, paths, screen
from studio.backend import library, logs, runs

OUT = paths.OUT


def prepare_data_root() -> None:
    """Prepare the places that will be written to, before startup.

    `out/` in every case: on a clean checkout it did not exist and the gallery
    returned 500. If a data root is given, the missing state files too. The
    folder layout starts empty and the ones in the repository are not copied:
    they carry the slugs of a local install's screens and would point at
    screens that do not exist on the new disk. The shell, on the other hand, is
    copied once from the image; it is the product's data, not those screens'.
    """
    OUT.mkdir(parents=True, exist_ok=True)
    if not paths.DATA:
        return
    empty = {library.FOLDERS: {"folders": [], "placements": {}}}
    for path, data in empty.items():
        if not path.exists():
            fileio.write_atomic(path, json.dumps(data, ensure_ascii=False, indent=1))


# How long since the last change before a half-finished screen is touched.
# During a deploy the old replica may still be writing into the same folder:
# a screen with an empty root is "a turn in progress" to it and "left
# half-done" to us. A folder that has not moved for fifteen minutes has no
# owner any more.
REPAIR_GRACE_S = 15 * 60


def _last_change(folder: pathlib.Path) -> float:
    """The newest modification time of the folder and the entries at its root.

    The folder's own time moves only when an entry is added or removed;
    writing to an existing file does not change it. The trace of a running turn
    is in the files at the root.
    """
    latest = folder.stat().st_mtime
    with os.scandir(folder) as entries:
        for entry in entries:
            try:
                latest = max(latest, entry.stat(follow_symlinks=False).st_mtime)
            except OSError:
                continue
    return latest


def repair_pass(candidates: list[pathlib.Path] | None = None
                ) -> dict[pathlib.Path, float]:
    """Put half-finished screens back; return the ones that cannot be touched yet.

    A follow-up turn has `prepare` archive the current screen and empty the
    root, and at the end of the turn `emit` either sees the new one or puts the
    old one back. If the process dies in between — a deploy, the memory limit
    — neither happens and the screen drops out of the gallery, while its files
    sit one folder down.

    The returned dict: folder skipped because it is too recent → how many
    seconds until it can be touched. The folder of a live run in this process
    is not counted at all; the run's own end tidies it.
    """
    now = time.time()
    live = runs.live_slugs()
    if candidates is None:
        candidates = library.out_entries()
    waiting: dict[pathlib.Path, float] = {}
    for folder in candidates:
        try:
            if (folder.name in live or not folder.is_dir()
                    or (folder / screen.PAGE_FILE).exists()
                    or not screen.versions(folder)):
                continue
            remaining = _last_change(folder) + REPAIR_GRACE_S - now
            if remaining > 0:
                waiting[folder] = remaining
                continue
            logs.log("repair", slug=folder.name, version=screen.restore(folder))
        except OSError as error:
            logs.log("repair.error", slug=folder.name,
                error=f"{type(error).__name__}: {error}")
    return waiting


def repair() -> None:
    """One scan at startup, then a second look at the deferred ones once their time is up.

    It runs in the background: if scanning hundreds of folders on a network
    share exceeded the startup probe's time, the container would enter a
    restart loop. The port is opened before this, so startup time does not
    depend on the number of screens. The second look covers only the skipped
    ones: another folder can only be left half-done by this process in its own
    run, and the end of that run tidies it already.
    """
    try:
        waiting = repair_pass()
        while waiting:
            time.sleep(min(waiting.values()) + 1)
            waiting = repair_pass(list(waiting))
    except Exception as error:  # a background thread must not die silently
        logs.log("repair.error", error=f"{type(error).__name__}: {error}")

