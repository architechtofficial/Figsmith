"""Build the agent's skills from the design system's single source.

    python3 -m tools.build_skills

Reads the design data from the selected pack (`FIGSMITH_DS`, by default
`design-systems/sample/`: `components/`, `layout/`, `patterns/`, `tokens/`,
`contract/`) and writes three skills under
`core/skills/`:

    component-docs/    component, layout and token documents
    screen-patterns/   the screen patterns
    design-system-core/references/tokens.md   the Figma tokens

All of them are regenerated on every run and never edited by hand. Hand-written
rules live in the pack's `skills/`; `core/skills_repo.py` copies them in.

Why the prop table is embedded in each component document
---------------------------------------------------------
There are two separate truths about a design system, and the agent needs both:

* **The Figma contract** — `Button` has a `Size` prop whose values are
  `Small · Medium · Large`. Prop names cannot be guessed.
* **The design team's documentation** — Button is used for confirm and save
  actions.

These used to live in two files: props in `components.md`, usage in
`components/button.md`. The agent usually opened one and skipped the other, and
wrote the screen without the other's information. Embedding the prop table at
the top of the document removes that choice: everything to know about a
component is in one file, one open.

The source file is not touched — the block goes only into the generated copy,
so the text in the repository stays as the design team wrote it.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
from core import paths
from core import fileio  # atomic write: an interrupted build must not leave an empty file

SKILLS_ROOT = paths.SKILLS

_SHELL_RE = re.compile(r"const\s*\{(.+?)\}\s*=\s*MaterialUI", re.S)

# `icons/` is not in the component list because its MUI counterpart is not a
# component but a font. The document itself is the design system's icon
# standard — Material Symbols Rounded, weight 300 — and while it was skipped
# the agent could not read that rule anywhere. It is copied as-is to
# `references/icons.md`.
SKIP_COMPONENT_DIRS = {"icons"}
ICON_DOC = "icons/icons.md"
ICON_BRIDGE = """
---

## How to use it in the preview

The icon family is loaded as a font in the shell; there is no `<Icon>` MUI
component in use:

```jsx
<IconButton color="inherit">
  <span className="material-symbols-rounded">close</span>
</IconButton>
```

The weight (300) is fixed in the font URL. Icon names are Google's names:
lowercase with underscores — `account_balance` · `swap_horiz` · `chevron_right`.

The font carries thousands of icons; **a name that is not in the list shows up
as a word instead of a symbol on screen** and the check counts it as an error.
Do not invent names. These are verified and cover most product screens:

| Area | Names |
|---|---|
| Shell | `menu` · `search` · `notifications` · `account_circle` · `logout` · `lock` |
| Money and cards | `account_balance` · `account_balance_wallet` · `credit_card` · `payments` · `currency_exchange` |
| Transactions | `swap_horiz` · `send` · `receipt_long` · `request_quote` · `price_check` · `percent` |
| Direction and time | `trending_up` · `trending_down` · `call_made` · `call_received` · `schedule` · `calendar_month` · `history` |
| Actions | `add` · `edit` · `delete` · `close` · `check` · `download` · `upload` · `print` · `share` · `content_copy` |
| Status | `check_circle` · `error` · `warning` · `info` · `help` |
| Lists and tables | `filter_alt` · `sort` · `visibility` · `visibility_off` · `refresh` · `more_vert` · `description` · `folder` |
| Navigation | `chevron_right` · `chevron_left` · `expand_more` · `expand_less` · `arrow_back` · `arrow_forward` · `home` |

