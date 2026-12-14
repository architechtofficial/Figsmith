"""Keep the generated skills current, and record which version produced each screen.

The design data lives in the selected design-system pack (`FIGSMITH_DS`,
see `core/paths.py`): `components/ contract/ layout/ patterns/ tokens/
skills/`. The agent does not read those folders directly; it
reads *skills* generated from them (`tools/build_skills.py`) plus the
hand-written ones. This module is the glue between the two:

* **`describe()`** returns the commit that last touched the design data. Every
  run records it. The answer to "were the skills current" is not trusting a
  sync but reading what the run itself reported: an old version shows up on
  screen instead of being assumed away, and a screen generated last month can
  be traced back to the design system it was generated with.
* **`ensure_fresh()`** checks whether the generated skills on disk come from
  the same version as the design data, and regenerates them if not. The
  yardstick is the commit — plus a trace of any uncommitted change. A command
  that has to be run by hand is not a sync: it works for a week, then screens
  are generated against a design system nobody has looked at for a month and
  nothing on the page says so.

The module only reads from git. It never runs a git command that writes
(`fetch`, `reset --hard`, `checkout`): the design data sits next to the code in
the same repository, so such a command would reset the repository itself and
delete every piece of uncommitted work.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
import uuid
from typing import Callable

from core import paths

ROOT = paths.ROOT
# Git commands run inside the pack, with paths relative to it: a pack can live
# in this repository, in a repository of its own, or in no repository at all.
DS_ROOT = paths.DS_ROOT

# The design data folders — both the version and the change trace come from
# looking at these alone. A commit in platform code does not require
# regenerating the skills; a line in the design data does.
EXPECTED = ("tokens", "layout", "components", "patterns", "contract")
DATA_PATHS = (*EXPECTED, "skills")

SKILLS_DIR = paths.SKILLS

# Which design version the generation was made with. It sits next to the
# generated skills, because the two either exist together or not at all.
MARKER = SKILLS_DIR / ".build-state"

# `prepare()` refreshes, the engine reports: so there are not two git calls
# for the same fact.
last: dict = {}

# `ensure_fresh` is called at the start of every run and runs are concurrent:
# two generations used to write into the same folder at the same time and
# delete half of each other's files.
_LOCK = threading.Lock()

# Whether some work is going on that should postpone regeneration. The studio
# ties this to its own run counter (`studio/backend/runs.py`): the files under an
# agent's feet must not change while it reads the skills. Tools (the build
# command) have no such work.
busy: Callable[[], bool] = lambda: False


def _git(*command: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ("git", *command), cwd=DS_ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120
    )


def linked() -> bool:
    """Whether the design-system pack sits in a git checkout at all."""
    try:
        return _git("rev-parse", "--is-inside-work-tree").stdout.strip() == "true"
    except OSError:
        return False


def _dirty() -> str:
    """A short trace of uncommitted design changes, or empty if there are none.

    The version alone is not enough: the data sits next to the code, and a rule
    line can be tried before it is committed. Then the generated skills are
    stale but the commit looks the same.

    The trace comes from content: `git status` only gave the file name, so a
    second edit of the same file left the same trace and the skills stayed at
    the first edit. The diff against `HEAD` also covers staged changes; the
    contents of untracked files are added separately.
    """
    trace = hashlib.sha1()
    trace.update(_git("diff", "HEAD", "--no-ext-diff", "--binary", "--",
                   *DATA_PATHS).stdout.encode())
    untracked = _git("ls-files", "--others", "--exclude-standard", "-z", "--",
                   *DATA_PATHS).stdout.split("\0")
    for name in sorted(filter(None, untracked)):
        trace.update(name.encode())
        try:
            trace.update((DS_ROOT / name).read_bytes())
        except OSError:
            pass
    if trace.digest() == hashlib.sha1().digest():
        return ""
    return trace.hexdigest()[:8]


def describe() -> dict:
    """What is on disk: where it came from and which commit it is.

    Returned for every run, whether or not a repository is involved — a local
    folder says so, so "no repo" is a stated fact rather than a silence.
    """
    if not linked():
        # A container image has no `.git` (the sources arrive with COPY). The
        # version comes from a build arg: whichever commit the image was built
        # from, the screen traces back to it. The same variable is read at build
        # time and at run time, so the marker key comes out the same on both
        # sides and no regeneration is needed at run time.
        if version := os.environ.get("FIGSMITH_DS_VERSION", "").strip():
            return {
                "source": "image",
                "version": version,
                "date": os.environ.get("FIGSMITH_DS_DATE", "").strip() or None,
            }
        # A pack outside git: the version is whatever its manifest says, and
        # the change trace is its content, so editing a doc still rebuilds.
        return {"source": "local", "version": _manifest_version(), "date": None,
                "dirty": _content_trace()}
    log = _git("log", "-1", "--format=%h\x1f%ad\x1f%s", "--date=short",
               "--", *DATA_PATHS)
    remote = _git("remote", "get-url", "origin")
    if log.returncode != 0 or not log.stdout.strip():
        return {"source": "repo", "version": None, "date": None}
    commit, date, subject = (log.stdout.strip().split("\x1f") + ["", "", ""])[:3]
    state = {
        "source": remote.stdout.strip() or "repo",
        "version": commit,
        "date": date,
        "message": subject,
    }
    if dirty := _dirty():
        # Let the record itself say so: this screen was generated with an
        # uncommitted design change. Otherwise the version looks right and the
        # screen is not.
        state["dirty"] = dirty
    return state


def _manifest_version() -> str | None:
    try:
        manifest = json.loads(paths.MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    return str(manifest.get("version") or "").strip() or None


def _content_trace() -> str:
    """Short hash of the pack's data files: names and contents."""
    trace = hashlib.sha1()
    for name in (*DATA_PATHS, paths.MANIFEST.name):
        base = DS_ROOT / name
        files = ([base] if base.is_file()
                 else sorted(f for f in base.rglob("*") if f.is_file()) if base.is_dir() else [])
        for path in files:
            trace.update(str(path.relative_to(DS_ROOT)).encode())
            try:
                trace.update(path.read_bytes())
            except OSError:
                pass
    return trace.hexdigest()[:8]


