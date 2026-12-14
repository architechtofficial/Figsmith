# config/

Text and settings that the code reads but does not compute. They are kept
here, apart from the Python files, so that they can be reviewed and changed
without opening any code. Every path is defined once, in `core/paths.py`.

| File | What it is | Read by |
|---|---|---|
| `prompts/brief.md` | The agent's system brief, shared by every engine. `__WRITING__` marks where the engine's own note goes. | `core/screen.py` (`brief()`) |
| `prompts/writing-copilot.md` | How the `copilot` engine writes the screen file (with the Copilot CLI's own file tools). | `core/screen.py`, for the `copilot` engine |
| `prompts/writing-maf.md` | How the `maf` engine writes the screen file (with the file tools Figsmith gives it). | `core/screen.py`, for the `maf` engine |
| `shell.json` | The neutral app shell (title, navigation, top actions) used when the design-system pack has no `shell.json` of its own. | `core/paths.py` (`SHELL_SEED`) |
| `rule-checks.json` | Which rule topics in a pack's ledger the code check already enforces, so the judge does not ask them again. | `tools/build_rules.py` |

What does **not** belong here:

- Anything about one design system. That goes in the pack
  (`design-systems/<pack>/`), so switching `FIGSMITH_DS` switches all of it.
- Secrets and per-install settings (API keys, ports, data folders). Those go
  in `.env`; see "Configuration" in the main README.
- The benchmark's prompt set, which stays with the benchmark
  (`benchmark/prompts.json`).

A new engine needs its own `prompts/writing-<engine-id>.md`.
