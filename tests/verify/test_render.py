"""Render gate with no network: it produces a finding and does not bring the run down.

    python -m unittest tests/verify/test_render.py

With a real Chromium and no internet: the "CDN" is either a local server that
accepts the connection and never answers (a black hole, `page.goto` times out)
or a name that never resolves (`.invalid`). A copy of the real template is also
pointed at the same black hole and passed through `screen.verify` — the finding
the engine sees is exactly this one.
"""

from __future__ import annotations

import http.server
import os
import pathlib
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
from core import screen
from core.verify import render


class BlackHole(http.server.BaseHTTPRequestHandler):
    """Accepts the connection and does not answer — an unreachable CDN."""

    def do_GET(self):  # noqa: N802 (http.server name)
        time.sleep(30)

    def log_message(self, *args):
        return None


def page_html(body: str) -> str:
    return f"<!doctype html><html><head><title>t</title>{body}</head><body>" \
           "<div id='root'><p>The summary of the application sits here, " \
           "the screen text is longer than forty characters.</p></div></body></html>"


class NoNetwork(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), BlackHole)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.cdn = f"http://127.0.0.1:{port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.screen = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-render-"))
        self.old = render.NETWORK_IDLE_MS
        render.NETWORK_IDLE_MS = 1_500
        # The fake CDNs are added to the allowed origins: what is tried here is
        # an unreachable CDN, not a disallowed request.
        self.old_origins = render.ALLOWED_ORIGINS
        render.ALLOWED_ORIGINS = (*render.ALLOWED_ORIGINS, f"{self.cdn}/",
                                  "https://cdn.figsmith.invalid/")

    def tearDown(self):
        render.NETWORK_IDLE_MS = self.old
        render.ALLOWED_ORIGINS = self.old_origins
        shutil.rmtree(self.screen, ignore_errors=True)

    def test_timeout_becomes_a_finding(self):
        (self.screen / "index.html").write_text(
            page_html(f"<script src='{self.cdn}/react.production.min.js'></script>"), encoding="utf-8")
        started = time.time()
        errors, blank = render.probe(self.screen)
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith(render.NETWORK_FINDING), errors)
        self.assertFalse(blank)
        # Retried once: two timeouts, not an endless wait.
        self.assertLess(time.time() - started, 15)

    def test_unresolvable_name_becomes_a_finding(self):
        (self.screen / "index.html").write_text(
            page_html("<script src='https://cdn.figsmith.invalid/react.js'></script>"), encoding="utf-8")
        errors, blank = render.probe(self.screen)
        self.assertEqual(len(errors), 1)
        self.assertIn(render.NETWORK_FINDING, errors[0])
        self.assertIn("cdn.figsmith.invalid", errors[0])
        self.assertFalse(blank)

    def test_page_needing_no_network_behaves_as_before(self):
        (self.screen / "index.html").write_text(page_html(""), encoding="utf-8")
        self.assertEqual(render.probe(self.screen), ([], False))
        self.assertTrue((self.screen / "preview.png").exists())

    def test_template_arrived_screen_is_waiting_not_network(self):
        # The page has no template resources; the screen's own image never
        # arrives and the page times out without the network going idle. Not a
        # network failure: the screen's defect, a repair round should open.
        (self.screen / "index.html").write_text(
            page_html("").replace("</p>", f"</p><img src='{self.cdn}/slow.png'>"),
            encoding="utf-8")
        errors, blank = render.probe(self.screen)
        self.assertFalse(any(render.NETWORK_FINDING in h for h in errors), errors)
        self.assertTrue(any("did not finish loading" in h for h in errors), errors)
        self.assertFalse(blank)

    def test_real_template_in_a_black_hole(self):
        # A copy of the template: unpkg and Google Fonts pointed at the black hole.
        template = self.screen / "template.html"
        template.write_text(screen.TEMPLATE.read_text(encoding="utf-8")
                          .replace("https://unpkg.com", self.cdn)
                          .replace("https://fonts.googleapis.com", self.cdn))
        target = self.screen / "screen"
        target.mkdir()
        # The smallest screen that passes the static gate: only then does the
        # render gate get its turn.
        (target / screen.SCREEN_FILE).write_text(
            "function Screen() {\n  return (\n"
            "    <Container maxWidth=\"lg\" sx={{ pb: 3 }}>\n"
            "      <Box sx={{ maxWidth: 800, mx: 'auto' }}>\n"
            "        <Typography variant=\"body1\">Hello</Typography>\n"
            "      </Box>\n    </Container>\n  );\n}\n", encoding="utf-8")
        old_template, screen.TEMPLATE = screen.TEMPLATE, template
        try:
            screen.assemble(target, "Test")
            findings = screen.verify(target)
        finally:
            screen.TEMPLATE = old_template
        self.assertEqual(len(findings), 1, findings)
        self.assertIn(render.NETWORK_FINDING, findings[0])


def playwright_chromiums() -> set[int]:
    """Open processes of the Chromium Playwright installed (POSIX)."""
    table = subprocess.run(["ps", "-A", "-o", "pid=,command="], capture_output=True,
                           text=True, encoding="utf-8", errors="replace").stdout
    return {int(row.split(None, 1)[0]) for row in table.splitlines()
            if "ms-playwright" in row and "chrom" in row.lower()}