def _remember(state: dict) -> dict:
    global last
    last = state
    return state


def _key(state: dict) -> str:
    return f"{state.get('version') or 'local'}:{state.get('dirty', '')}"


def _warn(message: str) -> None:
    print(f"[skills_repo] warning: {message}", file=sys.stderr)


def _writable() -> bool:
    """Whether the skills can be regenerated in place.

    `rebuild()` removes the old tree first; in a folder that cannot be written
    that would leave half-deleted skills. So it is checked BEFORE deleting. In a
    read-only image, `core/skills` stays as generated at build time and is used
    as it is at run time.
    """
    target = SKILLS_DIR
    while not target.exists() and target != target.parent:
        target = target.parent
    return os.access(target, os.W_OK | os.X_OK)


def _describe_safe() -> tuple[dict, str | None]:
    """`describe()`, plus the reason if it could not be read: `git` is not on PATH or hung."""
    try:
        return describe(), None
    except (OSError, subprocess.SubprocessError) as error:
        message = f"could not read the design version: {type(error).__name__}: {error}"
        return {"source": "local", "version": None, "date": None, "error": message}, message


def status() -> dict:
    """The version on disk and whether the skills are current with it — without generating.

    Every page load of the studio (`/engines`) asks this. It used to call
    `ensure_fresh`: a page load could delete and regenerate the skills folder
    while a run was going on.
    """
    state, error = _describe_safe()
    if error:
        return state
    try:
        built = MARKER.read_text(encoding="utf-8").strip()
    except OSError:
        built = ""
    if built != _key(state):
        return {**state, "status": "out of date — will be regenerated on the next run"}
    # If something happened for that version in this process (first
    # generation, regenerated), say so; otherwise the marker is enough.
    same = last if last and _key(last) == built else {}
    return {**state, "status": same.get("status") or "already current"}


