"""Turn the design system's prose into a rule ledger.

    python3 -m tools.build_rules

Why this exists
---------------
A design system states thousands of normative lines across its component
documents, patterns, layout files and token files. A single screen is governed
by a couple of hundred of them, and only a handful are enforced in code.

The rest are advice. A model reads 200 rules and applies most of them — the
ones it drops are not the same ones each time, which is why the same *kind* of
defect keeps reappearing under different prompts while no single rule looks
broken. Rewording the prompt cannot fix that: 200 prose instructions have no
mechanism behind them.

So every normative line becomes a record with a state:

* `code`   — a deterministic check in `core/verify/check.py` enforces it.
* `judge`  — no mechanical form; an independent judge pass reads the screen and
             answers applied / violated / not applicable, with evidence.
* `human`  — genuinely subjective ("the user must not think the field is
             editable"); a person decides, and the ledger says so out loud.

The ledger is regenerated on every pull. A rule that appears is reported as new
and a rule that disappears is reported as removed, so the design system cannot
grow or shrink a requirement without anyone noticing — which is exactly how an
icon standard can sit unread in a repository for a month.

The ledger is data, not a verdict: `status` starts at `judge` and moves to `code`
only when a check is actually written and named in
`config/rule-checks.json`. Claiming coverage that does not exist
would make the ledger worse than none.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
from core import paths
from core import fileio  # atomic write: an interrupted build must not leave an empty file

# Normative wording, English and Turkish (documents may be written in either).
# Deliberately broad: a line wrongly pulled in costs one judge question, a line
# missed costs a rule nobody enforces.
NORMATIVE_EN = (
    r"\b(must|must not|mustn't|should|should not|shouldn't|never|always|do not|don't"
    r"|required|requires?|avoid|only use|use only|is not allowed|are not allowed|not allowed)\b"
)
NORMATIVE_TR = (
    r"(malıdır|melidir|mamalıdır|memelidir|kullanılmaz|kullanmayın|kullanın"
    r"|yasak|zorunlu|gerekir|edilmelidir|edilmemelidir|olmalıdır|olmamalıdır)"
)
NORMATIVE = re.compile(f"{NORMATIVE_EN}|{NORMATIVE_TR}", re.I)

# Prose that describes the document rather than the screen.
SKIP = re.compile(
    r"^(this skill|this document|not edited by hand|do not edit|source:"
    r"|bu skill|bu doküman|elle düzenlenmez|kaynağı)", re.I)

MIN_LENGTH = 15

VIEWPORT = re.compile(r"(Desktop|Tablet ve Mobile|Tablet|Mobile|Mobil)", re.I)

SCOPES = {
    "components": "component",
    "patterns": "pattern",
    "layout": "layout",
    "tokens": "token",
    "skills": "core",
}

MAPPING = paths.RULE_CHECKS


def rule_id(source: str, text: str) -> str:
    """Stable across line moves and rewording of neighbours, not of itself."""
    return hashlib.sha1(f"{source}\x1f{text}".encode()).hexdigest()[:10]


def harvest() -> list[dict]:
    rules: list[dict] = []
    for folder, scope in SCOPES.items():
        root = paths.DS_ROOT / folder
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*.md")):
            heading = ""
            parent = ""
            viewport = ""
            for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                line = raw.strip()
                # The viewport label is a plain line, not a heading: "Desktop" and
                # "Tablet and Mobile" separate two blocks one under the other.
                # Since no heading splits them, this line is the only way to
                # tell which rule belongs to which width.
                if VIEWPORT.fullmatch(line):
                    viewport = line
                    continue
                if line.startswith("#"):
                    # Parent heading and sub-heading are kept apart: in a
                    # responsive-rules file half the rules sit under a
                    # "below MD" heading, i.e. apply to mobile only. Lose that
                    # context and the judge applies a mobile rule to a desktop
                    # screen — "content must be full width" then flags an
                    # 800px rule as violated, and the two rules eat each other.
                    if line.startswith("# ") and not line.startswith("## "):
                        parent = line.lstrip("# ").strip()
                        heading = ""
                    else:
                        heading = line.lstrip("# ").strip()
                    continue
                text = line.strip(" -*\t")
                if len(text) < MIN_LENGTH or SKIP.match(text):
                    continue
                if not NORMATIVE.search(text):
                    continue
                source = str(path.relative_to(paths.DS_ROOT))
                rules.append({
                    "id": rule_id(source, text),
                    "scope": scope,
                    "topic": path.stem,
                    "parent": parent,
                    "viewport": viewport,
                    "heading": heading,
                    "source": f"{source}:{number}",
                    "rule": text,
                    "status": "judge",
                })
    return rules


def apply_mapping(rules: list[dict]) -> tuple[int, int]:
    """Mark the rules a check enforces, and the ones only a person can judge.

    Keyed by pattern rather than by rule id on purpose: an id is a hash, so a
    hand-written id list would be unreadable and would silently go stale the
    first time the design system rewords a sentence. A pattern says *what* the
    check covers, which is also the thing a reviewer needs to disagree with.
    """
    if not MAPPING.exists():
        return 0, 0
    mapping = json.loads(MAPPING.read_text(encoding="utf-8"))
    code = [
        (re.compile(entry["pattern"], re.I), entry["check"], entry.get("scope"))
        for entry in mapping.get("code", [])
    ]
    human = [re.compile(pattern, re.I) for pattern in mapping.get("human", [])]

    code_count = human_count = 0
    for rule in rules:
        text = rule["rule"]
        for pattern, check, scope in code:
            if scope and rule["scope"] != scope:
                continue
            if pattern.search(text):
                rule["status"] = "code"
                rule["check"] = check
                code_count += 1
                break
        else:
            if any(pattern.search(text) for pattern in human):
                rule["status"] = "human"
                human_count += 1
    return code_count, human_count


def diff(previous: list[dict], current: list[dict]) -> tuple[list[dict], list[dict]]:
    before = {rule["id"]: rule for rule in previous}
    after = {rule["id"]: rule for rule in current}
    added = [after[i] for i in after if i not in before]
    removed = [before[i] for i in before if i not in after]
    return added, removed


def main() -> None:
    argparse.ArgumentParser(description=__doc__.split("\n\n")[0]).parse_args()
    destination = paths.RULES
    previous: list[dict] = []
    if destination.exists():
        previous = [json.loads(line) for line in destination.read_text(encoding="utf-8").splitlines() if line]

    rules = harvest()
    code, human = apply_mapping(rules)
    added, removed = diff(previous, rules)

    destination.parent.mkdir(parents=True, exist_ok=True)
    fileio.write_atomic(destination,
        "\n".join(json.dumps(rule, ensure_ascii=False) for rule in rules) + "\n"
    )

    by_scope: dict[str, int] = {}
    for rule in rules:
        by_scope[rule["scope"]] = by_scope.get(rule["scope"], 0) + 1

    print(f"rules       : {len(rules)}")
    for scope, count in sorted(by_scope.items(), key=lambda item: -item[1]):
        print(f"  {scope:10} {count}")
    print(f"by code     : {code}")
    print(f"by human    : {human}")
    print(f"by judge    : {len(rules) - code - human}")
    if added or removed:
        print(f"new         : {len(added)}")
        for rule in added[:10]:
            print(f"  + {rule['source']} → {rule['rule'][:80]}")
        print(f"removed     : {len(removed)}")
        for rule in removed[:10]:
            print(f"  - {rule['source']} → {rule['rule'][:80]}")
    print(f"written     : {destination}")


if __name__ == "__main__":
    main()
