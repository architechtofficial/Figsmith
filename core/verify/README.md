# core/verify/

The three gates every generated screen has to pass. They run in this order;
findings from any of them go back to the agent as its next instruction (at
most two repair rounds). A run is **clean** only when all three passed.

| File | Gate | What it does |
|---|---|---|
| `check.py` | Code check | Static, under a second, no network. Flags invented components and prop values (against the pack's contract), hard-coded colours, unknown icon names, and the checks the pack switches on in `design-system.json`. |
| `render.py` | Render | Opens the screen in headless Chromium with a time limit. Reports console errors, blank pages and any network request outside the allow-list (`unpkg.com`, Google Fonts, the screen's own files, images over `https://`), and saves a preview image. |
| `judge.py` | Judge | A separate model session asks the pack's written rules (`rules.jsonl`) about the source, in groups of 40. Every finding must cite the lines it is about. |

Which rules in the ledger `check.py` already enforces, so the judge does not
ask them again, is data and lives in `config/rule-checks.json`.

## Library first, command second

The gates are libraries: the run skeleton (`core/screen.py`) imports them and
calls them in its repair loop, with the shared settings from `core/paths.py`.
That is why they sit inside `core/` and use its other modules. Each gate also
has a small command-line entry point, only so it can be run by hand on a
finished screen while debugging:

```bash
python -m core.verify.check out/<screen>
python -m core.verify.render out/<screen>
```

Run them as modules from the repository root (`python -m …`), like every
entry point in the project. Tests: `tests/verify/`.