def ensure_fresh(force: bool = False, strict: bool = False) -> dict:
    """Rebuild the skills when the design data on disk has moved past them.

    See `_ensure_fresh`. One generation at a time: runs start concurrently.
    """
    with _LOCK:
        return _ensure_fresh(force, strict)


def _ensure_fresh(force: bool, strict: bool) -> dict:
    """Rebuild the skills when the design data on disk has moved past them.

    Returns `describe()` plus what happened, so a caller can report it without
    a second call.

    `strict=False` (run time: `/engines`, `screen.prepare`) never raises: if
    generation fails or the folder is read-only it prints a warning, carries on
    with the existing skills and reports the situation in the `status`/`error`
    fields. A skill generation failure must not stop screen generation from
    starting at all. `strict=True` (the build command: `tools/prepare_skills.py`)
    raises — so an image does not come out silently green with broken data.
    """
    if strict:
        state, error = describe(), None
    else:
        state, error = _describe_safe()
    key = _key(state)
    try:
        built = MARKER.read_text(encoding="utf-8").strip()
    except OSError:
        built = ""

    if built == key and not force and SKILLS_DIR.is_dir():
        return _remember({**state, "status": "already current"})
    if error and not force and SKILLS_DIR.is_dir():
        # If the version cannot be read, whether the skills are stale is
        # unknown too; carry on with what exists instead of regenerating on
        # every run, and say so.
        _warn(error)
        return _remember({**state, "status": "version unreadable — continuing with existing skills"})
    if not strict and busy():
        return _remember({**state, "status": "regeneration postponed — a run is in progress"})

    if not _writable():
        message = f"{SKILLS_DIR} is not writable (read-only) — continuing with existing skills"
        if strict:
            raise RuntimeError(message)
        _warn(message)
        return _remember({**state, "status": "could not regenerate — read-only",
                          "error": message})

    try:
        rebuild()
    except Exception as failure:  # noqa: BLE001 — nothing may bring a run down
        if strict:
            raise
        _warn(f"skill generation failed, continuing with existing skills: {failure}")
        return _remember({**state, "status": "could not regenerate", "error": str(failure)})
    try:
        # The marker goes last: if placement is cut short, the next call
        # regenerates.
        MARKER.parent.mkdir(parents=True, exist_ok=True)
        MARKER.write_text(key + "\n", encoding="utf-8")
    except OSError:
        # If the marker cannot be written the generation is still right; the
        # next run just regenerates needlessly. Not worth failing the run.
        pass
    outcome = "regenerated" if built else "first generation"
    # Only a git pack can be "uncommitted"; elsewhere the trace is just content.
    if state.get("dirty") and state.get("source") != "local":
        outcome += " — with an uncommitted design change"
    return _remember({**state, "status": outcome})


def rebuild() -> None:
    """Generate the skills into a temporary folder, then swap them in when done.

    This used to `rmtree` and rewrite `core/skills` directly: a generation cut
    short took the old skills with it (while the message said "continuing with
    existing skills", the existing ones had been deleted), and an agent reading
    the folder during generation saw a half-built tree. Now generation happens
    in a sibling `skills.new-<random>/`; on error that is deleted and
    `core/skills` is left untouched.

    Placement is file by file (`_place`), not by renaming the folder: between
    two `rename`s `core/skills` briefly did not exist, and on Windows a folder
    with an open file inside cannot be renamed.
    """
    if not (paths.WRITTEN_SKILLS.is_dir() or any((DS_ROOT / name).is_dir() for name in EXPECTED)):
        return  # no data to generate from: keep what is there
    new = SKILLS_DIR.with_name(f"{SKILLS_DIR.name}.new-{uuid.uuid4().hex[:8]}")
    try:
        _generate(new)
        _place(new, SKILLS_DIR)
    finally:
        shutil.rmtree(new, ignore_errors=True)


