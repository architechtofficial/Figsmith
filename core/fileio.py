"""Writing state files without leaving them half-written.

`write_text` truncates the file first and fills it afterwards. If the process
dies in between — a deploy SIGKILL, a memory limit — an empty or partial JSON
is left behind and every reader treats it as "no file" and starts from scratch:
folder layout, canvas, shell, hidden versions silently vanish. Writing next to
the file and then swapping it in with `os.replace` closes that: a reader sees
either the old state or the new one.

The temp file's name differs from process to process. During a deploy two
replicas write to the same disk, and a fixed `.tmp` name would let one's
half-written file replace the other's. File locks do not protect replicas from
each other on network shares, so the name collision itself has to be made
impossible.
"""

from __future__ import annotations

import os
import pathlib
import time
import uuid

# Transient errors on network shares (sharing violation, dropped connection)
# can clear a moment later; a second attempt that runs before then hits the
# same error.
_RETRY_DELAY_S = 0.2


def write_atomic(path: pathlib.Path, text: str) -> None:
    """Write `text` to `path` as a whole. Tries once more on failure.

    If the second attempt fails too, the error propagates: the caller knows
    what to do (some return 400, some continue without the note). The temp file
    is cleaned up in every case so half-written `.tmp` files do not pile up in
    a folder.
    """
    for attempt in range(2):
        temp = path.with_name(
            f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, path)
            return
        except OSError:
            try:
                temp.unlink()
            except OSError:
                pass
            if attempt:
                raise
            time.sleep(_RETRY_DELAY_S)
