"""The studio's HTTP server: routes, request checks and the live event stream.

Standard library only. The work behind each route lives in the sibling
modules: `runs` (queue and runs), `library` (screens and folders), `uploads`
(attachments), `security` (host, origin and preview isolation).

The point of the live timeline is not decoration. What makes this convincing to
someone who has never seen an agent work is not text appearing — it is watching
it load the design-system knowledge, write the file, run its own verification,
find its own mistakes and fix them. So the timeline shows the gates, not just
the tokens.

The UI consumes `core/events.py`, never the engine's native events, so a run
looks identical whichever engine produced it and swapping engines cannot break
the page.
"""

from __future__ import annotations

import functools
import http.server
import json
import mimetypes
import os
import pathlib
import re
import sys
import time
import traceback
import urllib.parse

from core import engines as engine_registry
from core import screen, skills_repo
from studio.backend import exporter, library, logs, report, runs, security, uploads
from studio.backend.security import FRONTEND

OUT = library.OUT
# How long to wait before writing a keep-alive when no event arrives.
HEARTBEAT_S = 15

# Upper bound on a request body. The image and document limits apply after the
# body is already in memory; a request of a few GB would take the container
# down before getting there. `/generate`'s default is sized for attachments:
# images 24 MB + documents 45 MB, a third more with base64.
MAX_BODY_GENERATE = int(float(os.environ.get("FIGSMITH_MAX_BODY_MB") or 100)
                        * 1024 * 1024)
MAX_BODY = 1024 * 1024
_LENGTH = re.compile(r"\s*\d+\s*")

_ICON_NAME = re.compile(r"[a-z][a-z0-9_]{1,40}")


