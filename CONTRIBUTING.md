# Contributing to Figsmith

Thanks for helping. This file is short on purpose: set up, change, test, open a
pull request.

## Set up

Create and activate the virtual environment as in the README's
[Quick start](README.md#quick-start) (the steps differ between macOS/Linux and
Windows), then:

```bash
python -m pip install -r requirements.txt
python -m playwright install chromium
```

You only need a model key (`.env`, see `.env.example`) to run the studio or
the benchmark. The tests never call a model.

## Before you open a pull request

- Run `python tests/run.py`; all must pass.
- Add a test for the behaviour you change. Tests use `unittest`, call no model
  and reach no network (serve CDN files locally with `page.route` when a test
  needs them — see `tests/verify/test_render.py`). Put the test under
  `tests/`, in the folder that mirrors the code it tests.
- Keep one change per pull request, and keep unrelated reformatting out of it.
- Do not add dependencies lightly. Everything in `requirements.txt` is pinned,
  transitive packages included; if you add one, pin it the same way and say why
  in the pull request.

## Code conventions

- Comments explain **why** — the decision and what went wrong without it — in a
  sentence or two. The code says what.
- Every code folder is a package, imported from the repository root
  (`from core import paths`). Do not add to `sys.path`; start entry points
  with `python -m <package>.<module>`.
- Text and settings the code reads (prompts, defaults, mappings) go in
  `config/`, with their path in `core/paths.py`.
- Read and write files with `encoding="utf-8"`. State files are written with
  `core/fileio.write_atomic`, never truncated in place.
- The UI consumes `core/events.py`, never an engine's native events. A new
  event field goes into `core/events.py` first.
- Anything the generated screen can reach is untrusted: it is written by a model
  that reads user-supplied documents. Keep the preview isolation intact (see
  "Security model" in the README) and escape everything that comes back from it.

## Design-system packs

Improvements to the sample pack (`design-systems/sample/`) are welcome. Keep it
small and generic — it is the template people copy. Run
`python -m tools.ds_validate --build` and `python -m tools.build_rules`
after editing it, and commit the regenerated `rules.jsonl`.

Do not contribute a company's real design system or any content you do not have
the right to publish.

## Reporting bugs and security issues

Bugs: open an issue with what you typed, what you expected, and what happened
(the run's timeline and report help). Security issues: please follow
[SECURITY.md](SECURITY.md) instead of opening a public issue.
