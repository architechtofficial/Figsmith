# Architecture

How Figsmith is put together: the parts it ships (block diagram), what talks to
what over the network (topology), and which packages each part uses. Every
part has its own README in its folder; this page is the map between them.

## Block diagram

```mermaid
flowchart LR
    user([User in a browser])

    subgraph figsmith [Figsmith — one Python process]
        studio["<b>Studio</b><br/>studio/frontend · studio/backend<br/>web UI · HTTP server · preview bridge · .jsx export"]
        core["<b>Core</b><br/>core/<br/>run skeleton · events · skills · documents · paths"]
        verify["<b>Gates</b><br/>core/verify/<br/>code check · render · judge"]
        engines["<b>Engines</b><br/>engines/copilot · engines/maf<br/>the agent conversation"]
    end

    config[("<b>Config</b><br/>config/<br/>agent brief · default shell · rule-check map")]
    pack[("<b>Design-system pack</b><br/>design-systems/&lt;pack&gt;/<br/>docs · contract · theme · shell · rules")]
    data[("<b>Screens and state</b><br/>out/ · studio state<br/>(FIGSMITH_DATA)")]
    tools["<b>Tools</b><br/>tools/<br/>pack validation · skill and rule builders · Figma extraction"]
    benchmark["<b>Benchmark</b><br/>benchmark/<br/>fixed prompts, scored runs"]

    user -- prompt, attachments --> studio
    studio -- live events, preview --> user
    studio --> core
    core --> engines
    engines -- screen.jsx --> core
    core --> verify
    verify -- findings: next instruction --> engines
    core -- skills built from --> pack
    core --> data
    tools -- build, validate --> pack
    benchmark --> engines
    core -- reads --> config
```

| Block | Folder | What it is | README |
|---|---|---|---|
| Studio | `studio/` | The product a user sees: a single-page web UI (`studio/frontend/`) and the HTTP server behind it (`studio/backend/`). Takes the prompt and attachments, queues runs, streams events live, serves previews in a sandbox, keeps versions and folders, exports `.jsx`. | [studio/README.md](../studio/README.md) |
| Core | `core/` | Everything that is the same whichever engine runs: where a screen is written, how it becomes a page, the event vocabulary the UI reads, skills built from the pack, attachment-to-text conversion. | [core/README.md](../core/README.md) |
| Gates | `core/verify/` | The three checks every screen must pass: static code check, browser render, rule-by-rule judge. Their findings are sent back to the agent. | [core/verify/README.md](../core/verify/README.md) |
| Engines | `engines/` | The agent itself, in two interchangeable implementations: GitHub Copilot SDK, or Microsoft Agent Framework on any OpenAI-compatible endpoint. An engine owns only the conversation with the model. | [engines/README.md](../engines/README.md) |
| Design-system pack | `design-systems/` | Data, not code: the documentation, component contract, theme, app shell and rules of one design system. `sample/` ships with the project. | [design-systems/README.md](../design-systems/README.md) |
| Tools | `tools/` | Command-line helpers run by hand: connect to a model, validate and build a pack, extract a pack from Figma. Not used by the studio at runtime, except the skill builder. | [tools/README.md](../tools/README.md) |
| Config | `config/` | Text and settings the code reads but does not compute: the agent's brief and each engine's writing note, the default app shell, the map from rule topics to code checks. | [config/README.md](../config/README.md) |
| Benchmark | `benchmark/` | Runs a fixed prompt set through the engines and records findings, repair rounds, time and tokens, to compare engines and models. | [benchmark/README.md](../benchmark/README.md) |
| Tests | `tests/` | Unit and integration tests for all of the above. No model calls, no network. | [tests/README.md](../tests/README.md) |

## Network topology

Figsmith runs as one process on one machine. It has no database and no
service of its own on the internet; everything outside the machine is a
third party the user configures or a public CDN.

