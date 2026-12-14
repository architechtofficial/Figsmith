"""Run every prompt through every engine and score the results.

    python -m benchmark.run                    # everything, 3 repeats
    python -m benchmark.run --repeats 1        # quick pass
    python -m benchmark.run --engine maf       # one engine
    python -m benchmark.run --report-only      # rewrite the table without running

Writes an append-only ledger (`benchmark/ledger.jsonl`, one line per run) and a
comparison table (`benchmark/report.md`). Each run's artifacts are kept under
`benchmark/out/<engine>/<prompt-id>-<repeat>/` so a number in the table can be
traced back to the screen that produced it.

Design notes
------------
* **Ledger as the source of truth for resume.** Finished runs are skipped,
  failed ones retried up to `--attempts`, and a run that keeps failing is left
  alone rather than blocking the sweep. A corrupt line — a crash mid-write —
  is skipped, not fatal.
* **A watchdog per run.** One screen once made 46 tool calls, the service hung
  with no answer and no 429, the SDK's own retries hung too, and a single item
  held the batch for 70 minutes. A per-item ceiling is the only cut that works
  regardless of cause.

Deliberately serial. This sweep measures duration, and parallel runs share one
API quota, so they would queue behind each other and the timings would record
contention rather than the engines. Serial is slower and is the only way the
numbers mean anything.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import shutil
import time
from dataclasses import asdict, dataclass, field

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
from core import envfile
envfile.load()  # LLM_* settings before the engine reads them

from core import engines  # noqa: E402
from core import events  # noqa: E402

PROMPTS = HERE / "prompts.json"
LEDGER = HERE / "ledger.jsonl"
REPORT = HERE / "report.md"
OUT = HERE / "out"

# Long enough for the slowest legitimate run seen so far (a repair round after
# a rate-limit wait ran to 112s), short enough that a hung one does not eat the
# sweep.
RUN_TIMEOUT = 420.0

# The two headings every report must carry (`studio/report.py` parses them).
REQUIRED_HEADINGS = ("## Components Used", "## Open Questions")


@dataclass
class Run:
    """One engine's attempt at one prompt. The row the table is built from."""

    key: str
    engine: str
    prompt_id: str
    repeat: int
    status: str  # ok | error | incomplete
    duration_s: float | None = None
    first_response_s: float | None = None
    tool_calls: int | None = None
    first_round_findings: int | None = None
    repair_rounds: int | None = None
    remaining_findings: int | None = None
    lines: int | None = None
    skills: list[str] = field(default_factory=list)
    # Whether the run did the thing this prompt exists to test.
    pattern_correct: bool | None = None
    uncertainty_count: int | None = None
    mention_correct: bool | None = None
    # Fields that measure the cost and quality levers. All have defaults, so
    # rows written before these fields existed do not break the table.
    tokens_main: int | None = None
    tokens_judge: int | None = None
    tokens_total: int | None = None
    usage: dict | None = None
    passed: bool | None = None
    skill_gate: bool | None = None
    static_findings: int | None = None
    judge_findings: int | None = None
    required_headings: bool | None = None
    denied_tools: int | None = None
    # The preview did not open because of the network: the run's quality
    # numbers do not measure the screen.
    network_failed: bool | None = None
    output: str = ""
    error: str = ""


def load_prompts() -> list[dict]:
    return json.loads(PROMPTS.read_text(encoding="utf-8"))["prompts"]


def ledger_state(max_attempts: int) -> tuple[set[str], dict[str, int]]:
    """(finished keys, key -> failure count) from the ledger.

    Finished runs are skipped. Failed ones are retried, because the failures we
    actually see — a rate limit, a content filter, a gateway timeout — are
    transient and losing that work to a crash would mean starting the sweep
    over.
    """
    done: set[str] = set()
    fails: dict[str, int] = {}
    if not LEDGER.exists():
        return done, fails
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue  # a line half-written when something died
        key, status = record.get("key"), record.get("status")
        if not key:
            continue
        if status == "ok":
            done.add(key)
        else:
            fails[key] = fails.get(key, 0) + 1
    return done, fails


def append(run: Run) -> None:
    with LEDGER.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({**asdict(run), "ts": time.time()}, ensure_ascii=False) + "\n")


