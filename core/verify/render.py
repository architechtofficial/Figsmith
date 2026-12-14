"""Render gate — does the generated screen actually open, and what does it look like?

    python -m core.verify.render out/<screen>

The static gate reads the source; this one runs it. Both are needed: valid
component names still produce a blank page if the JSX does not parse, and the
earlier run failed exactly that way — the agent appended its markdown report to
the component file and Babel refused the whole script.

Writes `preview.png` next to the screen, which doubles as what the user shows
in the meeting.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import http.server
import json
import os
import pathlib
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

# Failures that say nothing about the screen: a missing favicon is not a defect.
IGNORED_ERRORS = ("favicon.ico",)

# The CDN scripts have to arrive and Babel has to compile before anything
# renders, so a fixed short wait would report a false blank page.
NETWORK_IDLE_MS = 15_000
RENDER_SETTLE_MS = 1_500
# Longest lifetime of the render process. Waiting on the network takes 30 s
# over two attempts; anything beyond that is the screen itself — a page that
# locks up becomes a finding when this time runs out.
RENDER_TIMEOUT_S = 60

# Finding for a preview that could not open because of the network. The engine
# looks for this text: the agent cannot fix it, so it must not trigger a repair round.
NETWORK_FINDING = "preview could not load (network)"
# Resource types the template pulls from outside: React, MUI, Babel, fonts.
# An external image the screen adds itself is not among them — that is the
# screen's own defect.
_TEMPLATE_RESOURCES = ("script", "stylesheet", "font")
# One retry: a momentary CDN hiccup should not end the run with a finding, but
# a permanent block should not make us wait more than twice as long either.
ATTEMPTS = 2
# The model writes the screen's code and this gate runs it on the server's
# machine: the code could send requests to the studio itself
# (`http://127.0.0.1:8081/generate`) or to somewhere else on the internal
# network. The screen's own local server, `data:`/`blob:` and the template's
# external resources pass; so do external images (possibly the screen's
# defect, but not a request that matters). Prefix match, trailing `/` included:
# `https://unpkg.com.evil.example/` must not pass.
ALLOWED_ORIGINS = ("https://unpkg.com/", "https://fonts.googleapis.com/",
                   "https://fonts.gstatic.com/")
BLOCKED_FINDING = "disallowed network request blocked"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    # The default prints every request to stderr as plain text. The studio's
    # log is one JSON object per line; when the two streams merge in a
    # container these lines became records log tooling could not parse.
    def log_message(self, *args) -> None:
        return


@contextlib.contextmanager
def serve(directory: pathlib.Path):
    """A localhost server for the screen — file:// is blocked for scripts."""
    handler = functools.partial(_QuietHandler, directory=str(directory))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        # Close the listening socket too; in the long-lived studio process
        # every render used to leak a file descriptor.
        server.server_close()


def probe(
    screen_dir: pathlib.Path, width: int = 1440, height: int = 900,
    cancel: threading.Event | None = None,
) -> tuple[list[str], bool]:
    """(console errors, blank) — the gate's result, for callers that act on it.

    If the preview could not open because of the network, a single error is
    returned (starting with `NETWORK_FINDING`) and the page does not count as
    blank: we know nothing about the screen, and saying "blank" would make the
    agent fix a defect that does not exist.

    Runs in a separate process and waits at most `RENDER_TIMEOUT_S`. After the
    page opens, `evaluate` and `screenshot` never returned if the screen's main
    thread was locked (`useEffect(() => { while (true) {} })`): the render
    gate, the run's slot and Chromium were held forever. A process tree can be
    killed from outside; a Playwright call in the same process cannot. When
    `cancel` (the cancel event) is set the process is terminated at once, so
    Chromium does not outlive a cancelled run.
    """
    page_file = screen_dir / "index.html"
    if not page_file.exists():
        raise SystemExit(f"not found: {page_file}")
    # Module settings changed by tests and callers are passed on to the child process.
    command = [sys.executable, "-m", "core.verify.render", str(screen_dir.resolve()),
             "--json", "--width", str(width), "--height", str(height),
             "--network-wait-ms", str(NETWORK_IDLE_MS),
             "--allowed-origins", json.dumps(list(ALLOWED_ORIGINS))]
    # Started as a module from the repository root, so `core` is importable
    # in the child without touching `sys.path`.
    root = pathlib.Path(__file__).resolve().parents[2]
    proc = subprocess.Popen(command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, encoding="utf-8", errors="replace")
    deadline = time.monotonic() + RENDER_TIMEOUT_S
    try:
        while True:
            try:
                out, err = proc.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    _kill_tree(proc)
                    return ["render cancelled"], False
                if time.monotonic() >= deadline:
                    _kill_tree(proc)
                    # Does not start with `NETWORK_FINDING`: it is the screen's
                    # defect, not the network's, so a repair round should open.
                    return [f"screen could not be drawn within {RENDER_TIMEOUT_S} s — "
                            "possibly an infinite loop or a locked-up effect"], False
    except BaseException:
        _kill_tree(proc)
        raise
    try:
        outcome = json.loads(out.strip().splitlines()[-1])
        return list(outcome["errors"]), bool(outcome["blank"])
    except (IndexError, KeyError, TypeError, ValueError):
        raise RuntimeError(f"render process returned no result (exit {proc.returncode}): "
                           f"{(err or '').strip()[-500:]}") from None


