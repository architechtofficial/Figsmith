# tests/

All tests, in one place, mirroring the folders they test. Run them from the repository root with the virtual environment active. They call no model
and use no network; the render and preview tests start a real headless
Chromium (`playwright install chromium`).

```bash
python tests/run.py              # all tests
python tests/run.py verify       # one folder
python tests/run.py -v           # verbose
python -m unittest tests/core/test_events.py   # one file
```

`run.py` runs each file in its own process. Several modules read their
settings once at import (`core/paths.py` reads `FIGSMITH_DATA`), and every
test file points them at its own temporary folder; sharing one process would
leak the first file's settings into the rest.

| Folder | Tests | Covers |
|---|---|---|
| `core/` | `test_events`, `test_report`, `test_skills_repo`, `test_text_edit`, `test_encoding`, `test_paths` | Event vocabulary, run report, skill rebuilds, in-place text edits, UTF-8 on non-UTF-8 systems, data folders and config files |
| `verify/` | `test_check`, `test_render`, `test_judge` | The three gates |
| `studio/` | `test_flow`, `test_preview` | The server over real HTTP with a fake engine: live stream, queue, limits; preview sandbox and bridge in Chromium |
| `engines/` | `test_copilot`, `test_maf` | Each engine end to end with a scripted model |

Nothing is written into the repository: every test uses a temporary data
folder.
