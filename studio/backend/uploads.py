"""Attachments and references a `/generate` request brings, validated.

The client has its own limits for the user's convenience; the real limits are
here, because everything in a request body is external data.
"""

from __future__ import annotations

import base64
import binascii
import json

from core import documents, screen
from studio.backend import library

OUT = library.OUT


def decode_images(raw: object) -> tuple[list[tuple[str, bytes]], str | None]:
    """Turn the images the client sent into bytes, or say why not.

    The client has a limit too, but it is there for the user's convenience:
    the real limit is here. Like anything that comes from the browser this is
    external data — if format, size and count are not validated here, they are
    validated nowhere.
    """
    if not raw:
        return [], None
    if not isinstance(raw, list):
        return [], "images must be a list"
    if len(raw) > screen.IMAGE_MAX_COUNT:
        return [], f"at most {screen.IMAGE_MAX_COUNT} images can be attached per turn"
    out: list[tuple[str, bytes]] = []
    for item in raw:
        if not isinstance(item, dict):
            return [], "image entry could not be read"
        mime = str(item.get("type") or "").strip().lower()
        if mime not in screen.IMAGE_TYPES:
            return [], f"unsupported image type: {mime or 'unknown'}"
        data = str(item.get("data") or "")
        # The `data:` prefix is in the client's FileReader output; accepting
        # and stripping it here beats doing the same stripping in two places.
        if "," in data and data.startswith("data:"):
            data = data.split(",", 1)[1]
        try:
            blob = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            return [], "image could not be decoded"
        if not blob:
            return [], "image is empty"
        if len(blob) > screen.IMAGE_MAX_BYTES:
            limit = screen.IMAGE_MAX_BYTES // (1024 * 1024)
            return [], f"image exceeds {limit} MB"
        out.append((mime, blob))
    return out, None


def decode_documents(raw: object) -> tuple[list[dict], str | None]:
    """Turn the documents the client attached into bytes and text, or say why not.

    Same principle as images: the client's limit is a convenience, the real
    limit is here. The type is read from the extension — for `.md` or `.csv`
    the browser often sends an empty MIME type — and the content is checked
    against its first bytes: not everything named `.pdf` is a PDF.
    """
    if not raw:
        return [], None
    if not isinstance(raw, list):
        return [], "documents must be a list"
    if len(raw) > screen.DOCUMENT_MAX_COUNT:
        return [], f"at most {screen.DOCUMENT_MAX_COUNT} documents can be attached per turn"
    out: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            return [], "document entry could not be read"
        name = " ".join(str(item.get("name") or "").split())[:120] or "document"
        data = str(item.get("data") or "")
        if "," in data and data.startswith("data:"):
            data = data.split(",", 1)[1]
        try:
            blob = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            return [], f"{name} could not be decoded"
        if not blob:
            return [], f"{name} is empty"
        if len(blob) > screen.DOCUMENT_MAX_BYTES:
            return [], f"{name} exceeds {screen.DOCUMENT_MAX_BYTES // (1024 * 1024)} MB"
        ext = documents.extension(name)
        signature = {".pdf": b"%PDF", ".xlsx": b"PK", ".docx": b"PK", ".pptx": b"PK"}.get(ext)
        if signature and not blob.startswith(signature):
            return [], f"{name}: content is not a {documents.TYPES[ext]} file"
        try:
            text, summary = documents.to_text(name, blob)
        except documents.UnreadableError as error:
            return [], str(error)
        out.append({"name": name, "data": blob, "text": text, "summary": summary})
    return out, None


def resolve_references(raw: object, parent: str | None
                        ) -> tuple[list[dict], str | None]:
    """Screens the client points to as references: from a slug list to sources.

    The source is read here, not in the engine: an engine only knows its own
    folder, and reaching into another folder under `out/` would mean writing a
    separate sandbox check for every engine. A screen referencing itself makes
    no sense — the follow-up turn already reads it — so it is silently dropped.
    """
    if not raw:
        return [], None
    if not isinstance(raw, list):
        return [], "references must be a list"
    if len(raw) > screen.REFERENCE_MAX_COUNT:
        return [], f"at most {screen.REFERENCE_MAX_COUNT} screens can be referenced per turn"
    layout = library.read_folders()
    out: list[dict] = []
    for item in raw:
        folder = (OUT / str(item or "")).resolve()
        if OUT.resolve() not in folder.parents or not folder.is_dir():
            return [], f"referenced screen not found: {item}"
        if folder.name == parent or any(r["slug"] == folder.name for r in out):
            continue
        # With no file at the root the screen is going through a turn right
        # now: `prepare` has archived it. The last archived version is what the
        # user sees.
        root_file = folder / screen.SCREEN_FILE
        try:
            source = root_file.read_text(encoding="utf-8") if root_file.is_file() else screen.previous_source(folder)
        except OSError:
            source = None
        if not source:
            return [], f"referenced screen has no source: {folder.name}"
        if len(source.encode()) > screen.REFERENCE_MAX_BYTES:
            return [], f"referenced screen is too large: {folder.name}"
        try:
            note = json.loads((folder / library.RUN_FILE).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            note = {}
        # The title is the screen's first request, and that can easily be ten
        # lines; the name that goes to the agent and the record should only
        # identify the screen, not repeat the request.
        title = " ".join(str(note.get("request") or folder.name).split())
        if len(title) > 80:
            title = title[:79].rsplit(" ", 1)[0] + "…"
        out.append({"slug": folder.name, "source": source, "title": title,
                    "folder_path": library.folder_path(layout, layout["placements"].get(folder.name))})
    return out, None

