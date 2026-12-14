"""The screen library on disk: screens, folders, showcase and icon names.

Disk is the source of truth; what a run still in memory adds (its timeline) is
passed in by the caller as `live`, so this module does not depend on the run
queue. Every path built from a request goes through `out_path` or
`screen_folder`.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import threading
import time
import uuid

from core import fileio, paths, screen

OUT = paths.OUT
RUN_FILE = "run.json"

# The table of verified names in `icons.md`. The list is read from the
# document and no second copy is kept here: the two would drift apart within a
# week, and then the studio would suggest an icon the checks do not accept.
ICON_FILE = screen.SKILLS_DIR / "component-docs" / "references" / "icons.md"
_ICON_ROW = re.compile(r"^\| ([^|]+) \| (`[^|]+`) \|$", re.M)


def icon_list() -> list[dict]:
    """[{group, names[]}] — the list that fills the studio's icon picker."""
    try:
        text = ICON_FILE.read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for group, cell in _ICON_ROW.findall(text):
        names = re.findall(r"`([a-z][a-z0-9_]*)`", cell)
        if names and group.strip() not in ("Group", "Alan"):
            out.append({"group": group.strip(), "names": names})
    return out


SHOWCASE = paths.SHOWCASE


def showcase() -> dict:
    """Optional curation: which screens to show first, which to hide.

    `out/` accumulates everything ever generated, including two near-identical
    copies of one screen from when `slugify` changed. Ordering and hiding lets
    a demo be tidy without deleting work.
    """
    try:
        return json.loads(SHOWCASE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


# As in design tools: teams open their own folder, screens are spread across
# folders, and a folder can sit inside another. Like the canvas this is the
# studio's own state — "which screen is where" — so it is written here and not
# into `out/`. Screen folders stay flat on disk: the slug is the screen's
# identity on every path (preview, follow-up turn, download, versions) and
# moving it to a folder must not change it. Moving changes a record and does
# not touch the files.
FOLDERS = paths.FOLDERS
_FOLDER_LOCK = threading.Lock()
_FOLDER_NAME_MAX = 60


def read_folders() -> dict:
    try:
        data = json.loads(FOLDERS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    return {"folders": list(data.get("folders") or []),
            "placements": dict(data.get("placements") or {})}


def folder_path(layout: dict, folder_id: str | None) -> str:
    """"Team A / Campaigns" — which team's folder the screen sits in."""
    folders = {k["id"]: k for k in layout["folders"]}
    trail: list[str] = []
    while folder_id in folders and len(trail) < 40:
        trail.insert(0, folders[folder_id]["name"])
        folder_id = folders[folder_id].get("parent")
    return " / ".join(trail)


def _write_folders(data: dict) -> None:
    # To a temporary file first, then into place: a write cut short must not
    # wipe the whole layout.
    fileio.write_atomic(FOLDERS, json.dumps(data, ensure_ascii=False, indent=1))


def folder_action(payload: dict) -> tuple[dict, int]:
    """One endpoint, five jobs: create · rename · delete · move (screen) · move-folder.

    Deleting does not delete screens: what is inside the folder — screens and
    subfolders alike — moves up to the parent folder. In design tools deleting
    a project takes the files with it; here a screen's only record is itself,
    and a layout action costing someone their work is not a risk to take.
    """
    action = payload.get("action")
    with _FOLDER_LOCK:
        data = read_folders()
        folders = {k["id"]: k for k in data["folders"]}

        def take_name() -> str | None:
            name = " ".join(str(payload.get("name") or "").split())
            return name if 0 < len(name) <= _FOLDER_NAME_MAX else None

        def take_parent() -> tuple[str | None, bool]:
            parent = payload.get("parent") or None
            return parent, parent is None or parent in folders

        if action == "create":
            name = take_name()
            parent, valid = take_parent()
            if not name:
                return {"error": f"folder name must be 1–{_FOLDER_NAME_MAX} characters"}, 400
            if not valid:
                return {"error": "parent folder not found"}, 400
            created = {"id": "k" + uuid.uuid4().hex[:10], "name": name, "parent": parent,
                       "date": time.time()}
            data["folders"].append(created)
            _write_folders(data)
            return {"folder": created, **data}, 200

        fid = payload.get("id")
        if action in ("rename", "delete", "move-folder") and fid not in folders:
            return {"error": "no such folder"}, 404

        if action == "rename":
            name = take_name()
            if not name:
                return {"error": f"folder name must be 1–{_FOLDER_NAME_MAX} characters"}, 400
            folders[fid]["name"] = name
        elif action == "delete":
            parent = folders[fid].get("parent")
            for k in data["folders"]:
                if k.get("parent") == fid:
                    k["parent"] = parent
            data["placements"] = {slug: (parent if place == fid else place)
                                  for slug, place in data["placements"].items()}
            data["placements"] = {s: p for s, p in data["placements"].items() if p}
            data["folders"] = [k for k in data["folders"] if k["id"] != fid]
        elif action == "move-folder":
            parent, valid = take_parent()
            if not valid:
                return {"error": "parent folder not found"}, 400
            # Moving a folder under itself would turn the tree into a loop.
            step = parent
            while step:
                if step == fid:
                    return {"error": "a folder cannot be moved into itself"}, 400
                step = folders.get(step, {}).get("parent")
            folders[fid]["parent"] = parent
        elif action == "move":
            slug = str(payload.get("slug") or "")
            target_id = payload.get("folder") or None
            folder = (OUT / slug).resolve()
            if not slug or OUT.resolve() not in folder.parents or not folder.is_dir():
                return {"error": "screen not found"}, 404
            if target_id is not None and target_id not in folders:
                return {"error": "no such folder"}, 404
            if target_id:
                data["placements"][slug] = target_id
            else:
                data["placements"].pop(slug, None)
        else:
            return {"error": "unknown action"}, 400

        _write_folders(data)
        return data, 200


def out_entries() -> list[pathlib.Path]:
    """Everything under `out/`; nothing if the folder does not exist yet.

    Startup creates it, but if someone deletes it by hand the gallery should
    not return 500.
    """
    try:
        return list(OUT.iterdir())
    except FileNotFoundError:
        return []


def screen_record(folder: pathlib.Path, live: dict[str, tuple[str, dict]],
                  placements: dict) -> dict | None:
    """The gallery record of one screen; None if it has no page.

    The gallery applies this to every folder, `/screen` and `/download` only to
    the requested one.
    """
    # A folder without a page is a run that produced nothing. A page "below" a
    # file is ignored as well; asking "is it a folder" separately would be one
    # more call per folder.
    if not (folder / screen.PAGE_FILE).exists():
        return None
    note = {}
    try:
        note = json.loads((folder / RUN_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        pass  # produced before the studio started leaving notes
    key, run = live.get(folder.name, (None, None))
    version, versions, hidden = screen.version_state(folder)
    return {
        "slug": folder.name,
        "title": note.get("request") or run and (run.get("display_prompt")
                 or run["prompt"]) or folder.name,
        # The sequence of what has been asked of this screen. The studio is a
        # chat now: whoever opens a screen should see the whole conversation,
        # not just its latest state. The record was already kept in
        # `run.json`, it just never reached the UI.
        "turns": note.get("turns") or ([note["request"]] if note.get("request") else []),
        "engine": note.get("engine") or (run and run["engine"]),
        "model": note.get("model") or (run and run.get("model")),
        "date": note.get("date") or (folder / screen.PAGE_FILE).stat().st_mtime,
        "summary": note.get("summary") or (run and run.get("summary")),
        # Only a run still in memory can have its timeline replayed.
        "run_id": key,
        # How many turns this screen has been through. The archive is the
        # record, so this survives a restart while `RUNS` does not.
        "version": version,
        "versions": versions,
        "hidden": hidden,
        "folder": placements.get(folder.name),
        "references": note.get("references") or [],
    }


def screens(live: dict[str, tuple[str, dict]]) -> list[dict]:
    """Every generated screen: disk is the source, memory adds replayability.

    Disk survives a restart, so it decides what exists. A run still in memory
    contributes only the one thing the folder cannot hold — its timeline.
    """
    curation = showcase()
    hidden = set(curation.get("hidden", []))
    order = {slug: index for index, slug in enumerate(curation.get("order", []))}
    placements = read_folders()["placements"]

    found = [record for folder in out_entries()
             if folder.name not in hidden
             and (record := screen_record(folder, live, placements)) is not None]
    found.sort(key=lambda s: (order.get(s["slug"], len(order)), -s["date"]))
    return found


def out_path(relative: str) -> pathlib.Path | None:
    """`relative` under `out/`, or None when it would land outside it.

    Every path built from a request goes through here: the path is normalised
    (symbolic links and `..` resolved) and must still start with `out/`.
    `out/` itself is not a file and is refused too.
    """
    base = os.path.realpath(OUT)
    full = os.path.realpath(os.path.join(base, relative))
    if not full.startswith(base + os.sep):
        return None
    return pathlib.Path(full)


def screen_folder(slug: str) -> pathlib.Path | None:
    """The folder of one screen, by its name — None if the name is not a
    direct folder name under `out/` or the screen is hidden in the showcase."""
    if not slug or slug in (".", "..") or pathlib.PurePath(slug).name != slug:
        return None
    if slug in set(showcase().get("hidden", [])):
        return None
    return out_path(slug)


def download_name(slug: str) -> str:
    """A file name for `Content-Disposition`: line breaks, quotes and path
    separators would end or bend the header, so only a safe set is kept
    (`screen/v2` → `screen_v2`)."""
    flat = slug.replace("\r\n", "").replace("\n", "").replace("\r", "")
    return re.sub(r"[^A-Za-z0-9._-]", "_", flat) or "screen"


def single_screen(slug: str, live: dict[str, tuple[str, dict]]) -> dict | None:
    """Only the requested screen's gallery record — for `/screen` and `/download`.

    Both asked about a single screen but answered by scanning the whole
    gallery and picking from it: more than twenty file-system calls per
    screen, seconds on a network share with a hundred screens. How long
    opening one screen took depended on the size of the gallery.

    The name must be a direct folder name under `out/`: the gallery lists only
    those, so a request with `../` or `screen/v2` would not have been found
    there either. A screen hidden in the showcase is not in the gallery and is
    not here either.
    """
    folder = screen_folder(slug)
    if folder is None:
        return None
    return screen_record(folder, live, read_folders()["placements"])

