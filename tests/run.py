"""Run every test file, each in its own Python process.

    python tests/run.py              # all tests
    python tests/run.py studio       # only tests/studio/
    python tests/run.py -v           # unittest's verbose output

One process per file, not one `unittest discover` for all: several modules
read their configuration once, at import (`core/paths.py` takes the data root
from `FIGSMITH_DATA`), and each test file points that at its own temporary
folder before importing. In a shared process the first file's settings would
stay for every file after it.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"


def main(argv: list[str]) -> int:
    verbose = "-v" in argv
    folders = [a for a in argv if not a.startswith("-")]
    files = sorted(TESTS.rglob("test_*.py"))
    if folders:
        files = [f for f in files if f.parent.name in folders]
    if not files:
        print(f"no test files match {folders}")
        return 1

    failed: list[str] = []
    started = time.monotonic()
    for path in files:
        name = path.relative_to(ROOT).as_posix()
        command = [sys.executable, "-m", "unittest", name] + (["-v"] if verbose else [])
        t0 = time.monotonic()
        result = subprocess.run(command, cwd=ROOT, capture_output=not verbose, text=True)
        status = "ok" if result.returncode == 0 else "FAILED"
        print(f"{status:6} {name}  ({time.monotonic() - t0:.1f}s)")
        if result.returncode != 0:
            failed.append(name)
            if not verbose:
                print(result.stdout + result.stderr)

    print(f"\n{len(files) - len(failed)}/{len(files)} files passed "
          f"in {time.monotonic() - started:.0f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
