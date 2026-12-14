"""Build the design-system pack from the cached Figma REST document.

    FIGSMITH_DS=path/to/my-pack python3 -m tools.fetch_file   # once, ~minutes
    FIGSMITH_DS=path/to/my-pack python3 -m tools.build_pack   # seconds, offline

Why REST rather than the MCP server
-----------------------------------
The Dev Mode MCP server only serves pages the desktop app has loaded, so
sweeping an 80-page design system through it means opening every page by hand.
REST returns the whole document in one request, including text content — which
also removes the per-panel `get_design_context` round-trip the MCP path needed
just to read property names.

What a component entry is built from
------------------------------------
* **name, description, property names and types** — the
  `_Library / Component Information` panel. Property types are recovered from
  the icon each row uses (eye = boolean, unfold-more = variant, title = text,
  swap = instance), which is how Figma itself renders property types.
* **variant values** — the `COMPONENT` node names inside the component set
  (`Checked=False, Size=Small, Color=Primary`), scoped to the panel's own
  subtree so sibling components on one page do not pool their variants.

Panel is documentation, not definition
--------------------------------------
The panel is a frame a designer drew. A component whose panel omits a property —
or which has no panel at all — used to leave the contract empty, and the report
then said "no allowed prop/variant list". That reading was wrong: the
variants are in the file, on the component set itself. Figma names each variant
`Key=Value`, so the set defines its own property list whether or not anyone
documented it.

So the sweep runs twice. Panels give names, descriptions and property *types*
(only the panel's icons carry that). Component sets give the property list and
its values for everything — including components nobody wrote a panel for. Each
property records where it came from, because "the designer documented this" and
"we read it off the file" are different claims and the contract should not blur
them.
"""

from __future__ import annotations

import argparse
import json
import re

# `fetch_file` loads `.env` at import, before `core.paths` reads FIGSMITH_DS.
from tools import doc_panel, fetch_file, figma_rest, figma_tree
from core import fileio  # atomic write: an interrupted build must not leave an empty file
from core import paths

ROOT = paths.ROOT

TEMPLATE = paths.TEMPLATE
DOC_PANEL_NAME = "_Library / Component Information"

_SHELL_RE = re.compile(r"const\s*\{(.+?)\}\s*=\s*MaterialUI", re.S)


def renderable() -> set[str]:
    """Components the preview shell can actually render.

    Being in the design system is not the same as being renderable: the Figma
    file documents organisation-specific components (`Search`, `Document_Approval`),
    MUI-X components (`DataGrid`), and Figma-side names with no React
    counterpart (`TableHeadRow`). Marking that difference in the contract lets
    the static gate refuse them at generation time with a useful message,
    instead of the render gate reporting `X is not defined` a minute later.
    """
    if not TEMPLATE.exists():
        return set()
    match = _SHELL_RE.search(TEMPLATE.read_text(encoding="utf-8"))
    return {name.strip() for name in match.group(1).split(",") if name.strip()} if match else set()


def page_of(node_id: str, pages: dict[str, str]) -> str | None:
    return pages.get(node_id)


def build(document: figma_tree.Node, shell: set[str] | None = None) -> list[dict]:
    # Map every node to the page it lives on, so entries can be grouped and a
    # reviewer can find the source frame in Figma.
    page_by_node: dict[str, str] = {}
    for page in (n for n in document.walk() if n.tag == "canvas"):
        for node in page.walk():
            page_by_node[node.id] = page.name.strip()

    shell = shell if shell is not None else renderable()
    components: dict[str, dict] = {}
    for panel, scope in figma_tree.documentation_groups(document, DOC_PANEL_NAME):
        parsed = doc_panel.parse_tree(panel)
        heading = parsed["name"]
        names = doc_panel.code_names(heading)
        if not names:
            continue  # panels whose heading is not a code reference

        variants = figma_tree.variant_values(scope)
        properties = [
            {**prop, **({"values": variants[prop["name"]]} if prop["name"] in variants else {})}
            for prop in parsed["properties"]
        ]
        documented = {prop["name"] for prop in properties}

        entry = {
            "component": names[0],
            "codeNames": names,
            "heading": heading,
            # False means: documented in Figma, but the preview cannot render
            # it. Usable as a reference, not as something to put on a screen.
            "renderable": bool(set(names) & shell) if shell else True,
            "page": page_by_node.get(panel.id),
            "figmaNodeId": panel.id,
            "description": parsed["description"],
            "properties": properties,
            # Present in the variant matrix but absent from the panel: a
            # design-system documentation gap, reported rather than dropped.
            "undocumentedVariants": {
                name: values for name, values in variants.items() if name not in documented
            },
        }

        # A component can be demonstrated on several pages; keep the richest.
        existing = components.get(heading)
        if existing and _richness(existing) >= _richness(entry):
            continue
        components[heading] = entry

    return sorted(components.values(), key=lambda c: (c["component"], c["heading"]))


