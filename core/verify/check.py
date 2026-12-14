"""Static gate over a generated screen — catches invented components and rules.

    python3 -m core.verify.check out/<screen>

Runs in under a second, needs no network and no build, and is the same check
for every engine so their output can be compared on equal terms.

What it does and does not flag
------------------------------
It flags a component the design system does not have, a variant value outside
the documented set, and the non-negotiable layout and accessibility rules.

It deliberately does **not** flag unknown props. The contract documents design
variants, not the full Material UI API: `sx`, `onChange`, `fullWidth` and `key`
are legitimate and absent from the design-system contract. Flagging them would bury the real
findings in noise, and a gate people learn to ignore is worse than no gate.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

from core import paths

ROOT = paths.ROOT

DEFAULT_PACK = paths.CONTRACT
TEMPLATE = paths.TEMPLATE

# Components the shell destructures from the MUI bundle. Some are structural
# (Box, Grid, Stack) and have no Figma counterpart, so they are legitimate
# without appearing in the contract.
_DESTRUCTURE_RE = re.compile(r"const\s*\{(.+?)\}\s*=\s*MaterialUI", re.S)

# `<React.Fragment>` is a structural wrapper, not a component called `React`.
# The lookahead keeps it from matching; a bare `<Fragment>` is skipped below.
_ELEMENT_RE = re.compile(r"<(?!React\.Fragment\b)([A-Z][A-Za-z0-9]*)")
_STRUCTURAL_TAGS = {"Fragment"}
_ATTR_RE = re.compile(r"\b([a-z][A-Za-z0-9]*)\s*=\s*[\"']([^\"']*)[\"']")
_HEX_BODY = r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b"
# `Ticket #1234` is text; `color: '#ff0000'` is a colour. A hex counts as a colour
# only when it follows a style key (same line, without crossing a tag/expression
# boundary) or is a lone quoted value (data such as `['#fff', '#000']`).
_STYLE_KEY = (r"(?:\w*[Cc]olor|\w*[Bb]g\w*|background\w*|border\w*|outline\w*|"
              r"fill|stroke|boxShadow|textShadow|renk|colour)")
_HEX_RE = re.compile(
    rf"\b{_STYLE_KEY}\s*[:=]\s*[^<>{{}}\n;]*?({_HEX_BODY})"
    rf"|['\"`]({_HEX_BODY})['\"`]"
)

FORBIDDEN_PATTERNS = [
    (re.compile(r"^\s*(?:import|export)\s", re.M), "no import/export: the file is embedded into the shell"),
    (re.compile(r"@mui/icons-material"),
     "wrong icon family — use Material Symbols Rounded: "
     "<span className=\"material-symbols-rounded\">name</span>"),
    (re.compile(r"\bdangerouslySetInnerHTML\b"), "dangerouslySetInnerHTML is not allowed"),
]

class Finding:
    def __init__(self, severity: str, line: int, message: str):
        self.severity = severity
        self.line = line
        self.message = message

    def __str__(self) -> str:
        mark = {"error": "✗", "warn": "!"}.get(self.severity, "·")
        return f"  {mark} line {self.line:>4}  {self.message}"


def figma_to_mui_prop(name: str) -> str:
    """`Label Placement` -> `labelPlacement`, `Size` -> `size`."""
    words = re.split(r"[\s._]+", name.strip())
    if not words:
        return ""
    head, *rest = words
    return head[:1].lower() + head[1:] + "".join(word.capitalize() for word in rest)


# Most Figma values are the MUI value with different casing, but a few props
# use human-readable labels where MUI uses abbreviations. Keyed by prop, since
# `Large` means `large` on a Button and `lg` on a Container.
VALUE_ALIASES: dict[str, dict[str, str]] = {
    "maxwidth": {
        "extra small": "xs",
        "small": "sm",
        "medium": "md",
        "large": "lg",
        "extra large": "xl",
    },
    "underline": {"on hover": "hover"},
}


def figma_to_mui_values(prop: str, value: str) -> set[str]:
    """Every MUI spelling a documented Figma value could legitimately take."""
    # Figma marks defaults with a trailing asterisk and annotates variants in
    # parentheses; neither is part of the value.
    cleaned = re.sub(r"\s*\([^)]*\)", "", value).rstrip("*").strip().lower()
    spellings = {cleaned}

    if alias := VALUE_ALIASES.get(prop.lower(), {}).get(cleaned):
        spellings.add(alias)

    # Multi-word values are camelCase in MUI: `Full Width` -> `fullWidth`.
    words = cleaned.split()
    if len(words) > 1:
        spellings.add(words[0] + "".join(word.capitalize() for word in words[1:]))

    return spellings


def load_contract(path: pathlib.Path) -> dict[str, dict]:
    """Component name -> its contract entry, keyed by every code name it has."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    by_name: dict[str, dict] = {}
    for component in payload["components"]:
        for name in component["codeNames"]:
            existing = by_name.get(name)
            if existing is None or len(component["properties"]) > len(existing["properties"]):
                by_name[name] = component
    return by_name