@unittest.skipIf(os.name == "nt", "process counting uses `ps`")
class InfiniteLoop(unittest.TestCase):
    """A screen that locks the main thread does not hold the gate forever."""

    # Same moment as `React.useEffect(() => { while (true) {} }, [])`: once the
    # page has loaded the main thread never comes back.
    LOCK = ("<script>addEventListener('load', () => "
             "setTimeout(() => { while (true) {} }, 50));</script>")

    def setUp(self):
        self.screen = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-render-"))
        (self.screen / "index.html").write_text(page_html(self.LOCK), encoding="utf-8")
        self.old = (render.NETWORK_IDLE_MS, render.RENDER_TIMEOUT_S)
        render.NETWORK_IDLE_MS, render.RENDER_TIMEOUT_S = 1_500, 6
        self.before = playwright_chromiums()

    def tearDown(self):
        render.NETWORK_IDLE_MS, render.RENDER_TIMEOUT_S = self.old
        shutil.rmtree(self.screen, ignore_errors=True)

    def leftover_chromium(self) -> set[int]:
        deadline = time.monotonic() + 5
        while (left := playwright_chromiums() - self.before) and time.monotonic() < deadline:
            time.sleep(0.2)
        return left

    def test_when_time_runs_out_finding_and_no_chromium_left(self):
        started = time.monotonic()
        errors, blank = render.probe(self.screen)
        self.assertLess(time.monotonic() - started, render.RENDER_TIMEOUT_S + 5)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("could not be drawn within 6 s", errors[0])
        # Not a network finding: the agent should fix it.
        self.assertFalse(errors[0].startswith(render.NETWORK_FINDING))
        self.assertFalse(blank)
        self.assertEqual(self.leftover_chromium(), set())

    def test_cancel_stops_the_process_at_once(self):
        cancel = threading.Event()
        threading.Timer(1.0, cancel.set).start()
        render.RENDER_TIMEOUT_S = 60
        started = time.monotonic()
        errors, _ = render.probe(self.screen, cancel=cancel)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(errors, ["render cancelled"])
        self.assertEqual(self.leftover_chromium(), set())


class Recorder(http.server.BaseHTTPRequestHandler):
    """A local server standing in for the studio: it records every request."""

    received: list[str] = []

    def _record(self):
        Recorder.received.append(f"{self.command} {self.path}")
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = _record  # noqa: N815 (http.server name)

    def log_message(self, *args):
        return None


class DisallowedRequest(unittest.TestCase):
    """The screen's code cannot reach the studio or the internal network at the render gate."""

    @classmethod
    def setUpClass(cls):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Recorder)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.studio = f"http://127.0.0.1:{port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.screen = pathlib.Path(tempfile.mkdtemp(prefix="figsmith-render-"))
        Recorder.received = []

    def tearDown(self):
        shutil.rmtree(self.screen, ignore_errors=True)

    def test_request_does_not_reach_the_studio(self):
        (self.screen / "index.html").write_text(page_html(
            "<script>"
            f"fetch('{self.studio}/generate', {{method: 'POST', body: '{{}}'}})"
            ".catch(() => {});"
            f"new Image().src = '{self.studio}/folder';"
            "</script>"), encoding="utf-8")
        errors, blank = render.probe(self.screen)
        self.assertEqual(Recorder.received, [])
        blocked = [h for h in errors if h.startswith(render.BLOCKED_FINDING)]
        self.assertEqual(len(blocked), 2, errors)
        self.assertTrue(any("POST" in h and "/generate" in h for h in blocked), blocked)
        self.assertTrue(any("/folder" in h for h in blocked), blocked)
        # The screen's defect: counted as a network failure, no repair round would open.
        self.assertFalse(any(h.startswith(render.NETWORK_FINDING) for h in errors), errors)
        # The "Failed to load resource" console lines of the cut-off requests
        # are not counted separately.
        self.assertEqual(errors, blocked)
        self.assertFalse(blank)


class Allowed(unittest.TestCase):
    BASE = "http://127.0.0.1:40123"

    def test_allowed(self):
        for url in (f"{self.BASE}/index.html", f"{self.BASE}/images/g1.png",
                    "data:image/png;base64,AAAA", "blob:http://127.0.0.1:40123/x",
                    "about:blank", "https://unpkg.com/react@18.3.1/umd/react.js",
                    "https://fonts.googleapis.com/css2?family=Roboto",
                    "https://fonts.gstatic.com/s/roboto/v1.woff2"):
            self.assertTrue(render.allowed(url, self.BASE, "script"), url)
        self.assertTrue(render.allowed("https://example.com/logo.png", self.BASE, "image"))

    def test_disallowed(self):
        for url in ("http://127.0.0.1:8081/generate",
                    # prefix trap: the allowed origin's name sits at the start of another domain
                    "https://unpkg.com.evil.example/x.js",
                    "https://fonts.googleapis.com.evil.example/css",
                    # another port on the same host, or a digit appended to the base port
                    "http://127.0.0.1:401234/index.html",
                    "http://example.com/logo.png"):
            self.assertFalse(render.allowed(url, self.BASE, "script"), url)
        # An external image passes over `https:`; not as a script, and not over `http:`.
        self.assertFalse(render.allowed("https://example.com/x.js", self.BASE, "script"))
        self.assertFalse(render.allowed("http://example.com/logo.png", self.BASE, "image"))


if __name__ == "__main__":
    unittest.main()
