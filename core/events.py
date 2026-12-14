"""One event vocabulary for every engine.

Each engine emits its own native events. Translating them into a single vocabulary here
means the studio UI never learns which engine ran, swapping engines cannot
break the demo, and runs stay comparable: "how many repair rounds did it take"
is the same measurement whichever engine produced the screen.

The idea is borrowed from Scale AgentEx's canonical stream, without adopting
the platform it comes with.

An engine is expected to emit, in order:

    run.start
    skill.source        · where the knowledge came from and which version
    skill.loaded        · which knowledge the agent picked up
    think / delta       · reasoning and streamed text
    tool.call           · what it reached for
    file.write          · the artifact appearing
    gate.start          · one verification round beginning ("round N")
    gate.pass           · the static and render gates came back clean
    judge.start         · the rule judge asked within that round
    judge.done          · its one-line summary
    gate.finding        · one per problem found (none means it passed)
    repair.round        · findings handed back to the agent
    run.done            · with the outcome, the remaining findings and usage

Nothing enforces the order; the UI renders whatever arrives.

Only `gate.start` opens a round. The judge has kinds of its own because it
once reused `gate.start` for both its start and its summary, and every
verification round counted as three: a "1 finding left" run scored
`findings_by_round=[0, 0, 5, 0, 0, 1]` and, since a `gate.pass` had appeared
somewhere along the way, `passed=True`.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Iterable

# Event kinds. Strings rather than an enum so an engine can emit one without
# importing this module — useful when an engine runs in another process.
RUN_START = "run.start"
SKILL_SOURCE = "skill.source"
SKILL_LOADED = "skill.loaded"
THINK = "think"
DELTA = "delta"
TOOL_CALL = "tool.call"
FILE_WRITE = "file.write"
GATE_START = "gate.start"
GATE_FINDING = "gate.finding"
GATE_PASS = "gate.pass"
JUDGE_START = "judge.start"
JUDGE_DONE = "judge.done"
REPAIR_ROUND = "repair.round"
USAGE = "usage"
RUN_ERROR = "run.error"
RUN_DONE = "run.done"
RUN_QUEUED = "run.queued"

# How each kind should read in the timeline. The UI keeps its own labels; these
# are the fallback so a bare event stream is still legible in a terminal.
LABELS = {
    RUN_START: "started",
    SKILL_SOURCE: "skill source",
    SKILL_LOADED: "skill loaded",
    THINK: "planning",
    DELTA: "writing",
    TOOL_CALL: "tool call",
    FILE_WRITE: "file written",
    GATE_START: "verifying",
    GATE_FINDING: "finding",
    GATE_PASS: "verification clean",
    JUDGE_START: "rule round",
    JUDGE_DONE: "rule round done",
    REPAIR_ROUND: "repair round",
    USAGE: "usage",
    RUN_ERROR: "error",
    RUN_DONE: "done",
    RUN_QUEUED: "queued",
}


@dataclass
class Event:
    kind: str
    text: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    at: float = field(default_factory=time.time)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    def sse(self) -> str:
        """Server-sent-events framing, for streaming straight to a browser."""
        return f"event: {self.kind}\ndata: {self.to_json()}\n\n"

    def __str__(self) -> str:
        label = LABELS.get(self.kind, self.kind)
        return f"{label}: {self.text}" if self.text else label


Emit = Callable[[Event], None]


def to_stdout(event: Event) -> None:
    print(f"  {event}", flush=True)


def noop(event: Event) -> None:
    return None


def of_kind(events: Iterable[Event], *kinds: str) -> list[Event]:
    return [event for event in events if event.kind in kinds]


# Visible but not counted in a round's finding total: the judge's non-blocking
# report notes and the ones inherited from the previous version. What a round
# measures is the findings it brought itself, which are handed back to the
# agent to fix.
_NOT_COUNTED = ("report", "inherited")


def _rule(event: Event) -> str:
    return str((event.data or {}).get("rule") or "")


def blocking(event: Event) -> bool:
    """Whether a finding is one the agent is asked to fix."""
    return event.kind == GATE_FINDING and _rule(event) not in _NOT_COUNTED


def gate_of(event: Event) -> str:
    """Which gate produced a finding: static, render, judge, skill or network.

    The engine that emits a finding names the gate in its `gate` field. One that
    does not (maf) only emits `verify` output; counting that as static errs on
    the right side.
    """
    if _rule(event) == "skill-read":
        return "skill"
    return str((event.data or {}).get("gate") or "static")


def findings_by_round(events: Iterable[Event]) -> list[int]:
    """Blocking findings per verification round, in order.

    The first entry is the one that matters most: it measures how faithful the
    engine is to the design system *unaided*. An engine that produces no
    findings and one that produces three then fixes them both finish clean,
    but they are not the same engine — and only a per-round count tells them
    apart.

    A round is everything from one `gate.start` to the next, so the judge's
    findings land in the round whose static gate let it ask. Findings before
    the first round — the skill gate, inherited ones — belong to no round.
    """
    rounds: list[int] = []
    current = 0
    seen_gate = False
    for event in events:
        if event.kind == GATE_START:
            if seen_gate:
                rounds.append(current)
            seen_gate, current = True, 0
        elif blocking(event):
            current += 1
    if seen_gate:
        rounds.append(current)
    return rounds


def _usage(done: dict[str, Any]) -> dict[str, Any] | None:
    """The run's model usage, split by session group.

    An engine may emit `{"main": …, "judge": …, "total": …}`. A flat record
    (maf: main session only) is accepted too, so the summary does not break when
    the engine changes.
    """
    usage = done.get("usage")
    if not isinstance(usage, dict) or not usage:
        return None
    if isinstance(usage.get("total"), dict):
        return usage
    return {"main": usage, "total": usage}


def _tokens(bucket: dict[str, Any] | None) -> int | None:
    if not bucket:
        return None
    if isinstance(bucket.get("tokens"), (int, float)):
        return int(bucket["tokens"])
    counts = [bucket.get(k) for k in ("input_tokens", "output_tokens")]
    if not any(isinstance(n, (int, float)) for n in counts):
        return None
    return int(sum(n for n in counts if isinstance(n, (int, float))))


def first_delta_s(events: list[Event]) -> float | None:
    """Seconds until the model produced anything — the perceived wait."""
    if not events:
        return None
    started = events[0].at
    for event in events:
        if event.kind in (THINK, DELTA):
            return round(event.at - started, 1)
    return None


def summarise(events: list[Event]) -> dict[str, Any]:
    """The numbers a run is compared on, whichever engine produced it.

    A plain function over a list, not a method, because two callers need it
    from different places: the benchmark scores a `Recorder` it owns, and the
    studio scores the event history it already keeps for replay. Computing
    "first-pass findings" a second time in JavaScript would fork the
    definition, and then the studio and the benchmark would quietly disagree
    about the number this product is judged on.
    """
    started = events[0].at if events else time.time()
    ended = events[-1].at if events else started
    rounds = findings_by_round(events)
    findings = of_kind(events, GATE_FINDING)
    done_events = of_kind(events, RUN_DONE)
    done = (done_events[-1].data or {}) if done_events else {}
    remaining = done.get("findings")
    usage = _usage(done)
    return {
        "duration_s": round(ended - started, 1),
        "first_delta_s": first_delta_s(events),
        "skills": [event.text for event in of_kind(events, SKILL_LOADED)],
        "tool_calls": len(of_kind(events, TOOL_CALL)),
        # Attempts stopped by the permission policy (shell, internet, outside the folder).
        "denied_tool_calls": sum(1 for event in of_kind(events, TOOL_CALL)
                                 if (event.data or {}).get("denied")),
        # Fidelity unaided, then whether it could repair itself.
        "first_pass_findings": rounds[0] if rounds else None,
        "findings_by_round": rounds,
        "remaining_findings": len(remaining) if isinstance(remaining, list) else None,
        "repair_rounds": len(of_kind(events, REPAIR_ROUND)),
        # Whether the agent wrote without reading the design system — worth
        # knowing when reading the first round's fidelity: the skill round has
        # already corrected the screen once.
        "skill_gate": any(gate_of(event) == "skill" for event in findings),
        "static_findings": sum(1 for event in findings
                               if blocking(event) and gate_of(event) in ("static", "render")),
        "judge_findings": sum(1 for event in findings
                              if blocking(event) and gate_of(event) == "judge"),
        "judge_notes": sum(1 for event in findings if _rule(event) == "report"),
        # The preview did not open because of the network: the run ended with a
        # finding but there is no verdict on the screen. Lets the benchmark
        # keep this apart from quality measures.
        "network_failed": any(gate_of(event) == "network" for event in findings),
        # The run's verdict is read from the end: a screen was produced and no
        # findings remain. A `gate.pass` seen along the way is not a verdict —
        # the static gate can come back clean and the judge still find
        # something. If the checking itself was incomplete (a judge group that
        # could not be asked, a data file that could not be read), no findings
        # is not cleanliness, it is not having looked.
        "passed": (bool(done.get("screen")) and isinstance(remaining, list)
                   and not remaining and not done.get("incomplete_checks")),
        "incomplete_checks": list(done.get("incomplete_checks") or []),
        "errored": bool(of_kind(events, RUN_ERROR)),
        # Cost per screen: main session and judge separate, the total ready.
        "tokens": _tokens(usage and usage.get("total")),
        "usage": usage,
    }


class Recorder:
    """Collects events while forwarding them, so a run can be replayed or scored."""

    def __init__(self, forward: Emit = noop):
        self.events: list[Event] = []
        self._forward = forward

    def __call__(self, event: Event) -> None:
        self.events.append(event)
        self._forward(event)

    def of_kind(self, *kinds: str) -> list[Event]:
        return of_kind(self.events, *kinds)

    def findings_by_round(self) -> list[int]:
        return findings_by_round(self.events)

    def first_delta_s(self) -> float | None:
        return first_delta_s(self.events)

    def summary(self) -> dict[str, Any]:
        return summarise(self.events)


def fan_out(*emitters: Emit) -> Emit:
    """One emit call reaching several destinations — terminal and browser."""

    def emit(event: Event) -> None:
        for emitter in emitters:
            emitter(event)

    return emit


def replay(events: Iterable[Event]) -> str:
    return "\n".join(str(event) for event in events)
