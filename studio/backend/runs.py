"""Runs: the queue, starting and cancelling a run, and its event history.

A run's events stay in memory (`RUNS`) so a reconnecting browser can replay
the timeline; its artefact lives on disk under `out/`. The module-level
limits are read at call time, so tests and operators can change them.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import threading
import time
import uuid

from core import engines as engine_registry
from core import events, fileio, paths, screen, skills_repo
from studio.backend import library, logs

OUT = paths.OUT
# The note a finished run leaves next to its screen; the gallery reads it.
RUN_FILE = library.RUN_FILE

# A finished run keeps its events so a reconnecting browser sees the whole
# timeline rather than joining mid-way. Bounded: the artefact and its summary
# live on disk, so memory only has to hold what can still be replayed.
RUNS: dict[str, dict] = {}
MAX_RUNS = 12
LOCK = threading.Lock()

# How many runs may have their engine running at once. Each run opens an
# agent CLI process and a Chromium for rendering; five or ten of them exceed
# the memory limit of a 4 GiB container, the container restarts and every
# running run dies. The limit also caps spending. The rest wait in arrival
# order.
MAX_CONCURRENT_RUNS = max(1, int(os.environ.get("FIGSMITH_MAX_CONCURRENT_RUNS") or 3))
# Runs waiting for a slot, in arrival order. Not a `threading.Semaphore`,
# because that guarantees no order, cannot say which place one is in, and
# cannot release a waiter; the "position N" event and cancelling the next in
# line need all three.
_QUEUE: list[str] = []
_RUNNING = 0
_QUEUE_COND = threading.Condition()
# How many runs may wait in the queue. Every queued run holds its attachments
# (images, documents) in memory; an unbounded queue could fill a 4 GiB
# container before a slot ever opens.
MAX_QUEUE = max(0, int(os.environ.get("FIGSMITH_MAX_QUEUE") or 10))


def queue_full() -> bool:
    with _QUEUE_COND:
        return len(_QUEUE) >= MAX_QUEUE


# On the run's own thread: while `screen.prepare` refreshes the skills it must
# not count its own run as "another run in progress".
_LOCAL = threading.local()


def _other_run_active() -> bool:
    """Is there a run that should postpone rebuilding the skills — not counting the caller's own.

    If one run's agent is reading the skills while another run's start
    regenerates them, the agent reads a tree that is half old, half new.
    """
    with _QUEUE_COND:
        return _RUNNING - (1 if getattr(_LOCAL, "run", False) else 0) > 0


skills_repo.busy = _other_run_active


def trim_runs() -> None:
    """Drop the oldest finished runs. An unfinished one is never dropped."""
    with LOCK:
        finished = [key for key, run in RUNS.items() if run["done"]]
        for key in finished[: max(0, len(RUNS) - MAX_RUNS)]:
            del RUNS[key]


def remember(target: pathlib.Path, run: dict, summary: dict) -> None:
    """Write what a finished run was, next to what it produced.

    The gallery reads `out/` from disk so it survives a restart, but a folder
    cannot say which sentence produced it: the slug is derived from the prompt
    and lossy, and the engine is nowhere. So the studio drops a note beside the
    screen.

    The studio writes it, not the engine. A gallery is a studio concern, and
    `emit` already holds the prompt, the engine and the summary — putting it
    here keeps it out of three engines that would drift apart.

    A follow-up keeps the original title. Overwriting it with the change
    request made the gallery label a screen "Move the Save button to the bottom
    right", which describes an edit and not a screen — the card became
    unrecognisable the moment it was improved. The edits are kept as their own
    list instead, because "what has been asked of this screen" is worth reading
    and the turns are the only record of it.
    """
    # The previous note went into the archive with the screen it described, so
    # the root has none on a follow-up. Read whichever exists, newest first.
    before = {}
    archived = screen.versions(target)
    for candidate in [target] + [target / f"v{n}" for n in reversed(archived)]:
        try:
            before = json.loads((candidate / RUN_FILE).read_text(encoding="utf-8"))
            break
        except (OSError, json.JSONDecodeError):
            continue
    turns = list(before.get("turns") or ([before["request"]] if before.get("request") else []))
    # What gets recorded is the user's own sentence. On a turn with a selection,
    # the text sent to the agent starts with a machine-written description
    # ("Component to change: <Button> …"); echoing that back into the chat
    # would present the user with a sentence they never said as if it were
    # theirs.
    turns.append(run.get("display_prompt") or run["prompt"])
    # Which screens were consulted, across all turns: as teams reference each
    # other's screens, the answer to "where did this pattern come from" is
    # here.
    references = list(before.get("references") or [])
    for ref in run.get("references") or []:
        if all(r.get("slug") != ref["slug"] for r in references):
            references.append(ref)
    try:
        fileio.write_atomic(target / RUN_FILE, json.dumps({
            "request": before.get("request") if run.get("parent")
                       else (run.get("display_prompt") or run["prompt"]),
            "turns": turns,
            "references": references,
            "engine": run["engine"],
            # The engine no longer implies the model: one engine now reaches
            # several. A gallery card that says only "sdk" cannot answer "which
            # model produced this", and the comparison this product is judged on
            # is about to gain a model axis.
            "model": run.get("model"),
            "date": time.time(),
            "summary": summary,
            "skill": skills_repo.last or skills_repo.describe(),
        }, ensure_ascii=False, indent=1))
    except OSError:
        pass  # a screen without its note is still a screen


def start_run(prompt: str, engine_id: str, parent: str | None = None,
              model: str | None = None,
              display_prompt: str | None = None,
              images: list[tuple[str, bytes]] | None = None,
              references: list[dict] | None = None,
              documents: list[dict] | None = None) -> str:
    engine = engine_registry.get(engine_id)
    module = engine.load()

    run_id = uuid.uuid4().hex[:8]
    # Streams wait on this for a new event. The lock is `LOCK` itself: `emit`
    # already holds it when it notifies, and the history is read under the same
    # lock.
    cond = threading.Condition(LOCK)
    with LOCK:
        RUNS[run_id] = {"prompt": prompt, "display_prompt": display_prompt,
                        "engine": engine.id, "slug": parent,
                        "cond": cond, "history": [], "done": False,
                        "started": False,
                        "summary": None, "parent": parent, "model": None,
                        "images": len(images or []),
                        "references": [{"slug": r["slug"], "title": r["title"]}
                                       for r in references or []],
                        "documents": [d["name"] for d in documents or []]}

    def emit(event: events.Event) -> None:
        with LOCK:
            history = RUNS[run_id]["history"]
            history.append(event)
            # The engine names its own output directory. Deriving the slug from
            # the prompt a second time invites the two to disagree — `out/`
            # already holds `customer-search-screen` next to
            # `customer-search-screens` from a run where slugify had changed
            # underneath.
            if out := (event.data or {}).get("out"):
                RUNS[run_id]["slug"] = pathlib.Path(out).name
            # Reported by the engine rather than read from its module: the same
            # engine can be asked for a different model per run, so the constant
            # is the default and the event is the fact.
            if event.kind == events.RUN_START and (event.data or {}).get("model"):
                RUNS[run_id]["model"] = event.data["model"]
            if event.kind == events.RUN_DONE:
                # Time spent queued measures the load, not the run: duration and
                # first response are the engine's to measure, so they stay
                # comparable with the benchmark.
                summary = events.summarise(
                    [e for e in history if e.kind != events.RUN_QUEUED])
                RUNS[run_id]["summary"] = summary
                event.data = {**(event.data or {}), "summary": summary}
                # The engine of a run cancelled while queued never ran: on a
                # follow-up the folder still holds the previous screen, so
                # there is nothing to touch.
                if (slug := RUNS[run_id]["slug"]) and RUNS[run_id]["started"]:
                    target = OUT / slug
                    produced = bool(event.data.get("screen"))
                    # A turn that produced nothing left the folder empty, because
                    # `prepare` moved the previous screen aside before it started.
                    # Put it back: the user asked for one change and should not
                    # appear to have lost the screen they were looking at.
                    if not produced and screen.restore(target):
                        event.data["screen"] = str(target / screen.PAGE_FILE)
                    # A cancelled run leaves the folder `prepare` created and
                    # nothing in it. The gallery ignores it, but they pile up —
                    # and an `out/` full of empty directories makes the one
                    # place a person looks to see their work harder to read.
                    elif not produced and target.is_dir():
                        try:
                            target.rmdir()
                        except OSError:
                            pass  # not empty: something is in there, keep it
                    # Only a turn that produced a screen gets to describe the
                    # folder. A run that died before `prepare` — the proxy port
                    # was still held by the run before it — otherwise renamed a
                    # working screen after the request that failed to change it.
                    if produced:
                        remember(target, RUNS[run_id], summary)
            slug = RUNS[run_id]["slug"]
            cond.notify_all()
        # Outside the lock: if stdout blocks, not every run and the gallery
        # should wait for it. `delta` arrives every few thousand characters and
        # says nothing for the trail; errors are always written.
        if event.kind != events.DELTA:
            row = {"run": run_id, "slug": slug, "engine": engine.id,
                   "text": (event.text or "")[:logs.LOG_TEXT_MAX]}
            # Token counts and the summary: the source for tracking spend per
            # screen.
            if event.kind in (events.USAGE, events.RUN_DONE):
                row["data"] = event.data
            logs.log(event.kind, at=event.at, **row)

    def run_engine() -> None:
        # The loop is built by hand rather than with `asyncio.run` so that the
        # task handle survives outside this thread. Cancelling is the only way
        # to stop a run that is going nowhere, and a run nobody can stop keeps
        # spending on the gateway while the user waits for a button to work.
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        # The model is passed only when asked for: when it is not, the engine's
        # own default stays in force and no second default is born here.
        extra = {}
        if model: extra["model"] = model
        # Images are passed only when present: if an engine does not take
        # images yet, an empty list must not make it fail with `TypeError` —
        # the run should start.
        if images: extra["images"] = images
        if references: extra["references"] = references
        if documents: extra["documents"] = documents
        task = loop.create_task(
            module.generate(prompt, emit=emit, parent=parent, **extra))
        with LOCK:
            RUNS[run_id]["loop"] = loop
            RUNS[run_id]["task"] = task
            # A cancel that arrives between leaving the queue and the task
            # being created is caught here; a task cancelled before its first
            # step never runs the engine.
            if RUNS[run_id].get("cancelled"):
                task.cancel()
            else:
                RUNS[run_id]["started"] = True
        try:
            loop.run_until_complete(task)
        except asyncio.CancelledError:
            emit(events.Event(events.RUN_ERROR, "run cancelled"))
            emit(events.Event(events.RUN_DONE, "cancelled"))
        except Exception as error:  # a crash must still end the stream
            emit(events.Event(events.RUN_ERROR, f"{type(error).__name__}: {error}"))
            emit(events.Event(events.RUN_DONE, "ended with an error"))
        finally:
            try:
                loop.close()
            except RuntimeError:
                pass

    def worker() -> None:
        try:
            if not _wait_for_slot(run_id, emit):
                # Cancelled while queued: the engine never started, and no
                # slot was taken that needs releasing.
                emit(events.Event(events.RUN_ERROR, "run cancelled"))
                emit(events.Event(events.RUN_DONE, "cancelled"))
                return
            _LOCAL.run = True
            try:
                run_engine()
            finally:
                _LOCAL.run = False
                _release_slot()
        finally:
            with LOCK:
                RUNS[run_id]["done"] = True
                RUNS[run_id]["loop"] = None
                RUNS[run_id]["task"] = None
                # Streams that have read the whole history are waiting for
                # this: they will close the connection.
                cond.notify_all()
            trim_runs()

    # Joined to the queue here, before the id is returned: the queue is the
    # order requests arrived in, and a cancel that follows right away finds
    # the run in the queue.
    with _QUEUE_COND:
        _QUEUE.append(run_id)
    try:
        threading.Thread(target=worker, daemon=True).start()
    except RuntimeError:
        # An orphaned id left in the queue would make every run behind it wait
        # forever.
        _leave_queue(run_id)
        with LOCK:
            RUNS.pop(run_id, None)
        raise
    return run_id


def _leave_queue(run_id: str) -> bool:
    """Take the run out of the slot queue. True: it was queued."""
    with _QUEUE_COND:
        if run_id not in _QUEUE:
            return False
        _QUEUE.remove(run_id)
        _QUEUE_COND.notify_all()
        return True


def _wait_for_slot(run_id: str, emit: events.Emit) -> bool:
    """A slot for the engine; if they are full, wait in the queue. False: cancelled while queued.

    Only the head of the queue can take a slot: a later arrival cannot jump
    ahead into one that frees up. Every run waiting for a slot emits its new
    position as `run.queued` whenever it changes; one that finds a slot
    straight away emits none. The event is emitted outside the lock, because
    `emit` takes `LOCK`.
    """
    global _RUNNING
    announced = None
    try:
        while True:
            with _QUEUE_COND:
                if run_id not in _QUEUE:
                    return False  # `cancel_run` removed it from the queue
                position = _QUEUE.index(run_id) + 1
                if position == 1 and _RUNNING < MAX_CONCURRENT_RUNS:
                    _QUEUE.pop(0)
                    _RUNNING += 1
                    # Everyone behind moved up one; the new head should take
                    # another free slot if there is one.
                    _QUEUE_COND.notify_all()
                    return True
                if position == announced:
                    _QUEUE_COND.wait()
                    continue
            announced = position
            emit(events.Event(events.RUN_QUEUED, f"queued (position {position})",
                              {"position": position}))
    except BaseException:
        _leave_queue(run_id)
        raise


def _release_slot() -> None:
    global _RUNNING
    with _QUEUE_COND:
        _RUNNING -= 1
        _QUEUE_COND.notify_all()


def cancel_run(run_id: str) -> bool:
    """Ask a run to stop. True if there was one to ask.

    A run waiting in the queue is taken out of it and its engine never starts.

    Thread-safe by necessity: the loop belongs to the worker thread, and
    touching a task from outside it is undefined. `call_soon_threadsafe` is
    what makes the request arrive on the right thread.
    """
    if _leave_queue(run_id):
        return True
    with LOCK:
        run = RUNS.get(run_id)
        if not run or run["done"]:
            return False
        # A run that has just left the queue and whose task is not yet created:
        # the request must not be lost, `run_engine` sees this when it creates
        # the task.
        run["cancelled"] = True
        loop, task = run.get("loop"), run.get("task")
    if loop and task:
        if task.done():
            return False
        loop.call_soon_threadsafe(task.cancel)
    return True


def live_runs() -> dict[str, tuple[str, dict]]:
    """slug → (run id, the fields the gallery needs), a copy taken under the lock.

    A copy so that disk reads stay outside the lock: a slow gallery scan on a
    network file share must not hold up the events of running runs. Walking
    without the lock does not work either: while a run starts or is removed
    the dict changes, and the walk can fail with "dictionary changed size
    during iteration". If several runs share a screen, the newest stays.
    """
    with LOCK:
        return {run["slug"]: (key, {field: run.get(field) for field in
                                    ("prompt", "display_prompt", "engine", "model", "summary")})
                for key, run in RUNS.items() if run.get("slug")}


# A follow-up turn, reverting to a version, fixing text or an icon, and hiding
# a version queue on this lock: between asking "is a turn running on this
# screen" and the work itself, no other turn should start. The lock is held
# briefly — the longest is the shell icon rebuilding every page.
SCREEN_LOCK = threading.Lock()
SCREEN_BUSY = "this screen is being updated right now"


def live_slugs() -> set[str]:
    """Screens with an unfinished run on them (running or waiting in the queue)."""
    with LOCK:
        return {run["slug"] for run in RUNS.values()
                if not run["done"] and run.get("slug")}

