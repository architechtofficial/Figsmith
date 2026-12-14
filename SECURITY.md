# Security policy

## Reporting a vulnerability

Please do not open a public issue for security problems. Use GitHub's private
vulnerability reporting (the **Report a vulnerability** button on the
repository's Security tab). Include what you did, what happened, and the
version or commit you tested. We aim to acknowledge reports within a week.

## What is in scope

Figsmith runs model-written code. The protections that matter most:

- **Preview isolation.** Generated screens are served from `/preview/` with a
  CSP `sandbox` (opaque origin, `connect-src 'none'`), embedded in sandboxed
  iframes, and reach the studio only through the `postMessage` bridge
  (`studio/frontend/preview-bridge.js`). Anything that lets a generated screen read
  studio data, call studio endpoints, or read another screen's files is a
  vulnerability.
- **Render gate.** `core/verify/render.py` opens screens in Chromium on the
  server with network requests blocked except for the template's CDNs, the
  screen's own files and images over https. A way around that block is in
  scope.
- **Request handling.** Cross-site POSTs, host-header checks, request size
  limits, path traversal under `/preview/` and the `out/` folder.
- **Prompt injection that escapes the run's folder** — the agent's file tools
  are scoped to `out/<slug>/`.

## Known limitations

- The render gate lets a screen load images from any `https://` address, so a
  generated screen can make the server send GET requests to https hosts it can
  reach. If the server can reach internal https services, run the studio where
  its network is restricted.
- Design-system packs are trusted: the agent may run scripts contained in a
  pack's skills without asking. Only point `FIGSMITH_DS` at packs you trust.

## Out of scope

- The absence of authentication. The studio is designed to run locally or
  behind your own authentication proxy (see the README).
- Content the model writes into a screen inside the sandbox (that is what the
  sandbox is for), and model costs caused by a user with access to the studio.
- Vulnerabilities in third-party CDN libraries the preview loads (React, MUI,
  Babel) — report those upstream.

## Secrets

Figsmith reads your model key (or `COPILOT_GITHUB_TOKEN`) from the
environment or `.env` and passes it only to the model client. It is never
written to disk, logs or events. The Copilot CLI login made with
`tools/copilot_login.py` is kept by the Copilot CLI under your home folder, not
by Figsmith. Never commit `.env`.