def _probe_here(screen_dir: pathlib.Path, width: int, height: int
                  ) -> tuple[list[str], bool]:
    """The real work of `probe`, run in the child process."""
    errors, _, rendered, text_length, network = _load(screen_dir, width, height)
    if network:
        return [network], False
    return errors, rendered == 0 or text_length < 40


def _family(pid: int) -> list[int]:
    """`pid` and all its descendants, via `ps` (POSIX)."""
    try:
        table = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return [pid]
    children: dict[int, list[int]] = {}
    for row in table.splitlines():
        parts = row.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            children.setdefault(int(parts[1]), []).append(int(parts[0]))
    found, queue = [], [pid]
    while queue:
        current = queue.pop()
        found.append(current)
        queue.extend(children.get(current, []))
    return found


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the render process together with the Playwright driver and Chromium.

    Killing only the Python process is not enough: Playwright starts Chromium
    in its own process group and the driver cannot clean up when it dies of
    SIGKILL. The tree is read before killing; a child whose parent dies is
    re-parented under another process and drops out of the tree.
    """
    if proc.poll() is None:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True)
        else:
            for pid in _family(proc.pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
    proc.kill()
    try:
        proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _external_resource(request, base: str) -> bool:
    return request.resource_type in _TEMPLATE_RESOURCES and not request.url.startswith(base)


def _short(url: str) -> str:
    parca = urllib.parse.urlsplit(url)
    return f"{parca.netloc}{parca.path}"[:110]


def allowed(url: str, base: str, resource_type: str = "") -> bool:
    """Whether the screen may make this request (see `ALLOWED_ORIGINS`)."""
    if url == base or url.startswith(base + "/"):
        return True
    if url.startswith(("data:", "blob:", "about:")):
        return True
    if url.startswith(ALLOWED_ORIGINS):
        return True
    return resource_type == "image" and url.startswith("https://")


# Handlers are built with closure factories: Playwright passes a route handler
# as many arguments as it has parameters, and parameters with defaults count —
# `lambda route, errors=errors:` would receive the request as its second argument.
def _network_guard(base: str, errors: list[str], blocked: set[str]):
    def handle(route) -> None:
        request = route.request
        if allowed(request.url, base, request.resource_type):
            route.continue_()
            return
        if request.url not in blocked:
            blocked.add(request.url)
            errors.append(f"{BLOCKED_FINDING}: {request.method} {_short(request.url)}")
        route.abort("blockedbyclient")
    return handle


def _socket_guard(errors: list[str]):
    def handle(ws) -> None:
        errors.append(f"{BLOCKED_FINDING}: WS {_short(ws.url)}")
        ws.close()
    return handle


def _console(errors: list[str], blocked: set[str]):
    def handle(message) -> None:
        if message.type != "error":
            return
        if any(skip in message.text for skip in IGNORED_ERRORS):
            return
        # The "Failed to load resource" line of a request we cut off: its
        # finding is already written, no need to count it twice.
        if (message.location or {}).get("url") in blocked:
            return
        errors.append(message.text)
    return handle


def _failed(base: str, network: list[str], blocked: set[str]):
    def handle(request) -> None:
        # A request we cut off is not a network failure; if counted,
        # `NETWORK_FINDING` would skip the repair round and the screen's
        # defect would be blamed on the network.
        if request.url in blocked:
            return
        if _external_resource(request, base):
            network.append(f"{_short(request.url)} ({request.failure})")
    return handle


def _template_trace(base: str, pending: set):
    """Resources of the template (script, style, font) that have still not arrived."""
    def started(request) -> None:
        if _external_resource(request, base):
            pending.add(request)

    def finished(request) -> None:
        pending.discard(request)
    return started, finished


def _load(screen_dir: pathlib.Path, width: int, height: int):
    """(errors, title, rendered, text_length, network failure or "")."""
    page_file = screen_dir / "index.html"
    if not page_file.exists():
        raise SystemExit(f"not found: {page_file}")

    with serve(screen_dir) as base, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        # The browser is closed in every case: a Chromium left open after a
        # timeout is the next run's memory in a single-replica container.
        try:
            for attempt in range(1, ATTEMPTS + 1):
                errors: list[str] = []
                # If the template's CDN resources did not arrive, the console
                # errors that follow ("React is not defined") are the network's
                # problem, not the screen's. Handing them to the agent as
                # something to fix would burn a model round on something it
                # cannot fix.
                network: list[str] = []
                blocked: set[str] = set()
                pending: set = set()
                # A fresh page per attempt: the old one's half-finished requests
                # should not be cancelled and land in the new one's tally as "failed".
                page = browser.new_page(viewport={"width": width, "height": height})
                page.route("**/*", _network_guard(base, errors, blocked))
                page.route_web_socket("**/*", _socket_guard(errors))
                page.on("console", _console(errors, blocked))
                page.on("pageerror", lambda error, errors=errors: errors.append(str(error)))
                page.on("requestfailed", _failed(base, network, blocked))
                started, finished = _template_trace(base, pending)
                page.on("request", started)
                page.on("requestfinished", finished)
                page.on("requestfailed", finished)
                page.on("response", lambda response, network=network: (
                    network.append(f"{_short(response.url)} (HTTP {response.status})")
                    if response.status >= 400 and _external_resource(response.request, base)
                    else None))
                try:
                    page.goto(f"{base}/index.html", wait_until="networkidle",
                              timeout=NETWORK_IDLE_MS)
                except PlaywrightTimeout:
                    # An uncaught timeout used to end the whole run as "ended
                    # with an error"; the screen may have been fine, only the
                    # CDN did not arrive. But the cause is not always the
                    # network: if the template's resources arrived, it is the
                    # screen itself holding things up — a request that never
                    # ends or a script that never finishes loading. That
                    # finding must go to the agent, not skip the repair round
                    # as a network problem.
                    seconds = NETWORK_IDLE_MS // 1000
                    if pending:
                        missing = _short(next(iter(pending)).url)
                        network.append(f"page did not load within {seconds} s, {missing} did not arrive")
                    elif not network:
                        errors.append(f"page did not finish loading within {seconds} s — the template's "
                                      "resources arrived; the screen is waiting on a request that "
                                      "never ends or a script that locks up")
                if not network:
                    break
                page.close()
            if network:
                return errors, "", 0, 0, f"{NETWORK_FINDING}: {network[0]}"[:200]

            page.wait_for_timeout(RENDER_SETTLE_MS)
            # The icon font is only requested once the screen is drawn; a
            # network problem can show up during this wait too.
            if network:
                return errors, "", 0, 0, f"{NETWORK_FINDING}: {network[0]}"[:200]

            # A page that throws still has a <div id="root">; what matters is
            # whether React put anything inside it.
            rendered = page.evaluate("document.getElementById('root')?.children.length ?? 0")
            text_length = page.evaluate("document.body.innerText.trim().length")
            title = page.title()

            shot = screen_dir / "preview.png"
            page.screenshot(path=str(shot), full_page=True)
        finally:
            browser.close()

    return errors, title, rendered, text_length, ""


def render(screen_dir: pathlib.Path, width: int, height: int) -> int:
    errors, title, rendered, text_length, network = _load(screen_dir, width, height)
    page_file = screen_dir / "index.html"
    shot = screen_dir / "preview.png"

    if network:
        print(f"page       : {page_file}")
        print(f"  ✗ {network}")
        print("\nRESULT: PREVIEW COULD NOT LOAD (NETWORK)")
        return 1

    print(f"page       : {page_file}")
    print(f"title      : {title}")
    print(f"root nodes : {rendered}")
    print(f"text       : {text_length} characters")
    print(f"image      : {shot}")
    for error in errors[:10]:
        print(f"  ✗ {error.splitlines()[0][:160]}")

    blank = rendered == 0 or text_length < 40
    if blank:
        print("  ✗ screen rendered blank")
    print()
    ok = not errors and not blank
    print("RESULT: RENDER OK" if ok else f"RESULT: {len(errors)} console errors")
    return 0 if ok else 1


def main() -> None:
    global NETWORK_IDLE_MS, ALLOWED_ORIGINS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screen_dir")
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--height", type=int, default=900)
    # For `probe`'s child process: the result goes to stdout as one line of JSON.
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--network-wait-ms", type=int)
    parser.add_argument("--allowed-origins", help="JSON list")
    args = parser.parse_args()
    if args.network_wait_ms:
        NETWORK_IDLE_MS = args.network_wait_ms
    if args.allowed_origins is not None:
        ALLOWED_ORIGINS = tuple(json.loads(args.allowed_origins))
    if args.json:
        errors, blank = _probe_here(pathlib.Path(args.screen_dir), args.width, args.height)
        # ASCII: stays intact whatever the Windows console code page is.
        print(json.dumps({"errors": errors, "blank": blank}))
        sys.exit(0)
    sys.exit(render(pathlib.Path(args.screen_dir), args.width, args.height))


if __name__ == "__main__":
    main()
