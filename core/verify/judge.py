"""Third gate: an independent pass that asks the ledger's rules one by one.

The static gate measures what can be measured mechanically. The design system
states far more rules than that. The remainder is advice, and a model applies
most advice and drops some of it; which ones it drops changes from run to run,
which is why the same *kind* of deviation kept coming back under different
prompts while no single rule looked broken.

So the rules the code cannot measure get asked instead. Not by the agent that
wrote the screen — it reads its own output and finds it compliant, that is what
"looks fine to me" means — but by a pass that receives only the source and the
rules, with no knowledge of what was requested.

Two things keep it honest:

* **Evidence is mandatory.** An answer without a line number or a quote is
  discarded rather than believed. A judge that can say "violated" with no
  location is a judge that can invent findings.
* **Blocking is scoped.** Layout, token and core rules block: they are
  objective, and a screen that violates them is wrong in a way anyone can see.
  Component and pattern prose ("titles should be short and descriptive") is
  reported, not blocked — a machine's reading of it is an opinion, and an
  opinion should not hold up a draft. Rules the ledger marks `human` are never
  asked at all.

Rules already enforced in code are skipped: asking about them would spend
tokens to re-derive an answer we already have, and two gates disagreeing about
the same rule is worse than one gate deciding it.
"""

from __future__ import annotations

import json
import re

from core import paths

ROOT = paths.ROOT

# Objective enough to fail a screen over: page structure, measurements, token
# values, and the design system's own core rules.
BLOCKING_SCOPES = {"layout", "token", "core"}

# Rules per judge call. Small enough that every rule gets attention, large
# enough that a screen does not turn into twenty round trips.
GROUP_SIZE = 40

# Component prose is advisory here, so there is no point asking about all of
# it; the cap keeps a screen that uses fifteen components from costing ten
# calls. Dropped rules are reported, never silently omitted.
REPORT_CAP = 120

# The preview renders at a single desktop width (1440px), i.e. XL/LG. Half of
# the responsive rules sit in sections such as "below MD" and "between LG and
# MD": bottom navigation instead of a hamburger, full-width content, a menu
# overlay. Asking those about a desktop screen makes a correctly applied rule
# count as violated — on the first run six of seven findings came from here.
# The Turkish alternatives are kept for design docs written in Turkish.
OUT_OF_SCOPE_SECTION = re.compile(
    r"below\s*md|under\s*md|lg\s*[-–]\s*md|menu screen"
    r"|md\s*altı|lg\s*-\s*md|menü ekranı", re.I)

# Some docs separate the "Desktop" and "Tablet and Mobile" blocks with a plain
# line rather than a heading; the ledger carries that label as `viewport`.
# Asking a desktop screen for the mobile block means counting a correctly
# applied rule as violated.
OUT_OF_SCOPE_VIEWPORT = re.compile(r"tablet|mobile|mobil", re.I)

# Instructions aimed at the document itself. "HEX values must be taken
# directly from this file" is not a screen rule but a pointer for whoever reads
# the doc — with nothing to match on the screen, the judge counted it as violated.
META_RULE = re.compile(
    r"this (file|document|doc|table|list|section|page)|take (it|them) from here"
    r"|table above|documentation|should be used as (a )?reference"
    r"|bu (dosya|doküman|tablo|listede|bölüm)|buradan alın|yukarıdaki tablo"
    r"|dokümantasyon|referans alınmalıdır", re.I,
)

# A last filter for cases the labels do not catch: if the rule's own text talks
# about another breakpoint, it is not this screen's job.
OUT_OF_SCOPE_TEXT = re.compile(
    r"below the breakpoint|bottom navigation|drawer|hamburger|mobile|tablet"
    r"|should open (inside|in) a dialog"
    r"|breakpoint altında|mobil|dialog içerisinde açılmalıdır", re.I,
)

# Fixed facts about the preview. Without them the judge miscomputes measurement
# rules: `mb: 2.5` is 20px on the theme scale, but read as a bare number it
# produces a "not 20px" finding.
PREVIEW = (
    "Preview conditions — use these as facts when interpreting rules:\n"
    "- The screen is rendered at a single desktop width: 1440px, i.e. the "
    "XL/LG breakpoint. Tablet and mobile behaviour are out of scope for this "
    "screen.\n"
    "- The theme spacing scale is 8px: `sx={{ mb: 2.5 }}` = 20px, `p: 2` = "
    "16px, `gap: 3` = 24px. Do not read them as bare numbers.\n"
    "- Corner radius, colours and typography come from the theme and "
    "semantic props (`color=\"primary\"`); do not look for hard-coded values "
    "on the screen.\n"
    "- Content width and grid come from the shell and the design system's "
    "layout docs; a centred or constrained content area is expected, not a "
    "contradiction.\n"
    "- There is no `@mui/icons-material`; icons come from "
    "`<span className=\"material-symbols-rounded\">`.\n"
    "- The screen runs on sample data and does not talk to a real service; "
    "data fetching, error states and loading flows are out of scope.\n"
)

