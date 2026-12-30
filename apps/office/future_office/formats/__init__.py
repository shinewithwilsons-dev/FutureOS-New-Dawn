# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Office's own readers and writers for other programs' files. No other office suite is needed.

read_text(path)   .docx .odt .rtf .doc   -> Text   (Future Write)
read_sheet(path)  .ods .xls              -> Workbook   (Future Sheets)
read_deck(path)   .odp .ppt              -> Deck   (Future Slides)
"""
from __future__ import annotations

from pathlib import Path

from .common import FormatError, Text
from ..i18n import tr

__all__ = ["FormatError", "Text", "read_text", "read_sheet", "read_deck", "write_docx", "write_odp", "write_ods"]


def _kind(path: Path) -> str:
    """What the file really is: names are often wrong (a .doc is often RTF, a web page or a .docx)."""
    with open(path, "rb") as f:
        head = f.read(512)
    if head[:4] == b"PK\x03\x04":
        return "zip"
    if head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "ole"
    if head.lstrip(b"\xef\xbb\xbf \r\n\t")[:5].lower() == b"{\\rtf":
        return "rtf"
    if b"<html" in head.lower() or b"<!doctype html" in head.lower():
        return "html"
    return ""


def _zip_kind(path: Path) -> str:
    from .common import Package
    with Package(path) as z:
        if z.has("mimetype"):
            m = z.read("mimetype").decode("ascii", "replace")
            for k in ("text", "spreadsheet", "presentation"):
                if m.startswith("application/vnd.oasis.opendocument." + k):
                    return {"text": "odt", "spreadsheet": "ods", "presentation": "odp"}[k]
        for n, k in (("word/", "docx"), ("xl/", "xlsx"), ("ppt/", "pptx")):
            if any(x.startswith(n) for x in z.names):
                return k
    return ""


def _what(path: Path) -> str:
    k = _kind(path)
    return _zip_kind(path) if k == "zip" else k


def read_text(path: str | Path) -> Text:
    path = Path(path)
    if not path.stat().st_size:                 # "New document" in a file manager makes a file with nothing in it
        return Text("")
    k = _what(path)
    if k == "docx":
        from .docx_in import read
    elif k == "odt":
        from .odt_in import read
    elif k == "rtf":
        from .rtf_in import read
    elif k == "ole":
        from .doc_in import read
    elif k == "html":
        return Text(path.read_bytes().decode("utf-8", "replace"))
    else:
        raise FormatError(tr("This isn't a document Future Write knows, or the file is damaged."))
    return read(path)


def read_sheet(path: str | Path):
    path = Path(path)
    k = _what(path)
    if k == "ods":
        from .ods import read
    elif k == "ole":
        from .xls_in import read
    elif k == "xlsx":
        from ..workbook import Workbook
        return Workbook.load_xlsx(path)
    else:
        raise FormatError(tr("This isn't a spreadsheet Future Sheets knows, or the file is damaged."))
    return read(path)


def read_deck(path: str | Path):
    path = Path(path)
    k = _what(path)
    if k == "odp":
        from .odp import read
    elif k == "ole":
        from .ppt_in import read
    elif k == "pptx":
        from ..deck import Deck
        return Deck.load_pptx(path)
    else:
        raise FormatError(tr("This isn't a presentation Future Slides knows, or the file is damaged."))
    return read(path)


def write_docx(doc, path, **page) -> None:
    from .docx_out import write
    write(doc, path, **page)


def write_odp(deck, path) -> None:
    from .odp import write
    write(deck, path)


def write_ods(wb, path) -> None:
    from .ods import write
    write(wb, path)
