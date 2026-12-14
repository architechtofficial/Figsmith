# Figsmith

Describe a screen in one sentence — *"order list with filters and a status
column"* — and get a working React screen that follows **your** design system,
checked before you see it.

An agent reads your design system's documentation, writes the screen, and then
has to get it past three gates it does not control: a code check against your
component contract, a real browser render, and an independent judge that asks
your written rules one by one. Findings go back to the agent as the next
instruction. You watch every step live, and you can keep refining the screen in
the same conversation ("move the button to the right") or edit a label in place
with a double-click — no model call needed.

Figsmith ships with a small sample design system built on MUI's default
theme. Point it at your own with one environment variable.

**What is in this repository.** One Python application with no database: a
web studio (`studio/`, with `frontend/` and `backend/`), the shared run logic
and the three gates (`core/`), two interchangeable agent engines (`engines/`),
the prompts and defaults the code reads (`config/`), a sample design system
(`design-systems/`), command-line tools (`tools/`), a benchmark
(`benchmark/`) and the tests (`tests/`). Each code folder is a Python package,
started from the repository root with `python -m …`. Every folder has its own README;
[docs/architecture.md](docs/architecture.md) shows how the parts connect, what
talks to what over the network, and which packages each part uses.

**Contents:** [Quick start](#quick-start) ·
[Your first 10 minutes](#your-first-10-minutes) ·
[In the studio](#in-the-studio) ·
[Use your own design system](#use-your-own-design-system) ·
[How a run works](#how-a-run-works) · [Configuration](#configuration) ·
[Security model](#security-model) · [Repository layout](#repository-layout) ·
[Tests](#tests) · [Contributing](#contributing) · [License](#license)

## Quick start

Requirements: Python 3.13, git, a few hundred MB for Chromium, and a model —
either your **GitHub Copilot subscription** or an API key for any
**OpenAI-compatible endpoint** (OpenAI, Azure OpenAI, OpenRouter, a local
Ollama…).

### 1. Get the code and create a virtual environment

Every command in this README runs from the repository root, inside the
project's virtual environment (`.venv`). Create it once:

```bash
git clone <this repository> figsmith && cd figsmith
```

<table>
<tr><th>macOS / Linux (bash, zsh)</th><th>Windows (PowerShell)</th></tr>
<tr><td>

```bash
python3.13 -m venv .venv
source .venv/bin/activate
```

</td><td>

```powershell
py -3.13 -m venv .venv
.venv\Scripts\Activate.ps1
```

</td></tr>
</table>

On Windows with `cmd.exe` activate with `.venv\Scripts\activate.bat`. If
PowerShell refuses to run the activation script, allow local scripts once for
your user: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

Once activated, your prompt starts with `(.venv)` and `python` is the
project's Python on every operating system. Activate it again in every new
terminal (`deactivate` leaves it). Without activating, call the environment's
Python directly: `.venv/bin/python` on macOS/Linux, `.venv\Scripts\python` on
Windows.

### 2. Install the dependencies

The same on every operating system, in the activated environment:

```bash
python -m pip install -r requirements.txt
python -m playwright install chromium          # used by the render gate
```

On Linux, Chromium also needs a few system libraries; if the render gate
reports a missing library, run `python -m playwright install --with-deps chromium`
(it uses `sudo apt-get`).

### 3. Connect a model — one of the two

```bash
# A) GitHub Copilot: sign in once in the browser; runs use your own Copilot plan
#    (already signed in to the GitHub CLI `gh` or the Copilot CLI? then skip this)
python -m tools.copilot_login

# B) Your own endpoint and key: copy the example and fill in LLM_API_KEY and LLM_MODEL
cp .env.example .env                           # Windows PowerShell: Copy-Item .env.example .env
```

### 4. Check the connection and start the studio

```bash
python -m tools.smoke                          # copilot: lists your models · maf: one tiny request
python -m studio                               # http://127.0.0.1:8081
```

The studio runs on the Copilot engine unless `LLM_API_KEY` is set; force one
with `FIGSMITH_ENGINE=copilot` or `maf` (see [Configuration](#configuration)).

Open http://127.0.0.1:8081, type what the screen should be, and press Enter.
The first run builds the design system's skills (a few seconds) before the
agent starts.

**Cost.** Every run uses your model account — your Copilot plan's requests or
your endpoint's tokens: one agent session (plus up to two repair rounds) and
the judge's calls, which ask the rules in groups of 40. The studio shows the
usage of each run.

## Your first 10 minutes

A guided path from a fresh install to your first verified screen. Each step takes
about a minute. Type the prompts into the studio.

### 1. Open the studio and check it is ready

Open http://127.0.0.1:8081. You should see the prompt box in the middle of the
page. If you use GitHub Copilot, a model menu also appears next to the prompt
box; that means you are signed in. If you use your own API key, there is no
menu, so the quickest check is the next step: send your first prompt. If the
run fails with a connection or sign-in message, see
[If something goes wrong](#if-something-goes-wrong) below.

### 2. Your first screen

Start with the simplest list screen. It uses one pattern and should pass all
three gates.

```
Order list with a search field and a status column
```

Watch the run: skills load, the agent writes `screen.jsx`, then the code check,
render and judge gates run. A run that ends **clean** passed all three.

### 3. Refine it in the same conversation

Do not start over. Ask for changes on the screen you already have.

```
Add a "Created at" column and make the table sortable by it
```
```
Add a row-selection checkbox column and a bulk-delete button
```

Then double-click a label in the preview and rename it in place. No model call
is made for that.

### 4. Try a different pattern

```
Create-account sign-up screen
```
```
Sales overview dashboard
```

The first should pick the form pattern (two columns, cards, action bar). The
second is deliberately ambiguous: several patterns fit, so see which one the
agent chooses.

### 5. See the gates push back

These prompts ask for things the design system does not allow. A good result is
a report with findings or an "Open questions" note, not a silent pass.

```
Make the header hot pink
```

A hard-coded colour; the code check should flag it.

```
Image upload screen with drag and drop
```

The sample design system has no file-upload component. The agent should build it
with the closest component and write the gap under "Open questions".

```
Settings page
```

Too vague on purpose. The agent should make a sensible assumption and state it.

### 6. Start from a sketch or a document

Attach an image (a hand drawing, a screenshot) or a document to a prompt:

```
Build this screen from the attached sketch, using only design system components
```

### 7. Move to your own design system

Once the sample behaves as you expect, copy it and make it yours (see
[Use your own design system](#use-your-own-design-system)), then reuse the same
prompts with your own components:

```
<Page type> for <who uses it>: <fields or columns>, <actions>
```

For example: `Invoice list for the finance team: invoice number, customer,
amount, due date, a status chip and a "Send reminder" row action`.

### If something goes wrong

| Symptom | What to check |
|---|---|
| Studio refuses every request | `FIGSMITH_ALLOWED_HOSTS` / `FIGSMITH_ALLOWED_ORIGINS` when using another host name |
| Run says *not clean* | Read which check could not run (missing rule ledger, unreadable judge answer) |
| Render gate fails | Run `python -m playwright install chromium` again (on Linux add `--with-deps`) |
| No models listed, or a sign-in error | Re-run `python -m tools.copilot_login`, or check `LLM_API_KEY` and `LLM_MODEL` in `.env`; `python -m tools.smoke` tests the connection |
| `ModuleNotFoundError: No module named 'core'` (or `studio`, `tools`) | Run commands from the repository root, as modules: `python -m studio`, not `python studio/...` |
| `python` is not found, or packages are missing | The virtual environment is not active in this terminal: activate it again (step 1 of the Quick start) |

## In the studio

- **Describe and refine.** Each screen is a conversation: the first message
  builds it, later ones change it. Pick the engine and, where the engine offers
  more than one, the model for each run.
- **Attach context.** Images go to the model as they are. Documents — PDF,
  Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`), CSV, text and
  Markdown — are converted to text in the studio before the run starts, so an
  unreadable file is reported at once. Old Office formats (`.doc`, `.xls`,
  `.ppt`) are refused with a note to save them in the new format.
- **Small edits without the model.** Double-click a label to change its text,
  or swap an icon (in the screen or in the shared app shell); no run, no
  tokens, nothing else on the screen touched.
- **Versions.** Every run keeps the previous screen. Go back to any version,
  or hide versions you do not want to see; going back creates a new version
  rather than deleting anything.
- **Folders.** Group screens into folders and subfolders. Deleting a folder
  moves its contents up a level instead of deleting screens.
- **Download.** Get a screen as a `.jsx` file with its `import` lines added
  back, ready to paste into a React + MUI project.

## Use your own design system

1. Copy the sample as a starting point, anywhere you like:
   `cp -r design-systems/sample ~/my-design-system`
   (Windows: `Copy-Item -Recurse design-systems\sample $HOME\my-design-system`).
2. Edit its docs, contract, theme and shell.
3. Point Figsmith at it with one line in `.env`, using the full path:
   `FIGSMITH_DS=/Users/me/my-design-system` (Windows: `FIGSMITH_DS=C:\Users\me\my-design-system`).
4. Rebuild its rule ledger, validate it, and start the studio:

```bash
python -m tools.build_rules
python -m tools.ds_validate --build
python -m studio
```

A design system is a folder (a *pack*): component docs, a contract of components
and allowed prop values, an MUI theme, the app shell around every screen,
optional hand-written rules, and a manifest that switches code checks on. See
[docs/design-system-pack.md](docs/design-system-pack.md). If your design system
lives in Figma, `python -m tools.fetch_file` and `python -m tools.build_pack` extract a
contract and tokens from a Figma file into the pack.

## How a run works

```
your sentence
   │
   ├─ 1 · skills          core/skills_repo.py
   │      the pack's docs become skills; regenerated when the pack changes,
   │      and the pack's version is recorded with the screen
   │
   ├─ 2 · agent           engines/copilot/ or engines/maf/
   │      loads skills on demand, writes out/<slug>/screen.jsx
   │
   ├─ 3 · three gates     core/verify/
   │      code check → browser render → judge; findings go back to the agent
   │      (at most two repair rounds)
   │
   └─ 4 · artifact        out/<slug>/
          screen, report, preview image, and every earlier version
```

| Gate | Where | What it does |
|---|---|---|
| Code check | `core/verify/check.py` | invented components and prop values, hard-coded colours, icon names, the pack's own switches |
| Render | `core/verify/render.py` | opens the screen in Chromium with a time limit; console errors, blank pages, blocked network requests |
| Judge | `core/verify/judge.py` | asks the pack's written rules (`rules.jsonl`) about the source; every finding needs line evidence |

A run only ends **clean** when all three passed. If a check could not run — no
rule ledger, a judge group whose answers could not be read — the run says
*not clean* and names what was missing, instead of passing silently.

The same flow as a diagram, with the network connections and the packages
behind each step: [docs/architecture.md](docs/architecture.md).

## Configuration

Everything is configured with environment variables. The easiest place for
them is a `.env` file in the repository root: copy
[`.env.example`](.env.example), which lists every variable with a comment, and
uncomment what you need. The studio, the tools and the benchmark read `.env`
when they start; a variable set in the real environment wins over the file.
`.env` is git-ignored, so keys you put there are not committed.

A minimal `.env` for your own endpoint:

```dotenv
LLM_API_KEY=sk-...
LLM_MODEL=your-model-name
# LLM_BASE_URL=https://openrouter.ai/api/v1     # leave out for OpenAI itself
```

With GitHub Copilot you need no `.env` at all after `python -m tools.copilot_login`.

### Model and engine

| Variable | What it does | Default |
|---|---|---|
| `FIGSMITH_ENGINE` | Engine for runs: `copilot` or `maf` | `maf` if `LLM_API_KEY` is set, else `copilot` |
| `FIGSMITH_ENGINES` | Engines offered in the studio, comma-separated; the others are hidden | all |
| `COPILOT_MODEL` | Copilot model (`python -m tools.smoke` lists yours) | `auto` |
| `COPILOT_GITHUB_TOKEN` | Instead of the CLI login: a fine-grained PAT with "Copilot Requests" (CI, containers) | the Copilot CLI login |
| `LLM_API_KEY` | Key for the OpenAI-compatible endpoint (`maf`) | required for `maf` |
| `LLM_MODEL` | Model or deployment name (`maf`) | required for `maf` |
| `LLM_BASE_URL` | OpenAI-compatible base URL (`maf`); examples in `.env.example` | OpenAI |

### Design system

| Variable | What it does | Default |
|---|---|---|
| `FIGSMITH_DS` | Design-system pack folder (full path) | `design-systems/sample` |
| `FIGSMITH_SKILLS_DIR` | Where the skills built from the pack are read from | `core/skills` |
| `FIGSMITH_DS_VERSION` / `FIGSMITH_DS_DATE` | Pack version recorded with each screen when the pack is not a git checkout (container images) | the pack's git log, else its manifest version |
| `FIGMA_TOKEN`, `FIGMA_FILE_KEY` | Only for the Figma extraction tools | — |

### Where things are written

| Variable | What it does | Default |
|---|---|---|
| `FIGSMITH_DATA` | One root for everything written at run time: screens go to `<root>/out/`, studio state (folders, edited shell) to `<root>/` | screens in `out/`, state in `studio/` |
| `FIGSMITH_OUT` | Only the generated screens, for example on a shared disk; wins over `FIGSMITH_DATA` for screens | `out/` (or `<FIGSMITH_DATA>/out/`) |

### Server

| Variable | What it does | Default |
|---|---|---|
| `FIGSMITH_HOST` / `FIGSMITH_PORT` | Where the studio listens | `127.0.0.1` / `8081` |
| `FIGSMITH_ALLOWED_HOSTS` | Accepted `Host` headers, comma-separated | `127.0.0.1:<port>`, `localhost:<port>` |
| `FIGSMITH_ALLOWED_ORIGINS` | Origins allowed to POST | `http://127.0.0.1:<port>`, `http://localhost:<port>` |
| `FIGSMITH_MAX_CONCURRENT_RUNS` | Runs that may execute at once | `3` |
| `FIGSMITH_MAX_QUEUE` | Runs that may wait for a slot | `10` |
| `FIGSMITH_MAX_BODY_MB` | Request size limit for `/generate` (attachments) | `100` |

When you serve the studio under another host name, set both
`FIGSMITH_ALLOWED_HOSTS` and `FIGSMITH_ALLOWED_ORIGINS`, or every request
except `/health` is refused.

To set a variable for one command instead of in `.env`:
`FIGSMITH_PORT=9000 python -m studio` on macOS/Linux, or
`$env:FIGSMITH_PORT=9000; python -m studio` in Windows PowerShell (it then
stays set for that terminal).

## Security model

- **The generated screen is untrusted code.** The model writes it, and the
  model reads documents users attach. Screens are served with a CSP
  `sandbox` (opaque origin, no network), embedded in sandboxed iframes, and
  talk to the studio only through a narrow `postMessage` bridge. The render
  gate blocks the screen's network requests.
- **There is no authentication.** The studio is meant to run locally or behind
  your own authentication proxy. It refuses cross-site POSTs and unknown host
  names, limits request sizes, and never stores your API key or Copilot token
  (the Copilot login stays with the Copilot CLI in your home folder).
- **Your data goes where you send it.** Prompts, attached documents and images
  are sent to the model endpoint you configure, and stored with the generated
  screens in `out/` (or `FIGSMITH_DATA`). Nothing is sent anywhere else; check
  that flow against your organisation's data-protection rules.
- **Design-system packs are trusted input.** A pack's skills are given to the
  agent as they are, including any scripts in them. Only use packs you trust.

See [SECURITY.md](SECURITY.md) for reporting vulnerabilities.

## Repository layout

Every folder has its own README. For how the parts fit together, what talks to
what over the network, and which packages each part uses, see
[docs/architecture.md](docs/architecture.md).

| Folder | What it is |
|---|---|
| [`studio/`](studio/README.md) | The web application: browser UI (`frontend/`) and HTTP server (`backend/`), preview bridge, `.jsx` export |
| [`core/`](core/README.md) | What is the same for every engine: run skeleton, events, skills, documents, paths, preview template |
| [`core/verify/`](core/verify/README.md) | The three gates: code check, render, judge |
| [`engines/`](engines/README.md) | The agent, on GitHub Copilot (`copilot/`) or on any OpenAI-compatible endpoint (`maf/`) |
| [`config/`](config/README.md) | Text and settings the code reads: the agent's brief, each engine's writing note, the default shell, the rule-check map |
| [`design-systems/`](design-systems/README.md) | Design-system packs; `sample/` ships with the project |
| [`tools/`](tools/README.md) | Connection check, pack validation, rule and skill builders, Figma extraction — each tool explained |
| [`benchmark/`](benchmark/README.md) | Runs a fixed prompt set and records gate findings, rounds, time and tokens; latest results in its README |
| [`tests/`](tests/README.md) | All tests, mirroring the folders above |
| `docs/` | Architecture and the design-system pack format |

## Tests

```bash
python tests/run.py
```

The tests call no model and use no network; render and preview tests run a
real Chromium. Each test file runs in its own process; see
[tests/README.md](tests/README.md) for running one folder or one file.

## Contributing

Set-up, test and pull-request rules are in [CONTRIBUTING.md](CONTRIBUTING.md);
security reports go through [SECURITY.md](SECURITY.md).

## License

Figsmith is released under the [Apache License 2.0](LICENSE).
Copyright 2026 Architecht.
