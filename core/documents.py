"""Turns documents attached to a request into text: PDF, Excel, Word, PowerPoint, plain text.

An image goes along with the message and the model sees it; for a PDF or an
Excel file there is no such path — the common denominator of both engines is
that the agent can read a file in its folder as text. So the document is
converted to text once, here, and the agent reads the converted version. The
conversion happens in the studio, before the run starts: an unreadable file
should be reported to the user immediately, not at the end of a two-minute run.

Office formats are XML inside a zip. The standard library is enough to open
them without installing extra packages; only PDF needs `pypdf`, and if it is
not installed the PDF is rejected with a clear error.
"""

from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET

# Extension → type name shown to the user. The old binary formats (.xls, .doc,
# .ppt) are not supported: reading them needs a separate parser, and every
# current Office can "save as" the new format.
TYPES = {
    ".pdf": "PDF",
    ".xlsx": "Excel",
    ".docx": "Word",
    ".pptx": "PowerPoint",
    ".csv": "CSV",
    ".txt": "Text",
    ".md": "Markdown",
    ".json": "JSON",
}
OLD_FORMATS = {".xls": ".xlsx", ".doc": ".docx", ".ppt": ".pptx"}

# Limit on the text the agent reads. A 300-page PDF in full would fill the
# context window; the first part usually carries what the screen needs, and the
# cut is stated openly so the agent does not pretend to know the rest.
MAX_TEXT = 60_000
# Rows taken from one Excel sheet. A screen needs sample data, not a data warehouse.
MAX_ROWS = 200
# Total size of XML extracted from a zip: a 2 MB xlsx must not expand to 2 GB.
MAX_UNZIPPED = 60 * 1024 * 1024

_NS = {
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "p": "http://schemas.openxmlformats.org/package/2006/relationships",
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
}


class UnreadableError(ValueError):
    """The document could not be converted to text; the message is shown to the user as is."""


def extension(name: str) -> str:
    m = re.search(r"\.[A-Za-z0-9]+$", name or "")
    return m.group(0).lower() if m else ""


def to_text(name: str, data: bytes) -> tuple[str, str]:
    """(text, summary) — the summary reads like "PDF · 12 pages", shown in chat and in the note."""
    ext = extension(name)
    if ext in OLD_FORMATS:
        raise UnreadableError(f"{name}: old format — save it as {OLD_FORMATS[ext]} and attach again")
    if ext not in TYPES:
        raise UnreadableError(f"{name}: this file type cannot be attached")
    try:
        if ext == ".pdf":
            text, summary = _pdf(data)
        elif ext == ".xlsx":
            text, summary = _xlsx(data)
        elif ext == ".docx":
            text, summary = _docx(data)
        elif ext == ".pptx":
            text, summary = _pptx(data)
        else:
            text, summary = _plain(data), TYPES[ext]
    except UnreadableError as error:
        raise UnreadableError(f"{name}: {error}") from None
    except (zipfile.BadZipFile, ET.ParseError, KeyError, ValueError):
        raise UnreadableError(f"{name}: the file could not be opened — it may be corrupt or encrypted") from None

    text = text.strip()
    if not text:
        raise UnreadableError(f"{name}: no readable text inside")
    if len(text) > MAX_TEXT:
        text = (text[:MAX_TEXT] +
                f"\n\n[… document cut here: {len(text)} characters in total, "
                f"only the first {MAX_TEXT} are included]")
        summary += " · truncated"
    return text, summary


def _plain(data: bytes) -> str:
    # Some regional Excel installs' "save as CSV" still write cp1254.
    for codec in ("utf-8-sig", "cp1254"):
        try:
            return data.decode(codec)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _pdf(data: bytes) -> tuple[str, str]:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise UnreadableError("the PDF reader (pypdf) is not installed") from None
    try:
        reader = PdfReader(io.BytesIO(data))
        # PDFs that only have a permissions password open with an empty
        # password; if it does not open, it really is encrypted.
        if reader.is_encrypted and reader.decrypt("") == 0:
            raise UnreadableError("the PDF is encrypted")
        pages = [(page.extract_text() or "").strip() for page in reader.pages]
    except UnreadableError:
        raise
    except Exception:  # pypdf raises many different errors on corrupt files
        raise UnreadableError("the PDF could not be opened — it may be corrupt") from None
    if not any(pages):
        raise UnreadableError("the PDF has no text — it may be a scanned document; "
                              "attach screenshots of the pages instead")
    text = "\n\n".join(f"--- Page {i} ---\n{p}" for i, p in enumerate(pages, 1) if p)
    return text, f"PDF · {len(pages)} pages"