If you need an icon that is not here, do not guess Google's naming: use the
closest name from the list and write it under `## Open Questions`.
"""

TYPE_LABEL = {
    "variant": "variant",
    "boolean": "boolean",
    "text": "text",
    "instance": "component",
    "unknown": "?",
}

# Where the design system's name for a component is not its name in code.
# This cannot be derived — `progress-circular` and `CircularProgress` share no
# word order, and `table-head-row` and `table-cell-row` are both `TableRow`,
# distinguished in code by which parent they sit in rather than by their name.
ALIASES = {
    "progress-circular": "CircularProgress",
    "progress-linear": "LinearProgress",
    "divider-horizontal": "Divider",
    "divider-vertical": "Divider",
    "table-head-row": "TableRow",
    "table-cell-row": "TableRow",
    "checkbox-form-control-label": "FormControlLabel",
    "radio-form-control-label": "FormControlLabel",
    "checkbox-form-group": "FormGroup",
    "tabs-horizontal": "Tabs",
    "sub-menu-item": "MenuItem",
    "top-menu-item": "MenuItem",
    "speed-dial-item": "SpeedDialAction",
    "multiline": "TextField",
    # The Figma component set is named "Native / Chrome date picker" — the
    # contract holds the pascal form "NativeChromeDatePicker", and the
    # document's own heading says the same. But the file name
    # "chrome-native-date-time-picker" reverses the word order, so
    # `pascal(slug)` never matched.
    "chrome-native-date-time-picker": "NativeChromeDatePicker",
    # The panel heading is `<Document_Approval>` — with an underscore.
    # `pascal(slug)` treats the underscore as a word separator and yields
    # "DocumentApproval", while the contract keeps Figma's own spelling.
    "document-approval": "Document_Approval",
    # The Figma set is named "Information Text Width Label" — "Width", not
    # "With", the designer's own typo. The contract carries what Figma says;
    # we do not correct it here, only link it to the correctly spelled file.
    "information-text-with-label": "InformationTextWidthLabel",
}


def shell_components() -> set[str]:
    """Component names the preview can render, from the shell's own imports."""
    if not paths.TEMPLATE.exists():
        return set()
    match = _SHELL_RE.search(paths.TEMPLATE.read_text(encoding="utf-8"))
    return {name.strip() for name in match.group(1).split(",") if name.strip()} if match else set()


def pascal(kebab: str) -> str:
    return "".join(word.capitalize() for word in re.split(r"[-_]+", kebab) if word)


# ── Figma contract ────────────────────────────────────────────────────────


def contract_index() -> dict[str, list[dict]]:
    """Contract records grouped by code name.

    A component can hold several records — `Progress | Circular` and
    `Progress | Linear` are two panels of one name — so the value is a list and
    every heading is rendered.
    """
    if not paths.CONTRACT.exists():
        return {}
    records = json.loads(paths.CONTRACT.read_text(encoding="utf-8"))["components"]
    grouped: dict[str, list[dict]] = {}
    for record in records:
        grouped.setdefault(record["component"], []).append(record)
    return grouped


def prop_block(code: str, records: list[dict], shell: set[str],
               render_as: str | None = None) -> str:
    """The Figma contract for one component, as the header of its document."""
    lines = ["## Props — Figma contract", ""]
    renderable = code in shell
    if renderable:
        status = "renderable in the preview"
    elif render_as and render_as in shell:
        # It has its own name in Figma but another component in MUI. Calling
        # that "not renderable" threw the document away: the component's
        # contract and usage rules both apply, only the code name differs.
        status = f"built as `<{render_as}>` in the preview"
    else:
        status = (
            "**not renderable in the preview** — do not use it on screen; build "
            "with the closest component and write it under `## Open Questions`"
        )
    lines.append(f"`{code}` · {status}")

    for record in records:
        if len(records) > 1:
            lines += ["", f"**{record['heading']}**"]
        lines.append("")
        for prop in record.get("properties") or []:
            kind = TYPE_LABEL.get(prop["type"], prop["type"])
            if values := prop.get("values"):
                lines.append(f"- `{prop['name']}` · {kind} = {' · '.join(values)}")
            else:
                lines.append(f"- `{prop['name']}` · {kind}")
        # Variants the matrix has but the documentation panel omits. The values
        # are usable; flagging them keeps the gap visible to the design-system
        # owners instead of silently disappearing.
        for name, values in (record.get("undocumentedVariants") or {}).items():
            lines.append(
                f"- `{name}` · variant = {' · '.join(values)}  _(not documented in the panel)_"
            )

    lines += [
        "",
        "Going outside the names and values in this list is inventing. Figma prop "
        "names translate to MUI: `Size = Medium` → `size=\"medium\"`.",
        "",
        "---",
        "",
        "",
    ]
    return "\n".join(lines)


# ── component-docs ────────────────────────────────────────────────────────


class Doc:
    """One component's documentation file."""

    def __init__(self, path: pathlib.Path, root: pathlib.Path):
        self.path = path
        self.slug = path.stem
        self.code = ALIASES.get(self.slug, pascal(self.slug))


def collect(components: pathlib.Path) -> list[Doc]:
    found = [
        Doc(path, components)
        for path in sorted(components.rglob("*.md"))
        if not set(path.relative_to(components).parts) & SKIP_COMPONENT_DIRS
    ]
    # A component documented at several nesting levels keeps one entry.
    unique: dict[str, Doc] = {}
    for doc in found:
        unique.setdefault(doc.slug, doc)
    return list(unique.values())


