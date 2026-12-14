"""Turn extracted Figma variables into a Material UI theme.

    FIGSMITH_DS=path/to/my-pack python3 -m tools.render_theme

Reads the pack's `contract/tokens.json` (written by `tools/build_pack.py`) and
writes the pack's `theme.json`, which every preview passes to `createTheme`.

The design system is "MUI for Figma Material UI v5.14.0", and its variable
names are already MUI theme paths with `/` where MUI uses `.`:

    primary/main        -> palette.primary.main
    action/hover        -> palette.action.hover
    text/secondary      -> palette.text.secondary
    background/default  -> palette.background.default
    typography/h4Regular-> typography.h4

So the theme is derived mechanically rather than hand-written, which keeps it
from drifting from the design system and removes a class of error the agent
would otherwise make by guessing colour values.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
from core import fileio, paths

# `typography/body1Regular` and `typography/h4Regular` both target MUI's
# variant name; the weight suffix is descriptive, not part of the path.
_TYPOGRAPHY_RE = re.compile(r"^typography/(?P<variant>[a-z0-9]+)(?P<weight>[A-Z]\w*)?$")
_FONT_RE = re.compile(
    r'family: "(?P<family>[^"]+)", style: (?P<style>\w+), size: (?P<size>[\d.]+), '
    r"weight: (?P<weight>\d+), lineHeight: (?P<line>[\d.]+)"
    r"(?:, letterSpacing: (?P<spacing>-?[\d.]+))?"
)


def _nest(target: dict, path: list[str], value) -> None:
    for key in path[:-1]:
        target = target.setdefault(key, {})
    target[path[-1]] = value


def _has_path(target: dict, path: list[str]) -> bool:
    for key in path:
        if not isinstance(target, dict) or key not in target:
            return False
        target = target[key]
    return True


def _spacing_base(tokens: dict[str, str]) -> float | None:
    """The single multiplier behind the spacing scale, if there is one.

    Figma names spacing variables after their step (`0,5`, `1`, `1,5`, … with a
    a decimal comma) and stores the resolved pixel value. MUI expresses
    the same scale as one `spacing` base, so collapse it — but only after
    checking every step really is `base × step`. A single deviation means the
    scale is not linear and must not be flattened into one number.
    """
    steps: list[tuple[float, float]] = []
    for name, value in tokens.items():
        step = name.replace(",", ".")
        try:
            steps.append((float(step), float(value)))
        except (TypeError, ValueError):
            continue

    bases = {round(pixels / step, 6) for step, pixels in steps if step}
    return bases.pop() if len(bases) == 1 else None


def _export_walk(node, prefix=""):
    """Flatten a DTCG-style token export into `path -> value`."""
    if isinstance(node, dict):
        if "$value" in node or "value" in node:
            yield prefix, node.get("$value", node.get("value"))
            return
        for key, child in node.items():
            yield from _export_walk(child, f"{prefix}/{key}" if prefix else key)


def _css_color(value) -> str | None:
    """`{hex, alpha}` → `#RRGGBB` or `#RRGGBBAA`; CSS takes both."""
    if not isinstance(value, dict) or not value.get("hex"):
        return None
    hex_value = value["hex"].lower()
    alpha = value.get("alpha", 1)
    if alpha is None or alpha >= 0.999:
        return hex_value
    return hex_value + format(round(alpha * 255), "02x")


def palette_from_export(path) -> dict:
    """The palette as the design system exports it, not as Figma's API read it.

    Both describe the same variables, but the extraction that produced
    `contract/tokens.json` landed one role off: `success/main` carried the light
    tint (#9ad6ae instead of #27ae60) and `primary/dark` carried the light value
    (#31af96 instead of #139378). MUI uses `main` for text and borders and
    `dark` for hover, so every semantic chip read washed out and every hover
    got lighter instead of darker. The export is the design system's own file,
    so it wins.
    """
    if not path.exists():
        return {}
    import json as _json

    palette: dict = {}
    for name, value in _export_walk(_json.loads(path.read_text(encoding="utf-8"))):
        if name.startswith("components/"):
            continue  # component-specific; no palette path in MUI
        colour = _css_color(value)
        if colour is None:
            continue
        _nest(palette, name.split("/"), colour)
    return palette


def breakpoints_from_export(path) -> dict:
    """`{xs: 0, sm: 600, …}` — MUI reads them from `breakpoints.values`."""
    if not path.exists():
        return {}
    import json as _json

    values = {
        name.split("/")[-1]: value
        for name, value in _export_walk(_json.loads(path.read_text(encoding="utf-8")))
        if isinstance(value, (int, float))
    }
    return {"values": values} if values else {}


_DOC_VARIANT_RE = re.compile(
    r"^## (?P<name>H[1-6]|Body[012]|Caption|Overline|Subtitle[12])\s*$"
    r"(?P<body>.*?)(?=^## |\Z)",
    re.M | re.S,
)
_DOC_SIZE_RE = re.compile(r"Font Size:\s*([\d.]+)px", re.I)
_DOC_LINE_RE = re.compile(r"Line Height:\s*([\d.]+)%", re.I)

# The rule in `typography.md`: H1-H4 are not used. The Figma extraction gave
# exactly h4 and none of the allowed H5/H6/Subtitle1/Body0/Overline — so the
# theme carried the forbidden size and lacked the required ones. The rule that
# says a page title is `h5` fell back to MUI's default scale.
FORBIDDEN_VARIANTS = {"h1", "h2", "h3", "h4"}


def typography_from_doc(path) -> dict:
    """The full scale as `tokens/typography/typography.md` writes it.

    Sizes and line heights are in the document; per-variant weight is not, so
    Regular (400) is used — the document's own default — and the extracted
    variants keep their exact Figma weight where they exist.
    """
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    scale: dict = {}
    for match in _DOC_VARIANT_RE.finditer(text):
        name = match["name"].lower()
        if name in FORBIDDEN_VARIANTS:
            continue
        size = _DOC_SIZE_RE.search(match["body"])
        line = _DOC_LINE_RE.search(match["body"])
        if not size:
            continue
        entry = {
            "fontFamily": '"Roboto", sans-serif',
            "fontSize": f"{float(size[1]):g}px",
            "fontWeight": 400,
        }
        if line:
            entry["lineHeight"] = round(float(line[1]) / 100, 4)
        scale[name] = entry
    return scale


def build_theme(tokens: dict[str, str]) -> dict:
    palette: dict = {}
    typography: dict = {}
    unmapped: dict[str, str] = {}
    shape: dict = {}
    components: dict = {}

    documented = typography_from_doc(paths.TYPOGRAPHY_DOC)
    typography.update(documented)

    exported = palette_from_export(paths.PALETTE_LIGHT)
    if exported:
        palette = exported

    spacing = _spacing_base(tokens)
    spacing_names = set()
    if spacing is not None:
        spacing_names = {
            name for name in tokens if name.replace(",", ".").replace(".", "", 1).isdigit()
        }

    for name, value in sorted(tokens.items()):
        if name in spacing_names:
            continue  # folded into the single `spacing` base

        if name == "borderRadius":
            # Must be written as a number. Emotion appends `px` only to
            # numbers and leaves strings alone — the "10" Figma stores would
            # reach the browser as `border-radius: 10`, which is invalid CSS,
            # silently dropped, and the design system's 10px rule would show
            # up nowhere.
            try:
                shape["borderRadius"] = int(str(value))
            except ValueError:
                try:
                    shape["borderRadius"] = float(str(value).replace(",", "."))
                except ValueError:
                    unmapped[name] = value
            continue

        if name == "components/chip/defaultEnabledBorder":
            # There is no MUI path `palette.components.chip`; a colour written
            # there reached no component. A chip's border colour is given in
            # MUI through a component override.
            components["MuiChip"] = {"styleOverrides": {"outlined": {"borderColor": value}}}
            continue

        if name.startswith("components/"):
            # The rest are white-alpha (#ffffff33) — for chips on a dark
            # background. Bound to the light theme they would be invisible.
            # They are left unmapped: the design system has to say which
            # background they are for.
            unmapped[name] = value
            continue

        if isinstance(value, str) and value.startswith("#"):
            # Figma writes 8-digit hex as #RRGGBBAA; CSS accepts that directly.
            # The export wins when present: writing the same role from two
            # sources would leave which is right to file order.
            if not _has_path(palette, name.split("/")):
                _nest(palette, name.split("/"), value)
            continue

        if match := _TYPOGRAPHY_RE.match(name):
            font = _FONT_RE.search(value or "")
            if not font:
                unmapped[name] = value
                continue
            entry = {
                "fontFamily": f'"{font["family"]}", sans-serif',
                "fontSize": f"{float(font['size']):g}px",
                "fontWeight": int(font["weight"]),
                "lineHeight": float(font["line"]),
            }
            if font["spacing"]:
                entry["letterSpacing"] = f"{float(font['spacing']):g}px"
            if match["variant"] in FORBIDDEN_VARIANTS:
                # The document's rule: H1-H4 are not used. If they stay in the
                # theme the agent takes them as valid and the check lets it pass.
                unmapped[name] = value
                continue
            typography[match["variant"]] = entry
            continue

        unmapped[name] = value

    # Component-scoped tokens (input/helper, list/subheader) and the
    # documentation-only `_library/*` set have no MUI theme path.
    return {
        "palette": palette,
        "typography": typography,
        "shape": shape,
        "components": components,
        "breakpoints": breakpoints_from_export(paths.BREAKPOINT_VALUES),
        "spacing": spacing,
        "unmapped": unmapped,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=pathlib.Path, default=None,
                        help="default: the pack's theme.json")
    args = parser.parse_args()

    tokens = json.loads(paths.TOKENS.read_text(encoding="utf-8"))
    theme = build_theme(tokens)
    destination = args.out or paths.THEME
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Only what createTheme understands; unmapped variables stay in the
    # tokens file and the skills, not in the theme.
    body = {"palette": theme["palette"], "typography": theme["typography"]}
    fileio.write_atomic(destination, json.dumps(body, indent=2, ensure_ascii=False) + "\n")

    print(f"palette entries  : {sum(len(v) if isinstance(v, dict) else 1 for v in theme['palette'].values())}")
    print(f"typography       : {len(theme['typography'])} ({', '.join(sorted(theme['typography']))})")
    print(f"unmapped         : {len(theme['unmapped'])} ({', '.join(sorted(theme['unmapped']))})")
    print(f"written          : {destination}")


if __name__ == "__main__":
    main()