_PASCAL_PREFIX = re.compile(r"^(_Library\s*/\s*|↳\s*)+")

# The splitting regex only counted A-Za-z0-9 as letters; accented letters
# (e.g. Turkish ı, ğ, ş, ç, ö, ü) fell outside it, were treated as separators
# and dropped out of the word: a Figma name like "Dosya Formatı" became
# "DosyaFormat", the trailing "ı" lost. The doc file name is plain ASCII
# ("dosya-formati"), so the two never matched and variant values could not be
# linked to the document even when they were in the contract. Folding the
# letter to its ASCII counterpart before splitting keeps it instead of
# dropping it.
_TR_ASCII = str.maketrans({
    "ç": "c", "Ç": "C", "ğ": "g", "Ğ": "G", "ı": "i", "İ": "I",
    "ö": "o", "Ö": "O", "ş": "s", "Ş": "S", "ü": "u", "Ü": "U",
})


def _pascal(name: str) -> str:
    """`Account Item` -> `AccountItem`. Figma's display name, not the code name."""
    parts = re.split(r"[^A-Za-z0-9]+", name.translate(_TR_ASCII))
    return "".join(p[:1].upper() + p[1:] for p in parts if p)


def documented_names() -> dict[str, str]:
    """Documented components: the name in Figma -> the name in React.

    It does two jobs. First, it says which compound set names
    (`<DataGrid> | Cell`) are real components: if `data-grid-cell.md` exists it
    is real, otherwise the separator only marks a variant group.

    Second, it translates the name into the code's vocabulary. Figma says
    `Progress | Circular`, React says `CircularProgress`. If the contract does
    not carry the React name the check does not recognise it and the component
    looks undocumented — this was part of the cause of the "dozens of
    components have no variant list" finding.
    """
    if not paths.COMPONENTS.exists():
        return {}
    from tools.build_skills import ALIASES, pascal as slug_pascal

    slugs = {path.stem for path in paths.COMPONENTS.rglob("*.md")}
    slugs |= {path.name for path in paths.COMPONENTS.rglob("*") if path.is_dir()}
    return {_pascal(slug): ALIASES.get(slug, slug_pascal(slug)) for slug in slugs}


def set_names(raw: str, documented: dict[str, str] | None = None) -> list[str]:
    """Code name(s) from a component set name.

    `<DataGrid> | Cell` can be two things: a variant group of DataGrid, or a
    separate component with its own document. If the design system has
    `data-grid-cell.md` it is the second — and its variants belong there, not
    to DataGrid.
    """
    name = _PASCAL_PREFIX.sub("", (raw or "").strip())
    if not name:
        return []
    # "=" is the signature of a variant leaf's own name
    # (`Checked=False, Size=Small`) — not a set name, so it is filtered out
    # here. But of the symbol names containing "=" in the file, all but one are
    # unquoted; the exception is a component set's own name
    # (` Money - format="M"`), because the designer quoted the value. So "="
    # alone is not a sufficient signature: a quoted one is plain text, not a
    # real variant assignment — it must be treated as a set.
    if "=" in name and '"' not in name:
        return []

    documented = documented or {}
    parts = [p for p in re.split(r"\s*[|·]\s*", name) if p.strip()]
    compound = _pascal(" ".join(re.sub(r"[<>]", " ", p) for p in parts))
    if len(parts) > 1 and compound in documented:
        # React name first, Figma name beside it: when they differ, either can
        # be looked up.
        return list(dict.fromkeys([documented[compound], compound]))

    if bracketed := doc_panel.code_names(name):
        return list(dict.fromkeys(
            [documented.get(_pascal(ad), ad) for ad in bracketed] + bracketed))
    # Names without angle brackets are the design side's display names; when
    # turning them into code names, everything after the separator is dropped
    # so that one-word qualifiers (Small, Horizontal) are not mistaken for
    # components.
    code = _pascal(parts[0])
    if not code or not code[0].isupper():
        return []
    return list(dict.fromkeys([documented.get(code, code), code]))


