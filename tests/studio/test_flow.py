"""Tests for the live stream — with a fake engine, no model calls.

    python -m unittest tests/studio/test_flow.py -v

The real server runs in a thread and is talked to over real HTTP: the bugs
showed up in the stream's framing, in the headers and in how the connection
closes, none of which is visible in a test that calls `_stream` directly. The
engine is fake: its scenario is steps with gates between them, and when the
test opens a gate the run carries on. The data root is a temporary folder;
nothing is written to the repository's `out/`.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import pathlib
import random
import shutil
import socket
import tempfile
import threading
import time
import unittest

DATA_DIR = tempfile.mkdtemp(prefix="figsmith-flow-")
# `paths` reads the data root at import time; before the server.
os.environ["FIGSMITH_DATA"] = DATA_DIR

from studio.backend import library, logs, maintenance, runs, server  # noqa: E402
from core import events  # noqa: E402

TIMEOUT = 10  # the longest to wait for a condition to hold, in seconds


def wait_for(condition, timeout: float = TIMEOUT) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("the expected state was not reached")
        time.sleep(0.01)


class Scenario:
    """A run's events: `steps[i]` tool calls, with gates in between.

    `gates[i]` is the event that holds the run after the i-th chunk; when the
    test opens it, the run moves on to the next chunk.
    """

    def __init__(self, steps: list[int], blow_up: bool = False):
        self.steps = steps
        self.gates = [threading.Event() for _ in steps[1:]]
        self.started = threading.Event()
        self.blow_up = blow_up

    def open(self) -> None:
        for gate in self.gates:
            gate.set()


class FakeEngine:
    """Looks like an engine from `core/engines.py`; `load()` is itself."""

    id = "fake"

    def __init__(self):
        self.scenarios: dict[str, Scenario] = {}
        self.started: list[str] = []

    def load(self):
        return self

    def models(self) -> list[dict]:
        return []

    async def generate(self, prompt, *, emit, parent=None, **_):
        scenario = self.scenarios[prompt]
        self.started.append(prompt)
        scenario.started.set()
        emit(events.Event(events.RUN_START, prompt))
        counter = 0
        for before, count in enumerate(scenario.steps):
            if before:
                gate = scenario.gates[before - 1]
                while not gate.is_set():
                    await asyncio.sleep(0.01)
            for _ in range(count):
                emit(events.Event(events.TOOL_CALL, f"step {counter}"))
                counter += 1
                await asyncio.sleep(0.002)
        if scenario.blow_up:
            raise RuntimeError("fake crash")
        emit(events.Event(events.RUN_DONE, "done", {"screen": None}))
        return 0


ENGINE = FakeEngine()
HOST = "127.0.0.1"
PORT = 0
_SERVER: server.Server | None = None
_SAVED: dict = {}


def setUpModule() -> None:
    global PORT, _SERVER
    _SAVED.update(get=server.engine_registry.get, log=logs.log,
                  heartbeat=server.HEARTBEAT_S)
    server.engine_registry.get = lambda engine_id=None: ENGINE
    logs.log = lambda *a, **k: None
    maintenance.prepare_data_root()
    assert str(library.OUT).startswith(str(pathlib.Path(DATA_DIR).resolve()))
    # 8081 belongs to a live studio; the test looks for a free port in its own range.
    for port in random.sample(range(18000, 19000), 50):
        try:
            _SERVER = server.Server((HOST, port), server.Handler)
            PORT = port
            break
        except OSError:
            continue
    else:
        raise RuntimeError("no free port in the 18000-18999 range")
    threading.Thread(target=_SERVER.serve_forever, daemon=True).start()


def tearDownModule() -> None:
    if _SERVER:
        _SERVER.shutdown()
        _SERVER.server_close()
    server.engine_registry.get = _SAVED["get"]
    logs.log = _SAVED["log"]
    server.HEARTBEAT_S = _SAVED["heartbeat"]
    shutil.rmtree(DATA_DIR, ignore_errors=True)


def generate(prompt: str, scenario: Scenario, parent: str | None = None) -> str:
    ENGINE.scenarios[prompt] = scenario
    connection = http.client.HTTPConnection(HOST, PORT, timeout=TIMEOUT)
    body = {"prompt": prompt, "engine": "fake"}
    if parent:
        body["parent"] = parent
    connection.request("POST", "/generate", json.dumps(body),
                       {"Content-Type": "application/json"})
    response = connection.getresponse()
    data = json.loads(response.read())
    connection.close()
    if response.status != 200:
        raise AssertionError(f"/generate {response.status}: {data}")
    return data["id"]


def cancel(run_id: str) -> bool:
    connection = http.client.HTTPConnection(HOST, PORT, timeout=TIMEOUT)
    connection.request("POST", f"/cancel?id={run_id}", headers={"Content-Type": "application/json"})
    data = json.loads(connection.getresponse().read())
    connection.close()
    return data["cancelled"]


def history(run_id: str) -> list[tuple[str, str]]:
    with runs.LOCK:
        return [(e.kind, e.text) for e in runs.RUNS[run_id]["history"]]


class Listener:
    """One `/events` connection; collects the frames on a separate thread.

    Reads like a browser's EventSource: a blank line ends a frame, a line
    starting with `:` is a comment (ping).
    """

    def __init__(self, run_id: str, last_id: int | None = None):
        self.connection = http.client.HTTPConnection(HOST, PORT, timeout=TIMEOUT)
        headers = {"Accept": "text/event-stream"}
        if last_id is not None:
            headers["Last-Event-ID"] = str(last_id)
        self.connection.request("GET", f"/events?id={run_id}", headers=headers)
        # `http.client` takes the socket off the connection for a response that
        # will close; it is held now so the line can be cut.
        self.sock = self.connection.sock
        self.response = self.connection.getresponse()
        self.status = self.response.status
        self.events: list[tuple[int, str, dict]] = []
        self.pings = 0
        self.closed = threading.Event()  # the server closed the line or we cut it
        if self.status == 200:
            threading.Thread(target=self._read, daemon=True).start()
        else:
            self.body = self.response.read()
            self.connection.close()
            self.closed.set()

    def _read(self) -> None:
        fields: dict[str, str] = {}
        try:
            while True:
                line = self.response.fp.readline()
                if not line:
                    break
                line = line.decode().rstrip("\n")
                if not line:
                    if "event" in fields:
                        self.events.append((int(fields["id"]), fields["event"],
                                            json.loads(fields["data"])))
                    fields = {}
                elif line.startswith(":"):
                    self.pings += 1
                else:
                    name, _, value = line.partition(": ")
                    fields[name] = value
        except (OSError, ValueError):
            pass  # a line we cut
        finally:
            self.response.close()
            self.closed.set()

    def cut(self) -> None:
        """The network dropping: the socket closes on the client side, the server is not told."""
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.closed.wait(TIMEOUT)
        self.sock.close()

    @property
    def kinds(self) -> list[tuple[str, str]]:
        return [(kind, data["text"]) for _, kind, data in self.events]

    @property
    def ids(self) -> list[int]:
        return [index for index, _, _ in self.events]


class LiveStream(unittest.TestCase):
    """F1-5: every connection has its own cursor; no event is lost or repeated."""

    def complete(self, run_id: str, *parts: Listener) -> None:
        """Read one after another, the parts are the whole history, once and in order."""
        everything = [e for part in parts for e in part.events]
        expected = history(run_id)
        self.assertEqual([index for index, _, _ in everything], list(range(len(expected))))
        self.assertEqual([(kind, data["text"]) for _, kind, data in everything], expected)
        self.assertEqual(everything[-1][1], events.RUN_DONE)

    def test_two_connections_same_run(self):
        scenario = Scenario([5, 5])
        run_id = generate("two connections", scenario)
        a, b = Listener(run_id), Listener(run_id)
        wait_for(lambda: len(a.events) >= 6 and len(b.events) >= 6)
        scenario.open()
        self.assertTrue(a.closed.wait(TIMEOUT) and b.closed.wait(TIMEOUT),
                        "the run finished but the server did not close the line")
        self.complete(run_id, a)
        self.complete(run_id, b)

    def test_drop_and_return_with_last_event_id(self):
        scenario = Scenario([3, 4, 3])
        run_id = generate("dropping connection", scenario)
        a = Listener(run_id)
        wait_for(lambda: len(a.events) >= 4)
        a.cut()
        last = a.ids[-1]
        # The run carries on while there is no connection: these events must
        # arrive on return.
        scenario.gates[0].set()
        wait_for(lambda: len(history(run_id)) >= 1 + 3 + 4)
        a2 = Listener(run_id, last_id=last)
        self.assertEqual(a2.status, 200)
        wait_for(lambda: len(a2.events) >= 4)
        self.assertEqual(a2.ids[0], last + 1)
        scenario.gates[1].set()
        self.assertTrue(a2.closed.wait(TIMEOUT))
        self.complete(run_id, a, a2)

    def test_third_connection_opened_while_running(self):
        scenario = Scenario([3, 3])
        run_id = generate("latecomer", scenario)
        a = Listener(run_id)
        wait_for(lambda: len(history(run_id)) >= 4)
        c = Listener(run_id)
        # The whole history first, then live.
        wait_for(lambda: len(c.events) >= 4)
        self.assertEqual(c.ids[:4], [0, 1, 2, 3])
        scenario.open()
        self.assertTrue(a.closed.wait(TIMEOUT) and c.closed.wait(TIMEOUT))
        self.complete(run_id, a)
        self.complete(run_id, c)

    def test_reconnecting_to_a_finished_run(self):
        scenario = Scenario([2])
        run_id = generate("finished run", scenario)
        a = Listener(run_id)
        self.assertTrue(a.closed.wait(TIMEOUT))
        wait_for(lambda: runs.RUNS[run_id]["done"])
        last = len(history(run_id)) - 1
        # A client that has everything: 204, the browser stops retrying.
        self.assertEqual(Listener(run_id, last_id=last).status, 204)
        # One that is missing some gets only what it is missing, then the line closes.
        missing = Listener(run_id, last_id=last - 2)
        self.assertTrue(missing.closed.wait(TIMEOUT))
        self.assertEqual(missing.ids, [last - 1, last])
        # A connection with no header (the screen replaying the history) starts over.
        from_start = Listener(run_id)
        self.assertTrue(from_start.closed.wait(TIMEOUT))
        self.complete(run_id, from_start)

    def test_unknown_run(self):
        self.assertEqual(Listener("none").status, 404)

    def test_ping_in_silence(self):
        server.HEARTBEAT_S = 0.1
        try:
            scenario = Scenario([1, 1])
            run_id = generate("silent run", scenario)
            a = Listener(run_id)
            wait_for(lambda: a.pings >= 2)
            scenario.open()
            self.assertTrue(a.closed.wait(TIMEOUT))
            self.complete(run_id, a)
        finally:
            server.HEARTBEAT_S = _SAVED["heartbeat"]


def positions(run_id: str) -> list[int]:
    """The `run.queued` positions a run emitted, in order."""
    with runs.LOCK:
        return [e.data["position"] for e in runs.RUNS[run_id]["history"]
                if e.kind == events.RUN_QUEUED]


def finished(run_id: str) -> bool:
    with runs.LOCK:
        return runs.RUNS[run_id]["done"]


class RunQueue(unittest.TestCase):
    """F1-6: a run over the limit waits in arrival order, cancelling drops it."""

    def setUp(self):
        # The previous test's runs must have finished and the slot counter be back at zero.
        wait_for(lambda: not runs._QUEUE and runs._RUNNING == 0)
        self.old_limit = runs.MAX_CONCURRENT_RUNS
        runs.MAX_CONCURRENT_RUNS = 3
        self.scenarios: list[Scenario] = []

    def tearDown(self):
        for scenario in self.scenarios:
            scenario.open()
        runs.MAX_CONCURRENT_RUNS = self.old_limit
        wait_for(lambda: not runs._QUEUE and runs._RUNNING == 0)

    def run_(self, prompt: str, steps=(1, 1), **kw) -> tuple[str, Scenario]:
        scenario = Scenario(list(steps), **kw)
        self.scenarios.append(scenario)
        return generate(prompt, scenario), scenario

    def test_six_requests_three_run_three_wait(self):
        started = [self.run_(f"six requests {i}") for i in range(6)]
        ids = [run_id for run_id, _ in started]
        sc = [scenario for _, scenario in started]
        wait_for(lambda: all(s.started.is_set() for s in sc[:3])
                 and all(positions(r) for r in ids[3:]))
        # What the UI sees: the stream of the last run in the queue.
        stream = Listener(ids[5])
        self.assertEqual([positions(r) for r in ids[:3]], [[], [], []],
                         "a run that finds a slot must not emit a queue event")
        self.assertEqual([positions(r) for r in ids[3:]], [[1], [2], [3]])
        self.assertFalse(any(s.started.is_set() for s in sc[3:]))
        self.assertEqual(runs._RUNNING, 3)

        # A slot frees up: the head of the queue starts, those behind move up one.
        sc[0].open()
        wait_for(lambda: finished(ids[0]) and sc[3].started.is_set()
                 and positions(ids[4])[-1] == 1 and positions(ids[5])[-1] == 2)

        # Cancel the one in line: it drops without the engine ever starting, the one behind moves up.
        self.assertTrue(cancel(ids[4]))
        wait_for(lambda: finished(ids[4]) and positions(ids[5])[-1] == 1)
        tail = history(ids[4])[-2:]
        self.assertEqual(tail, [(events.RUN_ERROR, "run cancelled"),
                                (events.RUN_DONE, "cancelled")])
        self.assertNotIn("six requests 4", ENGINE.started)
        self.assertNotIn(events.RUN_START, [k for k, _ in history(ids[4])])
        self.assertEqual(runs._RUNNING, 3)

        for scenario in sc:
            scenario.open()
        wait_for(lambda: all(finished(r) for r in ids))
        self.assertTrue(stream.closed.wait(TIMEOUT))
        self.assertEqual(positions(ids[5]), [3, 2, 1])
        self.assertEqual([data["data"]["position"] for _, kind, data in stream.events
                          if kind == events.RUN_QUEUED], [3, 2, 1])
        self.assertEqual(stream.events[-1][1], events.RUN_DONE)
        for run_id in ids[:4] + ids[5:]:
            self.assertEqual(history(run_id)[-1], (events.RUN_DONE, "done"))
        self.assertEqual(runs._QUEUE, [])
        self.assertEqual(runs._RUNNING, 0)
        # The summary measures the engine, not the time spent queued.
        with runs.LOCK:
            all_events = runs.RUNS[ids[5]]["history"]
            summary = runs.RUNS[ids[5]]["summary"]
        self.assertLess(summary["duration_s"], all_events[-1].at - all_events[0].at)

    def test_cancelling_a_running_run_frees_its_slot(self):
        run_id, scenario = self.run_("cancel while running")
        wait_for(scenario.started.is_set)
        self.assertTrue(cancel(run_id))
        wait_for(lambda: finished(run_id))
        self.assertEqual(history(run_id)[-2:],
                         [(events.RUN_ERROR, "run cancelled"),
                          (events.RUN_DONE, "cancelled")])
        self.assertEqual(runs._RUNNING, 0)
        self.assertFalse(cancel(run_id), "a finished run cannot be cancelled")

    def test_crashing_engine_frees_its_slot(self):
        run_id, scenario = self.run_("crashing engine", steps=(1,), blow_up=True)
        wait_for(lambda: finished(run_id))
        self.assertEqual(history(run_id)[-1], (events.RUN_DONE, "ended with an error"))
        self.assertEqual(runs._RUNNING, 0)

    def test_follow_up_cancelled_in_queue_leaves_the_screen_alone(self):
        folder = library.OUT / "queued-screen"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text("<h1>previous screen</h1>", encoding="utf-8")
        fillers = [self.run_(f"slot holder {i}") for i in range(3)]
        wait_for(lambda: all(s.started.is_set() for _, s in fillers))
        scenario = Scenario([1])
        self.scenarios.append(scenario)
        run_id = generate("follow-up turn", scenario, parent="queued-screen")
        wait_for(lambda: positions(run_id) == [1])
        self.assertTrue(cancel(run_id))
        wait_for(lambda: finished(run_id))
        self.assertFalse(scenario.started.is_set())
        self.assertEqual((folder / "index.html").read_text(encoding="utf-8"), "<h1>previous screen</h1>")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["index.html"])
        with runs.LOCK:
            self.assertEqual(runs.RUNS[run_id]["slug"], "queued-screen")


def request(method: str, path: str, body: bytes | None = None,
            headers: dict | None = None) -> tuple[int, dict]:
    connection = http.client.HTTPConnection(HOST, PORT, timeout=TIMEOUT)
    connection.request(method, path, body, headers or {})
    response = connection.getresponse()
    raw = response.read()
    connection.close()
    return response.status, json.loads(raw) if raw.startswith(b"{") else {}


class Gates(unittest.TestCase):
    """G2: a POST from another site and an unrecognised host are stopped at the door."""

    FOREIGN = "https://evil.example"

    def setUp(self):
        self.started = len(ENGINE.started)
        self.running = len(runs.RUNS)

    def run_did_not_start(self) -> None:
        self.assertEqual(len(ENGINE.started), self.started)
        self.assertEqual(len(runs.RUNS), self.running)

    def test_foreign_origin_text_plain_generate(self):
        # What a `no-cors` fetch would send: no CORS preflight.
        body = json.dumps({"prompt": "gate", "engine": "fake"}).encode()
        status, data = request("POST", "/generate", body,
                               {"Origin": self.FOREIGN, "Content-Type": "text/plain"})
        self.assertIn(status, (403, 415))
        self.assertIn("error", data)
        self.run_did_not_start()

    def test_foreign_origin_even_with_json(self):
        body = json.dumps({"prompt": "gate", "engine": "fake"}).encode()
        status, data = request("POST", "/generate", body,
                               {"Origin": self.FOREIGN, "Content-Type": "application/json"})
        self.assertEqual((status, data), (403, {"error": "origin not allowed"}))
        self.run_did_not_start()

    def test_no_origin_wrong_content_type(self):
        for kind in ("text/plain", "application/x-www-form-urlencoded", None):
            headers = {"Content-Type": kind} if kind else {}
            status, _ = request("POST", "/folder", b'{"action": "create", "name": "x"}', headers)
            self.assertEqual(status, 415, kind)
        # /cancel has no body but the content type is still required.
        self.assertEqual(request("POST", "/cancel?id=none")[0], 415)

    def test_own_origin_and_originless_json_work(self):
        body = b'{"action": "unknown"}'
        for origin in (None, f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"):
            headers = {"Content-Type": "application/json; charset=utf-8"}
            if origin:
                headers["Origin"] = origin
            self.assertEqual(request("POST", "/folder", body, headers),
                             (400, {"error": "unknown action"}),
                             origin)
        self.assertEqual(request("POST", "/cancel?id=none", None,
                                 {"Content-Type": "application/json"}), (200, {"cancelled": False}))

    def test_disallowed_host(self):
        status, data = request("GET", "/screens", headers={"Host": "evil.example"})
        self.assertEqual((status, data), (403, {"error": "host not allowed"}))
        status, _ = request("POST", "/folder", b"{}", {"Host": f"evil.example:{PORT}",
                                                       "Content-Type": "application/json"})
        self.assertEqual(status, 403)
        # The health probe may come with a different host name.
        self.assertEqual(request("GET", "/health", headers={"Host": "evil.example"}),
                         (200, {"status": "ok"}))
        self.assertEqual(request("GET", "/screens", headers={"Host": f"localhost:{PORT}"})[0],
                         200)

    def test_allow_lists_from_the_environment(self):
        saved = {k: os.environ.get(k) for k in ("FIGSMITH_ALLOWED_ORIGINS",
                                                "FIGSMITH_ALLOWED_HOSTS")}
        os.environ["FIGSMITH_ALLOWED_ORIGINS"] = "https://studio.example.com/, https://b.example.com"
        os.environ["FIGSMITH_ALLOWED_HOSTS"] = "studio.example.com"
        try:
            headers = {"Host": "studio.example.com", "Origin": "https://studio.example.com",
                       "Content-Type": "application/json"}
            self.assertEqual(request("POST", "/cancel?id=none", None, headers)[0], 200)
            # Once a list is given the defaults no longer apply.
            self.assertEqual(request("GET", "/screens")[0], 403)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def raw_request(data: bytes, timeout: float = 3) -> tuple[int, dict]:
    """A hand-written HTTP request; the socket stays open, no body is sent.

    If no reply comes within `timeout`, the server is waiting for the body:
    `socket.timeout`.
    """
    with socket.create_connection((HOST, PORT), timeout=timeout) as sock:
        sock.sendall(data)
        reader = sock.makefile("rb")
        status = int(reader.readline().split()[1])
        headers = {}
        while line := reader.readline().strip():
            name, _, value = line.decode().partition(":")
            headers[name.lower()] = value.strip()
        body = reader.read(int(headers.get("content-length") or 0))
    return status, json.loads(body) if body.startswith(b"{") else {}


def post_head(path: str, length: str | None) -> bytes:
    lines = [f"POST {path} HTTP/1.1", f"Host: {HOST}:{PORT}",
             "Content-Type: application/json"]
    if length is not None:
        lines.append(f"Content-Length: {length}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


class MalformedRequest(unittest.TestCase):
    """G3: a large or broken request neither takes the server down nor locks it."""

    def test_invalid_length_gets_an_instant_400(self):
        for length in ("-1", "abc", None, "1_0"):
            status, data = raw_request(post_head("/generate", length))
            self.assertEqual(status, 400, length)
            self.assertIn("error", data)

    def test_over_limit_body_gets_413_unread(self):
        # No body is sent: if the server tried to read it, no reply would come.
        status, data = raw_request(post_head("/folder", str(2 * 1024 * 1024)))
        self.assertEqual(status, 413)
        self.assertIn("1 MB", data["error"])
        status, _ = raw_request(post_head("/generate", str(server.MAX_BODY_GENERATE + 1)))
        self.assertEqual(status, 413)

    def test_broken_bodies_get_400(self):
        J = {"Content-Type": "application/json"}
        for path, body in (("/generate", b"{broken"), ("/generate", b"[]"), ("/folder", b"\xff\xfe"),
                           ("/folder", b"[" * 100_000 + b"]" * 100_000)):
            status, data = request("POST", path, body, J)
            self.assertEqual(status, 400, (path, body[:10]))
            self.assertIn("error", data)

    def test_unexpected_field_types_get_400(self):
        J = {"Content-Type": "application/json"}
        screen_dir = library.OUT / "malformed-request-screen"
        screen_dir.mkdir(exist_ok=True)
        for path, body in (("/revert", {"slug": screen_dir.name, "version": "abc"}),
                           ("/hide", {"slug": screen_dir.name, "version": "abc", "hidden": True}),
                           ("/folder", {"action": "delete", "id": ["list"]}),
                           ("/generate", {"prompt": 123})):
            status, data = request("POST", path, json.dumps(body).encode(), J)
            self.assertEqual(status, 400, path)
            self.assertTrue(data["error"].startswith("invalid request"), data)

    def test_null_byte_path_gets_400(self):
        status, data = request("GET", "/preview/%00x")
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_server_still_up(self):
        # Even after the above, an ordinary request is answered.
        self.assertEqual(request("GET", "/health"), (200, {"status": "ok"}))


class QueueLimit(unittest.TestCase):
    """G3: once the queue is full a new generate gets 429; those waiting are left alone."""

    def setUp(self):
        wait_for(lambda: not runs._QUEUE and runs._RUNNING == 0)
        self.saved = (runs.MAX_CONCURRENT_RUNS, runs.MAX_QUEUE)
        runs.MAX_CONCURRENT_RUNS, runs.MAX_QUEUE = 1, 2
        self.scenarios: list[Scenario] = []

    def tearDown(self):
        for scenario in self.scenarios:
            scenario.open()
        runs.MAX_CONCURRENT_RUNS, runs.MAX_QUEUE = self.saved
        wait_for(lambda: not runs._QUEUE and runs._RUNNING == 0)

    def test_429_while_the_queue_is_full(self):
        for i in range(3):  # one running, two queued
            scenario = Scenario([1, 1])
            self.scenarios.append(scenario)
            generate(f"queue limit {i}", scenario)
        wait_for(lambda: len(runs._QUEUE) == 2)
        ENGINE.scenarios["queue limit extra"] = Scenario([1])
        status, data = request("POST", "/generate",
                               json.dumps({"prompt": "queue limit extra", "engine": "fake"}).encode(),
                               {"Content-Type": "application/json"})
        self.assertEqual(status, 429)
        self.assertIn("queue is full", data["error"])
        self.assertEqual(len(runs._QUEUE), 2)


class SocketTimeout(unittest.TestCase):
    """G3: the socket timeout does not cut the live stream — the ping keeps it alive."""

    def test_stream_continues_through_a_long_silence(self):
        saved = server.Handler.timeout
        server.Handler.timeout, server.HEARTBEAT_S = 0.5, 0.1
        try:
            scenario = Scenario([1, 1])
            run_id = generate("timeout run", scenario)
            a = Listener(run_id)
            # Three times the timeout in silence.
            time.sleep(1.5)
            self.assertFalse(a.closed.is_set())
            scenario.open()
            self.assertTrue(a.closed.wait(TIMEOUT))
            self.assertEqual(a.events[-1][1], events.RUN_DONE)
            self.assertEqual(a.ids, list(range(len(history(run_id)))))
        finally:
            server.Handler.timeout = saved
            server.HEARTBEAT_S = _SAVED["heartbeat"]

    def test_idle_connection_closes(self):
        saved = server.Handler.timeout
        server.Handler.timeout = 0.3
        try:
            with socket.create_connection((HOST, PORT), timeout=TIMEOUT) as sock:
                sock.sendall(b"GET /health HTTP/1.1\r\n")  # headers cut short
                began = time.monotonic()
                self.assertEqual(sock.recv(1024), b"")  # the server closed it
                self.assertLess(time.monotonic() - began, TIMEOUT / 2)
        finally:
            server.Handler.timeout = saved


class PathsAndHeaders(unittest.TestCase):
    """Paths built from a request stay under `out/`; header values carry no
    line breaks (CodeQL py/path-injection, py/http-response-splitting)."""

    def test_out_path_refuses_escapes(self):
        for relative in ("..", "../x", "a/../../x", "/etc/passwd", "", "."):
            self.assertIsNone(library.out_path(relative), relative)
        inside = library.out_path("some-screen/index.html")
        self.assertEqual(inside, pathlib.Path(os.path.realpath(library.OUT)) / "some-screen" / "index.html")

    def test_out_path_refuses_symlink_out(self):
        link = library.OUT / "escape-link"
        if not link.exists():
            try:
                link.symlink_to(tempfile.gettempdir())
            except OSError:
                self.skipTest("cannot create symbolic links here (Windows without the privilege)")
        self.assertIsNone(library.out_path("escape-link/x"))

    def test_screen_folder_takes_only_a_direct_name(self):
        for slug in ("", ".", "..", "../x", "a/b", "/etc"):
            self.assertIsNone(library.screen_folder(slug), slug)
        self.assertIsNotNone(library.screen_folder("some-screen"))

    def test_download_name_has_no_header_breakers(self):
        self.assertEqual(library.download_name("screen/v2"), "screen_v2")
        name = library.download_name('a\r\nSet-Cookie: x="1"')
        self.assertRegex(name, r"^[A-Za-z0-9._-]+$")
        self.assertEqual(library.download_name(""), "screen")

    def test_ui_assets_are_served_and_nothing_else(self):
        for path, kind in (("/static/css/studio.css", "text/css"),
                           ("/static/js/studio.js", "text/javascript")):
            connection = http.client.HTTPConnection(HOST, PORT, timeout=TIMEOUT)
            connection.request("GET", path)
            response = connection.getresponse()
            response.read()
            connection.close()
            self.assertEqual(response.status, 200, path)
            self.assertTrue(response.getheader("Content-Type").startswith(kind), path)
        for path in ("/static/js/..%2F..%2Fbackend%2Fserver.py", "/static/../backend/server.py",
                     "/static/preview-bridge.js", "/static/index.html", "/static/css/",
                     "/static/js/missing.js"):
            self.assertEqual(request("GET", path)[0], 404, path)

    def test_traversal_over_http(self):
        self.assertEqual(request("GET", "/preview/..%2F..%2Fetc%2Fpasswd")[0], 403)
        self.assertEqual(request("GET", "/download?slug=..%2F..")[0], 404)
        self.assertEqual(request("GET", "/download?slug=x%0d%0aSet-Cookie:%20a=1")[0], 404)
        self.assertEqual(request("GET", "/screen?slug=..%2F..")[0], 404)


if __name__ == "__main__":
    unittest.main()