_ELEMENT_RE = re.compile(r"<([A-Z][A-Za-z0-9]*)")
# An answer line, after `_clean` has stripped its decoration. The separator is
# `|` or `·`: the model also imitates the `id · text` form of the rule list.
_ANSWER_RE = re.compile(
    r"^(?P<id>[0-9a-f]{10})\s*[|·]\s*(?P<status>[^|·]+?)\s*[|·]\s*(?P<evidence>.*)$", re.I)
_BULLET = re.compile(r"^(?:[-*•]|\d+[.)])\s+")
_STATUSES = {"applied", "violated", "not_applicable"}
# Normalised answer words. The Turkish forms are still accepted (design docs
# and older prompts), including dotless/dotted i trouble: `"UYGULANMADI".lower()`
# gives "uygulanmadi", which a lookup for "uygulanmadı" used to miss and so
# dropped the violation. ASCII spellings are covered as well.
_STATUS_ALIASES = {
    "applied": "applied", "violated": "violated",
    "not_applicable": "not_applicable", "not applicable": "not_applicable",
    "not-applicable": "not_applicable", "notapplicable": "not_applicable",
    "uygulandı": "applied", "uygulandi": "applied",
    "uygulanmadı": "violated", "uygulanmadi": "violated",
    "gecersiz": "not_applicable", "geçersiz": "not_applicable",
    "gecersız": "not_applicable", "geçersız": "not_applicable",
}

# At least this share of a group's rules must come back with a readable
# answer; below it the group is asked once more, and if it is still below it
# counts as "not asked".
COVERAGE_THRESHOLD = 0.8
NO_LEDGER = "rule round could not run: rules.jsonl is missing"


