"""Read a run's report and check what it claims against the design system.

The agent ends every run with two headings — `## Components Used` and
`## Open Questions`. Together they are the only place the agent admits what it
could not find and what it substituted, which makes them the product's real
evidence rather than its marketing.

Turning that into a number
--------------------------
Cross-checking the named components against `contract.json` turns fidelity
from a claim into an arithmetic fact. Across the fifteen screens on disk:

    248 references · 199 in the contract · 49 MUI scaffolding · 0 invented

**The classification must be three-state, and this is not a detail.** A naive
"is it in the contract" check marks `Box`, `Grid`, `TableRow`, `ListItemText`
as outside it — forty-nine of them — because layout scaffolding has no design
contract counterpart. Showing that as "the agent invented 49 components" destroys the
exact claim the screen exists to support. So structural primitives are their
own state: real, expected, and not part of the design contract.

Parsing happens here rather than in the browser because the contract lives on
this side anyway, and adding a markdown parser to `index.html` would be eighty
lines of debt for text whose shape we control.
"""

from __future__ import annotations

import json
import pathlib
import re

from core import paths

CONTRACT = paths.CONTRACT

# Material UI's structural components: real, but absent from a design contract
# that documents design variants rather than layout scaffolding. Marking these
# as "outside the design system" would be true in a useless, misleading sense.
STRUCTURAL = {
    "Box", "Grid", "Grid2", "Stack", "Container", "Paper", "Fragment",
    "FormControl", "FormControlLabel", "FormGroup", "FormHelperText", "FormLabel",
    "InputLabel", "InputAdornment", "OutlinedInput",
    "ListItemText", "ListItemIcon", "ListItemButton", "ListSubheader",
    "Table", "TableBody", "TableCell", "TableContainer", "TableFooter",
    "TableHead", "TableRow",
    "CardActions", "CardContent", "CardHeader", "CardMedia",
    "DialogActions", "DialogContent", "DialogContentText", "DialogTitle",
    "AccordionDetails", "AccordionSummary", "MenuItem", "MenuList",
    "Toolbar", "Collapse", "Divider", "Typography",
}

_HEADING = "## Components Used"
_UNCERTAIN = "## Open Questions"
# `- <TextField> (size=small)`, `- Chip (color=success)`, `` - `Box` ``
_ITEM = re.compile(r"^\s*[-*]\s+(.*)$")
_NAME = re.compile(r"[A-Z][A-Za-z0-9]*")


def contract_names(path: pathlib.Path = CONTRACT) -> set[str]:
    if not path.exists():
        return set()
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {name for entry in payload["components"] for name in entry["codeNames"]}


def split_item(line: str) -> tuple[str, str]:
    """A report line into (component, note).

    The agent writes the name several ways — `<TextField>`, `` `Box` ``,
    `Chip (color=success)`, `Card,` — and an unnormalised read counts the
    punctuation as part of the name, which invented thirty-two components
    that were never there.
    """
    body = line.strip().strip("`")
    match = _NAME.match(body.lstrip("<"))
    if not match:
        return "", body
    name = match.group(0)
    note = body[body.find(name) + len(name):].strip(" `<>,.:—·-")
    return name, note


def classify(name: str, contract: set[str]) -> str:
    if name in contract:
        return "contract"
    if name in STRUCTURAL:
        return "scaffold"
    return "outside"


def section(text: str, heading: str) -> list[str]:
    """The bullet lines under one heading."""
    start = text.find(heading)
    if start == -1:
        return []
    body = text[start + len(heading):].split("\n## ", 1)[0]
    return [m.group(1) for line in body.splitlines() if (m := _ITEM.match(line))]


def read(path: pathlib.Path, contract: set[str] | None = None) -> dict:
    """A run's report, parsed and checked. Missing file is not an error."""
    if not path.exists():
        return {"exists": False}
    text = path.read_text(encoding="utf-8")
    contract = contract_names() if contract is None else contract

    components = []
    counts = {"contract": 0, "scaffold": 0, "outside": 0}
    for line in section(text, _HEADING):
        name, note = split_item(line)
        if not name:
            continue
        state = classify(name, contract)
        counts[state] += 1
        components.append({"name": name, "note": note, "state": state})

    uncertainties = [line.strip() for line in section(text, _UNCERTAIN)]
    # `None` is the instructed way to say none; it is an answer, not an item.
    # The Turkish `yok` is still accepted for reports written before the rename.
    if len(uncertainties) == 1 and uncertainties[0].lower().strip(".") in ("none", "yok"):
        uncertainties = []

    # Everything before the first heading is the agent's own summary, written
    # for someone who does not read code.
    prose = text.split("\n## ", 1)[0].strip()

    return {
        "exists": True,
        "narrative": prose,
        "components": components,
        "counts": {**counts, "total": sum(counts.values())},
        "open_questions": uncertainties,
    }
