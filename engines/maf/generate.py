"""Generate a screen from a prompt — Microsoft Agent Framework engine.

    python -m engines.maf.generate "loan application summary screen"

Same contract as every engine: write `out/<slug>/screen.jsx`, emit the
`core/events.py` vocabulary, let `core/screen.py` own the artifact and the
gates. Only the conversation with the model lives here.

The model is whatever OpenAI-compatible chat-completions endpoint the user
points it at — OpenAI, Azure OpenAI's v1 endpoint, OpenRouter, a local
Ollama or vLLM. Nothing is assumed: the key, the endpoint and the model name
come from the environment (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`), and a
missing one stops the run with a sentence that names it.

* **Skills are portable.** MAF reads the same `SKILL.md` + frontmatter format
  with progressive disclosure (`load_skill`, then `read_skill_resource` for
  references), so `core/skills/` is handed over unchanged.
* **File tools are ours.** MAF ships no file tools, so the three below are
  scoped to the run's own directory.
* **The judge is a plain chat call.** It needs no tools and no session: the
  screen's source and a list of rules go in, one line per rule comes back.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import re
import threading
import time
from typing import Annotated

from core import events
from core import skills_repo
from core.screen import (
    MAX_REPAIR_ROUNDS,
    REPORT_FILE,
    ROOT,
    SCREEN_FILE,
    SKILLS_DIR,
    brief,
    assemble,
    changed_lines,
    changed_region,
    current_version,
    extract_screen,
    image_note,
    inherited_findings,
    iterate_prompt,
    document_note,
    prepare,
    reference_note,
    save_documents,
    save_images,
    save_references,
    previous_turns,
    repair_prompt,
    report_text,
    seed_previous,
    verify_async,
    wrote_screen,
)
from core.verify import check, judge
from core.verify.render import NETWORK_FINDING

from agent_framework import Agent, AgentSession, Content, Message, tool
from agent_framework._skills import FileSkillsSource, SkillsProvider
from agent_framework.openai import OpenAIChatCompletionClient

# Read once at import: the studio lists the model before any run starts.
MODEL = os.environ.get("LLM_MODEL", "").strip() or None
SKILL_LOAD_TOOL = "load_skill"
SKILL_RESOURCE_TOOL = "read_skill_resource"


def config() -> dict:
    """The endpoint settings from the environment, or a sentence naming what is missing.

    `LLM_BASE_URL` may be empty: the OpenAI client then talks to OpenAI itself.
    The key is never logged or written anywhere; it goes to the client only.
    """
    settings = {
        "api_key": os.environ.get("LLM_API_KEY", "").strip(),
        "model": os.environ.get("LLM_MODEL", "").strip(),
        "base_url": os.environ.get("LLM_BASE_URL", "").strip() or None,
    }
    missing = [name for name, key in (("LLM_API_KEY", "api_key"), ("LLM_MODEL", "model"))
               if not settings[key]]
    if missing:
        raise RuntimeError("model settings missing: " + ", ".join(missing)
                           + " — see .env.example")
    return settings


def client_from_env(model: str | None = None) -> OpenAIChatCompletionClient:
    settings = config()
    return OpenAIChatCompletionClient(model=model or settings["model"], api_key=settings["api_key"],
                                      base_url=settings["base_url"])


class Usage:
    """One session group's model usage — every call, summed.

    The main agent and the judge are counted apart: they are the two levers on
    cost, and a total alone cannot say which one moved. Locked because judge
    groups run at the same time.
    """

    def __init__(self) -> None:
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self._lock = threading.Lock()

    def add(self, details) -> None:
        if details is None:
            return
        with self._lock:
            self.calls += 1
            self.input_tokens += getattr(details, "input_token_count", None) or 0
            self.output_tokens += getattr(details, "output_token_count", None) or 0

    def summary(self) -> dict:
        with self._lock:
            return {"calls": self.calls, "input_tokens": self.input_tokens,
                    "output_tokens": self.output_tokens,
                    "tokens": self.input_tokens + self.output_tokens}


def usage_report(main: Usage, judge: Usage) -> dict:
    """RUN_DONE's `usage`: main session, judge calls and their total."""
    a, y = main.summary(), judge.summary()
    return {"main": a, "judge": y, "total": {k: a[k] + y[k] for k in a}}


