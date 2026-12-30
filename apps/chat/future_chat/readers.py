# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Turning the user's files into text Ultron can read. Everything happens on this PC."""
from __future__ import annotations

import json
import re
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET
from future_lang import tr

PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
MOST = 400_000                   # characters: far more than any offline model can take at once
BIGGEST = 50 * 1024 * 1024
TEXT = {".txt", ".md", ".markdown", ".rst", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".conf", ".log", ".xml", ".tex",
        ".py", ".rs", ".js", ".ts", ".c", ".h", ".cpp", ".hpp", ".java", ".go", ".rb", ".php", ".sh", ".sql", ".css", ".srt", ".vtt"}
PAGES = {".html", ".htm", ".xhtml"}


class CantRead(Exception):
    pass


class _Words(HTMLParser):
    """The words of a web page, a line for each block."""
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "pre", "blockquote", "section"}
    SKIP = {"script", "style", "head", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, _a) -> None:
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" | ")

    def handle_endtag(self, tag) -> None:
        if tag in self.SKIP:
            self.skip = max(self.skip - 1, 0)
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, d) -> None:
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", d))


def words_of(html: str) -> str:
    p = _Words()
    p.feed(html)
    p.close()
    return re.sub(r"\n\s*\n\s*", "\n\n", re.sub(r" *\n *", "\n", "".join(p.out))).strip()


class _Zip:
    """An office file. Nothing is unpacked to disk, and a file that swells when opened is refused."""

    def __init__(self, p: Path) -> None:
        self.z, self.left = zipfile.ZipFile(p), 200 * 1024 * 1024
        self.names = self.z.namelist()

    def read(self, name: str) -> bytes:
        size = self.z.getinfo(name).file_size
        self.left -= size
        if size > 60 * 1024 * 1024 or self.left < 0:
            raise CantRead(tr("The file is too big inside."))
        return self.z.read(name)

    def xml(self, name: str) -> ET.Element:
        raw = self.read(name)
        if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw:
            raise CantRead(tr("The file has parts that office files don't have."))
        return ET.fromstring(raw)


def _tag(e: ET.Element) -> str:
    return e.tag.rsplit("}", 1)[-1]


def _attr(e: ET.Element, name: str) -> str:
    return next((v for k, v in e.attrib.items() if k.rsplit("}", 1)[-1] == name), "")


def _docx(z: _Zip) -> list[tuple[str, str]]:
    def walk(e, out) -> None:
        for c in e:
            t = _tag(c)
            if t == "t":
                out.append(c.text or "")
            elif t == "tab":
                out.append("\t")
            elif t in ("br", "cr"):
                out.append("\n")
            elif t in ("del", "instrText", "Fallback"):
                continue
            else:
                walk(c, out)
                if t == "p":
                    out.append("\n")
                elif t == "tc":
                    while out and out[-1] == "\n":
                        out.pop()
                    out.append(" | ")
                elif t == "tr":
                    out.append("\n")
    out: list[str] = []
    walk(z.xml("word/document.xml"), out)
    return [("", "".join(out))]


def _odf_text(e: ET.Element, out: list[str]) -> None:
    t = _tag(e)
    if t in ("annotation", "tracked-changes"):
        return
    if t == "s":
        out.append(" " * int(_attr(e, "c") or 1))
    elif t in ("tab", "line-break"):
        out.append("\t" if t == "tab" else "\n")
    out.append(e.text or "")
    for c in e:
        _odf_text(c, out)
        out.append(c.tail or "")
    if t in ("p", "h"):
        out.append("\n")


def _odf(z: _Zip, kind: str) -> list[tuple[str, str]]:
    root = z.xml("content.xml")
    if kind == ".ods":
        parts = []
        for table in (e for e in root.iter() if _tag(e) == "table"):
            rows = []
            for row in (e for e in table.iter() if _tag(e) == "table-row"):
                cells = []
                for c in row:
                    if _tag(c) not in ("table-cell", "covered-table-cell"):
                        continue
                    out: list[str] = []
                    for x in c:
                        _odf_text(x, out)
                    cells += ["".join(out).strip()] * min(int(_attr(c, "number-columns-repeated") or 1), 50)
                rows.append(cells)
            parts.append((f"sheet {_attr(table, 'name')}", _rows(rows)))
        return parts
    pages = [e for e in root.iter() if _tag(e) == "page"] if kind == ".odp" else []
    out_parts = []
    for n, page in enumerate(pages or [e for e in root.iter() if _tag(e) == "text" and len(e)][:1], 1):
        out = []
        _odf_text(page, out)
        out_parts.append((f"slide {n}" if pages else "", "".join(out)))
    return out_parts


def _rows(rows: list[list[str]]) -> str:
    lines = []
    for r in rows:
        while r and not r[-1]:
            r.pop()
        if r:
            lines.append(" | ".join(x.replace("\n", " ") for x in r))
    return "\n".join(lines)