def _is_component_set(node: figma_tree.Node) -> bool:
    return node.tag == "symbol" and any(
        child.tag == "symbol" and "=" in child.name for child in node.children
    )


def component_sets(document: figma_tree.Node) -> list[tuple[figma_tree.Node, dict]]:
    """(set node, variant property -> values) for every component set."""
    return [
        (node, figma_tree.variant_values(node))
        for node in document.walk()
        if _is_component_set(node)
    ]


def merge_component_sets(components: list[dict], sets, page_by_node, shell) -> dict:
    """Fill the contract from component sets: the file, not its documentation.

    A panel entry keeps its property types and description; the set only adds
    what the panel left out. A component with no panel gets an entry built from
    the set alone — marked as such, so nobody mistakes it for documented.
    """
    documented = documented_names()
    by_name: dict[str, dict] = {}
    for entry in components:
        for name in entry["codeNames"]:
            by_name.setdefault(name, entry)
        entry.setdefault("source", "panel")

    added_props = 0
    new_components: list[dict] = []
    for node, variants in sets:
        if not variants:
            continue
        names = set_names(node.name, documented)
        if not names:
            continue
        entry = next((by_name[n] for n in names if n in by_name), None)

        if entry is None:
            entry = {
                "component": names[0],
                "codeNames": names,
                "heading": node.name.strip(),
                "renderable": bool(set(names) & shell) if shell else True,
                "page": page_by_node.get(node.id),
                "figmaNodeId": node.id,
                "description": None,
                "properties": [],
                "undocumentedVariants": {},
                # No panel: its name and variants were read off the file and
                # nobody documented them. The report must be able to tell.
                "source": "component-set",
            }
            for name in names:
                by_name.setdefault(name, entry)
            new_components.append(entry)
        elif entry["source"] == "panel":
            entry["source"] = "panel+component-set"

        existing_names = {prop["name"] for prop in entry["properties"]}
        for prop, values in variants.items():
            if prop in existing_names:
                continue
            entry["properties"].append({
                "name": prop,
                "type": "variant",
                "values": values,
                "source": "component-set",
            })
            added_props += 1
        # Now in the list: the "not in the panel" note goes, since the contract carries it.
        entry["undocumentedVariants"] = {
            name: values for name, values in entry["undocumentedVariants"].items()
            if name not in {p["name"] for p in entry["properties"]}
        }

    combined = sorted(components + new_components,
                      key=lambda c: (c["component"], c["heading"]))
    return {"components": combined, "added_props": added_props,
            "new_components": len(new_components)}


def _richness(entry: dict) -> int:
    """How much a candidate entry actually says about the component."""
    return (
        len(entry["properties"]) * 10
        + sum(1 for prop in entry["properties"] if prop.get("values"))
        + (5 if entry["description"] else 0)
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.parse_args()

    document = figma_rest.to_tree(fetch_file.read_cached()["document"])
    shell = renderable()
    components = build(document, shell)

    page_by_node = {}
    for page in (n for n in document.walk() if n.tag == "canvas"):
        for node in page.walk():
            page_by_node[node.id] = page.name.strip()
    merged = merge_component_sets(components, component_sets(document),
                                   page_by_node, shell)
    components = merged["components"]

    # The output is written into the repository: the contract is data, and data
    # lives in the repo. A platform-local copy would create a truth nobody can
    # inspect — a token that turned button text black once sat on one disk for
    # months.
    paths.CONTRACT.parent.mkdir(parents=True, exist_ok=True)
    fileio.write_atomic(paths.CONTRACT,
        json.dumps(
            {"pack": paths.DS_ROOT.name, "source": "figma-rest", "components": components},
            indent=2,
            ensure_ascii=False,
        )
    )

    with_values = sum(
        1 for c in components if any(p.get("values") for p in c["properties"])
    )
    gaps = sum(1 for c in components if c["undocumentedVariants"])
    renderable_count = sum(1 for c in components if c["renderable"])
    print(f"components          : {len(components)}")
    print(f"renderable          : {renderable_count}")
    print(f"reference only      : {len(components) - renderable_count}")
    print(f"with variant values : {with_values}")
    from_set_only = sum(1 for c in components if c["source"] == "component-set")
    print(f"props missing in panel: {gaps} components")
    print(f"from component sets : +{merged['added_props']} props, "
          f"+{merged['new_components']} components ({from_set_only} set-only)")
    print(f"written             : {paths.CONTRACT}")


if __name__ == "__main__":
    main()
