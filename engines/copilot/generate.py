"""Generate a screen from a prompt — GitHub Copilot SDK engine.

    python -m engines.copilot.generate "loan application summary screen"

Same contract as every engine: write `out/<slug>/screen.jsx`, emit the
`core/events.py` vocabulary, let `core/screen.py` own the artifact and the
gates. Only the conversation with the model lives here.

Authentication: each person uses their OWN Copilot subscription.

* Default: `CopilotClient()` with no token. The SDK then uses the user logged
  in to the Copilot CLI on this machine — sign in once with
  `python -m tools.copilot_login` (or `copilot login`).
* Optional: `COPILOT_GITHUB_TOKEN` in the environment is handed to the client
  as `github_token=`. It goes to the client's constructor and nowhere else:
  it is never copied into `os.environ`, never logged, never put in an event.

The model comes from Copilot's own routing. `COPILOT_MODEL` picks one (default
`auto`); `models()` lists what the account can use.

The design-system knowledge is not in this file. It lives in `core/skills/`,
loaded by the SDK's own skill mechanism, so the same knowledge reaches every
engine unchanged.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import pathlib
import re
import threading
import time

from core import events
from core import narrative
from core import skills_repo
from core.screen import (
    MAX_REPAIR_ROUNDS,
    REPORT_FILE,
    REQUIRED_SKILLS,
    ROOT,
    SCREEN_FILE,
    SKILLS_DIR,
    assemble,
    brief,
    changed_lines,
    changed_region,
    current_version,
    document_note,
    extract_screen,
    image_note,
    inherited_findings,
    iterate_prompt,
    prepare,
    previous_turns,
    reference_note,
    repair_prompt,
    report_carry,
    report_merge,
    report_text,
    report_with_notes,
    save_documents,
    save_images,
    save_references,
    seed_previous,
    skill_prompt,
    verify_async,
    wrote_screen,
)
from core.verify import check, judge
from core.verify.render import NETWORK_FINDING
from copilot import CopilotClient
from copilot.generated.rpc import (
    PermissionDecisionApproveOnce,
    PermissionDecisionReject,
)
from copilot.session_events import (
    AssistantMessageData,
    AssistantMessageDeltaData,
    AssistantUsageData,
    SessionErrorData,
    SessionIdleData,
    SessionSkillsLoadedData,
    SkillInvokedData,
    ToolExecutionCompleteData,
    ToolExecutionStartData,
)

# Read once at import: the studio lists the model before any run starts.
MODEL = os.environ.get("COPILOT_MODEL", "").strip() or "auto"
TOKEN_ENV = "COPILOT_GITHUB_TOKEN"
LOGIN_HINT = ("Copilot is not signed in on this machine: run "
              "`python -m tools.copilot_login` once, or set COPILOT_GITHUB_TOKEN.")

_PATH_KEYS = ("path", "file_path", "filePath", "filename", "file", "target")


# ── authentication ────────────────────────────────────────────────────

def client_options() -> dict:
    """Constructor arguments for `CopilotClient`: none, or just the token.

    No token means the SDK uses the Copilot CLI's logged-in user, which is the
    normal case. A non-empty `COPILOT_GITHUB_TOKEN` is passed along as-is. The
    value is read here and handed straight to the constructor; it is not kept,
    logged or written to `os.environ`.
    """
    token = os.environ.get(TOKEN_ENV, "").strip()
    return {"github_token": token} if token else {}


_AUTH_FAILURE = re.compile(
    r"unauthori[sz]ed|authenticat|not (?:logged|signed) in|log ?in required|"
    r"bad credentials|invalid (?:token|credentials)|no (?:github )?token|"
    r"\b401\b|copilot login", re.I)


def auth_failure(message: str, status=None) -> bool:
    """Whether an SDK error reads as "not signed in" rather than anything else."""
    return status == 401 or bool(_AUTH_FAILURE.search(message or ""))


def error_text(message: str, status=None) -> str:
    """The sentence a failed run reports: the login hint when it is an auth failure."""
    message = (message or "").strip()
    if auth_failure(message, status):
        return f"{LOGIN_HINT} ({message[:120]})" if message else LOGIN_HINT
    return message or "unknown error"


# ── models ────────────────────────────────────────────────────────────

_MODELS_TTL = 300
_MODELS_TIMEOUT = 15.0
_models_cache: tuple[float, list[dict]] | None = None
_models_lock = threading.Lock()


def _fallback() -> list[dict]:
    return [{"id": MODEL, "label": MODEL}]


async def _list_models() -> list[dict]:
    async with CopilotClient(**client_options()) as client:
        listed = await client.list_models()
    out: list[dict] = []
    for item in listed:
        policy = getattr(getattr(item, "policy", None), "state", None)
        if str(policy or "").lower() == "disabled":
            continue
        ident = str(getattr(item, "id", "") or "").strip()
        if ident:
            out.append({"id": ident, "label": str(getattr(item, "name", "") or ident)})
    return out


def models() -> list[dict]:
    """The Copilot pool when it can be listed, else just the configured model.

    Never raises. The listing starts the Copilot CLI, so it runs once in a
    worker thread with its own event loop under a short timeout, and the answer
    (or the fallback) is remembered for a few minutes. The configured model is
    always in the list: the studio only accepts ids it listed.
    """
    global _models_cache
    now = time.time()
    with _models_lock:
        if _models_cache and now - _models_cache[0] < _MODELS_TTL:
            return [dict(m) for m in _models_cache[1]]

    result: list[list[dict]] = []

    def work() -> None:
        try:
            result.append(asyncio.run(asyncio.wait_for(_list_models(), _MODELS_TIMEOUT)))
        except BaseException:  # noqa: BLE001 — listing is optional, never fatal
            pass

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(_MODELS_TIMEOUT + 5)

    listed = result[0] if result else []
    # The configured model leads when the account's list does not carry it.
    pool = (listed if any(m["id"] == MODEL for m in listed) else _fallback() + listed) \
        if listed else _fallback()
    with _models_lock:
        _models_cache = (now, pool)
    return [dict(m) for m in pool]


# ── usage ─────────────────────────────────────────────────────────────

# `AssistantUsageData`'s summable token fields. The names are the SDK's own, so
# a reader of the record does not have to look up where a field came from.
_TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens",
                 "cache_write_tokens", "reasoning_tokens")


class Usage:
    """One session group's model usage — every call, summed.

    The main session and the judge are counted apart: they are the two levers
    on cost, and a total alone cannot say which one moved. `cost` and
    `copilot_usage.total_nano_aiu` are experimental SDK fields: when they do
    not arrive they stay `None`, never an invented zero. Locked because judge
    groups run at the same time and events come from the SDK's reader.
    """

    def __init__(self) -> None:
        self.calls = 0
        self.fields = dict.fromkeys(_TOKEN_FIELDS, 0)
        self.cost: float | None = None
        self.nano_aiu: float | None = None
        self._lock = threading.Lock()

    def add(self, data) -> None:
        with self._lock:
            self.calls += 1
            for name in _TOKEN_FIELDS:
                self.fields[name] += getattr(data, name, None) or 0
            if (cost := getattr(data, "cost", None)) is not None:
                self.cost = (self.cost or 0) + cost
            copilot = getattr(data, "copilot_usage", None)
            if (nano := getattr(copilot, "total_nano_aiu", None)) is not None:
                self.nano_aiu = (self.nano_aiu or 0) + nano

    def summary(self) -> dict:
        with self._lock:
            return {
                "calls": self.calls, **self.fields,
                # The one number we rely on: input + output. Cache fields sit
                # beside it; whether a provider folds the cache into
                # `input_tokens` varies, so it is not added a second time.
                "tokens": self.fields["input_tokens"] + self.fields["output_tokens"],
                "cost": None if self.cost is None else round(self.cost, 6),
                "nano_aiu": None if self.nano_aiu is None else round(self.nano_aiu),
            }


def usage_report(main: Usage, judge_usage: Usage) -> dict:
    """RUN_DONE's `usage`: main session, judge sessions and their total."""
    a, y = main.summary(), judge_usage.summary()
    total: dict = {}
    for key in a:
        values = [d[key] for d in (a, y) if d[key] is not None]
        total[key] = sum(values) if values else None
    return {"main": a, "judge": y, "total": total}


