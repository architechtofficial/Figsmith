"""Parse `get_metadata` XML into a node tree.

The MCP server returns indentation-structured XML with self-closing leaves:

    <frame id="1:2" name="Grid" x="0" y="0" width="10" height="10">
      <symbol id="1:3" name="Size=Small, Color=Primary" ... />
    </frame>

A tree — rather than flat regex matching — is what lets variant values be
scoped to the component they belong to: a documentation panel and the variant
matrix it documents are siblings under a common container, so each panel can
claim exactly the symbols in its own subtree instead of every symbol on the
page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_OPEN_RE = re.compile(
    r'<(?P<tag>\w+)\s+id="(?P<id>[^"]+)"\s+name="(?P<name>[^"]*)"(?P<rest>[^>]*?)(?P<selfclose>/)?>'
)


@dataclass
class Node:
    tag: str
    id: str
    name: str
    depth: int
    children: list["Node"] = field(default_factory=list)
    # Only the REST source carries these; MCP metadata omits both.
    text: str | None = None
    visible: bool = True

    def walk(self):
        yield self
        for child in self.children:
            yield from child.walk()

    def find(self, predicate) -> list["Node"]:
        return [node for node in self.walk() if predicate(node)]


def parse(markup: str) -> Node | None:
    """Build a tree from metadata markup, using indentation as nesting."""
    root: Node | None = None
    stack: list[Node] = []

    for line in markup.splitlines():
        match = _OPEN_RE.search(line)
        if not match:
            continue
        depth = len(line) - len(line.lstrip())
        node = Node(
            tag=match.group("tag"),
            id=match.group("id"),
            name=match.group("name"),
            depth=depth,
        )

        while stack and stack[-1].depth >= depth:
            stack.pop()

        if stack:
            stack[-1].children.append(node)
        elif root is None:
            root = node

        # Self-closing tags cannot parent anything.
        if not match.group("selfclose"):
            stack.append(node)

    return root


def variant_values(node: Node) -> dict[str, list[str]]:
    """Variant property -> sorted values, read from `<symbol>` names in a subtree.

    Figma names each variant of a component set by its full property
    assignment, e.g. `Checked=False, Size=Small, Color=Primary`. That makes the
    complete value set recoverable from metadata alone — no extra tool calls,
    and none of the cost of reading the variant matrix as code.
    """
    values: dict[str, set[str]] = {}
    for symbol in node.find(lambda n: n.tag == "symbol" and "=" in n.name):
        for assignment in symbol.name.split(","):
            if "=" not in assignment:
                continue
            prop, value = assignment.split("=", 1)
            values.setdefault(prop.strip(), set()).add(value.strip())
    return {prop: sorted(vals) for prop, vals in sorted(values.items())}


def unescape(name: str) -> str:
    """Undo the XML entity escaping the MCP server applies to layer names."""
    return (
        name.replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&amp;", "&")
    )


_COMPONENT_FRAME_RE = re.compile(r"^<[A-Za-z][\w.]*>(\s*\|\s*.+)?$")


def component_frames(root: Node) -> list[Node]:
    """Frames whose name is itself a code component reference, e.g. `<Button>`.

    Not every page in the design system carries a documentation panel: some
    pages document a component purely by naming the frame after the code
    element it demonstrates. Those pages still yield the component name and —
    via `variant_values` — its full variant value sets, so they must not be
    skipped just because no panel is present.
    """
    return [
        node
        for node in root.walk()
        if node.tag in ("frame", "canvas") and _COMPONENT_FRAME_RE.match(unescape(node.name).strip())
    ]


def documentation_groups(root: Node, panel_name: str) -> list[tuple[Node, Node]]:
    """(panel, scope) pairs — each documentation panel with its own subtree.

    The scope is the deepest ancestor that contains exactly one panel, so
    sibling components on the same page do not pool their variants.
    """
    panels = root.find(lambda n: n.name == panel_name)
    if not panels:
        return []

    parents: dict[str, Node] = {}
    for node in root.walk():
        for child in node.children:
            parents[child.id] = node

    groups: list[tuple[Node, Node]] = []
    for panel in panels:
        scope = panel
        cursor = parents.get(panel.id)
        while cursor is not None:
            if len(cursor.find(lambda n: n.name == panel_name)) > 1:
                break
            scope = cursor
            cursor = parents.get(cursor.id)
        groups.append((panel, scope))
    return groups