COMPONENT_SKILL = """---
name: component-docs
description: >-
  Design system components, layout (grid, container, navigation) and tokens.
  Every component file holds both the allowed props and the usage rules. Read a
  component's document before using it.
---

# Component docs

This skill is generated — `tools/build_skills.py`. It is not edited by hand.

## What a component file holds

Each file has two parts:

1. **Props — Figma contract.** The allowed prop names and values, extracted
   automatically. Going outside this list is inventing.
2. **The document itself.** The component's purpose, which variant to use
   when, and the rules. Text written by the design team.

So one file per component is enough. Do not look anywhere else.

## Components the preview can render

Only these can be used on screen:

{shell}

This list was produced from the preview shell's own import line. A name that
is not in it — even if the design system documents it — cannot be used on
screen; use the closest equivalent and write it under **Open Questions**.

## Layout — before building the screen

These are not components but the page skeleton. Read at least the first two
before building a screen:

{layout}

## Icons

The design system's icon standard: `references/icons.md` — family
(Material Symbols Rounded), weight (300), sizes, do/don't and accessibility
rules. Open it when you are going to place an icon.

## Tokens

{tokens}

## Components

Index: `references/component-index.md` — {count} components, which file each is
in, whether it has a contract, whether the preview can render it.

File path: `references/components/<name>.md`. Examples:
`references/components/table.md`, `references/components/date-range-picker.md`.

Open the file of every component you will use on screen. Do not read them all
up front. If you are unsure of a name, look it up in the index; do not guess.
"""

PATTERN_SKILL = """---
name: screen-patterns
description: >-
  Screen patterns — list, form, detail, filter, selection, empty state,
  action list. Read the matching pattern before building the screen.
---

# Screen patterns

This skill is generated — `tools/build_skills.py`. It is not edited by hand.

The design system's first rule: **existing patterns should be used first.**
Before inventing a new layout, open the one that matches.

{index}

A screen can contain several patterns — a filter panel above a list screen, an
action result at the end of a form. Read every one that fits.

After reading the pattern, see {layout} in the `component-docs` skill for the
page skeleton.
"""


def layout_docs() -> list[str]:
    """File names of the pack's layout docs; packs differ in which ones they ship."""
    return sorted({p.name for p in paths.LAYOUT.rglob("*.md")}) if paths.LAYOUT.is_dir() else []


def heading(path: pathlib.Path) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return path.stem


def copy_tree_flat(source: pathlib.Path, destination: pathlib.Path) -> list[str]:
    """Copy every `.md` under `source` into `destination`, flattened.

    Returns the file names, sorted. Flat on purpose: the source nests groups —
    a `grid/` folder holding `grid.md` — and an agent handed the nested path
    guesses wrong, reads nothing, and carries on as if it had.
    """
    destination.mkdir(parents=True, exist_ok=True)
    names = []
    for path in sorted(source.rglob("*.md")):
        shutil.copyfile(path, destination / path.name)
        names.append(path.name)
    return sorted(names)


