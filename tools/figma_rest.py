"""Read a whole Figma file through the REST API.

Why this exists alongside the MCP client
----------------------------------------
The Dev Mode MCP server only serves pages the desktop app has loaded into
memory. A page nobody has opened returns a single childless node, and
`get_design_context` errors outright. Sweeping an 81-page design system that
way would require opening every page by hand.

`GET /v1/files/{key}` has no such limit: one request returns the entire
document regardless of what the desktop app is showing. It also includes text
node content (`characters`), which the MCP metadata omits — so documentation
panels can be read directly instead of round-tripping through
`get_design_context` for every panel.

Requires a Figma personal access token with `file_content:read`.
Set it as FIGMA_TOKEN.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from tools.figma_tree import Node

API = "https://api.figma.com/v1"

# REST node types mapped onto the tags the MCP metadata dialect uses, so the
# tree helpers (variant_values, component_frames, documentation_groups) work
# unchanged against either source.
TAG_BY_TYPE = {
    "DOCUMENT": "document",
    "CANVAS": "canvas",
    "FRAME": "frame",
    "GROUP": "frame",
    "SECTION": "section",
    "COMPONENT": "symbol",
    "COMPONENT_SET": "symbol",
    "INSTANCE": "instance",
    "TEXT": "text",
}


class FigmaRestError(RuntimeError):
    pass


def fetch_file(file_key: str, token: str | None = None, timeout: int = 300) -> dict:
    token = token or os.environ.get("FIGMA_TOKEN")
    if not token:
        raise FigmaRestError("FIGMA_TOKEN is not set")

    request = urllib.request.Request(
        f"{API}/files/{file_key}",
        headers={"X-Figma-Token": token},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:200]
        raise FigmaRestError(f"HTTP {error.code}: {detail}") from error


def to_tree(rest_node: dict, depth: int = 0) -> Node:
    """Convert a REST document node into the shared `Node` tree."""
    node = Node(
        tag=TAG_BY_TYPE.get(rest_node.get("type", ""), rest_node.get("type", "").lower()),
        id=rest_node.get("id", ""),
        name=rest_node.get("name", ""),
        depth=depth,
    )
    # Text content is the reason REST beats MCP for reading documentation
    # panels; carry it on the node so callers need no second request.
    if characters := rest_node.get("characters"):
        node.text = characters
    # Hidden nodes are how the documentation template marks unused property
    # slots, so visibility is load-bearing rather than cosmetic here.
    node.visible = rest_node.get("visible", True)
    node.children = [to_tree(child, depth + 1) for child in rest_node.get("children", [])]
    return node


def document(file_key: str, token: str | None = None) -> Node:
    payload = fetch_file(file_key, token)
    return to_tree(payload["document"])