def shorten(path: str) -> str:
    """A path the reader can place, without inventing anything."""
    try:
        return str(pathlib.Path(path).resolve().relative_to(ROOT))
    except (ValueError, OSError):
        return str(path)


def file_tools(target: pathlib.Path):
    """Read and write, scoped to this run's directory.

    Scoping is not a security measure — the agent runs on our own machine —
    but a correctness one: the screen belongs in `out/<slug>/`, and a relative
    path that escapes it silently produces a run whose artifact is somewhere
    the studio will never look.
    """

    def resolve(name: str) -> pathlib.Path:
        path = (target / name).resolve()
        if not path.is_relative_to(target.resolve()):
            raise ValueError(f"{name} is outside the working directory")
        return path

    @tool(name="write_file", description="Writes a file into this screen's folder.")
    def write_file(
        path: Annotated[str, "File name relative to the folder, e.g. screen.jsx"],
        content: Annotated[str, "The complete content of the file"],
    ) -> str:
        file = resolve(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8")
        return f"{path} written ({len(content.splitlines())} lines)"

    @tool(name="read_file", description="Reads a file from this screen's folder.")
    def read_file(
        path: Annotated[str, "File name relative to the folder, e.g. screen.jsx"],
    ) -> str:
        file = resolve(path)
        return file.read_text(encoding="utf-8") if file.exists() else f"{path} does not exist"

    # Writing and editing are not the same job. With only `write_file`, changing
    # one word means regenerating the whole file: on a 332-line screen a
    # "move the card to the right" request took as long as the first round.
    @tool(name="edit_file",
          description="Replaces a single piece of text in a file, "
                      "without rewriting the whole file.")
    def edit_file(
        path: Annotated[str, "File name relative to the folder, e.g. screen.jsx"],
        old: Annotated[str, "The text to replace, exactly as it appears in the file"],
        new: Annotated[str, "The text to put in its place"],
    ) -> str:
        file = resolve(path)
        if not file.exists():
            return f"{path} does not exist"
        content = file.read_text(encoding="utf-8")
        # Single-match rule: if the piece appears twice it is unclear which
        # one is meant, and replacing both would do something unwanted. The
        # agent should pick a longer, unique piece.
        count = content.count(old)
        if count == 0:
            return f"“{old[:60]}…” not found in the file — copy the piece exactly"
        if count > 1:
            return (f"this piece appears in {count} places; add a few lines "
                    "of surrounding text to make it unique")
        file.write_text(content.replace(old, new, 1), encoding="utf-8")
        return f"{path} edited"

    return [write_file, read_file, edit_file]


# In priority order: the specific thing touched wins over the container it
# came from. `read_skill_resource` takes both `skill_name` and `resource_name`,
# and reporting the skill would hide which reference was actually read.
_TARGET_KEYS = ("path", "resource_name", "file", "skill_name", "skill", "name")


class Calls:
    """Assembles streamed tool calls, which arrive in pieces.

    Observed on the wire:

        call_id='call_miqH…'  name='load_skill'  arguments=''
        call_id=''            name=''            arguments='{"sk'
        call_id=''            name=''            arguments='ill_n'
        …

    Only the opening fragment carries the id and the name; the arguments
    accumulate afterwards under an *empty* id. So a fragment belongs to the
    most recently opened call, and keying by `call_id` — the obvious reading —
    files the name and its arguments under different keys, which is why the
    first MAF runs logged nameless "tool" rows with no target.

    A call is therefore reported when the next one opens, and whatever is
    still open is flushed at the end of the turn.
    """

    def __init__(self, report) -> None:
        self._report = report
        self._current: dict | None = None

    def add(self, content) -> None:
        if call_id := (getattr(content, "call_id", None) or ""):
            self.drain()
            self._current = {"id": call_id, "name": "", "arguments": ""}
        if self._current is None:
            return
        if name := (getattr(content, "name", None) or "").strip():
            self._current["name"] = name
        arguments = getattr(content, "arguments", None)
        if isinstance(arguments, str):
            self._current["arguments"] += arguments
        elif isinstance(arguments, dict) and arguments:
            self._current["arguments"] = json.dumps(arguments, ensure_ascii=False)

    def drain(self) -> None:
        if self._current is not None:
            self._report(*describe(self._current))
            self._current = None


def describe(entry: dict) -> tuple[str, dict]:
    """(line, detail) for one tool call — the real tool, the real target.

    Nothing is paraphrased: the name is the tool's own, the target is the
    argument it was actually given, so a reviewer can open the same file.
    """
    name = entry["name"] or "tool"
    try:
        arguments = json.loads(entry["arguments"]) if entry["arguments"] else {}
    except (TypeError, ValueError):
        arguments = {}

    target = ""
    if isinstance(arguments, dict):
        for key in _TARGET_KEYS:
            if value := arguments.get(key):
                target = str(value)
                break
    if target and ("/" in target or target.endswith(".md")):
        target = shorten(target)

    line = f"{name} · {target}" if target else name
    return line, {"tool": name, "target": target, "kind": "path" if "/" in target else ""}


def models() -> list[dict]:
    """The one model the environment names; the picker hides itself for one."""
    return [{"id": MODEL, "label": MODEL}] if MODEL else []


# ── judge ─────────────────────────────────────────────────────────────

JUDGE_BRIEF = (
    "You are a design-system auditor. You are given a screen's source and a "
    "list of rules; you did not write the screen and you do not know what was "
    "asked for. Judging only from the code in front of you, answer with one "
    "line per rule, in the format `<id> | applied|violated|not_applicable | "
    "evidence`. Do not write code, do not suggest fixes, do not write a summary."
)
# One line of tolerance when a follow-up turn's findings are confined to the
# lines it changed: an edit can break a rule on the neighbouring line.
SCOPE_TOLERANCE = 1


async def _ask(client, message: str, usage: Usage, timeout: float = 300) -> str:
    """One judge question, with no history: earlier verdicts are not evidence."""
    response = await asyncio.wait_for(client.get_response([
        Message("system", [Content.from_text(JUDGE_BRIEF)]),
        Message("user", [Content.from_text(message)]),
    ]), timeout=timeout)
    usage.add(getattr(response, "usage_details", None))
    return getattr(response, "text", "") or ""


def in_scope(evidence: str, ranges: str) -> bool:
    """Whether a finding's evidence points inside the lines this turn changed."""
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


async def judge_round(client, target: pathlib.Path, emit: events.Emit, usage: Usage,
                      focus: str | None = None, focus_lines: str = ""
                      ) -> tuple[list[str], list[str], list[str]]:
    """Ask the ledger's rules about this screen.

    Returns (blocking findings, report notes, gaps). A gap is a part of the
    check that could not be done — no ledger, or a group whose answers could
    not be read. With a gap the run does not finish "clean": passing a check
    that never ran is worse than having no check, because it claims coverage.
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
    first = await asyncio.gather(*(_ask(client, q, usage) for q in questions),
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
            *(_ask(client, questions[i], usage) for i in retry), return_exceptions=True)))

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

async def generate(
    prompt: str, *, timeout: float = 900, emit: events.Emit = events.to_stdout,
    parent: str | None = None, model: str | None = None,
    images: list[tuple[str, bytes]] | None = None,
    references: list[dict] | None = None,
    documents: list[dict] | None = None,
) -> int:
    # Before anything touches disk: a missing key should not leave an empty
    # folder or archive the screen a follow-up was about to change.
    client = client_from_env(model)
    model = model or config()["model"]

    target = prepare(prompt, parent)
    image_paths = save_images(target, images or [])
    reference_paths = save_references(target, references or [])
    document_records = save_documents(target, documents or [])
    previous = seed_previous(target) if parent else None
    history = previous_turns(target) if previous else []

    emit(events.Event(events.RUN_START, prompt,
                      {"engine": "maf", "model": model, "skill": skills_repo.describe(),
                       "out": str(target), "parent": parent,
                       "version": current_version(target)}))
    source = skills_repo.last or skills_repo.describe()
    emit(events.Event(events.SKILL_SOURCE, skills_repo.headline(source), source))
    if image_paths:
        emit(events.Event(events.FILE_WRITE,
                          f"{len(image_paths)} reference images added",
                          {"images": len(image_paths)}))
    if reference_paths:
        emit(events.Event(events.FILE_WRITE,
                          f"{len(reference_paths)} reference screens copied into the folder",
                          {"references": len(reference_paths)}))
    if document_records:
        emit(events.Event(events.FILE_WRITE,
                          f"{len(document_records)} documents converted to text and placed in the folder",
                          {"documents": len(document_records)}))

    skills = SkillsProvider(
        FileSkillsSource(SKILLS_DIR),
        # An unattended run has nobody to approve a skill being read.
        disable_load_skill_approval=True,
        disable_read_skill_resource_approval=True,
        disable_run_skill_script_approval=True,
    )
    agent = Agent(client, instructions=brief("maf"), tools=file_tools(target),
                  context_providers=[skills])
    session = AgentSession()

    started = time.time()
    main_usage, judge_usage = Usage(), Usage()
    errors: list[str] = []
    seen_tools: set[str] = set()
    first_delta: float | None = None
    last_report = response = ""
    remaining: list[str] = []
    data_gaps: list[str] = []
    judge_gaps: list[str] = []
    calls = Calls(lambda line, detail: report(line, detail))

    def report(line: str, detail: dict) -> None:
        """One assembled tool call, as a skill pickup or an ordinary call."""
        if detail["tool"] == SKILL_LOAD_TOOL and detail["target"]:
            emit(events.Event(
                events.SKILL_LOADED, detail["target"],
                {"path": shorten(str(SKILLS_DIR / detail["target"] / "SKILL.md")),
                 "source": "file"},
            ))
        elif line not in seen_tools:
            seen_tools.add(line)
            emit(events.Event(events.TOOL_CALL, line, detail))

    async def turn(message: str | Message) -> str:
        """One exchange, translated into the shared event vocabulary."""
        nonlocal first_delta, last_report
        parts: list[str] = []
        last: list[str] = []
        printed = 0
        async for update in agent.run(message, stream=True, session=session):
            for content in getattr(update, "contents", None) or []:
                kind = getattr(content, "type", None)
                if kind in ("text", "text_reasoning") and first_delta is None:
                    first_delta = time.time() - started
                    emit(events.Event(events.THINK, f"first response {first_delta:.1f}s"))
                if kind == "text":
                    parts.append(content.text or "")
                    last.append(content.text or "")
                    size = sum(len(part) for part in parts)
                    if size - printed > 4000:
                        printed = size
                        emit(events.Event(events.DELTA, f"{size // 1000}k characters",
                                          {"chars": size}))
                elif kind == "function_call":
                    # The report is the text after the last tool call.
                    last.clear()
                    calls.add(content)
                elif kind == "usage":
                    main_usage.add(getattr(content, "usage_details", None))
                elif kind == "error":
                    message_text = getattr(content, "message", "") or ""
                    errors.append(message_text)
                    emit(events.Event(events.RUN_ERROR, message_text[:200]))
        calls.drain()
        last_report = report_text(["".join(last)], "".join(parts)) or last_report
        return "".join(parts)

    component = target / SCREEN_FILE
    try:
        first_message = (
            iterate_prompt(previous, prompt, history) if previous
            else f"{prompt}\n\nWrite the `Screen` component into `{SCREEN_FILE}`."
        ) + image_note(target, image_paths) + reference_note(
            references or [], reference_paths) + document_note(target, document_records)
        # Images travel as content parts, not only as file paths: a vision
        # model reads the picture, a text-only one still has the note.
        first = Message("user", [Content.from_text(first_message)] + [
            Content.from_data(data, mime) for mime, data in (images or [])
        ]) if image_paths else first_message
        response = await asyncio.wait_for(turn(first), timeout=timeout)

        # Some models answer with the code instead of calling the tool.
        if not wrote_screen(target, previous) and (jsx := extract_screen(response)):
            component.write_text(jsx, encoding="utf-8")
            emit(events.Event(events.FILE_WRITE, f"{SCREEN_FILE} (extracted from the response)"))

        # Evaluator-optimizer: the agent does not get to declare success. The
        # gates decide, and their findings go back as the next instruction.
        for attempt in range(1, MAX_REPAIR_ROUNDS + 1):
            if not wrote_screen(target, previous):
                break
            assemble(target, prompt)
            emit(events.Event(events.FILE_WRITE, SCREEN_FILE,
                              {"lines": len(component.read_text(encoding="utf-8").splitlines())}))
            if attempt == 1:
                for gap in check.missing_data():
                    emit(events.Event(events.RUN_ERROR, gap))
                    data_gaps.append(gap)
                if previous:
                    for old in await asyncio.to_thread(inherited_findings, target, previous):
                        emit(events.Event(events.GATE_FINDING, f"carried over: {old}",
                                          {"rule": "inherited", "gate": "static"}))
            emit(events.Event(events.GATE_START, f"round {attempt}", {"round": attempt}))
            # The verdict belongs to the last round.
            judge_gaps = []
            remaining = await verify_async(target, previous)
            gates = ["static" if p.startswith("line ") else "render" for p in remaining]
            if any(NETWORK_FINDING in p for p in remaining):
                # The preview could not load for network reasons. The agent
                # cannot fix the network; the run ends with the finding.
                for problem in remaining:
                    emit(events.Event(events.GATE_FINDING, problem,
                                      {"gate": "network", "rule": "network"}))
                break
            if not remaining:
                emit(events.Event(events.GATE_PASS, "static and render clean",
                                  {"gate": "static"}))
                now = component.read_text(encoding="utf-8")
                focus = changed_region(previous, now) if previous else None
                lines = changed_lines(previous, now) if previous else ""
                remaining, notes, judge_gaps = await judge_round(
                    client, target, emit, judge_usage, focus=focus, focus_lines=lines)
                gates = ["judge"] * len(remaining)
                if not remaining:
                    break
            for problem, gate in zip(remaining, gates):
                emit(events.Event(events.GATE_FINDING, problem, {"gate": gate}))
            if attempt == MAX_REPAIR_ROUNDS:
                break
            emit(events.Event(events.REPAIR_ROUND, f"round {attempt}",
                              {"findings": len(remaining), "model": model}))
            response = await asyncio.wait_for(turn(repair_prompt(remaining)), timeout=timeout)
    except Exception as error:
        # A failed run still spent tokens; report them with the error rather
        # than letting the studio end the stream without usage. Cancellation
        # is not caught here: the studio owns it.
        errors.append(f"{type(error).__name__}: {error}")
        emit(events.Event(events.RUN_ERROR, errors[-1][:200]))

    if last_report or response:
        (target / REPORT_FILE).write_text(last_report or response, encoding="utf-8")
    usage = usage_report(main_usage, judge_usage)

    if errors:
        emit(events.Event(events.RUN_DONE, "ended with an error",
                          {"error": errors[0][:200], "usage": usage}))
        return 1
    if not wrote_screen(target, previous):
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
                       "findings": remaining, "incomplete_checks": gaps, "usage": usage}))
    return 0 if not remaining and not gaps else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", nargs="+", help="what the screen should be")
    parser.add_argument("--timeout", type=float, default=900)
    args = parser.parse_args()

    recorder = events.Recorder(events.to_stdout)
    code = asyncio.run(generate(" ".join(args.prompt), timeout=args.timeout, emit=recorder))
    print()
    for key, value in recorder.summary().items():
        print(f"  {key:<22} {value}")
    raise SystemExit(code)


if __name__ == "__main__":
    main()
