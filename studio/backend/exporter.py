"""Turn a generated screen into a file a developer can paste into a project.

`screen.jsx` is written to be embedded in our preview shell, where React and
Material UI are already globals — so the agent is told not to write `import`
lines, and it does not. That makes the file useless outside the shell, which
is a problem the moment a UI team member in the meeting asks for the code.

Adding the header back is mechanical: the components a screen uses are visible
in its own JSX, and the ones Material UI provides are known from the preview
shell's import list. Nothing is guessed.

What is deliberately not done
-----------------------------
No zip, no `package.json`, no build config. A zip implies a project; this is a
starting point for someone who already has one. One file they can paste is
both more honest about what this is and more likely to be used.
"""

from __future__ import annotations

import re

from core import paths

TEMPLATE = paths.TEMPLATE

_SHELL_RE = re.compile(r"const\s*\{(.+?)\}\s*=\s*MaterialUI", re.S)
_ELEMENT_RE = re.compile(r"<([A-Z][A-Za-z0-9]*)")
_HOOK_RE = re.compile(r"\b(useState|useEffect|useMemo|useCallback|useRef)\s*\(")

HEADER = """// {title}
// Generated with Figsmith — {date}{engine}
//
// This file is a starting draft. The sample data lives inside the component;
// remove it when you connect a real service.
"""


def mui_names() -> set[str]:
    """Components Material UI provides, from the preview shell's own list."""
    if not TEMPLATE.exists():
        return set()
    match = _SHELL_RE.search(TEMPLATE.read_text(encoding="utf-8"))
    return {n.strip() for n in match.group(1).split(",") if n.strip()} if match else set()


def convert(source: str, title: str = "", date: str = "", engine: str = "") -> str:
    """`screen.jsx` as a standalone module: imports added, default export."""
    available = mui_names()
    used = sorted({n for n in _ELEMENT_RE.findall(source) if n in available})
    hooks = sorted(set(_HOOK_RE.findall(source)))

    lines = [HEADER.format(
        title=title or "Generated screen",
        date=date or "",
        engine=f" · {engine}" if engine else "",
    )]
    lines.append(f"import React{', { ' + ', '.join(hooks) + ' }' if hooks else ''} from 'react';")
    if used:
        # Wrapped at a readable width rather than one long line.
        row, width = [], 0
        chunks = []
        for name in used:
            if width + len(name) > 68:
                chunks.append(", ".join(row))
                row, width = [], 0
            row.append(name)
            width += len(name) + 2
        if row:
            chunks.append(", ".join(row))
        body = ",\n  ".join(chunks)
        lines.append(f"import {{\n  {body},\n}} from '@mui/material';")
    lines.append("")
    # The shell renders `<Screen />`; a module has to say so itself.
    lines.append(source.strip().replace("function Screen(", "export default function Screen(", 1))
    lines.append("")
    return "\n".join(lines)