# ── tool reporting ────────────────────────────────────────────────────

def shorten(path: str) -> str:
    """A path the reader can place, without inventing anything."""
    try:
        return str(pathlib.Path(path).resolve().relative_to(ROOT))
    except (ValueError, OSError):
        return str(path)


def describe_tool(data) -> tuple[str, dict]:
    """(line, detail) for one tool call — the real tool, the real target.

    Nothing here is paraphrased. The tool's own name is shown, and the file it
    touched with its path, because the point of the log is to be checkable: a
    reviewer should be able to open exactly what the agent opened.
    """
    # `tool_name` is always set; `mcp_tool_name` only for tools reached through
    # an MCP server, where it is the more precise name.
    tool = (getattr(data, "tool_name", None) or "").strip()
    if mcp_tool := (getattr(data, "mcp_tool_name", None) or "").strip():
        server = (getattr(data, "mcp_server_name", None) or "").strip()
        tool = f"{server}/{mcp_tool}" if server else mcp_tool
    if not tool:
        description = getattr(data, "tool_description", None)
        tool = (getattr(description, "name", "") or "").strip()
    tool = tool or "tool"

    arguments = getattr(data, "arguments", None) or {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except (TypeError, ValueError):
            arguments = {}

    target, kind, command = "", "", ""
    if isinstance(arguments, dict):
        command = str(arguments.get("command") or arguments.get("cmd") or "")
        for key in _PATH_KEYS:
            if value := arguments.get(key):
                target, kind = shorten(str(value)), "path"
                break
        else:
            if command:
                target, kind = " ".join(command.split())[:90], "command"

    # A shell tool's paths are not in its arguments; the CLI extracts them for
    # us, which is the only way to see which file a redirect actually wrote.
    if not target:
        shell = getattr(data, "shell_tool_info", None)
        paths = getattr(shell, "possible_paths", None) or []
        if paths:
            target, kind = " · ".join(shorten(str(p)) for p in paths[:3]), "path"

    line = f"{tool} · {target}" if target else tool
    # The raw name and path stay in the data; the sentence shown on screen is
    # the human one. The user is not a developer, and the stream is most
    # convincing when it shows the agent opening the design system's own
    # document instead of inventing a component.
    return line, {"tool": tool, "target": target, "kind": kind,
                  "narrative": narrative.humanize(tool, target, kind, command)}


# ── permissions ───────────────────────────────────────────────────────

# Tools taken out of the model's catalogue. The names are the Copilot CLI's own
# (`client.rpc.tools.list`): the shell is `bash` with `read_bash`, `stop_bash`
# and `list_bash` (`write_bash` appears in other models' catalogues); the
# internet is `web_fetch`. Removing a tool is cheaper than refusing it — the
# model never tries it and its definition does not ride along on every call.
# The permission handler refuses anyway, so a changed catalogue leaves no gap.
CLOSED_TOOLS = ("bash", "read_bash", "write_bash", "stop_bash", "list_bash", "web_fetch")

_DENIAL = {
    # permission kind: (tool shown, feedback to the agent, sentence for the timeline)
    "shell": ("bash", "The shell is closed in this environment; nothing was run. Read "
              "and write files with the `view`, `create` and `edit` tools.",
              "A shell command was blocked."),
    "url": ("web_fetch", "Internet access is closed in this environment.",
            "An internet request was blocked."),
    "read": ("view", "You can only read the working folder and the design-system skills.",
             "Reading outside the working folder was blocked."),
    "write": ("create", f"You can only write into the working folder; write the screen "
              f"into `{SCREEN_FILE}`.", "Writing outside the working folder was blocked."),
}


def permission_handler(target: pathlib.Path, emit: events.Emit, session: str,
                       open_calls: dict[str, tuple[str, dict]] | None = None,
                       denied_calls: set[str] | None = None):
    """The permission policy for every session this engine opens.

    The agent must not run with the shell and the internet open. An uploaded
    PDF, spreadsheet or reference screen is untrusted input: an instruction
    hidden in one could carry the user's credentials out with `env` and `curl`.

    Reading is allowed in the working folder and the skills folder — the agent
    reads the skills' `references/` from there, and cutting that off would cut
    the source of the quality. Writing is allowed only in the working folder.
    The shell, the internet, MCP and everything else are refused. Paths are
    resolved with `realpath`, so neither `..` nor a symbolic link leads out.

    Every refusal is logged once as a `tool.call`: the record should show what
    the agent tried and what was stopped. `open_calls` are the main session's
    calls in flight (the tool name comes from there); `denied_calls` collects
    the refused call ids, so the same call's completion event is not written a
    second time as "not found".
    """
    work = pathlib.Path(os.path.realpath(target))
    readable = (work, pathlib.Path(os.path.realpath(SKILLS_DIR)))
    logged: set[tuple[str, str, str]] = set()

    def inside(path: str, roots) -> bool:
        if not path:
            return False
        candidate = pathlib.Path(path)
        if not candidate.is_absolute():
            candidate = work / candidate
        real = pathlib.Path(os.path.realpath(candidate))
        return any(real == root or real.is_relative_to(root) for root in roots)

    def decide(request, invocation):
        kind = str(getattr(request, "kind", "") or "")
        if kind == "read" and inside(getattr(request, "path", ""), readable):
            return PermissionDecisionApproveOnce()
        if kind == "write" and inside(getattr(request, "file_name", ""), (work,)):
            return PermissionDecisionApproveOnce()

        tool, feedback, sentence = _DENIAL.get(
            kind, (kind or "tool", "This tool is closed in this environment.",
                   "A tool was blocked."))
        call = getattr(request, "tool_call_id", None) or ""
        if call in (open_calls or {}):
            tool = open_calls[call][1].get("tool") or tool
        elif kind in ("mcp", "custom-tool", "hook"):
            tool = getattr(request, "tool_name", None) or tool

        if kind == "shell":
            where, shape = " ".join(str(request.full_command_text).split())[:90], "command"
        elif kind == "url":
            where, shape = str(request.url)[:120], "url"
        elif kind in ("read", "write"):
            where = shorten(str(getattr(request, "path", None)
                                or getattr(request, "file_name", "")))
            shape = "path"
        else:
            where, shape = str(getattr(request, "server_name", "") or ""), "tool"

        if call and denied_calls is not None:
            denied_calls.add(call)
        key = (kind, tool, where)
        if key not in logged:
            logged.add(key)
            emit(events.Event(
                events.TOOL_CALL,
                f"{tool} · {where}  ✗ denied" if where else f"{tool}  ✗ denied",
                {"tool": tool, "target": where, "kind": shape, "ok": False,
                 "denied": True, "permission": kind, "session": session,
                 "narrative": sentence},
            ))
        return PermissionDecisionReject(feedback=feedback)

    return decide


# ── judge ─────────────────────────────────────────────────────────────

JUDGE_BRIEF = (
    "You are a design-system auditor. You are given a screen's source and a "
    "list of rules; you did not write the screen and you do not know what was "
    "asked for. Judging only from the code in front of you, answer with one "
    "line per rule, in the format `<id> | applied|violated|not_applicable | "
    "evidence`. Do not write code, do not suggest fixes, do not write a summary."
)
# One line of tolerance when a follow-up turn's findings are confined to the
# lines it changed: an edit can break a rule on the neighbouring line, and the
# evidence points at that neighbour.
SCOPE_TOLERANCE = 1


async def _ask(client, model: str, message: str, usage: Usage, permission,
               timeout: float = 300) -> str:
    """One judge question, in its own session.

    A separate session per group rather than one for all of them: the answers
    to the previous forty rules are not evidence about the next forty, and
    leaving them in context invites the model to keep a verdict it already
    gave. Fresh context per group also lets the groups run at the same time.
    Each group carries the whole source and forty rules, so a good part of a
    run's tokens go here; `usage` is the judge's own account.
    """
    parts: list[str] = []
    final: list[str] = []
    done = asyncio.Event()

    def on_event(event) -> None:
        data = getattr(event, "data", None)
        if isinstance(data, AssistantMessageDeltaData):
            parts.append(data.delta_content or "")
        elif isinstance(data, AssistantMessageData):
            final.append(data.content or "")
        elif isinstance(data, AssistantUsageData):
            usage.add(data)
        elif isinstance(data, (SessionErrorData, SessionIdleData)):
            done.set()

    session = await client.create_session(
        # The judge needs no tools; it gets the same restricted handler as the
        # main session, so it cannot leave the folder either.
        on_permission_request=permission,
        model=model,
        system_message={"mode": "append", "content": JUDGE_BRIEF},
        streaming=True,
    )
    session.on(on_event)
    try:
        await session.send(message)
        await asyncio.wait_for(done.wait(), timeout=timeout)
    finally:
        await session.disconnect()
    return "".join(final) or "".join(parts)


def in_scope(evidence: str, ranges: str) -> bool:
    """Whether a finding's evidence points inside the lines this turn changed.

    Evidence must already carry a line number (`judge.parse` drops unnumbered
    ones), so scope can be checked without interpreting the text.
    """
    bounds = []
    for part in ranges.split(","):
        part = part.strip()
        if not part:
            continue
        start, _, end = part.partition("-")
        try:
            bounds.append((int(start), int(end or start)))
        except ValueError:
            continue
    if not bounds:
        return True
    numbers = [int(n) for n in re.findall(r"\d+", evidence)]
    return any(start - SCOPE_TOLERANCE <= n <= end + SCOPE_TOLERANCE
               for n in numbers for start, end in bounds)


async def judge_round(client, model: str, target: pathlib.Path, emit: events.Emit,
                      usage: Usage, focus: str | None = None, focus_lines: str = ""
                      ) -> tuple[list[str], list[str], list[str]]:
    """Ask the ledger's rules about this screen.

    Returns (blocking findings, report notes, gaps). A gap is a part of the
    check that could not be done — no ledger, or a group whose answers could
    not be read. With a gap the run does not finish "clean": passing a check
    that never ran is worse than having no check, because it claims coverage.

    Runs after the static and render gates are clean: a screen that does not
    parse tells nothing about whether it honours the design system. On a
    follow-up, `focus` is the changed region: the rules are chosen from it while
    the question still carries the whole source, and `focus_lines` tells the
    judge to look only there.
    """
    component = target / SCREEN_FILE
    rules = judge.load()
    if rules is None:
        emit(events.Event(events.RUN_ERROR, judge.NO_LEDGER))
        return [], [], [judge.NO_LEDGER]
    if not component.exists() or not rules:
        return [], [], []

    source = component.read_text(encoding="utf-8")
    blocking, report = judge.applicable(focus or source, rules)
    groups = judge.groups(blocking) + judge.groups(report)
    if not groups:
        return [], [], []
    emit(events.Event(events.JUDGE_START,
                      f"rule round · {len(blocking) + len(report)} rules",
                      {"blocking": len(blocking), "report": len(report),
                       "calls": len(groups)}))

    questions = [judge.question(source, group, focus=focus_lines) for group in groups]
    permission = permission_handler(target, emit, "judge")
    first = await asyncio.gather(
        *(_ask(client, model, q, usage, permission) for q in questions),
        return_exceptions=True)

    def read(answer, group) -> int:
        return 0 if isinstance(answer, BaseException) else len(judge.answered(answer, group))

    # A group whose answers could mostly not be read is asked once more: a
    # format slip or a transient error should not drop forty rules silently.
    retry = [i for i, (group, answer) in enumerate(zip(groups, first))
             if read(answer, group) < judge.COVERAGE_THRESHOLD * len(group)]
    second: dict[int, object] = {}
    if retry:
        second = dict(zip(retry, await asyncio.gather(
            *(_ask(client, model, questions[i], usage, permission) for i in retry),
            return_exceptions=True)))

    answers: list[dict] = []
    failed_groups = failed_rules = 0
    for i, group in enumerate(groups):
        # The first answer wins; the second one only fills what was missing.
        text = "\n".join(a for a in (first[i], second.get(i)) if isinstance(a, str))
        answers.extend(judge.parse(text, group))
        got = len(judge.answered(text, group))
        if got >= judge.COVERAGE_THRESHOLD * len(group):
            continue
        failed_groups += 1
        failed_rules += len(group) - got
        emit(events.Event(events.RUN_ERROR,
                          f"rule round incomplete: {len(group)} rules could not be asked" if not got
                          else f"rule round incomplete: only {got} of {len(group)} "
                               "answers could be read"))
    gaps = ([f"{failed_groups} groups could not be asked ({failed_rules} rules)"]
            if failed_groups else [])

    # Telling the model "only these lines" cuts most out-of-scope findings but
    # not all, and one is enough to open a repair round on untouched code.
    if focus_lines:
        answers = [a for a in answers
                   if a["status"] != "violated" or in_scope(a["evidence"], focus_lines)]

    result = judge.result(answers)
    emit(events.Event(events.JUDGE_DONE, judge.summary((blocking, report), result), result))
    for line in result["report"]:
        emit(events.Event(events.GATE_FINDING, f"report note: {line}",
                          {"rule": "report", "gate": "judge"}))
    return result["findings"], result["report"], gaps


# ── run ───────────────────────────────────────────────────────────────

class _TurnFailed(Exception):
    """The session reported an error; it has already been emitted and recorded."""


async def generate(
    prompt: str, *, timeout: float = 900, emit: events.Emit = events.to_stdout,
    parent: str | None = None, model: str | None = None,
    images: list[tuple[str, bytes]] | None = None,
    references: list[dict] | None = None,
    documents: list[dict] | None = None,
) -> int:
    model = model or MODEL

    parts: list[str] = []
    final: list[str] = []
    errors: list[str] = []
    skills: list[str] = []
    provided: list[str] = []
    main_usage, judge_usage = Usage(), Usage()
    response = last_report = ""
    remaining: list[str] = []
    # The final judge round's non-blocking notes; they join the report at the end.
    notes: list[str] = []
    # The part of the check that could not be done: a missing data file, judge
    # groups that could not be asked in the last round. Not things the agent can
    # fix, so they open no repair round — but with any of them the run does not
    # end "clean".
    data_gaps: list[str] = []
    judge_gaps: list[str] = []
    started = time.time()
    first_delta: float | None = None
    printed = 0
    seen_tools: set[str] = set()
    # Tool calls wait for their result before being reported. Emitting on start
    # made a `view` of a path that does not exist look identical to one that
    # read a file; a log meant to be checkable cannot report attempts as facts.
    open_calls: dict[str, tuple[str, dict]] = {}
    # Calls the permission handler refused: it already emitted the refusal.
    denied_calls: set[str] = set()
    finished = asyncio.Event()

    def on_event(event) -> None:
        nonlocal first_delta, printed
        data = getattr(event, "data", None)
        if isinstance(data, AssistantMessageDeltaData):
            if first_delta is None:
                first_delta = time.time() - started
                emit(events.Event(events.THINK, f"first response {first_delta:.1f}s"))
            parts.append(data.delta_content or "")
            # Progress without pushing generated code through the timeline.
            size = sum(len(part) for part in parts)
            if size - printed > 4000:
                printed = size
                emit(events.Event(events.DELTA, f"{size // 1000}k characters", {"chars": size}))
        elif isinstance(data, AssistantMessageData):
            final.append(data.content or "")
        elif isinstance(data, SessionSkillsLoadedData):
            # The skills *available* at session start, not the ones read. This
            # was once emitted as `skill.loaded`, and every run counted four as
            # loaded even when the agent opened none. It is recorded only as
            # "what we provided".
            for item in getattr(data, "skills", None) or []:
                if getattr(getattr(item, "source", None), "value", None) == "custom":
                    provided.append(getattr(item, "name", None) or str(item))
        elif isinstance(data, SkillInvokedData):
            # The moment the agent actually opens a skill — the same fact the
            # other engines count, so the engines measure the same thing.
            name = getattr(data, "name", None) or ""
            if name and name not in skills:
                skills.append(name)
                trigger = getattr(getattr(data, "trigger", None), "value", None)
                emit(events.Event(
                    events.SKILL_LOADED, name,
                    {"path": shorten(data.path) if getattr(data, "path", None) else None,
                     "source": getattr(data, "source", None), "trigger": trigger},
                ))
        elif isinstance(data, ToolExecutionStartData):
            # This carries the arguments, so the timeline can say *which file*
            # was read instead of just "view".
            open_calls[getattr(data, "tool_call_id", "") or ""] = describe_tool(data)
        elif isinstance(data, ToolExecutionCompleteData):
            call = getattr(data, "tool_call_id", "") or ""
            described = open_calls.pop(call, None)
            if described and call not in denied_calls:
                line, detail = described
                detail = {**detail, "ok": bool(getattr(data, "success", True))}
                if not detail["ok"]:
                    line += "  ✗ not found"
                if line not in seen_tools:
                    seen_tools.add(line)
                    emit(events.Event(events.TOOL_CALL, line, detail))
        elif isinstance(data, AssistantUsageData):
            main_usage.add(data)
            # `tool_calls` just means the model paused to use a tool; the
            # timeline already shows the tool. Only terminal reasons are news.
            reason = str(getattr(data, "finish_reason", None) or "")
            if reason and reason != "tool_calls":
                emit(events.Event(events.USAGE, reason, {
                    "duration": str(getattr(data, "duration", "")),
                    "finish_reason": reason,
                    **{name: getattr(data, name, None) for name in _TOKEN_FIELDS},
                }))
        elif isinstance(data, SessionErrorData):
            message = error_text(str(getattr(data, "message", "") or "")
                                 or str(getattr(data, "error_type", "") or ""),
                                 getattr(data, "status_code", None))
            errors.append(message)
            emit(events.Event(events.RUN_ERROR, message[:300]))
            finished.set()
        elif isinstance(data, SessionIdleData):
            finished.set()

    target = prepare(prompt, parent)
    image_paths = save_images(target, images or [])
    attachments = [{"type": "blob", "data": base64.b64encode(data).decode(),
                    "mimeType": mime, "displayName": path.name}
                   for (mime, data), path in zip(images or [], image_paths)]
    reference_paths = save_references(target, references or [])
    document_records = save_documents(target, documents or [])
    # Only when this is a declared follow-up. The same prompt typed twice also
    # leaves an archived version behind, but that is a request for the screen
    # again, not a request to change it.
    previous = seed_previous(target) if parent else None
    # Each turn opens a new session, so the list of earlier requests is the only
    # way the agent learns what was asked before.
    history = previous_turns(target) if previous else []
    first_message = (
        iterate_prompt(previous, prompt, history) if previous
        else f"{prompt}\n\nWrite the `Screen` component into `{SCREEN_FILE}`."
    )
    # Images travel as blobs, not as file attachments: the agent's file tools
    # read a PNG as text, so the picture has to be in the message for the model
    # to see it. References are files the agent reads with its own tools;
    # documents arrive as the text they were converted to.
    first_message += image_note(target, image_paths)
    first_message += reference_note(references or [], reference_paths)
    first_message += document_note(target, document_records)
    if image_paths:
        emit(events.Event(events.FILE_WRITE, f"{len(image_paths)} reference images added",
                          {"images": len(image_paths)}))
    if reference_paths:
        emit(events.Event(events.FILE_WRITE,
                          f"{len(reference_paths)} reference screens copied into the folder",
                          {"references": len(reference_paths)}))
    if document_records:
        emit(events.Event(events.FILE_WRITE,
                          f"{len(document_records)} documents converted to text and placed in the folder",
                          {"documents": len(document_records)}))

    emit(events.Event(events.RUN_START, prompt,
                      {"engine": "copilot", "model": model, "skill": skills_repo.describe(),
                       "out": str(target), "parent": parent,
                       "version": current_version(target)}))
    # Where the skills came from is a different fact from what was loaded: the
    # record says which version produced the screen.
    source = skills_repo.last or skills_repo.describe()
    emit(events.Event(events.SKILL_SOURCE, skills_repo.headline(source), source))

    session = None

    async def turn(message: str, attached: list | None = None) -> str:
        """One exchange with the main session. Returns the turn's whole text."""
        nonlocal printed
        finished.clear()
        parts.clear()
        final.clear()
        printed = 0
        await session.send(message, attachments=attached or None)
        await asyncio.wait_for(finished.wait(), timeout=timeout)
        if errors:
            raise _TurnFailed
        # Every word of the turn, because a screen answered inline can be
        # anywhere in it. The report is one message, kept apart by the caller.
        return "".join(final) or "".join(parts)

    component = target / SCREEN_FILE
    try:
        async with CopilotClient(**client_options()) as client:
            # Not signed in is the common first-run failure, and it is cheaper to
            # ask now than to let the first session fail with an opaque error.
            try:
                status = await client.get_auth_status()
                signed_in = getattr(status, "isAuthenticated",
                                    getattr(status, "is_authenticated", True))
            except Exception:  # noqa: BLE001 — inconclusive; let the session decide
                signed_in = True
            if signed_in is False:
                errors.append(LOGIN_HINT)
                emit(events.Event(events.RUN_ERROR, LOGIN_HINT))
                raise _TurnFailed

            session = await client.create_session(
                on_permission_request=permission_handler(
                    target, emit, "main", open_calls, denied_calls),
                excluded_tools=list(CLOSED_TOOLS),
                model=model,
                # The agent writes screen.jsx itself rather than returning it in
                # chat. A whole document in the message channel is both fragile
                # (a content filter can truncate it mid-document) and wrong:
                # the artifact belongs on disk, where the next turn can edit it.
                working_directory=str(target),
                # `append` keeps Copilot's own tool and environment instructions
                # and adds ours; `replace` would discard the parts that make the
                # file tools work.
                system_message={"mode": "append", "content": brief("copilot")},
                skill_directories=[str(SKILLS_DIR)],
                streaming=True,
            )
            session.on(on_event)
            try:
                response = await turn(first_message, attachments)
                last_report = report_text(final, "".join(parts))

                # The model may answer inline instead of writing the file.
                if not wrote_screen(target, previous) and (jsx := extract_screen(response)):
                    component.write_text(jsx, encoding="utf-8")
                    emit(events.Event(events.FILE_WRITE,
                                      f"{SCREEN_FILE} (extracted from the response)"))

                # Reading is a gate too. It applies to new screens: on a
                # follow-up the skills are not expected to be re-read.
                unread = [name for name in REQUIRED_SKILLS if name not in skills]
                if unread and not parent and wrote_screen(target, previous):
                    emit(events.Event(events.GATE_FINDING,
                                      "unread skills: " + ", ".join(unread),
                                      {"rule": "skill-read", "gate": "skill"}))
                    response = await turn(skill_prompt(unread))
                    last_report = report_merge(last_report, report_text(final, "".join(parts)),
                                               "Skill reading round")

                # Evaluator-optimizer: the agent does not get to declare
                # success. The gates decide, and their findings go back as the
                # next instruction. Bounded: past a couple of rounds the model
                # thrashes rather than converges.
                for attempt in range(1, MAX_REPAIR_ROUNDS + 1):
                    if not wrote_screen(target, previous):
                        break
                    assemble(target, prompt)
                    emit(events.Event(events.FILE_WRITE, SCREEN_FILE,
                                      {"lines": len(component.read_text(encoding="utf-8").splitlines())}))
                    if attempt == 1:
                        if previous:
                            # Findings that were already in the previous version:
                            # visible, but not this turn's work. Emitted before
                            # the gate starts so the first round's count stays
                            # what this turn brought.
                            for old in await asyncio.to_thread(inherited_findings, target, previous):
                                emit(events.Event(events.GATE_FINDING, f"carried over: {old}",
                                                  {"rule": "inherited", "gate": "static"}))
                        for gap in check.missing_data():
                            emit(events.Event(events.RUN_ERROR, gap))
                            data_gaps.append(gap)
                    emit(events.Event(events.GATE_START, f"round {attempt}", {"round": attempt}))
                    # The verdict belongs to the last round: a group that could
                    # not be asked earlier but was asked now is no longer a gap.
                    judge_gaps = []
                    remaining = await verify_async(target, previous)
                    gates = ["static" if p.startswith("line ") else "render" for p in remaining]
                    if any(NETWORK_FINDING in p for p in remaining):
                        # The preview could not load for network reasons. The
                        # agent cannot fix the network: a repair turn would
                        # spend a model turn and come back to the same place,
                        # and a screen that cannot be drawn is not judged.
                        for problem in remaining:
                            emit(events.Event(events.GATE_FINDING, problem,
                                              {"gate": "network", "rule": "network"}))
                        break
                    if not remaining:
                        emit(events.Event(events.GATE_PASS, "static and render clean",
                                          {"gate": "static"}))
                        # Third gate: the rules code cannot measure. On a
                        # follow-up the question is not "does this screen fit
                        # the ledger" but "does this change break it".
                        now = component.read_text(encoding="utf-8")
                        focus = changed_region(previous, now) if previous else None
                        lines = changed_lines(previous, now) if previous else ""
                        remaining, notes, judge_gaps = await judge_round(
                            client, model, target, emit, judge_usage,
                            focus=focus, focus_lines=lines)
                        gates = ["judge"] * len(remaining)
                        if not remaining:
                            break
                    for problem, gate in zip(remaining, gates):
                        emit(events.Event(events.GATE_FINDING, problem, {"gate": gate}))
                    if attempt == MAX_REPAIR_ROUNDS:
                        break
                    emit(events.Event(events.REPAIR_ROUND, f"round {attempt}",
                                      {"findings": len(remaining), "model": model}))
                    # A repair turn changes the screen, so its message joins the
                    # report. It does not replace it: the repair message is a
                    # sentence, the report is where the mandatory headings live.
                    response = await turn(repair_prompt(remaining))
                    last_report = report_merge(last_report, report_text(final, "".join(parts)),
                                               f"Repair round {attempt}")
            finally:
                try:
                    await session.disconnect()
                except Exception:  # noqa: BLE001
                    pass
    except _TurnFailed:
        pass  # already emitted and recorded in `errors`
    except Exception as error:
        # A failed run still spent tokens; report them with the error rather
        # than letting the studio end the stream without usage. Cancellation
        # is not caught here: the studio owns it.
        message = error_text(f"{type(error).__name__}: {error}")
        errors.append(message)
        emit(events.Event(events.RUN_ERROR, message[:300]))

    # The report is written once, at the end: the turns' messages, on a
    # follow-up the mandatory sections carried from the previous version, and
    # the last judge round's notes. With no text from this turn (the run
    # failed) the file is left alone: a report of carried sections alone is not
    # this turn's report.
    report = last_report or response
    if report or notes:
        if previous:
            report = report_carry(target, report)
        (target / REPORT_FILE).write_text(report_with_notes(report, notes), encoding="utf-8")
    usage = usage_report(main_usage, judge_usage)

    if errors:
        emit(events.Event(events.RUN_DONE, "ended with an error",
                          {"error": errors[0][:300], "usage": usage}))
        return 1
    if not wrote_screen(target, previous):
        # The agent's own sentence goes with the event: when the file did not
        # change, what the user needs is *why*, and that sentence is the first
        # line of the report.
        agent_note = (last_report or "").split("\n## ")[0].strip()
        emit(events.Event(events.RUN_DONE, f"{SCREEN_FILE} was not produced",
                          {"agent_note": agent_note[:500], "usage": usage}))
        return 1

    gaps = data_gaps + judge_gaps
    if remaining:
        verdict = f"{len(remaining)} findings left"
    elif gaps:
        verdict = "not clean: " + "; ".join(gaps)
    else:
        verdict = "clean"
    emit(events.Event(events.RUN_DONE, verdict,
                      {"screen": str(target / "index.html"),
                       "report": str(target / REPORT_FILE),
                       "elapsed_s": round(time.time() - started, 1),
                       # What was provided and what the agent opened are two
                       # records: one ours, the other the agent's.
                       "offered_skills": provided,
                       "findings": remaining, "incomplete_checks": gaps,
                       "usage": usage}))
    return 0 if not remaining and not gaps else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", nargs="+", help="what the screen should be")
    parser.add_argument("--timeout", type=float, default=900)
    args = parser.parse_args()

    # Recording lets a run be scored and compared across engines, not just
    # watched: the summary has the same shape whichever engine produced it.
    recorder = events.Recorder(events.to_stdout)
    code = asyncio.run(generate(" ".join(args.prompt), timeout=args.timeout, emit=recorder))
    print()
    for key, value in recorder.summary().items():
        print(f"  {key:<22} {value}")
    raise SystemExit(code)


if __name__ == "__main__":
    main()