def build_components(shell: set[str]) -> tuple[int, int, int]:
    skill = SKILLS_ROOT / "component-docs"
    references = skill / "references"
    shutil.rmtree(skill, ignore_errors=True)
    (references / "components").mkdir(parents=True)

    contract = contract_index()
    entries = collect(paths.COMPONENTS)
    matched = 0
    usable_count = 0

    rows = ["| Component | Code name | Contract | Preview | Document |", "|---|---|---|---|---|"]
    claimed: set[str] = set()
    for doc in sorted(entries, key=lambda d: d.slug):
        destination = references / "components" / f"{doc.slug}.md"
        body = doc.path.read_text(encoding="utf-8").strip() + "\n"
        # The contract record is looked up under the component's own name
        # first. ALIASES gives the render counterpart (TableHeadRow →
        # TableRow); using it for the contract lookup made the document's own
        # prop table vanish, and the stub loop below then overwrote the same
        # file as "no document" — wiping the design team's text for four
        # components.
        own = pascal(doc.slug)
        code = own if own in contract else doc.code
        render_as = doc.code if doc.code != code else None
        records = contract.get(code)
        if records:
            matched += 1
            body = prop_block(code, records, shell, render_as) + body
        fileio.write_atomic(destination, body)
        claimed.add(code)

        renderable = code in shell or (render_as in shell if render_as else False)
        usable_count += renderable
        rows.append(
            f"| {doc.slug} | `{doc.code}` | {'yes' if records else 'no'} | "
            f"{'yes' if renderable else 'no — reference only'} | "
            f"`components/{doc.slug}.md` |"
        )

    # Components in the contract that have no document. Since `components.md`
    # is gone, their prop information would live nowhere — a silent loss.
    # Records without props are skipped: they have nothing to say, and some are
    # only a Figma page title mistaken for a component.
    documented = claimed | {doc.code for doc in entries}
    stubs = 0
    for code, records in sorted(contract.items()):
        if code in documented or not any(r.get("properties") for r in records):
            continue
        slug = re.sub(r"(?<!^)(?=[A-Z])", "-", code.replace("_", "-")).lower()
        fileio.write_atomic(references / "components" / f"{slug}.md",
            prop_block(code, records, shell)
            + f"# {code}\n\nThe design team has no document for this — only the Figma "
            f"contract exists. For usage rules see the closest component's file and "
            f"write it under `## Open Questions`.\n"
        )
        stubs += 1
        rows.append(
            f"| {slug} | `{code}` | yes | "
            f"{'yes' if code in shell else 'no — reference only'} | "
            f"`components/{slug}.md` _(no document)_ |"
        )

    # Aliases: the agent looks for `divider.md` but the file is
    # `divider-horizontal.md`. Failing to find it, it either falls back to grep
    # (two wasted tool calls) or gives up on the component — both mean the
    # document sat there unread.
    slugs = {row.split("|")[1].strip() for row in rows if row.startswith("| ") and "Component |" not in row}
    # Layout components are documented under `layout/`; searching by name
    # similarity sent `Grid` to the DataGrid toolbar files.
    LAYOUT_TARGET = {
        stem: f"layout/{stem}.md" for stem in ("grid", "container")
        if f"{stem}.md" in layout_docs()
    }
    alias_rows = []
    for name in sorted(shell):
        guess = re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()
        if guess in slugs:
            continue
        if guess in LAYOUT_TARGET:
            alias_rows.append(f"| `{guess}.md` | `{LAYOUT_TARGET[guess]}` |")
            continue
        # Name hierarchy only: `divider` → `divider-horizontal`. Free substring
        # matching gave wrong targets such as `box` → `checkbox`.
        near = sorted(
            sl for sl in slugs
            if sl.startswith(guess + "-") or guess.startswith(sl + "-")
        )
        if not near:
            continue
        alias_rows.append(
            f"| `{guess}.md` | " + " · ".join(f"`{n}.md`" for n in near[:4]) + " |"
        )

    alias_block = ""
    if alias_rows:
        alias_block = (
            "\n## Aliases — if the file you want does not exist\n\n"
            "If the file you want does not exist, look here: the guessed name on "
            "the left, the document's real name on the right. If it is not here "
            "either, that component has no document at all (like `Box`, `Stack`, "
            "`InputAdornment`) — check the table above for a contract, build with "
            "the closest component and write it under `## Open Questions`. Do not "
            "try to grep for it.\n\n"
            "| Name you looked for | Real file |\n|---|---|\n"
            + "\n".join(alias_rows)
            + "\n"
        )

    fileio.write_atomic(references / "component-index.md",
        "# Component index\n\n"
        "The `Contract` column says whether the component's Figma prop table is in\n"
        "its file, the `Preview` column whether the name really exists in the\n"
        "preview shell.\n\n"
        + "\n".join(rows)
        + "\n"
        + alias_block
    )

    # Layout and token documents stay separate — they are not merged. Merging
    # the four layout files into one `layout.md` shortened the index but buried
    # the grid rule two steps deep and left no target a brief could name:
    # "read grid.md" was impossible because no such file existed.
    # SKILL.md always points at icons.md; a pack without its own icon doc still gets the bridge.
    icon_doc = paths.COMPONENTS / ICON_DOC
    icon_head = (icon_doc.read_text(encoding="utf-8").rstrip() + "\n"
                 if icon_doc.exists()
                 else "# Icons\n\nMaterial Symbols Rounded, weight 300.\n")
    fileio.write_atomic(references / "icons.md", icon_head + ICON_BRIDGE)

    layout = copy_tree_flat(paths.LAYOUT, references / "layout")
    token_docs = copy_tree_flat(paths.TOKEN_DOCS, references / "tokens")

    fileio.write_atomic(skill / "SKILL.md",
        COMPONENT_SKILL.format(
            shell=" · ".join(f"`{name}`" for name in sorted(shell)),
            layout="\n".join(f"- `references/layout/{name}`" for name in layout),
            tokens="\n".join(f"- `references/tokens/{name}`" for name in token_docs),
            count=len(entries) + stubs,
        )
    )
    return len(entries), matched, stubs