def shell_components(template: pathlib.Path) -> set[str]:
    if not template.exists():
        return set()
    match = _DESTRUCTURE_RE.search(template.read_text(encoding="utf-8"))
    if not match:
        return set()
    return {name.strip() for name in match.group(1).split(",") if name.strip()}


# The shell template defines its own names in the same Babel script as the
# screen: `SymbolIcon`, `Shell`, `MENU_ITEMS`… If the screen redeclares one, the
# script does not compile at all and the page opens blank. The render gate
# could not see this because it does not run until the static gate is clean —
# a screen with two static findings left in the last round shipped blank.
_TOP_DECL_RE = re.compile(r"^(?:function|const|let|var|class)\s+([A-Za-z_$][\w$]*)", re.M)


def shell_declarations(template: pathlib.Path) -> set[str]:
    if not template.exists():
        return set()
    text = template.read_text(encoding="utf-8")
    start = text.find('<script type="text/babel"')
    end = text.find("__SCREEN__", start)
    if start < 0 or end < 0:
        return set()
    return set(_TOP_DECL_RE.findall(text[start:end]))


def redeclaration_findings(source: str) -> list[Finding]:
    taken = shell_declarations(TEMPLATE)
    findings: list[Finding] = []
    for match in _TOP_DECL_RE.finditer(source):
        name = match.group(1)
        if name in taken:
            line = source[: match.start()].count("\n") + 1
            findings.append(Finding(
                "error", line,
                f"'{name}' is already defined in the shell — redeclaring it breaks "
                f"compilation and the page opens blank; use the shell's one or pick another name",
            ))
    return findings


# `function InfoRow(…)`, `const InfoRow = (…)`, `const InfoRow = ({…})`
_LOCAL_RE = re.compile(r"^\s*(?:function|const|let)\s+([A-Z][A-Za-z0-9]*)\b", re.M)


def local_components(source: str) -> set[str]:
    """Components the file defines for itself.

    The brief tells the agent to define a helper in the same file when it needs
    one — a label/value row repeated fifteen times is exactly that. Without this
    the gate called every use of that helper an invented component, and the
    agent “fixed” a defect that did not exist by deleting the helper and
    repeating its markup: a repair round spent making the screen worse.
    """
    return set(_LOCAL_RE.findall(source))


def allowed_values(component: dict, mui_prop: str) -> tuple[set[str], list[str]] | None:
    """(accepted spellings, values to show) for a prop, or None if unconstrained."""
    for prop in component.get("properties", []):
        if figma_to_mui_prop(prop["name"]) != mui_prop:
            continue
        values = prop.get("values")
        if not values:
            return None
        # Booleans are expressed as presence in JSX, not as "True"/"False".
        if set(values) <= {"True", "False"}:
            return None
        accepted: set[str] = set()
        for value in values:
            accepted |= figma_to_mui_values(mui_prop, value)
        return accepted, sorted(accepted)
    return None