def _retry(action: Callable[[], object], attempts: int = 5) -> None:
    """On Windows a file another process holds open raises `PermissionError`."""
    for index in range(attempts):
        try:
            action()
            return
        except PermissionError:
            if index == attempts - 1:
                raise
            time.sleep(0.1 * (index + 1))


def _place(new: pathlib.Path, target: pathlib.Path) -> None:
    """Move the `new` tree into `target`; each file with `os.replace`, in place.

    A reader sees either the old or the new file at every moment, never its
    absence. Files that are no longer generated are deleted at the end. The
    marker file is not among them: the caller writes it last.
    """
    target.mkdir(parents=True, exist_ok=True)
    incoming: set[pathlib.Path] = set()
    for source in sorted(new.rglob("*")):
        relative = source.relative_to(new)
        incoming.add(relative)
        place = target / relative
        if source.is_dir():
            if place.exists() and not place.is_dir():
                place.unlink()
            place.mkdir(exist_ok=True)
            continue
        if place.is_dir():
            shutil.rmtree(place)
        _retry(lambda: os.replace(source, place))
    for old in sorted(target.rglob("*"), reverse=True):  # deepest first
        relative = old.relative_to(target)
        if relative in incoming or old == MARKER:
            continue
        if old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
        else:
            _retry(old.unlink)


def _generate(target: pathlib.Path) -> None:
    """Copy the written skills, then regenerate the derived ones — in that order.

    The design data holds two kinds of content and neither replaces the other:

    * `components/ layout/ patterns/ tokens/ contract/` — the design system
      itself. Skills are *derived* from it (`tools/build_skills.py`); editing
      the derived output by hand is lost on the next generation.
    * `skills/` — hand-written skills, such as the non-negotiable rules. They
      are copied as they are.

    The order matters and used to be the other way round, which lost data. A
    hand-written skill is copied with `rmtree` + `copytree`, so it replaces the
    whole folder — and `design-system-core` has a `references/` folder that
    the hand-written data does not carry, because it is generated from the
    design contract. Copying afterwards deleted those references every time;
    the agent's only access to the token values vanished and nothing said so.
    Generating after the copy puts them back in the same run.
    """
    target.mkdir(parents=True)
    written = paths.WRITTEN_SKILLS
    if written.is_dir():
        for skill in written.iterdir():
            if not (skill / "SKILL.md").exists():
                continue
            shutil.copytree(skill, target / skill.name,
                            ignore=shutil.ignore_patterns(".DS_Store"))

    if any((DS_ROOT / name).is_dir() for name in EXPECTED):
        result = subprocess.run(
            [sys.executable, "-m", "tools.build_skills", "--output", str(target.resolve())],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        )
        if result.returncode != 0:
            # Raise so the marker is not written: if a failed generation were
            # counted as "current", the broken skills would not be retried on
            # the next run.
            tail = "\n".join(result.stderr.strip().splitlines()[-6:])
            raise RuntimeError(
                f"tools/build_skills.py exited with code {result.returncode}:\n{tail}"
            )


def summary(state: dict) -> str:
    """One line for a log or a header."""
    if not state.get("version"):
        return f"skill source: {state.get('source', 'local')}"
    date = f" ({state['date']})" if state.get("date") else ""
    return (
        f"skill source: {state['source']} · {state['version']}{date} "
        f"· {state.get('status', '')}"
    )


def headline(state: dict) -> str:
    """The one line the build log shows: where from, which version."""
    if not state.get("version"):
        return "local folder — not linked to a repository"
    remote = state.get("source", "")
    if remote == "image":
        date = f" ({state['date']})" if state.get("date") else ""
        return f"image · {state['version']}{date}"
    short = remote.replace("https://github.com/", "").removesuffix(".git")
    line = f"{short} · {state['version']}"
    if state.get("dirty"):
        line += " + uncommitted changes"
    return line
