"""Isolation of the preview: headers, the bridge, and the results in a real browser.

    python -m unittest tests/studio/test_preview.py -v

The generated screen's code is written by the model; it must not be able to
reach the studio's API, its document or the files of other screens. The header
tests use real HTTP; the isolation itself is tested with a real Chromium,
because what is measured is what the browser does with that header. The screen
asks for no CDN, so the test does not go out to the internet. The data root is
a temporary folder; nothing is written to the repository's `out/`.
"""

from __future__ import annotations

import base64
import http.client
import os
import random
import shutil
import tempfile
import threading
import unittest

DATA_DIR = tempfile.mkdtemp(prefix="figsmith-preview-")
# `paths` reads the data root at import time; before the server. If another
# test module was loaded first in the same process its root wins — the tests
# take their paths from `library.OUT`.
os.environ.setdefault("FIGSMITH_DATA", DATA_DIR)

from studio.backend import library, logs, maintenance, security, server  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

HOST = "127.0.0.1"
PORT = 0
SLUG = "isolation-check"
# A 1×1 transparent PNG: to see that the screen's own image arrives under `img-src 'self'`.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=")
# A small screen written by hand with the classes MUI leaves in the DOM: the
# bridge derives the name from these classes, not from the source.
PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Isolation</title>
</head>
<body>
<div id="root">
  <div class="MuiPaper-root MuiCard-root" style="padding:16px">
    <p class="MuiTypography-root">Summary of the order</p>
    <button class="MuiButtonBase-root MuiButton-root" style="padding:6px 16px">Submit</button>
  </div>
  <img id="picture" src="images/g1.png" alt="">
