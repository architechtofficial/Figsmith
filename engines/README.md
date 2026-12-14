# engines/

The agent: the part that talks to a model and writes `screen.jsx`. There are
two interchangeable implementations; pick one with `FIGSMITH_ENGINE`.

| Engine | Folder | Model access | Package |
|---|---|---|---|
| `copilot` | `copilot/` | Your GitHub Copilot subscription, through the Copilot CLI login (`python -m tools.copilot_login`) or `COPILOT_GITHUB_TOKEN` | `github-copilot-sdk` |
| `maf` | `maf/` | Any OpenAI-compatible endpoint: `LLM_API_KEY`, `LLM_MODEL`, optional `LLM_BASE_URL` | `agent-framework-core`, `agent-framework-openai` |

Each folder is a Python package with one module, `generate.py` — the engine.
Same contract for both: `async def generate(prompt, *, timeout, emit, parent=None) -> int`.
It writes `out/<slug>/screen.jsx`, emits events from `core/events.py`, and
leaves the artifact and the gates to `core/screen.py`.

The engine's instructions are not in this folder: the shared brief is
`config/prompts/brief.md`, and how each engine writes the file is
`config/prompts/writing-<engine>.md`, spliced into the brief.

Run one without the studio:

```bash
python -m engines.copilot.generate "order list with a status column"
python -m engines.maf.generate "order list with a status column"
```

To add an engine, give it a package folder (`__init__.py` and a `generate.py`
that keeps the same contract), add its `config/prompts/writing-<id>.md`, and
register it in `core/engines.py`. Tests: `tests/engines/`.