def _access_log(method):
    """An access line for every request: method, path, status, duration.

    The line is written at the end of the request; for the live stream
    (`/events`) that is the moment the stream closes, and the duration is the
    stream's lifetime. The health probe is not logged: it arrives every few
    seconds and would bury the log in its own noise.
    """
    @functools.wraps(method)
    def wrapped(self) -> None:
        began = time.monotonic()
        self._status = None
        failure = None
        try:
            method(self)
        except Exception as error:
            failure = f"{type(error).__name__}: {error}"
            raise
        finally:
            if urllib.parse.urlparse(self.path).path != "/health":
                row = {"method": self.command, "path": self.path[:300],
                       "status": self._status,
                       "duration_ms": round((time.monotonic() - began) * 1000)}
                if failure:
                    row["error"] = failure[:logs.LOG_TEXT_MAX]
                logs.log("request", **row)
    return wrapped


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        # The default prints a multi-line traceback to stderr; a log collector
        # counts every line as a separate record and the trace becomes
        # unreadable. Keep it on one line.
        kind, error, _ = sys.exc_info()
        logs.log("server.error", error=f"{getattr(kind, '__name__', kind)}: {error}",
            trace=traceback.format_exc()[-2000:])


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # Socket timeout: a client that sends its headers or body a drop at a time
    # must not hold a thread forever. The live stream (`/events`) writes every
    # `HEARTBEAT_S` in silence, well under this.
    timeout = 60

    def log_message(self, *args):  # the timeline is the log
        return

    def send_response(self, code: int, message: str | None = None) -> None:
        self._status = code  # for the access line
        super().send_response(code, message)

    # -- helpers -----------------------------------------------------------

    def _send(self, status: int, body: bytes, content_type: str,
              headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: dict, status: int = 200) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json")

    def _file(self, path: pathlib.Path) -> None:
        if not path.is_file():
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        guessed, _ = mimetypes.guess_type(path.name)
        self._send(200, path.read_bytes(), guessed or "application/octet-stream")

    def _static(self, relative: str) -> None:
        """The UI's own stylesheet and script, from `frontend/css` and `frontend/js`.

        Only those two folders and only the two types the UI uses; the path is
        normalised and must stay inside its folder, like every other path built
        from a request.
        """
        kinds = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}
        folder, _, name = relative.partition("/")
        base = os.path.realpath(FRONTEND / folder) if folder in ("css", "js") else None
        full = os.path.realpath(os.path.join(base, name)) if base and name else ""
        kind = kinds.get(pathlib.PurePath(full).suffix.lower())
        if not (base and full.startswith(base + os.sep) and kind and os.path.isfile(full)):
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        # Revalidated on every load: after an update the browser must not mix a
        # new page with an old script.
        self._send(200, pathlib.Path(full).read_bytes(), kind,
                   {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    def _preview_file(self, path: pathlib.Path) -> None:
        """A file under `/preview/`: with the isolation headers.

        `nosniff` on every response — the browser must not look at the content
        of a `.txt` or an unknown type and decide it is HTML. Types that can
        run scripts get the CSP and no caching; HTML also gets the inspector
        bridge.
        """
        headers = {"X-Content-Type-Options": "nosniff"}
        if not path.is_file():
            self._send(404, b"not found", "text/plain; charset=utf-8", headers)
            return
        # Looked up in the fixed type table, not derived from the request:
        # the header value can only be one of the table's own entries.
        kind = mimetypes.types_map.get(path.suffix.lower(), "application/octet-stream")
        body = path.read_bytes()
        if kind in security.ACTIVE_TYPES:
            headers["Content-Security-Policy"] = security.PREVIEW_CSP
            # The bridge is embedded at serve time; a cached copy must not
            # carry an old version of it.
            headers["Cache-Control"] = "no-store"
            if kind == "text/html":
                body = security.embed_bridge(body)
                # The bridge pushes `<meta charset>` beyond the first 1024
                # bytes the browser looks at for the encoding; say it in the
                # header. We write the screens and they are all UTF-8.
                kind = "text/html; charset=utf-8"
        self._send(200, body, kind, headers)

    def _host_allowed(self) -> bool:
        """If `Host` is not allowed, write 403 and return False."""
        host = (self.headers.get("Host") or "").strip().lower()
        if host in security.allowed_hosts(self.server.server_address[1]):
            return True
        # Returning without reading the body: if the connection stayed open,
        # the unread bytes would be parsed as the next request.
        self.close_connection = True
        self._json({"error": "host not allowed"}, 403)
        return False

    def _post_allowed(self) -> bool:
        """Shut out POSTs from other sites; if it does not pass, write the reply.

        If `Origin` is present it must be the studio itself. If it is absent
        (tools, tests) the body must be JSON: from another site a browser
        cannot send an `application/json` body without a CORS preflight, but
        it could send `text/plain` — and the body used to go to `json.loads`
        without a look.
        """
        origin = (self.headers.get("Origin") or "").strip().lower().rstrip("/")
        kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if origin and origin not in security.allowed_origins(self.server.server_address[1]):
            result, status = {"error": "origin not allowed"}, 403
        elif kind != "application/json":
            result, status = {"error": "body must be application/json"}, 415
        else:
            return True
        self.close_connection = True  # the body was not read
        self._json(result, status)
        return False

    def _read_body(self, limit: int, may_be_empty: bool = False) -> dict | None:
        """The request body as a JSON dict; if that fails, write the reply and return None.

        `rfile.read(int(Content-Length))` used to be unbounded, `-1` locked it
        until the client closed, and broken JSON dropped the connection with
        no reply. A body over the limit is rejected unread: taking it into
        memory is the very thing to prevent. `may_be_empty`: a request with no
        `Content-Length` and no body (`/cancel`).
        """
        raw = self.headers.get("Content-Length")
        if raw is None and may_be_empty:
            return {}
        if raw is None or not _LENGTH.fullmatch(raw):
            self.close_connection = True  # where the body ends is unknown
            self._json({"error": "Content-Length missing or invalid"}, 400)
            return None
        length = int(raw)
        if length > limit:
            self.close_connection = True
            self._json({"error": f"request body exceeds {limit // (1024 * 1024)} MB"}, 413)
            return None
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        # JSONDecodeError and UnicodeDecodeError are both ValueError; a
        # megabyte of `[[[[…` exceeds the parser's recursion limit.
        except (ValueError, RecursionError):
            self._json({"error": "body could not be read as JSON"}, 400)
            return None
        if not isinstance(data, dict):
            self._json({"error": "body must be a JSON object"}, 400)
            return None
        return data

    # -- routes ------------------------------------------------------------

    @_access_log
    def do_GET(self) -> None:
        try:
            self._handle_get()
        except ValueError as error:
            # A null byte in a client-supplied path (`/preview/%00x`):
            # `resolve` raised and the connection dropped with no reply.
            if self._status is not None:
                raise
            self._json({"error": f"invalid request: {error}"}, 400)

    def _handle_get(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        route = parsed.path

        # The first branch touches nothing: disk, git, model, lock. The probe
        # asks every few seconds; if the answer were late because a network
        # share slowed down or a run is going, the container would be judged
        # unhealthy and restarted, and every running run would die. It comes
        # before the host check too: the probe may arrive with a different
        # host name.
        if route == "/health":
            self._json({"status": "ok"})
        elif not self._host_allowed():
            return
        elif route in ("/", "/index.html"):
            self._file(FRONTEND / "index.html")
        elif route.startswith("/static/"):
            self._static(urllib.parse.unquote(route[len("/static/"):]))
        elif route == "/engines":
            # The skill version goes with the engine list: when the UI opens,
            # which design system is loaded should show without asking. It is
            # only read; generating happens at the start of a run
            # (`screen.prepare`). Opening a page must not regenerate the
            # skills under a running run.
            self._json({"engines": engine_registry.listing(),
                        "default": engine_registry.DEFAULT,
                        "skill": skills_repo.status()})
        elif route == "/models":
            # A separate endpoint: the list is asked live and on some engines
            # takes a few seconds. Attaching it to the engine list would tie
            # the studio's startup to that delay; asking when the picker opens
            # is enough.
            engine_id = urllib.parse.parse_qs(parsed.query).get("engine", [""])[0]
            try:
                engine = engine_registry.get(engine_id)
            except (KeyError, RuntimeError) as error:
                self._json({"error": str(error)}, 400)
                return
            self._json({"engine": engine.id, "models": engine.models(),
                        "default": engine.default_model()})
        elif route == "/events":
            self._stream(urllib.parse.parse_qs(parsed.query).get("id", [""])[0])
        elif route == "/icons":
            self._json({"icons": library.icon_list()})
        elif route == "/screens":
            self._json({"screens": library.screens(runs.live_runs())})
        elif route == "/folders":
            self._json(library.read_folders())
        elif route == "/screen":
            slug = urllib.parse.parse_qs(parsed.query).get("slug", [""])[0]
            folder = library.screen_folder(slug)
            entry = None if folder is None else library.single_screen(slug, runs.live_runs())
            if entry is None:
                self._json({"error": "screen not found"}, 404)
            else:
                self._json({**entry,
                            "report": report.read(folder / "report.md")})
        elif route == "/download":
            slug = urllib.parse.parse_qs(parsed.query).get("slug", [""])[0]
            source = library.out_path(os.path.join(slug, "screen.jsx"))
            if source is None or not source.is_file():
                self._send(404, b"not found", "text/plain; charset=utf-8")
                return
            # A version in the archive (`screen/v2`) can be downloaded too; it
            # has no record.
            entry = library.single_screen(slug, runs.live_runs()) or {}
            body = exporter.convert(
                source.read_text(encoding="utf-8"),
                title=entry.get("title", ""),
                date=time.strftime("%Y-%m-%d", time.localtime(entry.get("date") or time.time())),
                engine=entry.get("engine") or "",
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            # Download rather than open in the browser; the file name is the
            # screen's own name.
            self.send_header("Content-Disposition",
                             f'attachment; filename="{library.download_name(slug)}.jsx"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif route.startswith("/preview/"):
            # Generated screens are served from out/, sandboxed to that tree.
            relative = urllib.parse.unquote(route[len("/preview/") :])
            # Images are not archived with a version, they stay at the root of
            # the screen; the screen calls them by a relative path
            # (`images/g1.png`). Opening an archived version resolves that path
            # as `v2/images/`, where there is no file — an old version's
            # preview would show up without its images.
            relative = re.sub(rf"^([^/]+)/v\d+/({screen.IMAGE_DIR}/[^/]+)$",
                              r"\1/\2", relative)
            target = library.out_path(relative)
            if target is not None:
                self._preview_file(target)
            else:
                self._send(403, b"outside", "text/plain; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    @_access_log
    def do_POST(self) -> None:
        route = urllib.parse.urlparse(self.path).path
        if not (self._host_allowed() and self._post_allowed()):
            return
        if route == "/cancel":
            # The body is not used but it is read: the remaining bytes must not
            # be parsed as the next request.
            if self._read_body(MAX_BODY, may_be_empty=True) is None:
                return
            run_id = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id", [""])[0]
            self._json({"cancelled": runs.cancel_run(run_id)})
            return
        if route not in ("/generate", "/revert", "/hide", "/text", "/icon", "/folder"):
            self.close_connection = True  # the body was not read
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        payload = self._read_body(MAX_BODY_GENERATE if route == "/generate" else MAX_BODY)
        if payload is None:
            return
        try:
            self._handle_post(route, payload)
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            # A field of an unexpected type — `version: "abc"`, a folder id
            # that is a list — used to drop the connection with no reply. If
            # the reply had already started there is nothing left to say, so
            # the trace should land in the logs.
            if self._status is not None:
                raise
            self._json({"error": f"invalid request: {error}"}, 400)

    def _handle_post(self, route: str, payload: dict) -> None:
        if route == "/folder":
            try:
                result, status = library.folder_action(payload)
            except OSError as error:
                result, status = {"error": str(error)}, 500
            self._json(result, status)
            return

        # Reverting to a version, hiding a version and fixing a single piece
        # of text: all of them can be done without calling the model. Having
        # the model do what is not the model's job is both slow and a risk to
        # the rest of the screen.
        if route == "/icon":
            self._change_icon(payload)
            return
        if route in ("/revert", "/text", "/hide"):
            folder = self._screen_folder(payload.get("slug"))
            if folder is None:
                return
            with runs.SCREEN_LOCK:
                if not self._turn_running(folder):
                    self._version_action(route, folder, payload)
            return
        prompt = (payload.get("prompt") or "").strip()
        if not prompt:
            self._json({"error": "prompt is empty"}, 400)
            return
        # Before the attachments are decoded: a request that will not wait in a
        # full queue has no need for PDF parsing. The final decision is below,
        # under the lock.
        if runs.queue_full():
            self._queue_full_reply()
            return
        # The engine first: for a disabled or unknown engine there is no point
        # decoding attachments or reading references. The model validation
        # below depends on it too, and a `KeyError` not caught there dropped
        # the connection with no reply.
        try:
            engine = engine_registry.get(payload.get("engine"))
        except (KeyError, RuntimeError) as error:
            self._json({"error": str(error)}, 400)
            return
        # A follow-up names the screen it edits. Validated here rather than in
        # three engines: a slug that does not exist would otherwise create an
        # empty folder and the turn would silently become a new screen.
        #
        # Sandboxed like every other path the client supplies — this one ends up
        # as a directory the engine writes into, so a `../` would be the worst
        # of the three places to skip the check.
        parent = (payload.get("parent") or "").strip() or None
        if parent:
            folder = (OUT / parent).resolve()
            # While a turn runs, `prepare` has archived the page at the root;
            # so this is asked before looking for the page, or the answer would
            # be "screen not found". The early rejection also spares decoding
            # the attachments for nothing (turning a PDF into text can take
            # seconds); the real decision is below, under the lock.
            if folder.parent == OUT.resolve() and folder.name in runs.live_slugs():
                self._json({"error": runs.SCREEN_BUSY}, 409)
                return
            # A direct subfolder: the archive's `screen/v2` has a page too, and
            # if it passed, the turn's slug would be `v2`.
            if folder.parent != OUT.resolve() or not (folder / "index.html").is_file():
                self._json({"error": f"screen not found: {parent}"}, 400)
                return
            # Normalised to the folder name once it is known to be legitimate.
            # `../out/foo` resolves back inside the sandbox, so it passes the
            # check — but carried through as-is it becomes the run's slug, and
            # then the gallery cannot match the timeline to the card.
            parent = folder.name
        # The model comes from the client, so it needs validating: a name that
        # is not in the list the engine reports must not go straight to the
        # provider.
        model = (payload.get("model") or "").strip() or None
        if model:
            if model not in {m["id"] for m in engine.models()}:
                self._json({"error": f"no such model on this engine: {model}"}, 400)
                return
        images, error = uploads.decode_images(payload.get("images"))
        if not error:
            references, error = uploads.resolve_references(payload.get("references"), parent)
        if not error:
            docs, error = uploads.decode_documents(payload.get("documents"))
        if error:
            self._json({"error": error}, 400)
            return
        # One turn at a time on a screen. A second follow-up would have
        # `prepare` archive the first one's half-finished screen, and the end
        # of the first would overwrite the second — the user could not tell
        # which request changed what. Looking and recording the run are inside
        # the same lock: no other turn can start in between. A new request
        # does not take the lock on a screen, it gets its own folder.
        with runs.SCREEN_LOCK:
            if parent and parent in runs.live_slugs():
                self._json({"error": runs.SCREEN_BUSY}, 409)
                return
            # Every run starts through this lock: nobody can slip in between
            # the count and joining the queue.
            if runs.queue_full():
                self._queue_full_reply()
                return
            try:
                run_id = runs.start_run(prompt, payload.get("engine"), parent, model,
                                   (payload.get("display_prompt") or "").strip() or None,
                                   images, references, docs)
            except (KeyError, RuntimeError) as error:
                self._json({"error": str(error)}, 400)
                return
        self._json({"id": run_id})

    def _queue_full_reply(self) -> None:
        self._json({"error": f"queue is full — at most {runs.MAX_QUEUE} runs can wait, "
                             "try again shortly"}, 429)

    def _turn_running(self, folder: pathlib.Path) -> bool:
        """If the screen has an unfinished run, write 409 and return True.

        While a turn runs, the root has been archived by `prepare`: reverting
        to a version or fixing text in the meantime would put a version into
        the middle of the turn, and the end of the turn would overwrite it. The
        caller must hold `runs.SCREEN_LOCK`, or a turn could start between looking
        and the work.
        """
        if folder.name not in runs.live_slugs():
            return False
        self._json({"error": runs.SCREEN_BUSY}, 409)
        return True

    def _version_action(self, route: str, folder: pathlib.Path, payload: dict) -> None:
        """`/hide`, `/revert`, `/text` — no model, under the lock."""
        if route == "/hide":
            hidden = screen.set_hidden(folder, int(payload.get("version") or 0),
                                       bool(payload.get("hidden")))
            if hidden is None:
                self._json({"error": "this version cannot be hidden — it is the "
                                     "current version or does not exist"}, 400)
            else:
                self._json({"hidden": hidden})
            return
        if route == "/revert":
            new = screen.revert(folder, int(payload.get("version") or 0))
            if new is None:
                self._json({"error": "no such version"}, 400)
            else:
                self._json({"version": new, "versions": screen.versions(folder)})
            return
        error = screen.edit_text(folder, payload.get("old") or "",
                                 payload.get("new") or "",
                                 (payload.get("label") or "").strip())
        # The fix is a new version; its number is for the UI to add a card to
        # the strip.
        self._json({"error": error} if error else
                   {"ok": True, "version": screen.current_version(folder)},
                   400 if error else 200)

    def _change_icon(self, payload: dict) -> None:
        """Change an icon — without making the model do a run.

        The icon name is a plain string, both in the screen's source and in the
        shell data. Starting a thirty-second run for it, spending tokens and
        risking changes to the rest of the screen, would have been absurd for
        what is a string swap. If `label` is given the target is the shell
        (shared by every screen), otherwise the screen being looked at.
        """
        old = (payload.get("old") or "").strip()
        new = (payload.get("new") or "").strip()
        if not new or not _ICON_NAME.fullmatch(new):
            self._json({"error": "invalid icon name — lowercase letters and underscores"}, 400)
            return

        label = (payload.get("label") or "").strip()
        if label:
            data = screen.shell_data()
            found = False
            for key in ("primary", "menu", "top_actions"):
                for item in data.get(key) or []:
                    if item.get("name") == label:
                        item["icon"] = new
                        found = True
            tab = data.get("menu_tab") or {}
            if tab.get("name") == label:
                tab["icon"] = new
                found = True
            if not found:
                self._json({"error": f"no row named '{label}' in the shell"}, 400)
                return
            # The shell is shared: a screen that is not rebuilt keeps carrying
            # the old icon. Screens with a turn in progress are skipped (see
            # `rebuild_pages`); the lock is so that no new turn starts between
            # that list and the rebuild.
            with runs.SCREEN_LOCK:
                screen.write_shell(data)
                count = screen.rebuild_pages(skip=runs.live_slugs())
            self._json({"ok": True, "shell": True, "screens_rebuilt": count})
            return

        folder = self._screen_folder(payload.get("slug"))
        if folder is None:
            return
        if not old:
            self._json({"error": "no icon to replace was given"}, 400)
            return
        with runs.SCREEN_LOCK:
            if self._turn_running(folder):
                return
            error = screen.edit_text(folder, old, new)
            self._json({"error": error} if error else
                       {"ok": True, "version": screen.current_version(folder)},
                       400 if error else 200)

    def _screen_folder(self, slug: str | None) -> pathlib.Path | None:
        """The folder under `out/` that matches the slug the client gave.

        The path comes from the client, so `../` cannot pass unchecked. The
        reply is written here and None returned: if three endpoints copied the
        same check, one of them would forget it sooner or later.

        Only a direct subfolder of `out/`: a path like `screen/v2` would both
        open a version inside an archived version and slip past the "is a turn
        running on this screen" check because its name is `v2`.
        """
        slug = (slug or "").strip()
        if not slug:
            self._json({"error": "screen not specified"}, 400)
            return None
        folder = (OUT / slug).resolve()
        if folder.parent != OUT.resolve() or not folder.is_dir():
            self._json({"error": f"screen not found: {slug}"}, 400)
            return None
        return folder

    def _stream(self, run_id: str) -> None:
        """A run's events, with a cursor private to this connection.

        Every connection reads the history by its own position. It used to be
        that all of them read from a single queue, and a second tab opening the
        screen took the run owner's events — `run.done` included — and the
        owner stayed stuck on "running".

        Each event's `id:` is its position in the history. When the line drops,
        the browser reconnects by itself and says the last one it received
        with `Last-Event-ID`; the stream continues from there. Sending from the
        start doubled the timeline and the summary counts.
        """
        run = runs.RUNS.get(run_id)
        if not run:
            self._send(404, b"run not found", "text/plain; charset=utf-8")
            return
        try:
            cursor = max(0, int(self.headers.get("Last-Event-ID") or -1) + 1)
        except ValueError:
            cursor = 0
        with runs.LOCK:
            cursor = min(cursor, len(run["history"]))
            all_sent = run["done"] and cursor == len(run["history"])
        if all_sent:
            # A client that has received every event of a finished run. If a
            # 200 with an empty stream came back, the browser would keep
            # reconnecting every few seconds; 204 is the one reply that tells
            # it "done, do not try again".
            self.send_response(204)
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        # The stream has no length; its end is the connection closing. So the
        # line closes when the run is done; left open, the client would wait
        # forever.
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        cond = run["cond"]
        try:
            while True:
                with cond:
                    if cursor == len(run["history"]) and not run["done"]:
                        cond.wait(HEARTBEAT_S)
                    fresh = run["history"][cursor:]
                    finished = run["done"]
                if fresh:
                    for index, event in enumerate(fresh, cursor):
                        self.wfile.write(f"id: {index}\n{event.sse()}".encode())
                    self.wfile.flush()
                    cursor += len(fresh)
                elif finished:
                    break
                else:
                    # In silence the line used to die. A verification round
                    # takes fifteen seconds, a fixing round minutes, and not a
                    # byte flows in between; when the browser dropped the
                    # connection the run carried on on the server but the user
                    # saw "stream lost". A comment line is ignored in SSE; its
                    # only job is to keep the line alive.
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            # The user left the page; or stopped reading and the write waited
            # for `timeout`.
            pass