def _column(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return max(n - 1, 0)


def _table(cells: dict[tuple[int, int], str]) -> str:
    rows: dict[int, dict[int, str]] = {}
    for (r, c), v in cells.items():
        if v and c < 500:
            rows.setdefault(r, {})[c] = v
    return _rows([[row.get(c, "") for c in range(max(row) + 1)] for _, row in sorted(rows.items())])


def _xlsx(z: _Zip) -> list[tuple[str, str]]:
    text = lambda e: "".join(t.text or "" for t in e.iter() if _tag(t) == "t")
    shared = [text(e) for e in z.xml("xl/sharedStrings.xml") if _tag(e) == "si"] if "xl/sharedStrings.xml" in z.names else []
    names = [_attr(e, "name") for e in z.xml("xl/workbook.xml").iter() if _tag(e) == "sheet"]
    files = sorted((n for n in z.names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
    parts = []
    for i, f in enumerate(files):
        cells = {}
        for c in (e for e in z.xml(f).iter() if _tag(e) == "c"):
            ref = c.get("r", "")
            v = next((x.text or "" for x in c if _tag(x) == "v"), "")
            if c.get("t") == "s":
                v = shared[int(v)] if v.isdigit() and int(v) < len(shared) else ""
            elif c.get("t") == "inlineStr":
                v = text(c)
            m = re.search(r"\d+", ref)
            if m:
                cells[(int(m[0]), _column(ref))] = v.strip()
        parts.append((f"sheet {names[i] if i < len(names) else i + 1}", _table(cells)))
    return parts


def _pptx(z: _Zip) -> list[tuple[str, str]]:
    parts = []
    files = sorted((n for n in z.names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: int(re.search(r"\d+", n)[0]))
    for n, f in enumerate(files, 1):
        paras = ["".join(t.text or "" for t in p.iter() if _tag(t) == "t") for p in z.xml(f).iter() if _tag(p) == "p"]
        parts.append((f"slide {n}", "\n".join(x for x in paras if x.strip())))
    return parts


def _epub(z: _Zip) -> list[tuple[str, str]]:
    files = sorted(n for n in z.names if Path(n).suffix.lower() in PAGES)
    return [(f"part {n}", words_of(z.read(f).decode("utf-8", "replace"))) for n, f in enumerate(files, 1)]


def _future(z: _Zip, kind: str) -> list[tuple[str, str]]:
    """Future Office's own files."""
    if kind == ".mydoc":
        return [("", words_of(z.read("content.html").decode("utf-8", "replace")))]
    if kind == ".mysheet":
        parts = []
        for s in json.loads(z.read("sheets.json")).get("sheets", []):
            cells = {(int(re.search(r"\d+", a)[0]), _column(a)): str(c.get("v", "")) for a, c in s.get("cells", {}).items()}
            parts.append((f"sheet {s.get('name', '')}", _table(cells)))
        return parts
    if kind == ".myslides":
        parts = []
        for n, s in enumerate(json.loads(z.read("slides.json")).get("slides", []), 1):
            said = [words_of(e["html"]) for e in s.get("elements", []) if e.get("html") and not e.get("hint")]
            if s.get("notes"):
                said.append("Notes: " + s["notes"])
            parts.append((f"slide {n}", "\n".join(said)))
        return parts
    parts = []
    for s in json.loads(z.read("notebook.json")).get("sections", []):
        for p in s.get("pages", []):
            f = f"pages/{p.get('id')}.html"
            if f in z.names:
                parts.append((f"page “{p.get('title', '')}”", words_of(z.read(f).decode("utf-8", "replace"))))
    return parts


OFFICE = {".docx": _docx, ".xlsx": _xlsx, ".pptx": _pptx, ".epub": _epub}
CAN_READ = TEXT | PAGES | set(OFFICE) | {".pdf", ".odt", ".ods", ".odp", ".mydoc", ".mysheet", ".myslides", ".mynotes"}


def parts_of(path: str | Path) -> list[tuple[str, str]]:
    """The file's text in pieces, each with where it is: "page 3", "sheet Costs", or "" for the whole."""
    p = Path(path)
    kind = p.suffix.lower()
    if not p.is_file():
        raise CantRead(tr("{name} isn't a file.", name=p.name))
    if p.stat().st_size > BIGGEST:
        raise CantRead(tr("{name} is too big. The limit is 50 MB.", name=p.name))
    try:
        if kind == ".pdf":
            r = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", "--", str(p.resolve()), "-"], capture_output=True, timeout=60)
            pages = r.stdout.decode(errors="replace").split("\f")
            parts = [(f"page {n}", t) for n, t in enumerate(pages, 1)]
            if not any(t.strip() for _, t in parts):
                raise CantRead(tr("There is no text in {name}. It may be a scan.", name=p.name))
        elif kind in OFFICE:
            parts = OFFICE[kind](_Zip(p))
        elif kind in (".odt", ".ods", ".odp"):
            parts = _odf(_Zip(p), kind)
        elif kind.startswith(".my") and kind in CAN_READ:
            parts = _future(_Zip(p), kind)
        else:
            text = _plain(p)
            parts = [("", words_of(text) if kind in PAGES else text)]
    except CantRead:
        raise
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError, ET.ParseError, zipfile.BadZipFile,
            NotImplementedError, RuntimeError, subprocess.TimeoutExpired) as e:
        raise CantRead(tr("{name} couldn't be read. It may be damaged or have a password.", name=p.name)) from e
    out, left = [], MOST
    for where, text in parts:
        if text.strip() and left > 0:
            out.append((where, text[:left].rstrip()))
            left -= len(text)
    return out


def text_of(path: str | Path) -> str:
    parts = parts_of(path)
    named = len(parts) > 1 and not str(path).lower().endswith(".pdf")
    return "\n\n".join((f"({w})\n" if named and w else "") + t for w, t in parts)[:MOST]


def _plain(p: Path) -> str:
    raw = p.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    if b"\x00" in raw[:8000]:
        raise CantRead(tr("Ultron Chat can't read {name}. It isn't a text file.", name=p.name))
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")
