"""What every engine does with a screen, regardless of how it produced one.

An engine's job is narrow: turn a sentence into `screen.jsx`. Everything
around that — where the file goes, how it becomes a page, what counts as
correct — must be identical across engines or the comparison between them
measures our plumbing instead of the engines.

So this module owns the artifact, and an engine owns only the conversation.

    target = prepare(prompt)              # out/<slug>/, previous run archived
    ...                                   # engine writes target/screen.jsx
    assemble(target, prompt)              # screen.jsx -> index.html
    problems = verify(target)             # static gate, then render gate

`verify` blocks: Playwright's sync API cannot run inside an asyncio loop, so an
async engine hands it to a thread.

Versions
--------
The newest screen always sits at the root of `out/<slug>/`, and every earlier
one is moved into `v1/`, `v2/`, … as it is superseded. Newest-at-root is what
lets the gallery, the preview iframe, the download and both gates keep the
paths they already use — a version is something you opt into looking at, not
something every reader has to learn about.
"""

from __future__ import annotations

import asyncio
import collections
import difflib
import html
import importlib
import itertools
import json
import os
import pathlib
import re
import shutil
import threading
import unicodedata

from core import fileio, paths, skills_repo
from core.verify import check as static_gate
from core.verify import render as render_gate

ROOT = paths.ROOT

# The skills are read from the generated folder; one env var points elsewhere,
# and every engine reads the same one.
SKILLS_DIR = pathlib.Path(os.environ.get("FIGSMITH_SKILLS_DIR", ROOT / "core" / "skills"))
TEMPLATE = ROOT / "core" / "template" / "index.html"
# The shell's data: title, navigation, menu rows and their icons. It used to be
# fixed JSX inside the template; to make it selectable and editable from the
# studio it had to become data. Both are written at run time; their location is
# in `paths`.
SHELL_FILE = paths.SHELL
OUT_DIR = paths.OUT
SCREEN_FILE = "screen.jsx"
REPORT_FILE = "report.md"
PAGE_FILE = "index.html"
PREVIEW_FILE = "preview.png"
NOTE_FILE = "run.json"

# Everything a finished run leaves behind. Archived together or not at all: a
# version showing last week's screenshot beside this week's report would be
# worse than having no history.
ARTIFACTS = (SCREEN_FILE, PAGE_FILE, REPORT_FILE, PREVIEW_FILE, NOTE_FILE)
# Numbers of the versions hidden from the strip. At the root of the screen, not archived.
HIDDEN_FILE = "hidden.json"

# Reference images the user attaches to a request. They live in the screen's
# folder, at the root — they are not archived with `ARTIFACTS`, because they are
# the input of a turn, not its output: a screenshot given as "make it look like
# this" is still that screen's reference in the third turn. Moved into v3/ with
# the version, the fourth turn would point at a file that is no longer there.
IMAGE_DIR = "images"
# The formats the model can see. No SVG: it is text-based, can run script in the
# browser, and is no vision model's input.
IMAGE_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}
# How many images per turn, and how many bytes each. The limit itself is
# arbitrary; having a limit is not: twelve screenshots in one turn silently
# double both the context window and the bill.
IMAGE_MAX_COUNT = 4
IMAGE_MAX_BYTES = 6 * 1024 * 1024

# Pointing at another screen as a reference: "make it like the campaign list".
# Its source is copied into this folder at the start of the turn, at the root
# and unarchived for the same reason as the images — with one difference: the
# copy is a snapshot of that moment. Even if the reference screen changes
# later, what this screen was made from must not. Two limits: the agent reads
# the file whole, and a screen is easily 500 lines.
REFERENCE_DIR = "references"
REFERENCE_MAX_COUNT = 2
REFERENCE_MAX_BYTES = 200 * 1024

# Documents attached to a request — PDF, Excel, Word... They sit in the same
# place for the same reason as the images: the input of a turn, and the source
# of that screen in later turns. The original and the text version the agent
# reads (`<name>.txt`) sit side by side: one answers "what did the user give",
# the other "what did the agent see".
DOCUMENT_DIR = "documents"
DOCUMENT_MAX_COUNT = 3
DOCUMENT_MAX_BYTES = 15 * 1024 * 1024

_VERSION_DIR = re.compile(r"^v(\d+)$")

# Past two rounds the model tends to thrash rather than converge, and the
# honest outcome is to report what still fails.
MAX_REPAIR_ROUNDS = 2

# `ı`, `ş` and `ğ` have no Unicode decomposition, so NFKD leaves them intact
# and the ASCII fold then drops them outright: "kayıtlı talimatları" became
# "kaytl talimatlar". The slug is shown to the user in the studio, so it has
# to stay readable.
TURKISH = str.maketrans("ıİşŞğĞçÇöÖüÜ", "iisSgGcCoOuU")

_JSX_BLOCK = re.compile(r"```(?:jsx|javascript|js)?\s*\n(function Screen\b.*?)```", re.S)


def slugify(text: str, limit: int = 48) -> str:
    ascii_text = (
        unicodedata.normalize("NFKD", text.translate(TURKISH).lower())
        .encode("ascii", "ignore")
        .decode()
    )
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    return slug[:limit] or "screen"


BRIEF = paths.BRIEF


def brief(engine_id: str) -> str:
    """The agent's instructions: the shared brief plus how this engine writes.

    Almost nothing about the job depends on the engine — the design system, the
    rules, the report format are the same whoever produces the screen. Only the
    mechanics of putting bytes on disk differ, because some engines ship file
    tools and others do not.

    Keeping one brief matters for the comparison: two copies drift within a
    week, and then the benchmark measures which prompt was edited last rather
    than which engine is better.
    """
    return BRIEF.read_text(encoding="utf-8").replace(
        "__WRITING__", paths.engine_writing(engine_id).read_text(encoding="utf-8").strip())


def versions(target: pathlib.Path) -> list[int]:
    """Archived version numbers under a screen folder, oldest first."""
    # The name is checked first: most entries in the folder (screen, report,
    # images) are not `vN`, and asking each one "is it a folder" is a separate
    # call on a network share. `scandir` returns the type with the listing on
    # most file systems.
    try:
        with os.scandir(target) as entries:
            found = [int(match.group(1)) for entry in entries
                     if (match := _VERSION_DIR.match(entry.name)) and entry.is_dir()]
    except (FileNotFoundError, NotADirectoryError):
        return []
    return sorted(found)


def current_version(target: pathlib.Path, archived: list[int] | None = None) -> int:
    """Which version the screen at the root of `target` is.

    One past the highest archived number: the root is always the newest, and
    archiving is what assigns a number, so nothing has to be renumbered when a
    new turn lands. `archived` is `versions(target)` when the caller already
    has it.
    """
    if archived is None:
        archived = versions(target)
    return (archived[-1] if archived else 0) + 1


