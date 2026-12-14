"""What keeps the studio and the generated screens apart.

`Host` and `Origin` checks for requests, and the isolation of previews: the
CSP every active preview is served with and the `postMessage` bridge that is
the screen's only way to talk to the studio.
"""

from __future__ import annotations

import os
import pathlib
import re

FRONTEND = pathlib.Path(__file__).resolve().parents[1] / "frontend"

# The generated screen's code is written by the model, and the model reads the
# documents the user uploads: an instruction hidden in a document can make it
# write code into the screen. Because the screen used to be served from the
# same origin as the studio, that code could reach the studio's API, its
# document and the files of other screens. The CSP's `sandbox` puts the
# document in an opaque origin — even if the iframe attribute is forgotten,
# even if the screen is opened in a new tab. There is no `allow-same-origin`:
# the whole isolation depends on its absence. `'unsafe-eval'` is for Babel
# standalone; the external sources are the ones at the top of the template
# (`core/template/index.html`).
PREVIEW_CSP = (
    "sandbox allow-scripts allow-forms allow-modals; "
    "default-src 'none'; "
    "script-src 'unsafe-inline' 'unsafe-eval' https://unpkg.com; "
    "style-src 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob: https:; "
    "media-src 'self' data: blob:; "
    "connect-src 'none'; form-action 'none'; base-uri 'none'; "
    "frame-ancestors 'self'"
)
# Document types in which the browser runs scripts. XML is here too: a
# `<script>` in the XHTML namespace runs even when served as `text/xml`.
# PDF and other documents are not — a CSP can break the browser's PDF viewer.
ACTIVE_TYPES = ("text/html", "image/svg+xml", "application/xhtml+xml",
                 "text/xml", "application/xml")
BRIDGE = FRONTEND / "preview-bridge.js"
_HEAD = re.compile(rb"<head\b[^>]*>", re.I)
_DOCTYPE = re.compile(rb"\A\s*<!doctype[^>]*>", re.I)


def _env_set(name: str, default: list[str]) -> set[str]:
    value = os.environ.get(name) or ""
    items = [x.strip().lower().rstrip("/") for x in value.split(",") if x.strip()]
    return set(items or default)


def allowed_origins(port: int) -> set[str]:
    """`Origin`s a POST may come from.

    There is no authentication; a page on another site could make the user's
    browser send requests to the studio (paid runs, folder deletion). Locally
    that is the studio's own addresses; elsewhere `FIGSMITH_ALLOWED_ORIGINS`.
    """
    return _env_set("FIGSMITH_ALLOWED_ORIGINS",
                    [f"http://127.0.0.1:{port}", f"http://localhost:{port}"])


def allowed_hosts(port: int) -> set[str]:
    """Accepted `Host` headers — against DNS rebinding.

    Even if an attacker's domain resolves to the studio's address, the browser
    writes that domain into `Host`; a host we do not recognise gets no reply.
    """
    return _env_set("FIGSMITH_ALLOWED_HOSTS",
                    [f"127.0.0.1:{port}", f"localhost:{port}"])


def embed_bridge(body: bytes) -> bytes:
    """Embed the inspector bridge in the HTML, right after `<head>`.

    At serve time, not on disk: old screens get the bridge without being
    regenerated, and the render gate still sees the screen without it. With no
    `<head>` it goes at the start of the document — after the doctype, or the
    browser would put the page in quirks mode.
    """
    script = re.sub(r"</(script)", r"<\\/\1", BRIDGE.read_text(encoding="utf-8"),
                    flags=re.I)
    tag = b"<script>" + script.encode("utf-8") + b"</script>"
    if start := _HEAD.search(body):
        at = start.end()
    elif start := _DOCTYPE.search(body):
        at = start.end()
    else:
        at = 0
    return body[:at] + tag + body[at:]
