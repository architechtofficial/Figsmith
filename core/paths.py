"""Where the design data lives — one definition, imported everywhere.

The design data is a design-system pack (`FIGSMITH_DS`, by default
`design-systems/sample/`), kept apart from the code:

    <pack>/components/ contract/ layout/ patterns/ tokens/ skills/   <- data
    core/ engines/ studio/ tools/                                    <- code

This file exists because the `contract.json` path used to be spelled out in six
separate files. When one changed, the other five silently kept reading the old
location — and since the old location was not deleted, nothing failed; checks
just ran against a contract from months ago. A single definition makes that
impossible.
"""

from __future__ import annotations

import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent

# The design system the studio works with: a folder chosen with
# `FIGSMITH_DS`, by default the sample that ships with the project. Everything
# that describes one design system lives inside it — docs, contract, theme,
# shell, hand-written skills, the rule ledger — so pointing the variable at
# another folder switches the whole product to another design system. See
# `docs/design-system-pack.md` for the layout and `tools/ds_validate.py` to
# check a pack.
_DS = os.environ.get("FIGSMITH_DS", "").strip()
DS_ROOT = (pathlib.Path(_DS).expanduser().resolve() if _DS
           else ROOT / "design-systems" / "sample")

# The pack's own description: name, version, and the switches the gates read.
MANIFEST = DS_ROOT / "design-system.json"
# MUI theme options; injected into every preview as `window.dsTheme`.
THEME = DS_ROOT / "theme.json"

# Components and the prop values they accept, plus token values. Hand-written,
# or extracted from Figma by `tools/build_pack.py`.
CONTRACT = DS_ROOT / "contract" / "contract.json"
TOKENS = DS_ROOT / "contract" / "tokens.json"

# Docs the design system's authors write.
COMPONENTS = DS_ROOT / "components"
LAYOUT = DS_ROOT / "layout"
PATTERNS = DS_ROOT / "patterns"
TOKEN_DOCS = DS_ROOT / "tokens"

# Optional token exports; used to list colour and type values in the skills
# when a pack has them.
PALETTE_LIGHT = DS_ROOT / "tokens" / "palette" / "Light.tokens.json"
TYPOGRAPHY_DOC = DS_ROOT / "tokens" / "typography" / "typography.md"
PALETTE_DARK = DS_ROOT / "tokens" / "palette" / "Dark.tokens.json"
PRIMITIVE_COLORS = DS_ROOT / "tokens" / "palette" / "primitive-colors.json"
BREAKPOINT_VALUES = DS_ROOT / "tokens" / "breakpoints" / "Value.tokens.json"
WRITTEN_SKILLS = DS_ROOT / "skills"

# Material Symbols Rounded icon names — downloaded by tools/fetch_icons.py.
# The design system names the family and weight but not the icon names; an
# invented name has no glyph in the font and is printed on screen as a word.
ICON_NAMES = DS_ROOT / "icon-names.txt"

# Rule ledger — a record of every normative line in the design system and the
# layer that checks it. Built by tools/build_rules.py. It lives in the repo:
# the coverage itself is data to be reviewed, not an intermediate output that
# changes from run to run.
RULES = DS_ROOT / "rules.jsonl"

# Raw design-tool dump: a cache. If deleted, `tools/fetch_file.py` downloads it again.
FIGMA_CACHE = DS_ROOT / "figma-file.json.gz"

# Generated skills. All derived — not kept in the repo, rewritten on every run.
# Their sources are the hand-written `skills/` at the root and the design data
# itself.
SKILLS = ROOT / "core" / "skills"

# Preview skeleton: the page the generated screen is embedded into.
TEMPLATE = ROOT / "core" / "template" / "index.html"

# Text and settings the code reads but does not compute: the agent's brief,
# each engine's file-writing note, the default app shell and the map from rule
# topics to code checks. Kept in `config/`, apart from the code, so they can be
# reviewed and edited without opening a Python file.
CONFIG = ROOT / "config"
BRIEF = CONFIG / "prompts" / "brief.md"
RULE_CHECKS = CONFIG / "rule-checks.json"
DEFAULT_SHELL = CONFIG / "shell.json"


def engine_writing(engine_id: str) -> pathlib.Path:
    """How one engine puts files on disk, spliced into the shared brief."""
    return CONFIG / "prompts" / f"writing-{engine_id}.md"


# Everything written at run time: screens and the studio's own state. In a
# container the code lives in the image and the data on a mounted disk —
# otherwise every restart takes all the screens with it. When `FIGSMITH_DATA`
# is set, all of it goes under that root; when it is not, a local install's
# current locations stay exactly as they are, so a working install's data does
# not silently move.
_DATA = os.environ.get("FIGSMITH_DATA", "").strip()
DATA = pathlib.Path(_DATA).expanduser().resolve() if _DATA else None

# `FIGSMITH_OUT` moves only the screens (for example to a shared disk) and
# leaves the studio's state where it is; it wins over `FIGSMITH_DATA`.
_OUT = os.environ.get("FIGSMITH_OUT", "").strip()
OUT = (pathlib.Path(_OUT).expanduser().resolve() if _OUT
       else DATA / "out" if DATA else ROOT / "out")
# The studio's own state, next to the screens rather than inside `out/`.
STATE = DATA if DATA else ROOT / "studio"
FOLDERS = STATE / "folders.json"
SHOWCASE = STATE / "showcase.json"

# The shell (app bar, menus) comes from the design-system pack, or the neutral
# default when the pack has none. Icon edits made in the studio are kept per
# pack in the state folder: the pack folder is the user's and stays read-only,
# and switching packs does not carry one pack's menu into another.
SHELL_SEED = (DS_ROOT / "shell.json" if (DS_ROOT / "shell.json").exists()
              else DEFAULT_SHELL)
SHELL = STATE / f"shell.{DS_ROOT.name}.json"
