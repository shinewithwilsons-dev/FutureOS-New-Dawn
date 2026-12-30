# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""What all the readers share: safe unpacking, safe XML, and building the page Future Write shows."""
from __future__ import annotations

import html
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET
from ..i18n import tr

BIGGEST = 200 * 1024 * 1024        # one unpacked part
BIGGEST_ALL = 1024 * 1024 * 1024   # everything unpacked
PICTURES = {"png", "jpg", "jpeg", "gif", "bmp", "svg", "webp", "tif", "tiff"}


class FormatError(ValueError):
    pass


@dataclass
class Text:
    """A document ready for Future Write. Pictures are named media/<name> in the page."""
    html: str = ""
    media: dict[str, bytes] = field(default_factory=dict)
    page: dict = field(default_factory=dict)        # w_mm, h_mm, margin_mm
    header: str = ""
    footer: str = ""
    title: str = ""
    author: str = ""
    lost: list[str] = field(default_factory=list)   # what could not be brought in, in plain words

    def miss(self, words: str) -> None:
        if words not in self.lost:
            self.lost.append(words)


class Package:
    """A zip that refuses to unpack absurd sizes."""

    def __init__(self, path) -> None:
        try:
            self.z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise FormatError(tr("The file can't be read: {exc}", exc=exc)) from exc
        self.info = {i.filename.lstrip("/"): i for i in self.z.infolist()}
        self.names = list(self.info)
        self.used = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.z.close()

    def has(self, name: str) -> bool:
        return name in self.info

    def read(self, name: str) -> bytes:
        i = self.info.get(name)
        if i is None:
            raise FormatError(tr("The file is damaged: {name} is missing.", name=name))
        if i.flag_bits & 1:
            raise FormatError(tr("This file has a password. Take the password off in the program that made it, then try again."))
        self.used += i.file_size
        if i.file_size > BIGGEST or self.used > BIGGEST_ALL:
            raise FormatError(tr("The file is too big once unpacked."))
        try:
            with self.z.open(i) as f:
                data = f.read(i.file_size + 1)
        except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, ValueError) as exc:
            raise FormatError(tr("The file is damaged: {exc}", exc=exc)) from exc
        except Exception as exc:                    # zlib.error has no common parent
            raise FormatError(tr("The file is damaged: {exc}", exc=exc)) from exc
        if len(data) > i.file_size:
            raise FormatError(tr("The file is damaged."))
        return data

    def xml(self, name: str) -> ET.Element:
        return parse_xml(self.read(name))


def parse_xml(data: bytes) -> ET.Element:
    head = data[:4096]
    if b"<!DOCTYPE" in head or b"<!ENTITY" in data[:65536] or b"<\x00!\x00D" in head:
        raise FormatError(tr("The file holds instructions Future Office doesn't follow, so it wasn't opened."))
    try:
        return ET.fromstring(data)
    except (ET.ParseError, ValueError, LookupError) as exc:
        raise FormatError(tr("The file is damaged: {exc}", exc=exc)) from exc


def seek_all(e, path: str) -> list:
    """findall for our short names (w:p), which ElementTree's own paths don't take. './/x' looks at every depth."""
    if path.startswith(".//"):
        return list(e.iter(path[3:]))
    found = [e]
    for step in path.split("/"):
        found = [c for f in found for c in f if c.tag == step]
    return found


def seek(e, path: str):
    if path.startswith(".//"):
        return next(e.iter(path[3:]), None)
    return next(iter(seek_all(e, path)), None)


def esc(s: str) -> str:
    """Text for the page, keeping runs of spaces (which HTML would join) and leaving out control letters."""
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", s)
    s = html.escape(s, quote=True)
    return re.sub(r"  +", lambda m: "\u00a0" * (len(m.group()) - 1) + " ", s)


def link_ok(url: str) -> bool:
    return url.lower().startswith(("http://", "https://", "mailto:", "#"))


def css(d: dict) -> str:
    return "; ".join(f"{k}:{v}" for k, v in d.items() if v not in (None, ""))


def font_name(s: str) -> str:
    return re.sub(r"[^\w .\-]", "", s or "", flags=re.UNICODE).strip()[:60]


def span(text: str, st: dict) -> str:
    """text is already safe HTML."""
    if not text:
        return ""
    s = css(st)
    return f'<span style="{s}">{text}</span>' if s else text


@dataclass
class Para:
    body: str
    style: dict = field(default_factory=dict)
    align: str = ""
    head: int = 0               # 1..6 for a heading
    rtl: bool = False
    level: int = -1             # -1: not in a list
    mark: str = "ul"            # ul | ol
    kind: str = ""              # disc circle square / 1 a A i I
    start: int = 1
    list_id: object = None