def load() -> list[dict] | None:
    """The ledger; None when the file is missing.

    A missing ledger used to return an empty list and the judge was skipped
    silently: the run ended "clean" with the rules never asked. The caller must
    see the None and say so explicitly (`NO_LEDGER`).
    """
    if not paths.RULES.exists():
        return None
    return [
        json.loads(line)
        for line in paths.RULES.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def slug(code: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "-", code).lower()


def applicable(source: str, rules: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split the ledger into what this screen must obey and what to report on.

    Applicability is read from the screen itself rather than from the agent's
    own report: the report is a claim, the source is the fact.
    """
    used = {slug(name) for name in _ELEMENT_RE.findall(source)}

    blocking: list[dict] = []
    report: list[dict] = []
    for rule in rules:
        if rule["status"] in ("human", "code"):
            continue
        if OUT_OF_SCOPE_SECTION.search(rule.get("section", "")):
            continue
        if OUT_OF_SCOPE_VIEWPORT.search(rule.get("viewport", "")):
            continue
        if OUT_OF_SCOPE_TEXT.search(rule["rule"]):
            continue
        if META_RULE.search(rule["rule"]):
            continue
        if rule["scope"] in BLOCKING_SCOPES:
            blocking.append(rule)
        elif rule["topic"] in used:
            report.append(rule)
    return blocking, report[:REPORT_CAP]


def numbered(source: str) -> str:
    return "\n".join(
        f"{number:>4} | {line}"
        for number, line in enumerate(source.splitlines(), start=1)
    )


def question(source: str, rules: list[dict], focus: str = "") -> str:
    """One judge call: the screen, a rule list, and a fixed answer shape.

    `focus` holds the line ranges touched in an edit round ("84-96, 275"). When
    given, the judge checks those lines instead of the whole screen. We measured
    why: a round that changed a heading text triggered a repair round over a
    `Dialog` on the screen's untouched line 275 — doing work the user did not
    ask for, in twice the time of the work they did ask for. The untouched part
    did not change in this round and was checked in the previous one.
    """
    rule_lines = "\n".join(f"{rule['id']} · {rule['rule']}" for rule in rules)
    scope = (
        "This is an edit round. Only these lines of the screen changed: "
        f"{focus}.\n"
        "Check only these lines. Untouched lines did not change in this round "
        "and were checked in the previous one — anything you see there is not "
        "a finding of this round, write `not_applicable`. If the evidence line "
        "number falls outside these ranges, do not write that finding.\n\n"
    ) if focus else ""
    return (
        "Below are the React source of a screen and rules taken from the "
        "design system. For each rule, decide whether the screen follows it.\n\n"
        + scope
        + PREVIEW + "\n"
        "Source (with line numbers):\n```jsx\n" + numbered(source) + "\n```\n\n"
        "Rules:\n" + rule_lines + "\n\n"
        "Write exactly one line per rule and nothing else:\n\n"
        "`<id> | applied | evidence`\n"
        "`<id> | violated | evidence`\n"
        "`<id> | not_applicable | reason`\n\n"
        "Guidelines:\n"
        "- **Evidence is mandatory.** For `applied` and `violated` give a line "
        "number (`line 168`) and, if needed, a short quote. An answer without "
        "evidence does not count.\n"
        "- `not_applicable` is only for rules unrelated to this screen (they "
        "belong to a component that is not used). If you are unsure, do not "
        "write `not_applicable`.\n"
        "- Do not try to fix the screen, do not suggest anything, do not write "
        "a summary. Give the list only.\n"
        "- Do not assume anything that is not in the source. Look at the code "
        "you see."
    )


def groups(rules: list[dict]) -> list[list[dict]]:
    return [rules[i : i + GROUP_SIZE] for i in range(0, len(rules), GROUP_SIZE)]


def read_status(status: str) -> str:
    s = status.strip()
    plain = s.lower()
    if plain in _STATUS_ALIASES:
        return _STATUS_ALIASES[plain]
    # Turkish capitals: `"I".lower()` is "i" but Turkish "I" is "ı" (and "İ" is "i").
    folded = s.replace("I", "ı").replace("İ", "i").lower()
    return _STATUS_ALIASES.get(folded, folded)


def _clean(line: str) -> str:
    """Strip the decoration from an answer line.

    The example in the prompt sits in backticks and the model often imitates it
    that way; bullets, table rows and bold text show up too. Because matching
    requires the line to start with the id, any of these read zero answers and
    the violation was dropped.
    """
    line = line.replace("`", "").replace("**", "").strip()
    line = _BULLET.sub("", line).strip()
    return line.strip("|").strip()


def _answers(text: str, rules: list[dict]):
    """(rule, status, evidence) — the first answers given for the asked rules."""
    index = {rule["id"]: rule for rule in rules}
    seen: set[str] = set()
    for raw in (text or "").splitlines():
        match = _ANSWER_RE.match(_clean(raw))
        if not match:
            continue
        rule = index.get(match["id"].lower())
        if rule is None or rule["id"] in seen:
            continue  # an id that was not asked, or a second answer to a rule
        status = read_status(match["status"])
        if status not in _STATUSES:
            continue
        seen.add(rule["id"])
        yield rule, status, match["evidence"].strip()


def answered(text: str, rules: list[dict]) -> set[str]:
    """Ids of the rules whose answer could be read — with or without evidence."""
    return {rule["id"] for rule, _, _ in _answers(text, rules)}


def parse(text: str, rules: list[dict]) -> list[dict]:
    """Parse the answers, keep the ones that carry evidence."""
    out: list[dict] = []
    for rule, status, evidence in _answers(text, rules):
        if status == "violated" and not re.search(r"\d", evidence):
            # No line number: an unlocatable finding is a guess, and a guess
            # that blocks a screen costs more than the rule it defends.
            continue
        out.append({"rule": rule, "status": status, "evidence": evidence})
    return out


def result(answers: list[dict]) -> dict:
    """Findings that block, lines that only get reported, and the counts."""
    blocking: list[str] = []
    reported: list[str] = []
    for answer in answers:
        if answer["status"] != "violated":
            continue
        rule = answer["rule"]
        line = (
            f"{rule['rule']} — {answer['evidence']} "
            f"(source: {rule['source']})"
        )
        if rule["scope"] in BLOCKING_SCOPES:
            blocking.append(line)
        else:
            reported.append(line)

    return {
        "findings": blocking,
        "report": reported,
        "asked": len(answers),
        "applied": sum(1 for a in answers if a["status"] == "applied"),
        "not_applicable": sum(1 for a in answers if a["status"] == "not_applicable"),
    }


def summary(selection: tuple[list[dict], list[dict]], result: dict) -> str:
    """The one line a run reports: how much was asked and what came back."""
    blocking, report = selection
    return (
        f"{len(blocking) + len(report)} rules asked "
        f"({len(blocking)} blocking · {len(report)} report) · "
        f"{result['applied']} applied · "
        f"{len(result['findings'])} findings · "
        f"{len(result['report'])} report notes"
    )