def version_state(target: pathlib.Path) -> tuple[int, list[int], list[int]]:
    """(current, archived, hidden) — with the folder listed once.

    The gallery asks for all three per screen. Three separate calls listed the
    same folder three times (`hidden_versions` once more): hundreds of
    directory reads over a hundred screens, seconds on a network share.
    """
    archived = versions(target)
    return (current_version(target, archived), archived,
            hidden_versions(target, archived))


def archive(target: pathlib.Path) -> pathlib.Path | None:
    """Move the screen currently at the root into the next `vN/`.

    Returns the folder it was moved to, or None when there was nothing to keep.

    Called before every run so that no turn destroys the one before it. This
    used to be an `unlink`, which made the product's central promise
    impossible: asking for a change re-derived the same slug and deleted the
    screen the user was looking at.
    """
    if not any((target / name).exists() for name in (SCREEN_FILE, PAGE_FILE)):
        return None
    folder = target / f"v{current_version(target)}"
    folder.mkdir(parents=True, exist_ok=True)
    for name in ARTIFACTS:
        source = target / name
        if source.exists():
            source.replace(folder / name)
    return folder


def restore(target: pathlib.Path) -> int | None:
    """Put the newest archived version back at the root, if the root is empty.

    The counterpart to `archive`, for a turn that produced nothing. Without it
    a failed follow-up would take the screen off the gallery — the user asked
    for one change and appears to have lost the whole thing, while the file is
    in fact sitting one folder down. Returns the version number restored.
    """
    if (target / PAGE_FILE).exists():
        return None
    archived = versions(target)
    if not archived:
        return None
    newest = archived[-1]
    folder = target / f"v{newest}"
    for name in ARTIFACTS:
        source = folder / name
        if source.exists():
            source.replace(target / name)
    # Only if it emptied: a stray file means something else is in there and
    # deleting the folder would lose it.
    if not any(folder.iterdir()):
        folder.rmdir()
    return newest


def revert(target: pathlib.Path, number: int) -> int | None:
    """Bring an archived version back to the root as the newest one.

    This is the only honest way to go back: not by *deleting* newer versions
    but by copying the old one forward. The strip grows v1 · v2 · v3 · v4 and v4
    is really v2 — so the revert itself stays in the history and can be undone
    too. Had we overwritten, a "went back to the wrong version" mistake would be
    unrepairable.

    Returns the new current version number, or None if there is no such
    version or it holds no screen.
    """
    folder = target / f"v{number}"
    if not (folder / PAGE_FILE).exists():
        return None
    archive(target)
    # `copyfile`, not `copy2`: `copy2` copies permissions and times too, and on a
    # network share that metadata call can fail with EPERM. By this point
    # `archive` has already moved the current screen; a copy cut short would
    # drop the screen from the gallery.
    for name in ARTIFACTS:
        source = folder / name
        if source.exists():
            shutil.copyfile(source, target / name)
    return current_version(target)


