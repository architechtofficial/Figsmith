# studio/

The web application: what a user opens in the browser (`frontend/`), and the
HTTP server behind it (`backend/`). Start it from the repository root with:

```bash
python -m studio        # http://127.0.0.1:8081
```

## frontend/

Static files, no build step and no JavaScript dependencies. The server sends
`index.html` on `/` and the stylesheet and script under `/static/`.

| File | What it does |
|---|---|
| `index.html` | The page structure: prompt box, timeline, preview, report, versions, folders, and the `<template>`s the script fills. |
| `css/studio.css` | All of the UI's styles. |
| `js/studio.js` | All of the UI's behaviour: talking to the server, the live event stream, previews, in-place text and icon edits. |
| `preview-bridge.js` | Injected into every preview by the server. The only channel between the generated screen (sandboxed iframe) and the studio, over `postMessage`. |

## backend/

A Python package, standard library only. Each module has one job:

| Module | What it does |
|---|---|
| `app.py` | `main()`: prepares the data folder, starts the background repair and the HTTP server. |
| `server.py` | The HTTP handler: routes, request size and type checks, the live event stream (server-sent events), preview and static file serving. |
| `runs.py` | The run queue (`FIGSMITH_MAX_CONCURRENT_RUNS`, `FIGSMITH_MAX_QUEUE`), starting and cancelling runs, each run's event history, the note a finished run leaves beside its screen. |
| `library.py` | Screens on disk, folders, showcase and icon names; every path built from a request goes through `out_path` or `screen_folder`. |
| `uploads.py` | Validates and decodes a request's images, documents and referenced screens. |
| `security.py` | Accepted `Host` and `Origin` values, the preview CSP and embedding the preview bridge. |
| `maintenance.py` | Startup chores: creates the data folder and puts back screens a crash left half-finished. |
| `logs.py` | One JSON log line per event on stdout. |
| `report.py` | Reads a run's report (`## Components Used`, `## Open Questions`) and checks its claims against the design system. |
| `exporter.py` | Adds the `import` lines back to `screen.jsx` so it can be pasted into a React + MUI project (`/download`). |

## HTTP routes

| Method | Route | Purpose |
|---|---|---|
| GET | `/`, `/health` | UI; liveness check |
| GET | `/static/css/…`, `/static/js/…` | The UI's stylesheet and script |
| GET | `/engines`, `/models` | Engines offered and, for Copilot, the models available |
| GET | `/events` | Live events of a run (server-sent events) |
| GET | `/screens`, `/screen`, `/folders`, `/icons` | Stored screens, one screen with its versions, folder tree, icon names |
| GET | `/preview/<slug>/…` | A screen's preview page, sandboxed |
| GET | `/download` | A screen as a `.jsx` file |
| POST | `/generate` | Start a run (prompt, attachments, engine, model, parent screen) |
| POST | `/cancel` | Cancel a run |
| POST | `/folder`, `/icon`, `/text`, `/revert`, `/hide` | Folder changes, icon and text edits without the model, version actions |

Every POST must come from an allowed origin and host; see "Security model" in
the main README.

## Depends on

`core/` (run skeleton, events, documents, paths) and, through
`core/engines.py`, one of the engines in `engines/`. Tests: `tests/studio/`.