def score(run: Run, spec: dict, recorder: events.Recorder, target: pathlib.Path) -> None:
    """Fill in what the prompt was written to measure."""
    summary = recorder.summary()
    run.duration_s = summary["duration_s"]
    run.first_response_s = summary["first_delta_s"]
    run.tool_calls = summary["tool_calls"]
    run.first_round_findings = summary["first_pass_findings"]
    run.repair_rounds = summary["repair_rounds"]
    rounds = summary["findings_by_round"]
    # "Remaining" is the verdict at the end of the run; the last round's count
    # is only its fallback.
    run.remaining_findings = (summary["remaining_findings"]
                              if summary.get("remaining_findings") is not None
                              else (rounds[-1] if rounds else None))
    run.passed = summary.get("passed")
    run.skill_gate = summary.get("skill_gate")
    run.static_findings = summary.get("static_findings")
    run.judge_findings = summary.get("judge_findings")
    # The cost of a shell-less run shows here: how often the agent reached for
    # a tool that was closed to it.
    run.denied_tools = summary.get("denied_tool_calls")
    run.network_failed = summary.get("network_failed")
    if usage := summary.get("usage"):
        run.usage = usage
        run.tokens_main = (usage.get("main") or {}).get("tokens")
        run.tokens_judge = (usage.get("judge") or {}).get("tokens")
    run.tokens_total = summary.get("tokens")
    # Some engines load their own housekeeping skill; it is not ours and
    # counting it would make one engine look better read than the other.
    run.skills = [name for name in summary["skills"] if "cloud-agent" not in name]

    screen = target / "screen.jsx"
    if screen.exists():
        run.lines = len(screen.read_text(encoding="utf-8").splitlines())

    # Did it open the pattern this prompt should route to? Read from the tool
    # calls the engine actually made, not from what it claims in its report.
    if expected := spec.get("expected_skill"):
        targets = " ".join(event.data.get("target", "") for event in recorder.of_kind(events.TOOL_CALL))
        run.pattern_correct = expected in targets

    report = (target / "report.md").read_text(encoding="utf-8") if (target / "report.md").exists() else ""
    # The "missing pieces" view reads these two headings; if one drops, the
    # screen drops out of that list.
    run.required_headings = all(heading in report for heading in REQUIRED_HEADINGS)
    if spec.get("expects_uncertainty") or spec.get("expected_mention"):
        run.uncertainty_count = uncertainties(report)
    if mention := spec.get("expected_mention"):
        run.mention_correct = mention.lower() in report.lower()


def uncertainties(report: str) -> int:
    """How many items the agent listed under Open questions.

    `None` is the instructed way to say there are none, so it counts as zero
    rather than as an unparsed section — the distinction matters, because a
    missing section and an explicit "none" are different behaviours.
    """
    lowered = report.lower()
    index = lowered.find("uncertaint")
    if index == -1:
        return 0
    section = report[index:]
    section = section.split("\n## ", 1)[0]
    return sum(1 for line in section.splitlines() if line.strip().startswith(("-", "*")))