def _zip(data: bytes) -> zipfile.ZipFile:
    archive = zipfile.ZipFile(io.BytesIO(data))
    if sum(i.file_size for i in archive.infolist()) > MAX_UNZIPPED:
        raise UnreadableError("too large once unzipped")
    return archive


def _xml(archive: zipfile.ZipFile, path: str) -> ET.Element:
    return ET.fromstring(archive.read(path))


def _column(cell_ref: str) -> int:
    """"C7" → 2. Empty cells are not written in the XML; column alignment comes from here."""
    letters = re.match(r"[A-Z]+", cell_ref or "")
    index = 0
    for c in letters.group(0) if letters else "A":
        index = index * 26 + (ord(c) - 64)
    return index - 1


def _xlsx(data: bytes) -> tuple[str, str]:
    archive = _zip(data)
    ns = _NS
    shared: list[str] = []
    if "xl/sharedStrings.xml" in archive.namelist():
        for si in _xml(archive, "xl/sharedStrings.xml").findall("s:si", ns):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['s']}}}t")))
    book = _xml(archive, "xl/workbook.xml")
    relations = {r.get("Id"): r.get("Target") for r in
                 _xml(archive, "xl/_rels/workbook.xml.rels").findall("p:Relationship", ns)}

    sections: list[str] = []
    for sheet in book.findall("s:sheets/s:sheet", ns):
        target = relations.get(sheet.get(f"{{{ns['r']}}}id"), "")
        path = target.lstrip("/") if target.startswith("/") else "xl/" + target
        if path not in archive.namelist():
            continue
        lines: list[str] = []
        total = 0
        for row in _xml(archive, path).iter(f"{{{ns['s']}}}row"):
            cells: dict[int, str] = {}
            for c in row.findall("s:c", ns):
                kind, v = c.get("t"), c.find("s:v", ns)
                if kind == "s" and v is not None:
                    value = shared[int(v.text)]
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in c.iter(f"{{{ns['s']}}}t"))
                elif kind == "b" and v is not None:
                    value = "TRUE" if v.text == "1" else "FALSE"
                else:
                    value = v.text if v is not None and v.text else ""
                if value.strip():
                    cells[_column(c.get("r"))] = " ".join(value.split())
            if not cells:
                continue
            total += 1
            if len(lines) < MAX_ROWS:
                width = max(cells) + 1
                lines.append(" | ".join(cells.get(i, "") for i in range(width)))
        if not lines:
            continue
        extra = (f"\n[… {total - MAX_ROWS} more rows, not shown]"
                 if total > MAX_ROWS else "")
        sections.append(f"## Sheet: {sheet.get('name')} ({total} rows)\n"
                        + "\n".join(lines) + extra)
    return "\n\n".join(sections), f"Excel · {len(sections)} sheets"


def _docx(data: bytes) -> tuple[str, str]:
    w = _NS["w"]
    body = _xml(_zip(data), "word/document.xml").find(f"{{{w}}}body")
    if body is None:
        return "", "Word"

    def paragraph(p: ET.Element) -> str:
        pieces = []
        for el in p.iter():
            if el.tag == f"{{{w}}}t":
                pieces.append(el.text or "")
            elif el.tag == f"{{{w}}}tab":
                pieces.append("\t")
        return "".join(pieces).strip()

    lines: list[str] = []
    for el in body:
        if el.tag == f"{{{w}}}p":
            if text := paragraph(el):
                lines.append(text)
        elif el.tag == f"{{{w}}}tbl":
            # Tables row by row: the place in a document that most often
            # carries a "field list".
            for tr in el.iter(f"{{{w}}}tr"):
                cells = [" ".join(paragraph(p) for p in tc.iter(f"{{{w}}}p")).strip()
                         for tc in tr.findall(f"{{{w}}}tc")]
                if any(cells):
                    lines.append(" | ".join(cells))
    return "\n".join(lines), "Word"


def _pptx(data: bytes) -> tuple[str, str]:
    archive = _zip(data)
    a = _NS["a"]
    slides = sorted((n for n in archive.namelist()
                     if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                    key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
    sections = []
    for path in slides:
        i = int(re.search(r"(\d+)\.xml$", path).group(1))
        paragraphs = ["".join(t.text or "" for t in p.iter(f"{{{a}}}t")).strip()
                      for p in _xml(archive, path).iter(f"{{{a}}}p")]
        if text := "\n".join(x for x in paragraphs if x):
            sections.append(f"--- Slide {i} ---\n{text}")
    return "\n\n".join(sections), f"PowerPoint · {len(slides)} slides"