</div>
</body>
</html>
"""
_SERVER: server.Server | None = None
_POSTS: list[str] = []
_SAVED: dict = {}


def setUpModule() -> None:
    global PORT, _SERVER
    _SAVED.update(log=logs.log, post=server.Handler.do_POST)
    logs.log = lambda *a, **k: None

    def counting_post(self):
        _POSTS.append(self.path)
        return _SAVED["post"](self)
    server.Handler.do_POST = counting_post

    maintenance.prepare_data_root()
    screen_dir = library.OUT / SLUG
    (screen_dir / "images").mkdir(parents=True, exist_ok=True)
    (screen_dir / "index.html").write_text(PAGE, encoding="utf-8")
    (screen_dir / "images" / "g1.png").write_bytes(PNG)
    (screen_dir / "notes.txt").write_text("<script>alert(1)</script>", encoding="utf-8")
    for port in random.sample(range(19000, 20000), 50):
        try:
            _SERVER = server.Server((HOST, port), server.Handler)
            PORT = port
            break
        except OSError:
            continue
    else:
        raise RuntimeError("no free port in the 19000-19999 range")
    threading.Thread(target=_SERVER.serve_forever, daemon=True).start()


def tearDownModule() -> None:
    if _SERVER:
        _SERVER.shutdown()
        _SERVER.server_close()
    logs.log = _SAVED["log"]
    server.Handler.do_POST = _SAVED["post"]
    shutil.rmtree(library.OUT / SLUG, ignore_errors=True)
    shutil.rmtree(DATA_DIR, ignore_errors=True)


def fetch(path: str) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection(HOST, PORT, timeout=10)
    connection.request("GET", path)
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response.status, {k.lower(): v for k, v in response.getheaders()}, body


class Headers(unittest.TestCase):
    def test_html_is_isolated(self):
        status, headers, _ = fetch(f"/preview/{SLUG}/index.html")
        self.assertEqual(status, 200)
        csp = headers["content-security-policy"]
        self.assertTrue(csp.startswith("sandbox allow-scripts"), csp)
        self.assertNotIn("allow-same-origin", csp)
        self.assertIn("connect-src 'none'", csp)
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["cache-control"], "no-store")

    def test_bridge_after_head_disk_unchanged(self):
        _, _, body = fetch(f"/preview/{SLUG}/index.html")
        bridge = security.BRIDGE.read_text(encoding="utf-8")
        self.assertIn(b"<head><script>" + bridge.encode() + b"</script>\n<meta charset",
                      body)
        self.assertEqual((library.OUT / SLUG / "index.html").read_text(encoding="utf-8"),
                         PAGE)

    def test_non_html_file(self):
        status, headers, body = fetch(f"/preview/{SLUG}/notes.txt")
        self.assertEqual(status, 200)
        self.assertNotIn("content-security-policy", headers)
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(body, b"<script>alert(1)</script>")

    def test_bridge_placement(self):
        tag = b"<script>" + security.BRIDGE.read_text(encoding="utf-8").encode() + b"</script>"
        self.assertTrue(security.embed_bridge(b"<HEAD lang=en><title>x</title>")
                        .startswith(b"<HEAD lang=en>" + tag))
        # `<header>` is not a `<head>`; with no head it goes after the doctype.
        self.assertEqual(security.embed_bridge(b"<!DOCTYPE html><header>x</header>"),
                         b"<!DOCTYPE html>" + tag + b"<header>x</header>")
        self.assertEqual(security.embed_bridge(b"<p>x</p>"), tag + b"<p>x</p>")


class Browser(unittest.TestCase):
    """A real Chromium: what the header and the bridge do in the browser."""

    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.page = self.browser.new_page()
        # A page on the studio's origin: the screen is embedded from there.
        self.page.goto(f"http://{HOST}:{PORT}/health")
        _POSTS.clear()

    def tearDown(self):
        self.page.close()

    def embed(self, sandbox: bool):
        attribute = "f.setAttribute('sandbox', 'allow-scripts allow-forms allow-modals');" \
            if sandbox else ""
        self.page.evaluate(
            "src => new Promise(done => {"
            "  window.__messages = [];"
            "  window.addEventListener('message', e => window.__messages.push(e.data));"
            "  const f = document.createElement('iframe');"
            f"  {attribute}"
            "  f.onload = () => done();"
            "  f.src = src; document.body.append(f);"
            "})", f"/preview/{SLUG}/index.html")
        frame = next(c for c in self.page.frames if c.url.endswith("/index.html"))
        frame.wait_for_function("document.getElementById('picture').complete")
        return frame

    def test_isolated_even_without_the_sandbox_attribute(self):
        frame = self.embed(sandbox=False)
        self.assertEqual(frame.evaluate("window.origin"), "null")
        self.assertEqual(frame.evaluate(
            "(() => { try { return parent.document.title, 'reached'; }"
            "         catch (e) { return e.name; } })()"), "SecurityError")
        result = frame.evaluate(
            "fetch('/folder', {method: 'POST', mode: 'no-cors', body: '{}'})"
            ".then(() => 'sent', e => 'rejected')")
        self.assertEqual(result, "rejected")
        self.assertEqual(_POSTS, [])
        # In an opaque origin storage throws; the bridge's in-memory fallback kicks in.
        self.assertEqual(frame.evaluate(
            "localStorage.setItem('a', '1'), sessionStorage.setItem('b', '2'),"
            "[localStorage.getItem('a'), sessionStorage.getItem('b'), localStorage.length]"),
            ["1", "2", 1])
        # The screen's own image (`img-src 'self'`) arrives in the opaque origin too.
        self.assertEqual(frame.evaluate("document.getElementById('picture').naturalWidth"), 1)

    def wait_for_message(self, type_: str) -> dict:
        self.page.wait_for_function(
            "type => window.__messages.some(m => m && m.type === type)", arg=type_, timeout=5000)
        return self.page.evaluate(
            "type => window.__messages.filter(m => m && m.type === type).pop()", type_)

    def send(self, data: dict) -> None:
        self.page.evaluate(
            "v => document.querySelector('iframe').contentWindow.postMessage("
            "  Object.assign({channel: 'figsmith'}, v), '*')", data)

    def test_inspector_tree_and_selection(self):
        self.embed(sandbox=True)
        self.send({"type": "inspector", "open": True})
        self.send({"type": "tree"})
        tree = self.wait_for_message("tree")
        self.assertEqual(tree["channel"], "figsmith")
        names = [n["name"] for n in tree["nodes"]]
        self.assertEqual(names, ["Card", "Typography", "Button"])
        self.assertEqual([n["depth"] for n in tree["nodes"]], [0, 1, 1])
        button = next(n for n in tree["nodes"] if n["name"] == "Button")
        self.assertEqual(button["text"], "Submit")

        self.send({"type": "treeSelect", "i": button["i"]})
        selection = self.wait_for_message("selection")
        self.assertEqual(selection["name"], "Button")
        self.assertEqual(selection["inside"], "Card")
        self.assertEqual(selection["text"], "Submit")
        measures = dict(selection["measures"])
        self.assertIn("size", measures)
        self.assertEqual(measures["padding"], "6px 16px")

    def test_message_sent_to_itself_is_not_heard(self):
        # The bridge listens only to `window.parent`: the screen's own code
        # cannot open the inspector and ask for the tree.
        frame = self.embed(sandbox=True)
        frame.evaluate("window.postMessage({channel: 'figsmith', type: 'tree'}, '*')")
        self.page.wait_for_timeout(300)
        self.assertEqual(self.page.evaluate("window.__messages.length"), 0)


if __name__ == "__main__":
    unittest.main()