async def one(engine_id: str, spec: dict, repeat: int, timeout: float) -> Run:
    key = f"{engine_id}/{spec['id']}/{repeat}"
    run = Run(key=key, engine=engine_id, prompt_id=spec["id"], repeat=repeat, status="error")
    recorder = events.Recorder()
    module = engines.get(engine_id).load()

    try:
        # The engine's own verdict, not merely "it did not raise". One MAF run
        # read every skill, then described the screen in prose instead of
        # calling the write tool: no `screen.jsx`, no gate, no findings — and
        # scored as a success because nothing threw. A benchmark that counts a
        # run which produced nothing is worse than no benchmark.
        code = await asyncio.wait_for(
            module.generate(spec["prompt"], timeout=timeout, emit=recorder), timeout=timeout + 60
        )
        run.status = "ok" if code == 0 else "incomplete"
    except asyncio.TimeoutError:
        # The watchdog. Whatever the cause — a hung service, a tool loop — the
        # sweep moves on and this key is retried on the next pass.
        run.error = f"exceeded {timeout:.0f}s"
    except Exception as error:  # an engine failing must not end the sweep
        run.error = f"{type(error).__name__}: {error}"[:200]

    if run.status == "incomplete" and not run.error:
        done = recorder.of_kind(events.RUN_DONE)
        run.error = ((done[-1].data or {}).get("error") or done[-1].text
                     if done else "no screen was produced")

    start = recorder.of_kind(events.RUN_START)
    produced = pathlib.Path(start[0].data["out"]) if start else None
    if produced and produced.exists():
        # Runs share `out/<slug>/` — the same prompt, the same directory — so
        # each result is moved somewhere only it owns before the next engine
        # overwrites it.
        #
        # Moved, not copied. Copying left the last repeat of every prompt
        # sitting in `out/`, where the studio's gallery reads from: a sweep
        # quietly overwrote screens the user had made by hand, and then showed
        # its own leftovers back to them as their work. A measurement should
        # not edit the thing it measures.
        target = OUT / engine_id / f"{spec['id']}-{repeat}"
        if target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(produced), str(target))
        run.output = str(target.relative_to(ROOT))
        score(run, spec, recorder, target)
    return run


async def sweep(engine_ids: list[str], specs: list[dict], repeats: int,
                max_attempts: int, timeout: float) -> None:
    done, fails = ledger_state(max_attempts)
    todo = [
        (engine_id, spec, repeat)
        for engine_id in engine_ids
        for spec in specs
        for repeat in range(1, repeats + 1)
        if f"{engine_id}/{spec['id']}/{repeat}" not in done
        and fails.get(f"{engine_id}/{spec['id']}/{repeat}", 0) < max_attempts
    ]
    total = len(engine_ids) * len(specs) * repeats
    print(f"[bench] total={total} done={len(done)} to-do={len(todo)} "
          f"(serial, per-run budget {timeout:.0f}s)", flush=True)

    for index, (engine_id, spec, repeat) in enumerate(todo, start=1):
        label = f"{engine_id}/{spec['id']}/{repeat}"
        print(f"[bench] {index}/{len(todo)} {label}", flush=True)
        run = await one(engine_id, spec, repeat, timeout)
        append(run)
        print(f"[bench]   {run.status} {run.duration_s}s "
              f"first-round-findings={run.first_round_findings} {run.error}", flush=True)


def rows() -> list[dict]:
    """Every ledger line, latest attempt per key."""
    seen: dict[str, dict] = {}
    if LEDGER.exists():
        for line in LEDGER.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            seen[record["key"]] = record
    return list(seen.values())


def average(values: list) -> float | None:
    numbers = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return round(sum(numbers) / len(numbers), 1) if numbers else None


def share(values: list) -> str:
    """`3/12` — how many of the runs that recorded the flag had it set."""
    flags = [v for v in values if isinstance(v, bool)]
    return f"{sum(flags)}/{len(flags)}" if flags else "—"