def hidden_versions(target: pathlib.Path,
                    archived: list[int] | None = None) -> list[int]:
    """Versions the user hid from the strip, oldest first.

    Hiding is not deleting: the folder stays on disk, it just does not show in
    the strip. Deleting would shift the numbers — the current version's number
    derives from the highest archive, so deleting v5 would turn v6 into
    "Version 5" — and a wrongly deleted version would not come back. The record
    sits at the root; it is not in `ARTIFACTS`, so it is not moved along with
    archiving.
    """
    try:
        found = json.loads((target / HIDDEN_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    existing = set(versions(target) if archived is None else archived)
    return sorted({n for n in found if isinstance(n, int) and n in existing})


def set_hidden(target: pathlib.Path, number: int, hidden: bool) -> list[int] | None:
    """Hide or unhide an archived version. None if it cannot be hidden.

    The current version cannot be hidden: asking for a change writes over it, so
    work would be going on top of a hidden version. You have to go back to
    another version first.
    """
    if number not in versions(target):
        return None
    current = set(hidden_versions(target))
    if hidden:
        current.add(number)
    else:
        current.discard(number)
    fileio.write_atomic(target / HIDDEN_FILE, json.dumps(sorted(current)) + "\n")
    return sorted(current)


_TITLE = re.compile(r"<title>(.*?)</title>", re.S)


def page_title(target: pathlib.Path) -> str:
    """The title already on the page, so a rebuild does not lose it.

    It sits escaped on the page; it is returned unescaped so that `assemble`
    does not escape it a second time (`&` → `&amp;amp;`).
    """
    try:
        match = _TITLE.search((target / PAGE_FILE).read_text(encoding="utf-8"))
        return html.unescape(match.group(1).strip()) if match else ""
    except OSError:
        return ""


def first_request(target: pathlib.Path) -> str:
    """The screen's first request, from `run.json` — the source of the page title.

    While a turn is running, the root note sits in the archive (`prepare` moved
    it along with the screen), so the newest archive's one counts. With no note
    at all — the first turn itself, or a screen from the time the studio left no
    note — empty.
    """
    def places():
        yield target
        # The archive is only listed when the root has no note: not needed in
        # most calls.
        yield from (target / f"v{n}" for n in reversed(versions(target)))

    for place in places():
        try:
            note = json.loads((place / NOTE_FILE).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        request = note.get("request") or (note.get("turns") or [""])[0]
        return str(request or "").strip()
    return ""


def edit_text(target: pathlib.Path, old: str, new: str,
              tag: str = "") -> str | None:
    """Replace one literal string in the component and rebuild the page.

    Running the model to fix a label is wasteful: thirty seconds, a pile of
    tokens and the risk of the rest of the screen changing — all to turn
    "Filter" into "Search". The text sits verbatim in `screen.jsx`; fixing it is
    a string replacement.

    The single-match requirement is deliberate: if the same text appears in two
    places on the screen it is unclear which is meant, and changing both would
    do something the user did not ask for. Then the job goes to the model.

    Returns None on success, or a sentence explaining why it did not happen.

    Every successful edit is a new version: before the file is touched, the
    screen at the root is archived. Until now it was written in place and could
    not be undone. An edit that is not found, ambiguous or rejected opens no
    version.
    """
    source_file = target / SCREEN_FILE
    try:
        source = source_file.read_text(encoding="utf-8")
    except OSError:
        return "The screen's source could not be read."
    if not old or old == new:
        return "The text did not change."
    # In JSX `{…}` is code and `<…>` a tag: a label edited to `{alert(1)}` runs
    # in the browser of everyone who opens the screen. The preview is isolated
    # now, but the render gate also runs the same code on the server's machine.
    if any(ch in new for ch in "{}<>"):
        return ("The new text cannot contain { } < > characters — in the "
                "screen's code they are read as code, not text.")
    # Putting `javascript:` in place of an `href` string runs code on click. The
    # browser swallows whitespace and case in between.
    if "javascript:" in re.sub(r"\s+", "", new).lower():
        return "The new text cannot contain “javascript:” — in a link it runs as code."

    # The same word can appear both in a heading and in sample data: "Name" once
    # in the table header, three times in the rows. A raw search cannot tell
    # them apart and said "unclear" — yet in JSX a text node sits as `>Name<`
    # and a string literal sits in quotes. The narrowest pattern is tried
    # first, and the first pattern that gives a single match wins.
    # The narrowest pattern is the component itself: the same word can appear
    # both in `<TableCell>Name</TableCell>` and in `<Typography>Name</Typography>`
    # and the browser knows which one was double-clicked. `>text<` could not
    # tell them apart.
    #
    # The third field is the characters that would close the text where the
    # match sits. `{ }` is not needed in a string literal: writing
    # `x' + alert(1) + '` in place of `'Filter'` escapes the literal and runs
    # code. In a text node a quote is harmless.
    replaced = closers = None
    found = 0
    if tag and tag.isalnum():
        pattern = re.compile(rf"(<{tag}\b[^>]*>\s*){re.escape(old)}(\s*</{tag}>)")
        matches = pattern.findall(source)
        found = max(found, len(matches))
        if len(matches) == 1:
            replaced = pattern.sub(lambda m: m.group(1) + new + m.group(2), source, count=1)
            closers = ""

    # Raw text whose position is unclear is not a candidate: any string that
    # appears once in code such as `setStep(1)` could be changed as "text".
    # Instead, a JSX text node broken across lines —
    # `<Typography>\n  Title\n</Typography>` — with its whitespace preserved.
    candidates = [
        (f">{old}<", f">{new}<", ""),               # JSX text node
        (re.compile(rf">(\s*){re.escape(old)}(\s*)<"),
         lambda m: f">{m.group(1)}{new}{m.group(2)}<", ""),  # text node broken across lines
        (f'"{old}"', f'"{new}"', '"\\\n\r'),        # double-quoted string
        (f"'{old}'", f"'{new}'", "'\\\n\r"),        # single-quoted string
    ]
    for pattern, replacement, closing in candidates:
        if replaced is not None:
            break
        is_regex = isinstance(pattern, re.Pattern)
        count = len(pattern.findall(source)) if is_regex else source.count(pattern)
        found = max(found, count)
        if count == 1:
            replaced = (pattern.sub(replacement, source, count=1) if is_regex
                        else source.replace(pattern, replacement, 1))
            closers = closing

    if replaced is None:
        if found == 0:
            return (f"“{old}” was not found in the screen's source — "
                    "the text may be written in pieces in the code.")
        return (f"“{old}” appears {found} times in the source and which one is "
                "meant cannot be told apart. Ask for it in chat.")
    if ch := next((ch for ch in new if ch in closers), None):
        shown = {"\n": "line break", "\r": "line break"}.get(ch, ch)
        return (f"“{old}” sits inside quotes in the code and the {shown} in the "
                "new text would close them. Ask for it in chat.")

    if error := _take_version(target):
        return error
    fileio.write_atomic(source_file, replaced)
    assemble(target, page_title(target))
    return None


def _take_version(target: pathlib.Path) -> str | None:
    """Archive the root screen as a new version and put a copy back in its place.

    The same path as `revert`: `archive` moves the files, and the copies copied
    back are the ones that will be edited. `copyfile`, not `copy2` — on a
    network share the permission/time copy can fail with EPERM. If the copies
    are cut short, the archive is moved back as it was: with an empty root the
    screen would drop out of the gallery.
    """
    folder = archive(target)
    if folder is None:
        return None
    try:
        for name in ARTIFACTS:
            if (folder / name).exists():
                shutil.copyfile(folder / name, target / name)
    except OSError:
        try:
            for name in ARTIFACTS:
                if (folder / name).exists():
                    (folder / name).replace(target / name)
            folder.rmdir()
        except OSError:
            pass  # best effort: a file that cannot be moved stays in the archive, not lost
        return "Could not take a version; the text did not change."
    return None


def prepare(prompt: str, parent: str | None = None) -> pathlib.Path:
    """The output directory for a run, with any previous screen archived.

    Also the one place every engine passes through before it starts, so the
    skills are refreshed here rather than in three engines that would drift.

    `parent` is the slug of a screen being iterated on: the new turn lands in
    that folder rather than one derived from the prompt, because "move the card
    to the right" slugifies to something that has nothing to do with the screen
    it edits.
    Without it a follow-up would silently start a second, unrelated screen.

    Whatever was at the root is moved aside first. Left in place it gets graded
    as this run's output: a run that produced nothing once reported "421 lines ·
    matches the design system". A gate that can pass without the run having
    written anything is worse than no gate.

    A new request (no `parent`) never lands in an existing folder: see
    `_new_folder`.
    """
    skills_repo.ensure_fresh()
    if not parent:
        return _new_folder(slugify(prompt))
    target = OUT_DIR / parent
    target.mkdir(parents=True, exist_ok=True)
    archive(target)
    return target


def _new_folder(slug: str, limit: int = 48) -> pathlib.Path:
    """A new folder for this run: `slug`, or `slug-2`, `slug-3`… if taken.

    The folder name is the first 48 characters of the request. Two people using
    the same example prompt or the same long opening sentence ended up in the
    same folder and became each other's versions; `remember` also carried the
    first person's turns into the second's screen.

    The folder is taken with `exist_ok=False`, not by checking "does it exist"
    and creating afterwards: of two identical requests arriving at once, only
    one can take a name and the other moves on to the next. On SMB too, `mkdir`
    is a single atomic operation. The suffix stays inside the limit and what
    gets cut is the end of the slug — if the suffix were cut, `-12` would become
    `-1` and collide again.
    """
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for index in itertools.count(1):
        name = slug if index == 1 else slug[: limit - len(f"-{index}")].rstrip("-") + f"-{index}"
        target = OUT_DIR / name
        try:
            target.mkdir()
        except FileExistsError:
            continue
        return target


def save_images(target: pathlib.Path,
                images: list[tuple[str, bytes]]) -> list[pathlib.Path]:
    """Write the reference images that came with the turn into the screen's folder, return their paths.

    They sit on disk because it is the persistent artifact, as everywhere in the
    product: the next turn opens a new session and has nowhere else to find the
    screenshot the user gave two turns ago. Also, the answer to "what was this
    screen made from" is right there for anyone who opens the folder.
    """
    if not images:
        return []
    folder = target / IMAGE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    # Numbering starts one past the highest in the folder: an image added in the
    # second turn to the same screen must not overwrite the first one's.
    existing = [int(m.group(1)) for f in folder.glob("g*")
                if (m := re.match(r"^g(\d+)", f.name))]
    index = max(existing, default=0)
    paths_out: list[pathlib.Path] = []
    for mime, data in images:
        suffix = IMAGE_TYPES.get(mime)
        if not suffix:
            continue
        index += 1
        path = folder / f"g{index}{suffix}"
        try:
            path.write_bytes(data)
        except OSError:
            continue  # if one image could not be written, the turn runs anyway
        paths_out.append(path)
    return paths_out


def saved_images(target: pathlib.Path) -> list[pathlib.Path]:
    """All images in the screen's folder, in the order they were added."""
    folder = target / IMAGE_DIR
    if not folder.is_dir():
        return []
    def order(path: pathlib.Path) -> int:
        m = re.match(r"^g(\d+)", path.name)
        return int(m.group(1)) if m else 0
    return sorted((f for f in folder.iterdir() if f.suffix in IMAGE_TYPES.values()),
                  key=order)


def image_note(target: pathlib.Path, paths_in: list[pathlib.Path]) -> str:
    """The line that describes the images to the agent — the same sentence in every engine.

    The image goes along with the message; this line says what it is. When that
    is not said, the model has taken the image for "the screen to be produced"
    and tried to copy it exactly, and has also ignored the design system
    altogether.

    There are two uses and both are stated. This line once only said
    "reference, do not copy"; when the user attached an image and said "put it
    here", the agent had no way to put it on the screen — the instruction
    explicitly told it not to. The image already sits in the screen's folder and
    the preview is served from that folder; all that was missing was telling it
    the path.

    Images added in earlier turns are counted too: every turn is a new session,
    and for "put the picture I gave two turns ago under the title" the agent has
    nowhere else to learn that file's name.
    """
    new = {p.name for p in paths_in}
    old = [p for p in saved_images(target) if p.name not in new]
    if not paths_in and not old:
        return ""
    path = lambda p: f"{IMAGE_DIR}/{p.name}"
    parts: list[str] = []
    if paths_in:
        single = len(paths_in) == 1
        parts.append(
            f"In this turn the user attached {'an image' if single else str(len(paths_in)) + ' images'} "
            f"({', '.join(path(p) for p in paths_in)}); "
            f"{'it is' if single else 'they are'} attached to this message and you can see "
            f"{'it' if single else 'them'}."
        )
    if old:
        parts.append(
            "This screen's folder also holds images attached in earlier turns: "
            + ", ".join(path(p) for p in old)
            + ". They are not attached to this turn; if the user says \"the previous "
            "picture\" or \"that image\", they mean these."
        )
    example = path((paths_in or old)[0])
    parts.append(
        "An image has two uses; decide which one from the request:\n"
        "1. **Content to put on the screen.** If the request says to put, place "
        "or use the image somewhere (\"put it here\", \"use it as the banner\", "
        "\"this is the campaign image\", \"this is the logo\", in place of / inside "
        "the selected component): add the image as the file itself — "
        f"`<Box component=\"img\" src=\"{example}\" alt=\"<short description>\" "
        "sx={{ display: 'block', width: '100%', height: 'auto', objectFit: 'cover', "
        "borderRadius: 1 }} />` (inside a card, `CardMedia` works too, "
        f"`image=\"{example}\"`). The path is exactly this: relative, with its name "
        "in the folder. Do not turn it into an absolute address, base64 or an "
        "external link; do not try to redraw the image or turn the text in it into "
        "code. The size and ratio are decided by the area it is placed in.\n"
        "2. **Reference.** If the request says \"make it like this\", \"look like "
        "that screen\", or does not say where the image goes, look at it as a "
        "screenshot: the layout, the field order, which information stands out. "
        "Do not copy it exactly and do not carry over its colors, fonts or "
        "component styles — the screen is written to the design system, not to "
        "the image.\n"
        "If the request describes a place, (1) applies. In your report, say in one "
        "sentence which of the two you used the image as."
    )
    return "\n\n" + "\n\n".join(parts)


def save_references(target: pathlib.Path,
                    references: list[dict]) -> list[pathlib.Path]:
    """Write the source of the screens pointed at as references into this screen's folder.

    `references` come from the studio already validated: `{slug, title, place, source}`.
    The agent's file tools only see its own folder; the way it can read another
    screen's `screen.jsx` is for the copy to be here. Embedding it in the message
    would also work, but two 500-line screens would multiply the request by ten
    and be a path left for the same reason in the follow-up turn.
    """
    if not references:
        return []
    folder = target / REFERENCE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    paths_out: list[pathlib.Path] = []
    for ref in references[:REFERENCE_MAX_COUNT]:
        path = folder / f"{ref['slug']}.jsx"
        try:
            path.write_text(ref["source"], encoding="utf-8")
        except OSError:
            continue  # if one copy could not be written, the turn runs anyway
        paths_out.append(path)
    return paths_out


def reference_note(references: list[dict], paths_in: list[pathlib.Path]) -> str:
    """The paragraph that describes the reference screens to the agent — the same in every engine.

    The same lesson as the image note: a reference whose purpose is not stated
    is either copied exactly or ignored by the model. Here there is a third
    trap — the reference screen was also written with the design system, so if
    copied it passes the checks; but someone who says "make it like the campaign
    list" does not want the campaign texts, they want the layout.
    """
    written = {p.stem for p in paths_in}
    lines = [
        f"- `{REFERENCE_DIR}/{r['slug']}.jsx` — “{r['title']}”"
        + (f" ({r['folder_path']})" if r.get("folder_path") else "")
        for r in references if r["slug"] in written
    ]
    if not lines:
        return ""
    single = len(lines) == 1
    return (
        "\n\n"
        + ("In this turn the user pointed at another screen in the studio as a "
           "reference; its source is in the working folder:" if single else
           "In this turn the user pointed at other screens in the studio as "
           "references; their sources are in the working folder:")
        + "\n" + "\n".join(lines) + "\n\n"
        + f"First read {'it' if single else 'them'} with your own tool. Choose how "
        "to use it from the request:\n"
        "1. If the request says what to take from the reference (\"make the top "
        "part like that one\", \"use its filter area\"), take only that part.\n"
        "2. If it does not, look at the reference's layout, section order, "
        "component choices and interaction pattern; make the screen resemble them.\n"
        "In both cases the content — headings, field names, sample data, texts — "
        "is written for this screen's own subject; do not carry over text that "
        "belongs to the reference's subject. The reference file is there to read: "
        f"do not edit it, the screen is written only to the `{SCREEN_FILE}` file. In "
        "your report, say in one sentence what you took from the reference."
    )


def _document_name(folder: pathlib.Path, name: str) -> str:
    """A name that is safe on disk and unique in the folder: "Customer List.xlsx" →
    "customer-list.xlsx", the second one "customer-list-2.xlsx"."""
    m = re.search(r"\.[A-Za-z0-9]+$", name)
    suffix = m.group(0).lower() if m else ""
    stem = slugify(name[: len(name) - len(suffix)] if suffix else name, 60) or "document"
    candidate, index = f"{stem}{suffix}", 1
    while (folder / candidate).exists():
        index += 1
        candidate = f"{stem}-{index}{suffix}"
    return candidate


def save_documents(target: pathlib.Path, documents: list[dict]) -> list[dict]:
    """Write the documents and their text versions into the screen's folder.

    `documents` come from the studio already converted to text:
    `{name, data, text, summary}`. Each returned record is
    `{name, summary, text_path}` — as much as the note needs.
    """
    if not documents:
        return []
    folder = target / DOCUMENT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    written: list[dict] = []
    for document in documents[:DOCUMENT_MAX_COUNT]:
        name = _document_name(folder, document["name"])
        try:
            (folder / name).write_bytes(document["data"])
            (folder / f"{name}.txt").write_text(document["text"], encoding="utf-8")
        except OSError:
            continue  # if one document could not be written, the turn runs anyway
        written.append({"name": document["name"], "summary": document["summary"],
                        "text_path": f"{DOCUMENT_DIR}/{name}.txt"})
    return written


def document_note(target: pathlib.Path, written: list[dict]) -> str:
    """The paragraph that describes the documents to the agent — the same in every engine.

    How it differs from an image: a document is not the screen's picture, it is
    the source of its content. A PDF holds a field list, rules, texts; an Excel
    file holds columns and rows. When this is not said, the agent either
    ignores the document or dumps the Excel file's two hundred rows onto the
    screen.
    """
    new = {w["text_path"] for w in written}
    folder = target / DOCUMENT_DIR
    old = sorted(f"{DOCUMENT_DIR}/{f.name}" for f in folder.glob("*.txt")
                 if f"{DOCUMENT_DIR}/{f.name}" not in new) if folder.is_dir() else []
    if not written and not old:
        return ""
    parts: list[str] = []
    if written:
        parts.append(
            "In this turn the user attached documents. Their text versions are in "
            "the working folder:\n" + "\n".join(
                f"- `{w['text_path']}` — “{w['name']}” ({w['summary']})" for w in written))
    if old:
        parts.append(
            "This screen's folder also holds documents attached in earlier turns: "
            + ", ".join(f"`{e}`" for e in old)
            + ". If the user says \"that document\" or \"the one in the PDF\", they mean these.")
    if written:
        parts.append(
            "First read the document with your own tool. The document is the source "
            "of the screen's **content**: field names, required fields, business "
            "rules, warning texts, table columns, sample data. If the request says "
            "what to take from the document, take that; if it does not, take what "
            "relates to the screen's subject.\n"
            "- Table data (Excel, CSV) stays on the screen as a few representative "
            "rows; do not dump all the rows into the code.\n"
            "- Do not carry over the document's own format — fonts, colors, page "
            "layout; the screen is written to the design system.\n"
            "- Do not invent a field or rule that is not in the document; write "
            "what you see missing as an open question in your report.\n"
            f"Do not edit the documents, the screen is written only to the `{SCREEN_FILE}` file. "
            "In your report, say in one sentence what you took from the document.")
    return "\n\n" + "\n\n".join(parts)


def clean_component(source: str) -> str:
    """Drop anything after the component code.

    The report belongs in chat, but agents also append it to the file, and a
    trailing `## Components Used` block is a syntax error to Babel. A
    line starting with `##` cannot occur in valid JSX at top level, so cutting
    there is safe — and being tolerant here is cheaper than relying on any
    model to never do it.
    """
    lines = source.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("##"):
            return "\n".join(lines[:index]).rstrip()
    return source.rstrip()


_REPORT_HEADING = re.compile(r"^##\s*Components Used", re.M)


def report_text(messages: list[str], stream: str = "") -> str:
    """The report out of a turn's messages — the last one, not all of them.

    The agent narrates while it works ("I'll start by loading the design
    system skills…", "Now I'll write the screen."), and every one of those is
    an assistant message. Joining them put that narration at the top of
    `report.md`, and the studio reads the first line of that file as the
    sentence it shows the user when a run ends — so a finished screen was
    announced with three lines of English process talk. The report is a single
    message and it carries the mandatory headings; that is what we keep.
    """
    for text in reversed(messages):
        if _REPORT_HEADING.search(text or ""):
            return (text or "").strip()
    for text in reversed(messages):
        if (text or "").strip():
            return (text or "").strip()
    return stream.strip()


# The report's two required sections. The Open Questions view
# (`studio/backend/report.py`) looks for these two headings; if one is dropped the
# screen silently disappears from that list.
REPORT_SECTIONS = ("## Components Used", "## Open Questions")
# The messages of the rounds the gates triggered (skill, repair) and the
# judge's notes sit under their own `## ` headings: added without one, they
# would count as items of the last section (Open Questions).
REPORT_LATER = "## Changes After Review"
REPORT_NOTES = "## Report — non-blocking rule notes"


_ITEM = re.compile(r"^\s*[-*]\s+(.*)$")


def _section_span(text: str, heading: str) -> tuple[int, int, int] | None:
    """(start, body start, end) of a section whose title is `heading`, at any level.

    `##` or `###`: the agent does not write the heading level the same every turn.
    """
    title = re.escape(heading.lstrip("# "))
    match = re.search(rf"^#{{2,}}\s*{title}[^\n]*$", text, re.M)
    if not match:
        return None
    end = text.find("\n## ", match.end())
    return match.start(), match.end(), len(text) if end == -1 else end


def _items(body: str) -> list[str]:
    items = [m.group(1).strip() for line in body.splitlines() if (m := _ITEM.match(line))]
    # "None" is the instructed way to say there are no open questions; it is not
    # an item. The Turkish "yok" is still accepted for reports written earlier.
    return [item for item in items if item.lower().strip(". ") not in ("none", "yok")]


def report_merge(report: str, message: str, label: str) -> str:
    """A later turn's message joined to the report it follows.

    Skill and repair rounds end with a short message ("fixed the findings").
    When that message replaced the report, the two required headings were lost —
    the screen dropped out of the Open Questions view and the record of what it
    used vanished.

    Even if the message carries the headings, it does not replace the report. In
    a real run the repair round wrote both headings, but under "Components Used"
    there was only the single component it had changed: a 262-line screen was
    summarised as "1 design system component" and the first round's open
    questions were lost. The turn's message is appended at the end, labelled with
    the turn it came from; its headings go one level down (`####`) so they do
    not compete with the real sections. The open questions it reports are joined
    into the real "Open Questions" section — the Open Questions view only reads
    that.
    """
    report, message = (report or "").strip(), (message or "").strip()
    if not message or message == report:
        return report
    if not report:
        return message

    base = report.split(f"\n{REPORT_LATER}", 1)[0]
    main = _section_span(base, REPORT_SECTIONS[1])
    incoming = _section_span(message, REPORT_SECTIONS[1])
    if main and incoming:
        start, body, end = incoming
        to_add = _items(message[body:end])
        message = (message[:start].rstrip() + "\n\n" + message[end:].lstrip("\n")).strip()
        start, body, end = main
        existing = _items(report[body:end])
        to_add = [item for item in to_add if item not in existing]
        if to_add:
            # If the single item is "None" it gets replaced; two "states" must
            # not sit side by side.
            lines = [line for line in report[body:end].strip("\n").splitlines()
                     if existing or not _ITEM.match(line)]
            new_body = "\n".join([*lines, *(f"- {item}" for item in to_add)]).strip("\n")
            rest = report[end:].lstrip("\n")
            report = report[:body] + "\n" + new_body + ("\n\n" + rest if rest else "")
        if not message:
            return report

    addendum = f"### {label}\n\n" + re.sub(r"^#{1,3} ", "#### ", message, flags=re.M)
    if REPORT_LATER in report:
        return f"{report}\n\n{addendum}"
    return f"{report}\n\n{REPORT_LATER}\n\n{addendum}"


def _report_section(text: str, heading: str) -> tuple[str, str] | None:
    """(heading line, body) of one section, found the way `report.py` finds it.

    The same search (`find`) and the same boundary (the next `## `) on purpose:
    the carried section must be exactly the section the Open Questions view
    sees in that file.
    """
    start = text.find(heading)
    if start == -1:
        return None
    end = text.find("\n", start)
    end = len(text) if end == -1 else end
    return text[start:end].strip(), text[end:].split("\n## ", 1)[0].strip()


def report_carry(target: pathlib.Path, report: str) -> str:
    """Bring the mandatory sections forward from the previous version's report.

    On a follow-up turn the report is deliberately asked to be one sentence
    (`iterate_prompt`): describing the screen from scratch is both tokens and
    repetition for the reader. But the Open Questions view only reads the
    root `report.md`, so a one-sentence turn dropped the screen from that list.
    A section not written this turn is carried over as it was in the newest
    archive (`vN/report.md`), and it says it was carried — so as not to present
    a list nobody rewrote this turn as this turn's declaration.

    Only to be called on a follow-up turn: a screen built from scratch with the
    same request must not inherit the previous screen's component list.
    """
    # Only the report's main part is looked at: the "Components Used" in a
    # repair round's addendum (demoted one level) only counts what that turn
    # changed, and does not stand in for the screen's component list.
    base = report.split(f"\n{REPORT_LATER}", 1)[0]
    missing = [h for h in REPORT_SECTIONS if not _section_span(base, h)]
    archived = versions(target)
    if not missing or not archived:
        return report
    try:
        previous = (target / f"v{archived[-1]}" / REPORT_FILE).read_text(encoding="utf-8")
    except OSError:
        return report
    carried = []
    for heading in missing:
        if found := _report_section(previous, heading):
            line, body = found
            carried.append(f"{line}\n\n_Carried over from the v{archived[-1]} report; this turn only "
                           f"reported the change._\n\n{body}".rstrip())
    if not carried:
        return report
    # The carried sections go right under the report's first sentence: that
    # sentence is the summary the studio shows the user and must come before
    # the sections.
    first = re.search(r"^## ", report, re.M)
    lead = (report[:first.start()] if first else report).strip()
    rest = report[first.start():].strip() if first else ""
    return "\n\n".join(part for part in (lead, *carried, rest) if part) + "\n"


def report_with_notes(report: str, notes: list[str]) -> str:
    """The judge's non-blocking notes, at the end of the final report.

    The notes used to be appended to the file in the judge round, and the file
    was rewritten from scratch at the end of the run: no report carried them.
    The report is now written once, at the very end, and the notes are the last
    judge round's — if a repair round changed the screen, earlier notes describe
    a screen that no longer exists.
    """
    report = (report or "").strip()
    if not notes:
        return report + "\n" if report else ""
    return (report + "\n\n" if report else "") + REPORT_NOTES + "\n\n" + "\n".join(
        f"- {note}" for note in notes) + "\n"


def extract_screen(response: str) -> str | None:
    """A screen component out of a reply, if the agent answered in chat."""
    if match := _JSX_BLOCK.search(response):
        return match.group(1).strip()
    start = response.find("function Screen")
    return response[start:].strip() if start != -1 else None


def shell_data() -> dict:
    """The shell's data, or an empty shell if the file is missing/broken.

    Returning empty does not leave the page blank: the template carries its own
    defaults. Not being able to render every screen because of one broken JSON
    costs far more than a missing menu.
    """
    source = SHELL_FILE if SHELL_FILE.exists() else paths.SHELL_SEED
    try:
        return json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def write_shell(data: dict) -> None:
    fileio.write_atomic(SHELL_FILE, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


_PLACEHOLDER = re.compile(r"__(TITLE|SCREEN|SHELL_DATA|SHELL|THEME)__")


def theme_data() -> dict:
    """The pack's MUI theme options, or `{}` (MUI's defaults)."""
    try:
        theme = json.loads(paths.THEME.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return theme if isinstance(theme, dict) else {}


def _script_json(data: dict) -> str:
    """JSON safe to place inside a `<script>`: pack data must not close it."""
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


def assemble(target: pathlib.Path, title: str) -> pathlib.Path:
    """Put the generated component into our shell and write the page.

    The title is the screen's first request (`first_request`); `title` only when
    there is no note, that is, in the first turn. Engines pass the turn's
    request, and in a follow-up turn the page's name became "move the card to
    the right". HTML-escaped in every case: the request is text the user wrote,
    and a request ending in `</title><script>…` ran in the studio of everyone who
    opened the screen — same origin, iframe without a sandbox.
    """
    component = (target / SCREEN_FILE).read_text(encoding="utf-8")
    # The shell draws the top bar and the menu itself. A screen that writes its
    # own header — every screen generated before this change — would show two
    # headers together with the shell; for those the shell opens switched off.
    # New screens do not write a header, so the shell takes over.
    shell = "<AppBar" not in component
    values = {
        "TITLE": html.escape(first_request(target) or title),
        "SCREEN": clean_component(component),
        "SHELL_DATA": _script_json(shell_data()),
        "THEME": _script_json(theme_data()),
        "SHELL": "true" if shell else "false",
    }
    # One pass: the text that was put in is not scanned again. With sequential
    # `replace`, a `__TITLE__` in the component's source was also replaced with
    # the title — the request, unescaped, inside the JSX.
    page = _PLACEHOLDER.sub(lambda m: values[m.group(1)], TEMPLATE.read_text(encoding="utf-8"))
    screen = target / PAGE_FILE
    screen.write_text(page, encoding="utf-8")
    return screen


def rebuild_pages(skip: set[str] | frozenset[str] = frozenset()) -> int:
    """Re-assemble every screen's page. Returns how many were rebuilt.

    The shell is shared: changing an icon concerns all screens, not one. Since
    pages are assembled at run time, a screen that is not rebuilt keeps carrying
    the old shell and two different menus show up in the same product.

    `skip`: screens with a turn in progress. `prepare` has moved their
    root into the archive; a page written from here would make the root of a
    turn that ends without producing anything look full, and `restore` would not
    put the old screen back. The turn's own `assemble` already re-reads the shell.
    """
    count = 0
    for folder in sorted(OUT_DIR.glob("*")):
        if folder.name in skip or not (folder / SCREEN_FILE).exists():
            continue
        try:
            assemble(folder, page_title(folder) or folder.name)
            count += 1
        except OSError:
            continue
    return count


def _static_errors(source: str) -> list[tuple[int, str]]:
    importlib.reload(static_gate)
    contract = static_gate.load_contract(static_gate.DEFAULT_PACK)
    shell = static_gate.shell_components(static_gate.TEMPLATE)
    return [(finding.line, finding.message)
            for finding in static_gate.check(source, contract, shell)
            if finding.severity == "error"]


def _static_split(target: pathlib.Path, previous: str | None
                  ) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """Static findings in two piles: what this turn brought, and what is left from the previous version.

    Matching is by message, not by line: when a follow-up turn adds three lines
    above, the old finding shifts down but is the same finding. If the same
    message appears twice it is counted twice — if the previous version had one
    empty form field and this turn added a second, the second is this turn's
    finding.
    """
    now = _static_errors((target / SCREEN_FILE).read_text(encoding="utf-8"))
    if not previous:
        return now, []
    remaining = collections.Counter(message for _, message in _static_errors(previous))
    new: list[tuple[int, str]] = []
    inherited: list[tuple[int, str]] = []
    for line, message in now:
        if remaining[message]:
            remaining[message] -= 1
            inherited.append((line, message))
        else:
            new.append((line, message))
    return new, inherited


def inherited_findings(target: pathlib.Path, previous: str | None) -> list[str]:
    """Static findings that were also in the previous version — they do not block this turn."""
    return [f"line {line}: {message}"
            for line, message in _static_split(target, previous)[1]]


def verify(target: pathlib.Path, previous: str | None = None,
           cancel: threading.Event | None = None) -> list[str]:
    """Run both gates and return their findings as feedback lines.

    `previous` is the source edited in a follow-up turn. When given, the static
    gate still runs on the whole screen but only the findings this turn brought
    block; the ones that were also in the previous version are reported
    separately by `inherited_findings`. Measured: on a screen whose first turn
    ended with a finding, every later small request — "do not use this
    component", "remove this icon" — first opened a repair round for that old
    finding. Work the user did not ask for, at twice the time of the work they
    did. The judge's scope had been narrowed to the changed lines for the same
    reason; the static gate had been left behind. The render gate makes no
    distinction: a screen that cannot be drawn cannot be shown, whoever brought
    the error.

    Blocking on purpose: Playwright's sync API cannot run inside an asyncio
    loop, so callers in async context must hand this to a thread — through
    `verify_async`, which also stops the render when the run is cancelled.

    The gate module is reloaded first. The studio imports it once at startup,
    so a rule added afterwards did nothing until someone restarted the server —
    and the run still reported "matches the design system", from a gate that was
    hours old in memory. A verdict from a stale checker is the one kind of
    silence this product cannot afford. Reloading costs a millisecond; the
    module holds no state, only regexes.
    """
    problems = [f"line {line}: {message}"
                for line, message in _static_split(target, previous)[0]]

    # Rendering is only meaningful once the source is valid; a static failure
    # already tells the agent what to fix, and rendering broken source adds a
    # confusing second error rather than information.
    if not problems:
        errors, blank = render_gate.probe(target, cancel=cancel)
        problems.extend(f"browser error: {error.splitlines()[0][:200]}" for error in errors)
        if blank:
            problems.append("the screen rendered blank — the component draws nothing")
    return problems


async def verify_async(target: pathlib.Path, previous: str | None = None) -> list[str]:
    """`verify`, in a thread; if the run is cancelled the render stops too.

    When a task awaiting `asyncio.to_thread` is cancelled it returns at once but
    the thread carries on: the render process and Chromium lived until the gate
    ran out its own time. The cancel event reaches the render and kills the
    process.
    """
    cancel = threading.Event()
    try:
        return await asyncio.to_thread(verify, target, previous, cancel)
    except asyncio.CancelledError:
        cancel.set()
        raise


def previous_source(target: pathlib.Path) -> str | None:
    """The screen a follow-up turn is editing, from the newest archived version.

    Read from the archive rather than left at the root on purpose. The gate
    grades whatever `screen.jsx` it finds, so a previous screen sitting there
    would let a turn that wrote nothing pass as this turn's work. Handing the
    source to the agent as context instead keeps the root honest: if the file
    exists after the turn, this turn wrote it.
    """
    archived = versions(target)
    if not archived:
        return None
    source = target / f"v{archived[-1]}" / SCREEN_FILE
    return source.read_text(encoding="utf-8") if source.exists() else None


def seed_previous(target: pathlib.Path) -> str | None:
    """Put the previous screen back at the root so a follow-up can edit it.

    The earlier design left the folder empty and embedded the source in the
    prompt. The cost of that arrangement was measured: even with the screen
    sitting in a file, the agent had to rewrite it from scratch, because it had
    no file to edit. On a 332-line screen a "move the card to the right" request
    made it produce 17 thousand characters, and the follow-up turn took as long
    as the first.

    With the file at the root, whether a turn wrote anything is measured by
    `wrote_screen` — the gate's honesty is tied not to the file's absence but to
    its content having changed.
    """
    source = previous_source(target)
    if source is None:
        return None
    (target / SCREEN_FILE).write_text(source, encoding="utf-8")
    return source


def wrote_screen(target: pathlib.Path, baseline: str | None) -> bool:
    """Whether this turn actually produced a screen.

    In the first turn the question is "does the file exist"; in a follow-up turn
    the file already exists, and the question is "did it change". A turn cannot
    be laid on top of history without doing anything: the gate counting an
    unchanged file as this turn's work led to a run being reported as "421
    lines · matches the design system".
    """
    component = target / SCREEN_FILE
    if not component.exists():
        return False
    if baseline is None:
        return True
    try:
        return component.read_text(encoding="utf-8").strip() != baseline.strip()
    except OSError:
        return False


def changed_region(old: str, new: str, context: int = 4) -> str:
    """The lines a follow-up turn touched, with a little context around them.

    The judge's rules are chosen by the components that appear in the source;
    given the whole screen, the whole ledger becomes applicable and a one-line
    change costs four separate model calls. The parts not touched did not change
    this turn and already passed review in an earlier turn — what needs asking
    is the rules the changed region brings.
    """
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(),
                                 n=context, lineterm="")
    return "\n".join(
        line[1:] for line in lines
        if not line.startswith(("---", "+++", "@@"))
    )


def changed_lines(old: str, new: str, context: int = 0) -> str:
    """The line ranges a follow-up touched, in the new file: "84, 86".

    Without context: including a neighbouring line had a measurable cost. In a
    turn that changed a heading's text, ±2 lines of context pulled in the
    `mb: 3` just above; this turn had not written that value, but the judge
    counted it as a finding and a two-minute repair round was opened. What this
    turn is responsible for is only the lines it changed.

    Narrowing the rule set was not enough — we measured. The narrowed rules were
    still asked of the whole source and the judge produced findings on untouched
    lines: a turn that changed a heading's text opened a repair round for the
    `Dialog` on line 275 of the screen. Telling the judge what changed by line
    number is essential; the evidence is already asked for by line number, so
    they speak the same language.
    """
    old_lines, new_lines = old.splitlines(), new.splitlines()
    ranges: list[tuple[int, int]] = []
    for tag, _, _, j1, j2 in difflib.SequenceMatcher(
            None, old_lines, new_lines).get_opcodes():
        if tag == "equal":
            continue
        # A deleted block has no lines on the new side: show its neighbour.
        start = max(1, j1 + 1 - context)
        end = min(len(new_lines), max(j2, j1 + 1) + context)
        if ranges and start <= ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
        else:
            ranges.append((start, end))
    return ", ".join(f"{a}" if a == b else f"{a}-{b}" for a, b in ranges)


def previous_turns(target: pathlib.Path, limit: int = 6) -> list[str]:
    """What the user has already asked for on this screen, oldest first.

    Every turn is a new session: the agent does not see the earlier
    conversation. That makes a product that looks like a chat but does not
    behave like one — when the user says "make it a bit smaller" it is not known
    what they are shrinking, and the agent describes the screen from scratch in
    its report as if for the first time. Earlier requests do not replace the
    session but they set the turn in context, and cost a few hundred tokens.
    """
    archived = versions(target)
    if not archived:
        return []
    note = target / f"v{archived[-1]}" / NOTE_FILE
    try:
        record = json.loads(note.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    turns = record.get("turns") or ([record["request"]] if record.get("request") else [])
    # The same request twice in a row comes from the studio's "Same request"
    # button: running the same sentence with a second engine is a comparison,
    # not a new request. Writing it into the context four times over does
    # nothing but take up space.
    deduped: list[str] = []
    for request in (str(t) for t in turns):
        if not deduped or deduped[-1] != request:
            deduped.append(request)
    return deduped[-limit:]


def iterate_prompt(source: str, request: str, history: list[str] | None = None) -> str:
    """What the agent is told on a follow-up turn — identical for every engine.

    The product's promise is an artifact that evolves within a session rather
    than being rebuilt from nothing each time, so the instruction has to be
    "change this" and not "make one of these". Spelling out that everything
    unmentioned stays put is what keeps a request to move one card from
    quietly restyling the whole screen.

    `source` is no longer embedded in the prompt: the file sits in the folder
    and the agent reads it with its own tool. Embedding it both doubled the
    request and invited the "write the whole thing" behaviour.
    """
    before = ""
    if history:
        # Only the requests, not the agent's own answers: the answers already
        # sit in the screen itself, and carrying them too would double the
        # turn. This list is the answer to "what was asked before".
        before = ("What has been asked on this screen so far (oldest to newest):\n"
                  + "\n".join(f"{i}. {item}" for i, item in enumerate(history, 1))
                  + "\n\n")
    return (
        before
        + f"This screen's source sits in the working folder as `{SCREEN_FILE}` "
        f"({len(source.splitlines())} lines). The user wants a change made to it.\n\n"
        f"Requested change: {request}\n\n"
        # A full rewrite is a cost that was measured in this product: the
        # follow-up turn took as long as the first, because however small the
        # request, the output was always the whole file. A targeted edit is both
        # fast and the only real guarantee that what was not touched will not
        # change by accident.
        f"First read the `{SCREEN_FILE}` file. Then edit ONLY the relevant lines "
        "in place — do not rewrite the file from scratch, do not regenerate the "
        "parts you did not touch. If you have no edit tool you may write the whole "
        "file, but that is a last resort.\n\n"
        "Apply only this change — do not change, reorganise or 'improve' anything "
        "that was not asked for.\n\n"
        # Measured behaviour: the agent reads the file and ends the turn by
        # writing "it could be done like this" in the chat. What the user sees
        # is a run in which nothing changed — and they cannot find out why
        # either, because that answer goes into the report, not into the chat.
        "**Write the change to the file.** Describing in chat what to do does not "
        "count as work; if the file does not change, the turn was wasted. If what "
        "was asked is already done or cannot be done, do not touch the file and "
        "write the reason in one sentence on the first line of your report.\n\n"
        "In your report, do not describe the screen from scratch — it was described "
        "in the earlier turn. Only write in one sentence what you changed this turn."
    )


# Skills that must have been opened before building a screen. The pinned skill
# is not in the list: it is loaded in every run anyway.
REQUIRED_SKILLS = ("screen-patterns", "component-docs")


def skill_prompt(missing: list[str]) -> str:
    """The turn given to an agent that wrote without reading the skills — a gate, not advice.

    Opening a skill is the model's decision: only its name and one-line
    description go into the system prompt, and opening the body is not
    mandatory. We measured — in six of thirteen runs at least one skill was
    never opened, in two none was. The output of those runs has off-grid
    layouts and components whose documents were never read, but the static gate
    cannot catch it: there is no invented component, just no design system
    either.

    So reading is checked too. This turn is the counterpart of the "this step
    cannot be skipped" sentence in the brief; without it the sentence would only
    be a wish.
    """
    layout = sorted({p.name for p in paths.LAYOUT.rglob("*.md")}) if paths.LAYOUT.is_dir() else []
    layout_files = ", ".join(f"`references/layout/{name}`" for name in layout) or "the layout docs"
    return (
        "You wrote the screen without reading the design system. These skills were "
        "never opened: "
        + ", ".join(f"`{name}`" for name in missing)
        + ".\n\n"
        "Now, in order:\n"
        "1. From `screen-patterns`, open and read the pattern that fits this screen\n"
        f"2. From `component-docs`, read {layout_files}\n"
        "3. From `component-docs`, read `references/icons.md` — the icon "
        "family, weight and the list of valid names are there\n"
        "4. Open the `references/components/<name>.md` file of every component you use\n\n"
        "Then review the screen against what you read: does the layout match the "
        "pattern, are the variants of the components you use as the document says. "
        f"Write the corrected version to the `{SCREEN_FILE}` file again.\n\n"
        "In your report, write the files you read and what you changed."
    )


def repair_prompt(problems: list[str]) -> str:
    """What the agent is told after a failed gate — identical for every engine.

    Evaluator-optimizer: the agent does not get to declare success. The gates
    decide, and their findings come back as the next instruction.
    """
    return (
        "Verification found these errors. Fix only these, "
        "do not change the rest of the screen:\n\n"
        + "\n".join(f"- {problem}" for problem in problems)
        + f"\n\nWrite the corrected version to the `{SCREEN_FILE}` file again."
    )
