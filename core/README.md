# core/

Everything that is the same whichever engine produced the screen. An engine
owns only the conversation with the model; this folder owns the artifact,
the events, the skills and the checks, so that two engines are compared on
equal terms.

`core` is a library, not an application: nothing here is started on its own.
The studio (`python -m studio`), the engines and the benchmark import it as a
package (`from core import screen`). The only command-line entry points are
the gates in `verify/`, for debugging a finished screen by hand.

## Files

| File | What it does |
|---|---|
| `screen.py` | The run skeleton: where a screen is written (`out/<slug>/`), how it becomes a preview page, versions, reports, the repair loop around the gates. |
| `engines.py` | Which engines exist and how to load one. Both entry points are called `generate.py`, so each is loaded under its own module name. |
| `events.py` | The single event vocabulary the UI reads. Engines translate their native events into it. |
| `narrative.py` | Turns a tool call into one sentence a non-developer can read, for the live timeline. |
| `skills_repo.py` | Keeps the skills built from the design-system pack current, and records which pack version produced each screen. |
| `documents.py` | Converts attachments (PDF, Word, Excel, PowerPoint, CSV, text) to text before a run starts. |
| `paths.py` | Where the pack, the skills, `config/` and the data folders are. Read once at import from `FIGSMITH_DS`, `FIGSMITH_DATA` and `FIGSMITH_OUT`. |
| `envfile.py` | Loads `.env` into the environment; real environment variables win. |
| `fileio.py` | Atomic writes for state files. |
| `template/index.html` | The preview page a screen is rendered in: React, MUI and Babel from `unpkg.com`, the pack's theme, the shell. |
| `verify/` | The three gates. See [verify/README.md](verify/README.md). |

## Generated, not committed

`core/skills/` is built from the selected pack by `tools/build_skills.py`
(automatically before a run) and is in `.gitignore`.

Tests: `tests/core/`.