def report(specs: list[dict]) -> str:
    records = rows()
    if not records:
        return "# Engine comparison\n\nNo runs yet.\n"

    engine_ids = sorted({r["engine"] for r in records})
    lines = ["# Engine comparison", ""]
    lines.append(f"{len(records)} runs · {len(specs)} prompts · "
                 f"{', '.join(engines.BY_ID[e].label for e in engine_ids if e in engines.BY_ID)}")
    lines += ["", "## Overall", "",
              "| Engine | Runs | Finished clean | **First-round findings** | Remaining | Repair rounds | Time (s) | First response (s) | Tools |",
              "|---|---|---|---|---|---|---|---|---|"]
    for engine_id in engine_ids:
        mine = [r for r in records if r["engine"] == engine_id]
        ok = [r for r in mine if r["status"] == "ok"]
        clean = [r for r in ok if r.get("remaining_findings") == 0]
        lines.append(
            f"| {engine_id} | {len(mine)} | {len(clean)}/{len(ok)} | "
            f"**{average([r.get('first_round_findings') for r in ok])}** | "
            f"{average([r.get('remaining_findings') for r in ok])} | "
            f"{average([r.get('repair_rounds') for r in ok])} | "
            f"{average([r.get('duration_s') for r in ok])} | "
            f"{average([r.get('first_response_s') for r in ok])} | "
            f"{average([r.get('tool_calls') for r in ok])} |"
        )

    lines += ["", "First-round findings is the most important column: it measures how",
              "faithful the run was to the design system **without** the repair loop.",
              "Starting with zero findings and finding three then fixing them end in the",
              "same place, but they are not the same engine.", ""]

    # Cost covers every run: a failed run spent tokens too. A record without
    # the field (a row written before this measurement) is left out of the average.
    lines += ["## Cost and gates", "",
              "| Engine | Tokens / screen | Main session | Judge | Static findings | Judge findings | Skill gate | Required headings | Denied tools |",
              "|---|---|---|---|---|---|---|---|---|"]
    for engine_id in engine_ids:
        mine = [r for r in records if r["engine"] == engine_id]
        ok = [r for r in mine if r["status"] == "ok"]
        lines.append(
            f"| {engine_id} | **{average([r.get('tokens_total') for r in mine])}** | "
            f"{average([r.get('tokens_main') for r in mine])} | "
            f"{average([r.get('tokens_judge') for r in mine])} | "
            f"{average([r.get('static_findings') for r in ok])} | "
            f"{average([r.get('judge_findings') for r in ok])} | "
            f"{share([r.get('skill_gate') for r in ok])} | "
            f"{share([r.get('required_headings') for r in ok])} | "
            f"{average([r.get('denied_tools') for r in mine])} |"
        )
    lines.append("")

    lines += ["## Per prompt", ""]
    for spec in specs:
        lines += [f"### {spec['id']} — {spec['prompt']}", "", f"_{spec['measures']}_", "",
                  "| Engine | Status | First round | Remaining | Time | Lines | Pattern | Open questions | Output |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for engine_id in engine_ids:
            mine = [r for r in records if r["engine"] == engine_id and r["prompt_id"] == spec["id"]]
            if not mine:
                continue
            ok = [r for r in mine if r["status"] == "ok"]
            pattern = tick(all(r.get("pattern_correct") for r in ok) if ok and
                           spec.get("expected_skill") else None)
            declared = tick(all((r.get("uncertainty_count") or 0) > 0 for r in ok) if ok and
                            spec.get("expects_uncertainty") else None)
            if mention := spec.get("expected_mention"):
                declared += f" ({mention}: {tick(all(r.get('mention_correct') for r in ok) if ok else None)})"
            sample = ok[0]["output"] if ok else ""
            lines.append(
                f"| {engine_id} | {len(ok)}/{len(mine)} | "
                f"{average([r.get('first_round_findings') for r in ok])} | "
                f"{average([r.get('remaining_findings') for r in ok])} | "
                f"{average([r.get('duration_s') for r in ok])} | "
                f"{average([r.get('lines') for r in ok])} | {pattern} | {declared} | "
                f"`{sample}` |"
            )
        lines.append("")

    failures = [r for r in records if r["status"] != "ok"]
    if failures:
        lines += ["## Failed runs", ""]
        lines += [f"- `{r['key']}` — {r['error']}" for r in failures]
        lines.append("")
    return "\n".join(lines)


def tick(value) -> str:
    return {True: "yes", False: "**no**", None: "—"}[value]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", action="append", help="only this engine (repeatable)")
    parser.add_argument("--prompt-id", action="append", help="only this prompt id (repeatable)")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--attempts", type=int, default=2, help="how many times a failed run is retried")
    parser.add_argument("--timeout", type=float, default=RUN_TIMEOUT, help="ceiling per run (s)")
    parser.add_argument("--report-only", action="store_true", help="do not run, only rewrite the table")
    args = parser.parse_args()

    specs = load_prompts()
    if args.prompt_id:
        specs = [s for s in specs if s["id"] in args.prompt_id]

    if not args.report_only:
        available = [e.id for e in engines.ENGINES if e.available]
        engine_ids = [e for e in (args.engine or available) if e in available]
        if not engine_ids:
            raise SystemExit("no engine installed")
        asyncio.run(sweep(engine_ids, specs, args.repeats, args.attempts, args.timeout))

    REPORT.write_text(report(load_prompts()), encoding="utf-8")
    print(f"\nwritten: {REPORT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
