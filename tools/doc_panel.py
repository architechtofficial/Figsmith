"""Parse a `_Library / Component Information` panel into a component contract.

The design system documents every component with a panel whose markup is
strictly regular, so the contract can be derived rather than hand-written:

    Heading                       -> code component name, e.g. "<FormGroup> | <Checkbox>"
      <p>                         -> prose description (optional)
    Properties
      <ListSubheader>             -> literal "Properties"
      _Library / Component Properties
        <ListItem> / Container / Left Content
          Size=Small
          <icon name>             -> encodes the property TYPE
        ListItem Text
          <property name>

Figma's own property-type icons are what make the type recoverable: a boolean
property renders the eye icon, a variant renders the unfold-more icon, and so
on. `PROPERTY_TYPE_BY_ICON` is that mapping.
"""

from __future__ import annotations

import re

PROPERTY_TYPE_BY_ICON = {
    # boolean — eye icon (show/hide a nested layer)
    "RemoveRedEyeFilled": "boolean",
    "RemoveRedEyeOutlined": "boolean",
    # variant — unfold-more icon (pick one of an enumerated set)
    "UnfoldMoreOutlined": "variant",
    "UnfoldMoreFilled": "variant",
    # text — title/text-fields icon (free-text content)
    "TitleOutlined": "text",
    "TitleFilled": "text",
    "TextFieldsOutlined": "text",
    "TextFieldsFilled": "text",
    # instance swap — diamond icon (substitute a nested component)
    "SwapHorizOutlined": "instance",
    "DiamondOutlined": "instance",
}

# Visible text arrives either as a JSX template literal (`{`<Checkbox>`}`) or as
# a bare text node between tags. Node names arrive as data-name attributes.
_TOKEN_RE = re.compile(
    r'data-name="(?P<name>[^"]+)"'
    r'|\{`(?P<tpl>[^`]*)`\}'
    r'|>\s*(?P<txt>[^<>{}][^<>]{0,200}?)\s*<'
)


def _stream(markup: str):
    """Yield ('name', value) and ('text', value) in document order."""
    for match in _TOKEN_RE.finditer(markup):
        if name := match.group("name"):
            yield "name", name
        elif (text := match.group("tpl")) is not None:
            if text.strip():
                yield "text", text.strip()
        elif text := match.group("txt"):
            if text.strip():
                yield "text", text.strip()


def parse(markup: str) -> dict:
    """Extract {name, description, properties[]} from one panel's markup."""
    events = list(_stream(markup))

    heading: str | None = None
    description: str | None = None
    properties: list[dict] = []

    # Pending state for the property row currently being assembled.
    icon: str | None = None
    in_property_row = False
    awaiting_text = False

    for index, (kind, value) in enumerate(events):
        if kind == "name":
            if value == "Heading":
                # Heading holds the code name, then optionally a description.
                texts = [v for k, v in events[index + 1 : index + 4] if k == "text"]
                if texts:
                    heading = texts[0]
                if len(texts) > 1:
                    description = texts[1]
            elif value == "_Library / Component Properties":
                in_property_row, icon, awaiting_text = True, None, False
            elif in_property_row:
                if value in PROPERTY_TYPE_BY_ICON:
                    icon = value
                elif value == "ListItem Text":
                    awaiting_text = True
        elif kind == "text" and in_property_row and awaiting_text:
            properties.append(
                {
                    "name": value,
                    "type": PROPERTY_TYPE_BY_ICON.get(icon or "", "unknown"),
                    "icon": icon,
                }
            )
            in_property_row, icon, awaiting_text = False, None, False

    return {
        "name": heading,
        "description": description,
        "properties": properties,
    }


HEADING_NAME = "Heading"
PROPERTY_ROW_NAME = "_Library / Component Properties"
PROPERTY_TEXT_NAME = "ListItem Text"

# Unfilled description slots keep the template's filler text.
_LOREM = "lorem ipsum"


def _direct_texts(node) -> list[str]:
    """Text of a node's immediate text children, in order.

    Deliberately not recursive: the Heading frame also contains a `<Chip>`
    badge whose own text nodes ("OP", "Chip") would otherwise be mistaken for
    the component name.
    """
    return [
        child.text.strip()
        for child in node.children
        if child.tag == "text" and child.text and child.text.strip()
    ]


def parse_tree(panel) -> dict:
    """Same contract as `parse`, read from a REST node tree instead of markup.

    The REST document carries text content directly (`characters`), so a panel
    can be read without a `get_design_context` round-trip per component — both
    cheaper and less brittle than parsing generated Tailwind markup.
    """
    heading_nodes = [n for n in panel.walk() if n.name == HEADING_NAME]
    heading_texts = _direct_texts(heading_nodes[0]) if heading_nodes else []

    name = heading_texts[0] if heading_texts else None
    description = heading_texts[1] if len(heading_texts) > 1 else None
    if description and _LOREM in description.lower():
        description = None

    properties: list[dict] = []
    seen: set[str] = set()
    for row in (n for n in panel.walk() if n.name == PROPERTY_ROW_NAME):
        # The template ships a fixed number of property slots and hides the
        # unused ones, which keep the placeholder label "Property". Visibility
        # is therefore the discriminator — filtering by label would also drop
        # genuine props that happen to be named Value or Label.
        if not row.visible:
            continue
        label_nodes = [n for n in row.walk() if n.name == PROPERTY_TEXT_NAME]
        labels = _direct_texts(label_nodes[0]) if label_nodes else []
        if not labels:
            continue
        label = labels[0]
        # Most unused slots are hidden, but a few were left visible with the
        # template's placeholder label still in place. No real property in the
        # system is named exactly "Property", so this is safe to drop.
        if label == "Property" or label in seen:
            continue
        seen.add(label)
        icon = next((n.name for n in row.walk() if n.name in PROPERTY_TYPE_BY_ICON), None)
        properties.append(
            {
                "name": label,
                "type": PROPERTY_TYPE_BY_ICON.get(icon or "", "unknown"),
                "icon": icon,
            }
        )

    return {"name": name, "description": description, "properties": properties}


def code_names(heading: str | None) -> list[str]:
    """Code component names referenced by a panel heading.

    Angle brackets are the design system's marker for "this is a code
    element", and only bracketed names are treated as components:

        "<FormGroup> | <Checkbox>"  -> ["FormGroup", "Checkbox"]
        "<FormControlLabel> | Checkbox" -> ["FormControlLabel"]
        "Progress | Circular"       -> ["Progress"]

    An earlier version also accepted bare capitalised words after the
    separator, which invented components out of variant labels — `Circular`,
    `Linear`, `Horizontal`, `Cell`. Those then passed the static gate and
    failed only at render, as `ReferenceError: … is not defined`.

    When nothing is bracketed the first word is taken as the component, since
    a handful of headings drop the brackets entirely.
    """
    if not heading:
        return []
    bracketed = re.findall(r"<([A-Za-z][\w.]*)>", heading)
    if bracketed:
        return list(dict.fromkeys(bracketed))
    first = heading.split("|")[0].strip()
    return [first] if re.fullmatch(r"[A-Z][\w.]*", first) else []


def tokens_used(markup: str) -> list[str]:
    """Design-token names referenced as CSS custom properties in the markup."""
    raw = re.findall(r"var\(--([A-Za-z0-9_\\/-]+)", markup)
    return sorted({name.replace("\\/", "/").replace("\\", "") for name in raw})