def build_patterns() -> int:
    skill = SKILLS_ROOT / "screen-patterns"
    references = skill / "references"
    shutil.rmtree(skill, ignore_errors=True)
    references.mkdir(parents=True)

    lines = []
    for path in sorted(paths.PATTERNS.glob("*.md")):
        shutil.copyfile(path, references / path.name)
        lines.append(f"- **{heading(path)}** — `references/{path.name}`")

    layout = " and ".join(f"`references/layout/{name}`" for name in layout_docs()) or "the layout docs"
    fileio.write_atomic(skill / "SKILL.md",
                        PATTERN_SKILL.format(index="\n".join(lines), layout=layout))
    return len(lines)


# ── design-system-core/references/tokens.md ───────────────────────────────


def build_tokens() -> int:
    """The Figma token values, as the pinned skill's reference.

    Kept separate because it belongs to no single component: it applies to every
    screen. The design team's documents under `references/tokens/` are the
    *explanation*; this file holds the *values*.
    """
    if not paths.TOKENS.exists():
        return 0
    tokens = json.loads(paths.TOKENS.read_text(encoding="utf-8"))
    # Colours come from the design system's own export: the colour roles in
    # `contract/tokens.json` had slipped one step (success/main on the light
    # tint, primary/dark on the light value). Whichever file the theme uses,
    # the agent's list must show the same, or what it sees on screen and what
    # it reads diverge.
    from tools import render_theme

    exported = {
        name: colour
        for name, value in render_theme._export_walk(
            json.loads(paths.PALETTE_LIGHT.read_text(encoding="utf-8"))
        )
        if (colour := render_theme._css_color(value))
    } if paths.PALETTE_LIGHT.exists() else {}
    colors = exported or {
        k: v for k, v in tokens.items() if isinstance(v, str) and v.startswith("#")
    }
    fonts = {k: v for k, v in tokens.items() if isinstance(v, str) and v.startswith("Font(")}
    other = {
        k: v for k, v in tokens.items()
        if not (isinstance(v, str) and (v.startswith("#") or v.startswith("Font(")))
    }

    out = [
        "# Design tokens",
        "",
        "Extracted automatically from Figma variables. **Not edited by hand.**",
        "",
        "Never hard-code a colour or a size on screen; use the tokens listed here.",
        "",
        f"## Colour ({len(colors)})",
        "",
    ]
    out += [f"- `{name}` = `{value}`" for name, value in sorted(colors.items())]
    if paths.PALETTE_DARK.exists():
        out += [
            "",
            "The dark theme (`tokens/palette/Dark.tokens.json`) is defined in the "
            "design system, but the preview renders only the light theme. For a "
            "screen that asks for a dark theme, write it under `## Open Questions`.",
        ]
    out += ["", f"## Typography ({len(fonts)})", ""]
    out += [f"- `{name}` = {value}" for name, value in sorted(fonts.items())]
    if other:
        out += ["", f"## Other ({len(other)})", ""]
        out += [f"- `{name}` = {value}" for name, value in sorted(other.items())]

    destination = SKILLS_ROOT / "design-system-core" / "references"
    destination.mkdir(parents=True, exist_ok=True)
    fileio.write_atomic(destination / "tokens.md", "\n".join(out) + "\n")
    return len(tokens)


def main() -> None:
    global SKILLS_ROOT
    parser = argparse.ArgumentParser(description=__doc__)
    # `core/skills_repo.py` has the build written to a temporary folder and
    # swaps it in when ready. Defaults to `core/skills`.
    parser.add_argument("--output", dest="output", type=pathlib.Path)
    args = parser.parse_args()
    if args.output:
        SKILLS_ROOT = args.output

    if not paths.COMPONENTS.is_dir():
        raise SystemExit(f"design data not found: {paths.COMPONENTS}")

    shell = shell_components()
    if not shell:
        raise SystemExit(f"could not read the preview shell: {paths.TEMPLATE}")

    components, matched, stubs = build_components(shell)
    patterns = build_patterns()
    tokens = build_tokens()

    print(f"component-docs   : {components} docs, {matched} matched a contract, "
          f"{stubs} contract records without a doc")
    print(f"screen-patterns  : {patterns} patterns")
    print(f"tokens           : {tokens} values")
    print(f"written          : {SKILLS_ROOT}")


if __name__ == "__main__":
    main()