# How far back an `<InputLabel>` may sit and still belong to a `<Select>`.
# In MUI they are siblings inside one `<FormControl>`, so the gap is the
# FormControl's own opening tag plus the label's attributes — small.
_LABEL_LOOKBACK = 8


def select_findings(lines: list[str]) -> list[Finding]:
    """`<Select>` used outside a FormControl, or with no value.

    Not an invented component and not an invalid variant, so nothing else here
    catches it — but the result is a filter box that renders completely empty,
    which is exactly the kind of defect a reviewer blames on the design system.
    `label` on a Select only positions the notch; the visible text comes from
    a sibling `<InputLabel>`.
    """
    findings: list[Finding] = []
    for index, line in enumerate(lines):
        if "<Select" not in line:
            continue
        number = index + 1
        window = "\n".join(lines[max(0, index - _LABEL_LOOKBACK) : index])
        if "<InputLabel" not in window:
            findings.append(
                Finding("error", number,
                        "<Select> is not inside a FormControl + InputLabel — "
                        "the label is invisible")
            )
        # The opening tag can wrap; read to the end of the element's props.
        tag = "\n".join(lines[index : index + _LABEL_LOOKBACK]).split(">", 1)[0]
        if "value=" not in tag:
            findings.append(
                Finding("error", number, "<Select> has no value — the box renders empty")
            )
    return findings


# Variants Material UI defines itself, whatever the theme adds on top.
MUI_TYPOGRAPHY = {
    "h1", "h2", "h3", "h4", "h5", "h6", "subtitle1", "subtitle2",
    "body1", "body2", "button", "caption", "overline", "inherit",
}
_TYPOGRAPHY_RE = re.compile(r"<Typography\b[^>]*?\bvariant=[\"']([^\"']+)[\"']")