```mermaid
flowchart LR
    subgraph local [User's machine]
        browser["Browser<br/>studio UI"]
        server["Studio server<br/>127.0.0.1:8081"]
        iframe["Preview iframe<br/>sandboxed, opaque origin"]
        cli["Copilot CLI<br/>child process"]
        chromium["Headless Chromium<br/>render gate"]
        disk[("out/ · studio state<br/>pack folder")]
    end

    copilot["GitHub Copilot API<br/>(GitHub)"]
    llm["OpenAI-compatible endpoint<br/>OpenAI · Azure OpenAI · OpenRouter · Ollama"]
    cdn["unpkg.com<br/>React · MUI · Babel"]
    fonts["fonts.googleapis.com<br/>fonts.gstatic.com"]
    figma["api.figma.com"]
    gh["raw.githubusercontent.com<br/>icon names"]

    browser -- HTTP, SSE --> server
    browser --- iframe
    iframe -- postMessage only --> browser
    iframe -- HTTPS --> cdn
    iframe -- HTTPS --> fonts
    server -- files --> disk
    server -- stdio --> cli
    cli -- HTTPS --> copilot
    server -- HTTPS --> llm
    server -- launches --> chromium
    chromium -- HTTPS, allow-list --> cdn
    chromium -- HTTPS, allow-list --> fonts
    chromium -. images only .-> web["any https:// host"]

    tools["tools/ (run by hand)"] -.-> figma
    tools -.-> gh
```

| From | To | Protocol | When | Notes |
|---|---|---|---|---|
| Browser | Studio server `127.0.0.1:8081` | HTTP; live events as server-sent events | always | Host and origin are checked (`FIGSMITH_ALLOWED_HOSTS`, `FIGSMITH_ALLOWED_ORIGINS`). No authentication: run locally or behind your own proxy. |
| Preview iframe | Studio UI | `postMessage` | always | The only channel between the generated screen and the studio (`studio/frontend/preview-bridge.js`). |
| Preview iframe | `unpkg.com`, Google Fonts | HTTPS | each preview | Allowed by the preview's CSP; nothing else is. |
| Studio server | Copilot CLI | stdio (child process) | `copilot` engine | The Copilot SDK starts the CLI; the CLI holds the login. |
| Copilot CLI | GitHub Copilot API | HTTPS | `copilot` engine | Agent and judge requests, billed to the user's Copilot plan. |
| Studio server | OpenAI-compatible endpoint (`LLM_BASE_URL`) | HTTPS | `maf` engine | Agent and judge requests, with `LLM_API_KEY`. |
| Studio server | Headless Chromium | local process | render gate | Chromium may reach `unpkg.com`, Google Fonts, the screen's own files, and images on any `https://` host; every other request is blocked and reported. Because of the image exception, run the studio where it cannot reach internal https services (see SECURITY.md). |
| `tools/fetch_file.py` | `api.figma.com` | HTTPS | by hand | Only when extracting a pack from Figma (`FIGMA_TOKEN`). |
| `tools/fetch_icons.py` | `raw.githubusercontent.com` | HTTPS | by hand | Downloads the Material Symbols name list once. |

Data that leaves the machine: the prompt, attached documents (as text) and
images, and the pack's skills go to the model endpoint the user configures.
Nothing else is sent anywhere.

## Packages

All Python dependencies are pinned in `requirements.txt`. The direct ones:

| Package | Used by | For |
|---|---|---|
| `github-copilot-sdk` | `engines/copilot/` | Talking to GitHub Copilot through the Copilot CLI |
| `agent-framework-core`, `agent-framework-openai` | `engines/maf/` | The agent loop on an OpenAI-compatible endpoint (Microsoft Agent Framework) |
| `playwright` | `core/verify/render.py`, tests | Headless Chromium for the render gate and the preview tests |
| `pypdf` | `core/documents.py` | Reading attached PDFs |

Everything else in `requirements.txt` is a transitive dependency of these.
Word, Excel and PowerPoint attachments are read with the standard library
(`zipfile`), so they need no package.

In the browser, generated screens use React 18, Material UI 5 and Babel
standalone from `unpkg.com` (versions pinned in `core/template/index.html`).
The studio UI itself is one HTML page with its stylesheet and script beside it
(`studio/frontend/`), with no build step and no JavaScript dependencies.

## A run, step by step

```mermaid
sequenceDiagram
    participant U as User
    participant S as Studio
    participant C as Core
    participant E as Engine
    participant M as Model
    participant G as Gates

    U->>S: prompt (+ attachments)
    S->>C: queue run
    C->>C: build skills from the pack if it changed
    C->>E: generate(prompt)
    E->>M: agent session, skills loaded on demand
    M-->>E: screen.jsx
    E->>G: code check → render → judge
    G-->>E: findings
    E->>M: repair (at most two rounds)
    E-->>C: events, final screen, report
    C-->>S: events
    S-->>U: live timeline, preview, report
```
