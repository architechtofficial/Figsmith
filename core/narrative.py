"""Turns a tool call into a sentence a non-developer can read.

The user does not read code. When the stream shows `view · core/skills/
component-docs/references/components/table.md` they learn nothing — yet that
line is the most convincing moment in the product: the agent is not inventing
the table from memory, it is opening the design system's table document.

The output is **one full sentence**: capitalised, past tense, ending in a
period. An earlier version produced broken fragments like "read — grid
system"; fine as a log line, but not something you read in a chat. Objects are
spelled out in a table rather than derived from the file name, and paths that
fall outside the table become "… file".

The raw name is not lost. It stays in the event's data, so anyone who wants to
audit can open the same file; only the sentence shown on screen changes.
"""

from __future__ import annotations

import pathlib
import re

# Readable names for the skill folders. Folder names are generated elsewhere and
# stay as they are; the values slot straight into "Opened the … skill."
_SKILL_NAME = {
    "design-system-core": "rules",
    "component-docs": "component docs",
    "screen-patterns": "screen patterns",
}

_PATTERN_NAME = {
    "list-pattern": "the list pattern",
    "form-flow-pattern": "the form flow pattern",
    "detail-pattern": "the detail pattern",
    "filter-pattern": "the filter pattern",
    "selection-pattern": "the selection pattern",
    "empty-state-pattern": "the empty state pattern",
    "action-list-pattern": "the action list pattern",
}

_LAYOUT_NAME = {
    "grid": "the grid system",
    "container": "the content area rules",
    "navigation": "the navigation measurements",
    "responsive-rules": "the responsive rules",
}

_READ = {"view", "read", "cat", "open", "read_file"}
_WRITE = {"create", "write", "write_file"}
_EDIT = {"apply_patch", "str_replace", "edit", "edit_file"}

# The screen itself is handled separately: "wrote the screen" is not the same
# as "wrote a file", and the first is the sentence the user expects.
_SCREEN = "the screen"


def _capitalize(sentence: str) -> str:
    """Uppercases the first letter only. `capitalize()` is not used: it
    lowercases the rest and used to mangle code names like `TextField`."""
    if not sentence:
        return sentence
    return sentence[0].upper() + sentence[1:]


def _object(target: str) -> str | None:
    """What a path is — the name of its content, not the file name."""
    if not target:
        return None
    path = pathlib.PurePosixPath(target.replace("\\", "/"))
    parts = path.parts
    name = path.stem

    if "skills" not in parts:
        if path.name == "screen.jsx":
            return _SCREEN
        if path.name == "index.html":
            return "the preview page"
        return None

    skill = ""
    for part in parts:
        if part in _SKILL_NAME:
            skill = _SKILL_NAME[part]
            break

    if path.name == "SKILL.md":
        return f"the {skill} skill" if skill else "the skill definition"
    if "layout" in parts:
        return _LAYOUT_NAME.get(name, f"the {name} layout rule")
    if name in _PATTERN_NAME:
        return _PATTERN_NAME[name]
    if "components" in parts:
        return f"the {name} component docs"
    if name in ("tokens", "tokenlar"):
        return "the color and size values"
    if name == "component-index":
        return "the component index"
    if "tokens" in parts:
        return f"the {name} token docs"
    return f"the {name} file"


def _command_meaning(command: str) -> str:
    """What the shell command does — not the command itself."""
    first = command.strip().split()[0] if command.strip() else ""
    if first in ("grep", "rg", "egrep"):
        if pattern := re.search(r'"([^"]{2,60})"|\'([^\']{2,60})\'', command):
            needle = pattern.group(1) or pattern.group(2)
            return f"Searched the design system for “{needle}”."
        return "Searched the design system."
    if first in ("ls", "find", "tree"):
        return "Looked at which files the design system has."
    if first in ("cat", "head", "tail", "sed"):
        return "Looked at the contents of a file."
    if first == "cd":
        return "Moved to the working folder."
    if first in ("mkdir", "cp", "mv", "touch"):
        return "Organised some files."
    return f"Ran the “{first}” command." if first else "Ran a command."


def humanize(tool: str, target: str, kind: str, command: str = "") -> str:
    """One sentence: what the agent did in this step.

    The sentence is in the past tense: what builds up in the stream is a log
    that is read afterwards, not something happening right now.
    """
    tool = (tool or "").lower()
    obj = _object(target) if kind == "path" else None

    if tool in _READ:
        if obj:
            return _capitalize(f"read {obj}.")
        return f"Read the “{target}” file." if target else "Read a file."

    if tool in _WRITE:
        if obj == _SCREEN:
            return "Wrote the screen to a file."
        if obj:
            return _capitalize(f"wrote {obj}.")
        return f"Wrote the “{target}” file." if target else "Wrote a file."

    if tool in _EDIT:
        if obj == _SCREEN:
            return "Edited the screen."
        if obj:
            return _capitalize(f"edited {obj}.")
        return f"Edited the “{target}” file." if target else "Edited a file."

    if tool in ("bash", "shell", "run", "terminal"):
        return _command_meaning(command or target)

    if tool == "skill":
        if target:
            return _capitalize(f"opened the {_SKILL_NAME.get(target, target)} skill.")
        return "Opened a skill."

    if obj:
        return _capitalize(f"inspected {obj}.")
    return f"Ran the “{tool}” tool." if tool else "Ran a tool."
