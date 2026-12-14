"""The studio's log: one JSON object per line on stdout.

Callers use `logs.log(...)` through the module, so a test can replace the
function in one place.
"""

from __future__ import annotations

import datetime
import json
import sys
import threading
import time

_LOG_LOCK = threading.Lock()
# An event's text goes into a log line up to this many characters. The text is
# sometimes the whole request or a judge summary; the line should stay readable
# without losing the trail.
LOG_TEXT_MAX = 500


def log(event: str, at: float | None = None, **fields) -> None:
    """One JSON record on stdout, one line.

    Once a run has failed in a deployed container, this is the only way to
    investigate it: events live in memory, are limited to the last twelve runs
    and are gone after a restart. One JSON object per line, because a log
    collector splits it into fields; plain text is searchable but not
    filterable.

    The lock keeps two threads' lines from interleaving. It never raises: a
    run or a request must not fail because a log line could not be written.
    """
    try:
        stamp = datetime.datetime.fromtimestamp(
            at or time.time(), datetime.timezone.utc
        ).isoformat(timespec="milliseconds")
        line = json.dumps({"time": stamp, "event": event, **fields},
                          ensure_ascii=False, default=str)
        with _LOG_LOCK:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()
    except Exception:
        pass