class Page:
    """Turns paragraphs and tables into one page of HTML, opening and closing lists as needed."""

    def __init__(self) -> None:
        self.out: list[str] = []
        self.open: list[tuple] = []             # (mark, kind, list_id)
        self.count: dict = {}                   # (list_id, level) -> last number, so a list can go on after a gap

    def _close(self, to: int = 0) -> None:
        while len(self.open) > to:
            self.out.append(f"</{self.open.pop()[0]}>")

    def para(self, p: Para) -> None:
        st = dict(p.style)
        al = f' align="{p.align}"' if p.align in ("left", "center", "right", "justify") else ""
        rtl = ' dir="rtl"' if p.rtl else ""
        if p.level < 0:
            self._close()
            tag = f"h{p.head}" if p.head else "p"
            st.setdefault("margin-top", "0px"); st.setdefault("margin-bottom", "0px")
            if not p.body:
                st["-qt-paragraph-type"] = "empty"
            self.out.append(f'<{tag}{al}{rtl} style="{css(st)}">{p.body or "<br />"}</{tag}>')
            return
        want = p.level + 1
        key = (p.mark, p.kind, p.list_id)
        if len(self.open) >= want and self.open[want - 1] != key:
            self._close(want - 1)
        self._close(min(want, len(self.open)))
        while len(self.open) < want:
            lv = len(self.open)
            here = lv == want - 1
            mark, kind = (p.mark, p.kind) if here else ("ul", "disc")
            n = self.count.get((p.list_id, lv), p.start - 1) + 1 if here and mark == "ol" else 1
            typ = f' type="{kind}"' if kind else ""
            begin = f' start="{n}"' if mark == "ol" and n != 1 else ""
            self.out.append(f'<{mark}{typ}{begin} style="margin-top:0px; margin-bottom:0px; margin-left:0px; margin-right:0px; -qt-list-indent:{lv + 1}">')
            self.open.append((mark, kind, p.list_id if here else None))
        for k in [k for k in self.count if k[0] == p.list_id and k[1] > p.level]:
            del self.count[k]
        k = (p.list_id, p.level)
        self.count[k] = self.count.get(k, p.start - 1) + 1
        st.pop("margin-left", None); st.pop("text-indent", None)
        st.setdefault("margin-top", "0px"); st.setdefault("margin-bottom", "0px")
        self.out.append(f'<li{al}{rtl} style="{css(st)}">{p.body}</li>')

    def raw(self, s: str) -> None:
        self._close()
        self.out.append(s)

    def html(self) -> str:
        self._close()
        return "".join(self.out)


def document(body: str, font: str = "", size: float = 0) -> str:
    st = css({"font-family": f"'{font}'" if font else None, "font-size": f"{size:g}pt" if size else None})
    return f'<html><head><meta charset="utf-8" /></head><body style="{st}">{body}</body></html>'


def picture_name(media: dict, data: bytes, ext: str) -> str | None:
    """Keep a picture and give its name, or None when it isn't one Qt can show (WMF and EMF drawings)."""
    import hashlib
    ext = ext.lower().lstrip(".")
    if ext not in PICTURES:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            ext = "png"
        elif data[:3] == b"\xff\xd8\xff":
            ext = "jpg"
        elif data[:4] == b"GIF8":
            ext = "gif"
        else:
            return None
    name = hashlib.sha1(data).hexdigest()[:16] + "." + ext
    media[name] = data
    return name


def table(rows: list[list[dict]], border: bool = True, width: str = "100%", widths: list[float] | None = None, align: str = "") -> str:
    """rows of cells: {html, colspan, rowspan, bg, width, valign}. Percentages in widths belong to the columns."""
    al = f' align="{align}"' if align in ("center", "right") else ""
    out = [f'<table border="{1 if border else 0}" cellspacing="0" cellpadding="4" width="{width}"{al} '
           'style="border-collapse:collapse; border-color:#808080; border-style:solid; margin-top:4px; margin-bottom:4px">']
    for row in rows:
        out.append("<tr>")
        for c in row:
            a = ""
            for k in ("colspan", "rowspan"):
                if c.get(k, 1) > 1:
                    a += f' {k}="{min(int(c[k]), 1000)}"'
            if c.get("bg"):
                a += f' bgcolor="{c["bg"]}"'
            if c.get("width"):
                a += f' width="{c["width"]}"'
            if c.get("valign") in ("middle", "bottom"):
                a += f' valign="{c["valign"]}"'
            out.append(f'<td{a}>{c.get("html") or "<p></p>"}</td>')
        out.append("</tr>")
    out.append("</table>")
    return "".join(out)