def theme_typography() -> set[str]:
    """Typography variants the preview can actually style: the pack's theme."""
    try:
        theme = json.loads(paths.THEME.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    typography = theme.get("typography") if isinstance(theme, dict) else None
    return set(typography) if isinstance(typography, dict) else set()


def pack_forbidden() -> list[tuple[re.Pattern, str]]:
    """The pack's own banned patterns: `checks.forbidden: [{pattern, message}]`.

    A design system has words and images it never wants on a screen — a brand
    term spelled one way, an icon that means the wrong thing in its market.
    Matched case-insensitively per line; an invalid pattern is skipped (the
    pack validator reports it).
    """
    out = []
    for entry in _checks().get("forbidden") or []:
        if not isinstance(entry, dict) or not entry.get("pattern"):
            continue
        try:
            out.append((re.compile(str(entry["pattern"]), re.I),
                        str(entry.get("message") or f"not allowed: {entry['pattern']}")))
        except re.error:
            continue
    return out


def manifest() -> dict:
    """The pack's `design-system.json`; the switches below default to off."""
    try:
        data = json.loads(paths.MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _checks() -> dict:
    checks = manifest().get("checks")
    return checks if isinstance(checks, dict) else {}


# The design system's typography doc forbids H1-H4. They are left out of the
# theme, but MUI still renders them with its own defaults, so they are
# forbidden here too — otherwise the ban can be bypassed silently.
# Variants the design system forbids on screens, e.g. display sizes it keeps
# for marketing pages. From the pack: `checks.forbidden_typography`.
def forbidden_typography() -> set[str]:
    return {str(v) for v in _checks().get("forbidden_typography") or []}


def typography_findings(lines: list[str], known: set[str]) -> list[Finding]:
    """`<Typography variant>` values Material UI does not implement.

    The contract lists `body0`, because Figma's typography set has it. MUI does
    not, and the generated theme does not either, so `<Typography
    variant="body0">` renders as an unstyled span — no console error, nothing
    blank, so neither the contract check nor the render gate notices. It is the
    `TableHeadRow` problem one level down: documented by the design system,
    absent from the code.
    """
    findings: list[Finding] = []
    for index, line in enumerate(lines):
        for variant in _TYPOGRAPHY_RE.findall(line):
            if variant in forbidden_typography():
                findings.append(Finding(
                    "error", index + 1,
                    f"<Typography variant=\"{variant}\"> is forbidden by the design "
                    f"system (typography doc: do not use H1-H4) — "
                    f"use `h5` for the page title, `h6` for sub-sections, `body0` for card titles",
                ))
                continue
            if variant not in known:
                findings.append(Finding(
                    "error", index + 1,
                    f"<Typography variant=\"{variant}\"> does not exist in MUI — "
                    f"it renders unstyled; use one of: {' · '.join(sorted(known))}",
                ))
    return findings


# A grid cell this narrow cannot carry a wide table: column headings are
# long, and the last column simply leaves the card.
NARROW_GRID = 4
NARROW_COLUMNS = 3
# `[^>]` already spans line breaks; an extra `|\n` alternative made the
# match backtrack exponentially on a long unclosed `<Grid`.
_GRID_OPEN_RE = re.compile(r"<Grid\b([^>]*?)(/?)>")
_GRID_CLOSE_RE = re.compile(r"</Grid>")
_MD_RE = re.compile(r"\bmd=\{(\d+)\}")


def enclosing_width(lines: list[str], upto: int) -> int:
    """Width of the innermost `<Grid item>` still open at line `upto`.

    Tracked as a stack rather than "the last md= seen". A filter panel is a row
    of `md={2}` fields, and reading line by line left that 2 in place for
    everything after it — so a full-width table further down the screen was
    reported as not fitting a narrow cell. The finding was unfixable, which is
    worse than a missed one: the agent was handed an error it could not clear,
    burned a repair round on it, and the run ended dirty over a defect that did
    not exist.
    """
    stack: list[int] = []
    for line in lines[:upto]:
        for attributes, self_closing in _GRID_OPEN_RE.findall(line):
            if self_closing:
                continue
            found = _MD_RE.search(attributes)
            stack.append(int(found.group(1)) if found else 12)
        for _ in _GRID_CLOSE_RE.findall(line):
            if stack:
                stack.pop()
    return stack[-1] if stack else 12


def table_findings(lines: list[str]) -> list[Finding]:
    """Tables too wide for the grid cell they sit in.

    The skill states the limit and an agent still put a four-column table in
    an `md={4}` card, so the amount column ran off the edge — the third time
    this defect appeared. A rule the agent can quietly skip is not a rule; the
    gate is where it becomes one.

    A table's width is the number of header cells; the cell it sits in comes
    from `enclosing_width`.
    """
    findings: list[Finding] = []
    for index, line in enumerate(lines):
        if "<TableHead>" not in line:
            continue
        width = enclosing_width(lines, index)
        columns, cursor = 0, index
        while cursor < len(lines) and "</TableHead>" not in lines[cursor]:
            columns += lines[cursor].count("<TableCell")
            cursor += 1
        if width <= NARROW_GRID and columns > NARROW_COLUMNS:
            findings.append(Finding(
                "error", index + 1,
                f"a {columns}-column table does not fit an md={{{width}}} cell "
                f"(at most {NARROW_COLUMNS}) — merge columns, "
                f"make the table full width or switch to a <List> layout",
            ))
    return findings


# ── The design system's layout rules ──────────────────────────────────────
#
# These were rules the agent kept skipping. All of them were written in the
# docs; with no matching check, violations passed silently. A rule that is
# written but not measured is not a rule.

_APPBAR_RE = re.compile(r"<AppBar\b")
# Navigation components the shell owns. Seeing them inside the screen is a
# finding: it means drawing the app frame a second time.
_SHELL_RE = re.compile(r"<(AppBar|Toolbar|BottomNavigation)\b")
_NO_SHELL_RE = re.compile(r"Screen\.noShell\s*=\s*true")
# Content width of a single-column screen without a side panel. From the pack:
# `checks.content_max_width` (pixels); absent means the check is off.
def content_max_width() -> int | None:
    value = _checks().get("content_max_width")
    return value if isinstance(value, int) and value > 0 else None
_SIDE_PANEL_RE = re.compile(r"\bmd=\{(?:4|8)\}")
_ICON_SPAN_RE = re.compile(r"material-symbols-rounded[\"']?[^>]*>\s*([^<]*?)\s*<")
_WRONG_FAMILY_RE = re.compile(r"material-(?:icons|symbols-(?:outlined|sharp))")
# `icon: 'receipt_long'` — when the icon name comes from data it shows up in
# the span as an expression; this is where it gets verified.
# `icon|ikon|simge` (and the English variants) must sit inside the group: outside it the first branch
# leaves group(1) empty (None) and even valid names got "'None' is not in the font".
_ICON_DATA_RE = re.compile(r"\b(?:icon|iconName|icon_name|symbol|ikon|simge)\s*:\s*['\"]([a-z0-9_]+)['\"]"
                           r"|<SymbolIcon\b[^>]*?\b(?:name|ad)=['\"]([a-z0-9_]+)['\"]")
_ICON_NAME_RE = re.compile(r"^[a-z0-9_]+$")


def icon_names() -> set[str]:
    """The icon names the font actually carries.

    A font does not report a missing icon: a name with no glyph shows up as
    a word instead of a symbol (the text `transfer_money`). That was noticed
    in screenshots, not at generation time — hence the list lives in the repo.
    """
    if not paths.ICON_NAMES.exists():
        return set()
    return {
        line.strip()
        for line in paths.ICON_NAMES.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    }


NO_ICON_LIST = f"icon check could not run: {paths.ICON_NAMES.name} is missing"


def missing_data() -> list[str]:
    """Missing data files that switch off a check in this gate, as readable sentences.

    Without the list `icon_names` returns an empty set and the invented-icon
    check silently closes, yet the screen was still called "clean". The agent
    cannot fix that, so it cannot be a finding — but the run must know and say so.
    """
    return [] if paths.ICON_NAMES.exists() else [NO_ICON_LIST]
_HAND_RADIUS_RE = re.compile(r"borderRadius\s*:")


def header_findings(source: str) -> list[Finding]:
    """The header belongs to the shell, not to the screen.

    This rule once pointed the other way: no screen had a header and its
    absence was a finding. Once the agent started writing one, a second
    problem appeared — every screen drew its own header, put in a hamburger
    icon with no menu behind it, and the mobile view never got a bottom
    navigation.

    The fixed area now lives in the preview shell: `core/template/index.html`
    builds the top bar, the two-level menu, the drawer and the bottom
    navigation once. Seeing the same components inside the screen means
    drawing the frame twice — the screen ends up with two headers.
    """
    if _NO_SHELL_RE.search(source):
        return []   # menu-less screen: the screen builds its own top bar
    found = _SHELL_RE.search(source)
    if not found:
        return []
    return [Finding(
        "error", source[: found.start()].count("\n") + 1,
        f"<{found.group(1)}> is inside the screen — the top bar and menu "
        "come from the shell, the screen writes only the content area "
        "(if you need a menu-less screen use `Screen.noShell = true`)",
    )]


def width_findings(source: str) -> list[Finding]:
    """Without a side panel the content is centred with empty columns at the edges.

    The layout docs state the rule in grid columns; it could not be turned into
    code until it was expressed in pixels, which makes it measurable.
    """
    if _SIDE_PANEL_RE.search(source):
        return []  # 8/4 or 4/8 layout: full width is correct
    width = content_max_width()
    if width is None:
        return []
    if re.search(rf"maxWidth:\s*{width}\b", source):
        return []
    return [Finding(
        "error", 1,
        f"content width is not limited in a single-column layout — "
        f"<Box sx={{{{ maxWidth: {width}, mx: 'auto' }}}}> "
        f"(layout docs: leave empty columns at the edges)",
    )]


def icon_findings(lines: list[str], source: str) -> list[Finding]:
    """Leaving Material Symbols Rounded, and invented icon names."""
    findings: list[Finding] = []
    for index, line in enumerate(lines, start=1):
        if _WRONG_FAMILY_RE.search(line):
            findings.append(Finding(
                "error", index,
                "wrong icon family — only material-symbols-rounded is loaded",
            ))
    known = icon_names()
    for match in _ICON_SPAN_RE.finditer(source):
        name = match.group(1)
        if not name or "{" in name:
            # `{item.icon}` is an expression, not a literal name: the name sits
            # in the data source and is already checked there as `icon: 'receipt_long'`.
            continue
        line = source[: match.start()].count("\n") + 1
        if not _ICON_NAME_RE.match(name):
            findings.append(Finding(
                "error", line,
                f"'{name}' is not a Material Symbols icon name — lower case and "
                f"underscores: account_balance · swap_horiz · chevron_right",
            ))
        elif known and name not in known:
            findings.append(Finding(
                "error", line,
                f"'{name}' is not in Material Symbols Rounded — a name with no glyph "
                f"shows up as a word instead of a symbol "
                f"(list: {paths.ICON_NAMES.name})",
            ))
    for match in _ICON_DATA_RE.finditer(source):
        name = match.group(1) or match.group(2)
        line = source[: match.start()].count("\n") + 1
        if known and name not in known:
            findings.append(Finding(
                "error", line,
                f"'{name}' is not in Material Symbols Rounded — an icon name inside "
                f"data must also exist in the font",
            ))

    if not _ICON_SPAN_RE.search(source) and "<SymbolIcon" not in source:
        # This used to be an error while the header lived inside the screen:
        # the header needed at least four icons, so no icons at all proved the
        # screen had no header. The header moved to the shell, so an icon-less
        # content area is now legitimate — lists and tables do want icons in
        # places, but the rule that measures that lives on the pattern side.
        findings.append(Finding(
            "warn", 1,
            "no icons in the content area — list, status and action patterns "
            "expect icons: <span className=\"material-symbols-rounded\">name</span>",
        ))
    return findings


_OPEN_TAG_RE = re.compile(r"<[A-Z]\w*\b")
_IMG_COMPONENT_RE = re.compile(r"\bcomponent\s*=\s*[\"'{]+\s*img\b")


def _tag_end(source: str, start: int) -> int:
    """The closing `>` of an opening tag that starts at `<`; skips braces and quotes."""
    depth, quote = 0, ""
    for i in range(start, len(source)):
        c = source[i]
        if quote:
            if c == quote:
                quote = ""
        elif c in "\"'`":
            quote = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c == ">" and depth <= 0:
            return i
    return len(source)


def _image_tag_spans(source: str) -> list[tuple[int, int]]:
    """Spans of tags that carry `<CardMedia>` or `component="img"`.

    The image note tells the agent to give an image `borderRadius: 1`: the theme
    corner exists on cards and buttons, a bare `<img>` carries none. Because
    `sx` belongs to that element, the exception is granted per tag, not per
    line — so a neighbouring Box's radius does not slip through.
    """
    spans = []
    for m in _OPEN_TAG_RE.finditer(source):
        end = _tag_end(source, m.start())
        tag = source[m.start():end]
        if tag.startswith("<CardMedia") or _IMG_COMPONENT_RE.search(tag):
            spans.append((m.start(), end))
    return spans


def radius_findings(lines: list[str]) -> list[Finding]:
    """Corner rounding comes from the theme and is not hand-written.

    The theme carries `shape.borderRadius`; a hand-written value is a silent
    way to drift from the design system. The only exception is image elements
    (see `_image_tag_spans`).
    """
    # On by default; a pack whose theme leaves corners to each screen turns it
    # off with `checks.hand_border_radius: "allow"`.
    if _checks().get("hand_border_radius") == "allow":
        return []
    source = "\n".join(lines)
    allowed = _image_tag_spans(source)
    return [
        Finding("error", source[: m.start()].count("\n") + 1,
                "do not hand-write borderRadius — the theme provides it")
        for m in _HAND_RADIUS_RE.finditer(source)
        if not any(a <= m.start() < b for a, b in allowed)
    ]


# ── Empty form and empty icon button ──────────────────────────────────────────

_INPUT_RE = re.compile(r"<(?:TextField|Select|Autocomplete)\b")
_USESTATE_RE = re.compile(r"useState\(", re.S)
_EMPTY_KEY_RE = re.compile(r"(\w+)\s*:\s*(?:''|\"\")")
_EMPTY_VALUE_RE = re.compile(r"value=\{?(?:''|\"\")\}?")
_APPBAR_BLOCK_RE = re.compile(r"<AppBar\b.*?</AppBar>", re.S)
_ICONBUTTON_BLOCK_RE = re.compile(r"<IconButton\b[^>]*>(.*?)</IconButton>", re.S)


def empty_form_findings(source: str) -> list[Finding]:
    """A draft screen has to look filled in.

    The rule is stated in the pinned skill: reset or empty fields make the
    screen look like an unfilled form, and this screen is exactly what gets
    shown in a review. There can be a legitimate reason to leave one empty —
    then it goes under `## Open Questions`, not silently left blank.
    """
    if not _INPUT_RE.search(source):
        return []
    empty = set()
    for match in _USESTATE_RE.finditer(source):
        tail = source[match.end(): match.end() + 400]
        empty |= set(_EMPTY_KEY_RE.findall(tail))
    count = len(empty) + len(_EMPTY_VALUE_RE.findall(source))
    if count < 2:
        return []
    fields = " · ".join(sorted(empty)) or "value"
    return [Finding(
        "error", 1,
        f"{count} form fields start empty ({fields}) — a draft screen should "
        f"look filled in, give sample values; if one must stay empty "
        f"say so under `## Open Questions`",
    )]


def aria_findings(source: str) -> list[Finding]:
    """The accessible name of an icon-only button.

    The icon docs say clickable icons must be keyboard accessible and that
    icon-only actions need a Tooltip; the icon-button doc says users must not
    have to guess what an icon means. It was missing on three screens and
    nobody measured it — the first real catch of the rule round.
    """
    findings: list[Finding] = []
    for match in _ICONBUTTON_BLOCK_RE.finditer(source):
        opening = source[match.start(): match.start() + (match.group(1) and 200 or 200)]
        label = re.search(r"aria-label\s*=", opening) or re.search(
            r"aria-label\s*=", match.group(0)[:200]
        )
        if label:
            continue
        if "material-symbols-rounded" not in match.group(1):
            continue  # button with text; its name already comes from the text
        line = source[: match.start()].count("\n") + 1
        findings.append(Finding(
            "error", line,
            "icon-only <IconButton> has no accessible name — "
            "add `aria-label=\"Notifications\"` (icons doc: an icon-only "
            "action needs a description)",
        ))
    return findings


def empty_icon_button_findings(source: str) -> list[Finding]:
    """An empty `<IconButton>` is drawn as an empty square."""
    findings: list[Finding] = []
    for match in _ICONBUTTON_BLOCK_RE.finditer(source):
        inner = match.group(1)
        if "material-symbols-rounded" in inner or inner.strip():
            continue
        line = source[: match.start()].count("\n") + 1
        findings.append(Finding(
            "error", line,
            "empty <IconButton> — add an icon: "
            "<span className=\"material-symbols-rounded\">name</span>",
        ))
    return findings


# Row count of a table. A three-row table does not show how the screen fills
# up; the rule says ten rows. Only for `<Table>` — `<List>` is another
# component and the rule names the table explicitly.
_TABLE_RE = re.compile(r"<Table\b")
_ARRAY_RE = re.compile(r"=\s*\[(.*?)\]\s*;", re.S)
_RECORD_RE = re.compile(r"\{[^{}]*\}")
TABLE_ROWS = 10


def row_count_findings(source: str) -> list[Finding]:
    if not _TABLE_RE.search(source):
        return []
    longest = 0
    for match in _ARRAY_RE.finditer(source):
        longest = max(longest, len(_RECORD_RE.findall(match.group(1))))
    if longest == 0 or longest >= TABLE_ROWS:
        return []
    return [Finding(
        "error", 1,
        f"the table has {longest} rows — it should have {TABLE_ROWS}; "
        f"it does not show how the screen fills up",
    )]


def check(source: str, contract: dict[str, dict], shell: set[str]) -> list[Finding]:
    findings: list[Finding] = []
    lines = source.splitlines()
    # What the file defines itself has the same status as the shell's: both are
    # real, neither is part of the design contract. The shell's own components
    # (`SymbolIcon`) count too — when not recognised, the agent redefined
    # `SymbolIcon` to silence the "<SymbolIcon> is not in the design system"
    # finding, and the page stopped compiling.
    shell = shell | local_components(source) | shell_declarations(TEMPLATE)
    findings.extend(select_findings(lines))
    findings.extend(typography_findings(lines, MUI_TYPOGRAPHY | theme_typography()))
    findings.extend(table_findings(lines))
    findings.extend(header_findings(source))
    findings.extend(width_findings(source))
    findings.extend(icon_findings(lines, source))
    findings.extend(redeclaration_findings(source))
    findings.extend(radius_findings(lines))
    findings.extend(empty_form_findings(source))
    findings.extend(empty_icon_button_findings(source))
    findings.extend(aria_findings(source))
    findings.extend(row_count_findings(source))

    for number, line in enumerate(lines, start=1):
        for pattern, message in FORBIDDEN_PATTERNS + pack_forbidden():
            if pattern.search(line):
                findings.append(Finding("error", number, message))

        for match in _HEX_RE.finditer(line):
            hex_value = match.group(1) or match.group(2)
            findings.append(
                Finding("error", number, f"hard-coded colour '{hex_value}' — use a token")
            )

        for element in _ELEMENT_RE.findall(line):
            if element in shell or element in _STRUCTURAL_TAGS:
                continue
            component = contract.get(element)
            if component is None:
                findings.append(
                    Finding("error", number, f"<{element}> is not in the design system")
                )
            else:
                # Documented in the contract but with no React counterpart the
                # preview can render — e.g. custom components, MUI-X, or design-tool
                # names like TableHeadRow. Caught here rather than at render,
                # where it surfaces a minute later as "X is not defined".
                findings.append(
                    Finding(
                        "error",
                        number,
                        f"<{element}> is in the design system but the preview "
                        f"cannot render it — use the closest MUI equivalent "
                        f"and note it under Open questions",
                    )
                )

        # Variant values are checked per element occurrence on the line.
        for element in _ELEMENT_RE.findall(line):
            component = contract.get(element)
            if not component:
                continue
            for prop, value in _ATTR_RE.findall(line):
                permitted = allowed_values(component, prop)
                if permitted and value.lower() not in permitted[0]:
                    findings.append(
                        Finding(
                            "error",
                            number,
                            f"<{element} {prop}=\"{value}\"> is invalid — "
                            f"allowed: {' · '.join(permitted[1])}",
                        )
                    )

    return findings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("screen_dir", help="generated screen folder (out/<screen>)")
    parser.add_argument("--contract", default=str(DEFAULT_PACK))
    args = parser.parse_args()

    screen_dir = pathlib.Path(args.screen_dir)
    component = screen_dir / "screen.jsx"
    if not component.exists():
        raise SystemExit(f"not found: {component}")

    contract = load_contract(pathlib.Path(args.contract))
    shell = shell_components(TEMPLATE)
    findings = check(component.read_text(encoding="utf-8"), contract, shell)

    errors = [f for f in findings if f.severity == "error"]
    warnings = [f for f in findings if f.severity == "warn"]

    print(f"file     : {component}")
    print(f"contract : {len(contract)} components")
    for finding in findings:
        print(finding)
    print()
    print(f"RESULT: {len(errors)} errors, {len(warnings)} warnings")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
