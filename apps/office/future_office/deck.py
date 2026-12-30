# SPDX-FileCopyrightText: © 2026 Toparma Ltd
""".myslides: Future Slides' presentation model and file formats.

A .myslides file is a ZIP archive holding:
  mimetype       "application/x-future-myslides" (stored first, uncompressed)
  meta.json      {"format": "myslides", "version": 1, title, author, created, modified}
  slides.json    {"size": [w, h], "theme": name, "slides": [slide, ...]}
  media/<name>   pictures used by the slides

Coordinates are pixels at 96 dpi: a 16:9 slide is 1280 x 720 (13.33 x 7.5 inches),
so 1 px = 9525 EMU in PowerPoint terms and font point sizes match PowerPoint's.

slide   = {"layout", "elements": [element], "notes", "bg" (colour or None), "transition"}
element = {"type": text|rect|round|ellipse|triangle|arrow|line|image,
           "x", "y", "w", "h", "rot", "fill", "line", "line_w", "html", "media", "role"}
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .i18n import tr

from .page_html import set_html

MIMETYPE = "application/x-future-myslides"
VERSION = 1
MAX_MEMBER = 200 * 1024 * 1024
EMU = 9525                       # EMU per pixel at 96 dpi
SIZES = {"Widescreen (16:9)": (1280, 720), "Standard (4:3)": (960, 720)}
TRANSITIONS = ("None", "Fade", "Push", "Wipe")
SHAPES = ("rect", "round", "ellipse", "triangle", "arrow", "diamond", "hexagon", "star", "callout",
          "parallelogram", "line")

THEMES = {
    # name: background, title colour, body colour, accent, title font, body font, decoration
    "Clean":    dict(bg="#ffffff", title="#1f1f1f", body="#404040", accent="#c0603a",
                     tfont="Carlito", bfont="Carlito", deco="none"),
    "Sunset":   dict(bg="#fff8f3", title="#8a3517", body="#4a3b33", accent="#c0603a",
                     tfont="Caladea", bfont="Carlito", deco="band"),
    "Midnight": dict(bg="#14213d", title="#ffffff", body="#d9e1f2", accent="#fca311",
                     tfont="Carlito", bfont="Carlito", deco="line"),
    "Forest":   dict(bg="#f2f7f2", title="#1e5631", body="#2f3e2f", accent="#4c9a2a",
                     tfont="Caladea", bfont="Carlito", deco="side"),
    "Slate":    dict(bg="#2b2d42", title="#edf2f4", body="#c9ced6", accent="#ef233c",
                     tfont="Carlito", bfont="Carlito", deco="band"),
    "Paper":    dict(bg="#fbf7ee", title="#3d2c1e", body="#4b3f33", accent="#9c6644",
                     tfont="Caladea", bfont="Caladea", deco="line"),
    # Future Glass: a soft slope of colour from bg to bg2, with glass bubbles
    "Glass Dawn":   dict(bg="#ffeadb", bg2="#e3e6ff", title="#7a2f12", body="#43332d", accent="#b5502b",
                         tfont="Carlito", bfont="Carlito", deco="glass"),
    "Glass Sky":    dict(bg="#e6f3ff", bg2="#d9e2ff", title="#143f78", body="#2c3a4e", accent="#2563b8",
                         tfont="Carlito", bfont="Carlito", deco="glass"),
    "Glass Sea":    dict(bg="#dff6f3", bg2="#d3e9f7", title="#0d4f55", body="#27424a", accent="#0f7a80",
                         tfont="Carlito", bfont="Carlito", deco="glass"),
    "Glass Meadow": dict(bg="#eef7e0", bg2="#d6f0e2", title="#24532a", body="#33452f", accent="#3b7d34",
                         tfont="Caladea", bfont="Carlito", deco="glass"),
    "Glass Stone":  dict(bg="#f4f5f7", bg2="#dfe4ea", title="#23303f", body="#3c4754", accent="#50637a",
                         tfont="Carlito", bfont="Carlito", deco="glass"),
    "Glass Night":  dict(bg="#131a2e", bg2="#2a2148", title="#ffffff", body="#d5dcee", accent="#ff9b6a",
                         tfont="Carlito", bfont="Carlito", deco="glass"),
    "Glass Ember":  dict(bg="#2a1420", bg2="#47201a", title="#fff1e6", body="#f0d6c8", accent="#ff9a5c",
                         tfont="Caladea", bfont="Carlito", deco="glass"),
    "Glass Berry":  dict(bg="#2b1237", bg2="#15264a", title="#ffeefa", body="#e3d2ea", accent="#f58ac8",
                         tfont="Carlito", bfont="Carlito", deco="glass"),
}



def mix(a: str, b: str, k: float) -> str:
    """The colour k of the way from a to b."""
    x, y = (tuple(int(c[-6:][i:i + 2], 16) for i in (0, 2, 4)) for c in (a, b))
    return "#" + "".join(f"{round(p + (q - p) * k):02x}" for p, q in zip(x, y))


LAYOUTS = ("Title Slide", "Title and Content", "Section Header", "Two Content", "Title Only", "Blank")


class DeckError(Exception):
    pass


def _text(html_body: str, size: int, colour: str, font: str, bold: bool = False, align: str = "left") -> str:
    weight = "700" if bold else "400"
    return (f'<p align="{align}" style="margin:0"><span style="font-family:\'{font}\'; font-size:{size}pt; '
            f'font-weight:{weight}; color:{colour};">{html_body}</span></p>')


def placeholder(role: str, layout: str, size: tuple[int, int], theme: str) -> dict:
    """A text element for a layout's title/subtitle/body box, styled for the theme."""
    w, h = size
    t = THEMES.get(theme, THEMES["Clean"])
    m = 64 * w // 1280
    if role == "title" and layout == "Title Slide":
        box, html = (m, h * 0.30, w - 2 * m, 140), _text(tr("Click to add title"), 48, t["title"], t["tfont"], True, "center")
    elif role == "subtitle":
        box, html = (m, h * 0.30 + 160, w - 2 * m, 80), _text(tr("Click to add subtitle"), 24, t["body"], t["bfont"], False, "center")
    elif role == "title" and layout == "Section Header":
        box, html = (m, h * 0.40, w - 2 * m, 120), _text("Section title", 44, t["title"], t["tfont"], True)
    elif role == "title":
        box, html = (m, 36, w - 2 * m, 100), _text(tr("Click to add title"), 36, t["title"], t["tfont"], True)
    elif role == "left":
        box, html = (m, 160, (w - 3 * m) / 2, h - 220), _bullets(tr("Click to add text"), 22, t)
    elif role == "right":
        box, html = (2 * m + (w - 3 * m) / 2, 160, (w - 3 * m) / 2, h - 220), _bullets(tr("Click to add text"), 22, t)
    else:  # body
        box, html = (m, 160, w - 2 * m, h - 220), _bullets(tr("Click to add text"), 24, t)
    x, y, bw, bh = box
    return new_element("text", x, y, bw, bh, html=html, role=role, hint=True)


def _bullets(first: str, size: int, t: dict) -> str:
    st = f'font-family:\'{t["bfont"]}\'; font-size:{size}pt; color:{t["body"]};'
    return f'<ul style="margin-left:0; -qt-list-indent:1"><li style="{st}"><span style="{st}">{first}</span></li></ul>'


LAYOUT_ROLES = {"Title Slide": ("title", "subtitle"), "Title and Content": ("title", "body"),
                "Section Header": ("title",), "Two Content": ("title", "left", "right"),
                "Title Only": ("title",), "Blank": ()}


def new_element(kind: str, x: float, y: float, w: float, h: float, **kw) -> dict:
    e = {"type": kind, "x": round(x), "y": round(y), "w": round(w), "h": round(h), "rot": 0,
         "fill": None, "line": None, "line_w": 2, "html": "", "media": None, "role": None, "hint": False}
    e.update(kw)
    return e


def new_slide(layout: str = "Title and Content", size: tuple[int, int] = (1280, 720), theme: str = "Clean") -> dict:
    return {"layout": layout, "notes": "", "bg": None, "transition": "None",
            "elements": [placeholder(r, layout, size, theme) for r in LAYOUT_ROLES.get(layout, ())]}


@dataclass
class Deck:
    MIME = MIMETYPE
    FORMAT = "myslides"
    NAME = "Future Slides"
    slides: list[dict] = field(default_factory=list)
    size: tuple[int, int] = (1280, 720)
    theme: str = "Clean"
    meta: dict = field(default_factory=dict)
    media: dict[str, bytes] = field(default_factory=dict)

    @classmethod
    def blank(cls) -> "Deck":
        d = cls()
        d.slides.append(new_slide("Title Slide", d.size, d.theme))
        return d

    def add_media(self, data: bytes, ext: str = "png") -> str:
        name = hashlib.sha1(data).hexdigest()[:16] + "." + (ext.lower().lstrip(".") or "png")
        self.media[name] = data
        return name

    def used_media(self) -> set[str]:
        return {e["media"] for s in self.slides for e in s["elements"] if e.get("media")}

    def to_json(self) -> dict:
        return {"size": list(self.size), "theme": self.theme, "slides": copy.deepcopy(self.slides)}

    def restore(self, state: dict) -> None:
        self.size = tuple(state["size"])
        self.theme = state["theme"]
        self.slides = copy.deepcopy(state["slides"])

    @staticmethod
    def plain_text_html(html: str) -> str:
        from PySide6.QtGui import QTextDocument
        d = QTextDocument()
        d.setHtml(html)
        return d.toPlainText()

    def plain_text(self, i: int) -> str:
        out = [self.plain_text_html(e["html"]) for e in self.slides[i]["elements"]
               if e.get("html") and not e.get("hint")]
        return "\n".join(t for t in out if t.strip())

    # ---- .myslides --------------------------------------------------------
    def save(self, path: str | Path) -> None:
        path = Path(path)
        meta = {"format": self.FORMAT, "version": VERSION, "created": _now(), **self.meta, "modified": _now()}
        used = self.used_media()
        tmp = path.with_suffix(path.suffix + ".tmp")
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), self.MIME, compress_type=zipfile.ZIP_STORED)
            z.writestr("meta.json", json.dumps(meta, indent=2), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("slides.json", json.dumps(self.to_json(), indent=1), compress_type=zipfile.ZIP_DEFLATED)
            for name, data in self.media.items():
                if name in used:
                    z.writestr(f"media/{_safe(name)}", data, compress_type=zipfile.ZIP_DEFLATED)
        with open(tmp, "rb+") as fh:
            os.fsync(fh.fileno())
        tmp.replace(path)
        self.meta = meta

    @classmethod
    def load(cls, path: str | Path) -> "Deck":
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise DeckError(tr("Not a .{cls_format} file: {exc}", cls_format=cls.FORMAT, exc=exc)) from exc
        with z:
            names = set(z.namelist())
            if "mimetype" not in names or z.read("mimetype").decode(errors="replace") != cls.MIME:
                raise DeckError(tr("Not a .{cls_format} file (missing or wrong mimetype)", cls_format=cls.FORMAT))
            for info in z.infolist():
                if info.file_size > MAX_MEMBER:
                    raise DeckError(tr("{info_filename} is too large", info_filename=info.filename))
            meta = json.loads(z.read("meta.json")) if "meta.json" in names else {}
            if int(meta.get("version", 1)) > VERSION:
                raise DeckError(tr("This file was made by a newer {cls_name}", cls_name=cls.NAME))
            data = json.loads(z.read("slides.json"))
            media = {_safe(n[6:]): z.read(n) for n in names if n.startswith("media/") and not n.endswith("/")}
        d = cls(meta=meta, media=media)
        d.restore({"size": data.get("size", [1280, 720]), "theme": data.get("theme", "Clean"),
                   "slides": data.get("slides", [])})
        for s in d.slides:
            s.setdefault("notes", ""); s.setdefault("bg", None); s.setdefault("transition", "None")
            s.setdefault("layout", "Blank")
            s["elements"] = [new_element(e.get("type", "rect"), e.get("x", 0), e.get("y", 0), e.get("w", 10),
                                         e.get("h", 10), **{k: v for k, v in e.items()
                                                            if k not in ("type", "x", "y", "w", "h")})
                             for e in s.get("elements", [])]
            for e in s["elements"]:
                if e.get("media") and e["media"] not in d.media:
                    e["media"] = None
        if not d.slides:
            d.slides.append(new_slide("Blank", d.size, d.theme))
        return d

    # ---- PowerPoint -------------------------------------------------------
    def save_pptx(self, path: str | Path) -> None:
        save_pptx(self, path)

    @classmethod
    def load_pptx(cls, path: str | Path) -> "Deck":
        return load_pptx(path)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _safe(name: str) -> str:
    base = PurePosixPath(name.replace("\\", "/")).name
    if not base or base in (".", ".."):
        raise DeckError(tr("Bad media name {name!r}", name=name))
    return base


# ---------------------------------------------------------------------------
# .pptx export / import (python-pptx)
# ---------------------------------------------------------------------------
def _rgb(colour: str):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(colour.lstrip("#")[-6:].upper())     # "#99aabbcc" is see-through; keep its colour


def _html_paragraphs(html: str):
    """Yield (alignment, bullet, [(text, bold, italic, underline, size_pt, colour, font)]) per paragraph."""
    from PySide6.QtGui import QTextDocument
    d = QTextDocument()
    set_html(d, html)
    b = d.begin()
    while b.isValid():
        al = b.blockFormat().alignment()
        align = "center" if al & 0x4 else "right" if al & 0x2 else "justify" if al & 0x8 else "left"
        runs = []
        it = b.begin()
        while not it.atEnd():
            f = it.fragment()
            if f.isValid():
                cf = f.charFormat()
                col = cf.foreground().color().name() if cf.foreground().style() else None
                fams = cf.fontFamilies() or []
                runs.append((f.text(), cf.fontWeight() >= 600, cf.fontItalic(), cf.fontUnderline(),
                             cf.fontPointSize() or None, col, fams[0] if fams else None))
            it += 1
        yield align, b.textList() is not None, runs
        b = b.next()


def save_pptx(deck: Deck, path: str | Path) -> None:
    import io
    from pptx import Presentation
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Emu, Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(deck.size[0] * EMU), Emu(deck.size[1] * EMU)
    blank = prs.slide_layouts[6]
    theme = THEMES.get(deck.theme, THEMES["Clean"])
    kinds = {"rect": MSO_SHAPE.RECTANGLE, "round": MSO_SHAPE.ROUNDED_RECTANGLE, "ellipse": MSO_SHAPE.OVAL,
             "triangle": MSO_SHAPE.ISOSCELES_TRIANGLE, "arrow": MSO_SHAPE.RIGHT_ARROW, "diamond": MSO_SHAPE.DIAMOND,
             "hexagon": MSO_SHAPE.HEXAGON, "star": MSO_SHAPE.STAR_5_POINT,
             "callout": MSO_SHAPE.ROUNDED_RECTANGULAR_CALLOUT, "parallelogram": MSO_SHAPE.PARALLELOGRAM}
    aligns = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
    for s in deck.slides:
        ps = prs.slides.add_slide(blank)
        bg = ps.background.fill
        bg.solid()
        bg.fore_color.rgb = _rgb(s.get("bg") or theme["bg"])
        for e in s["elements"]:
            if e.get("hint"):
                continue                 # untouched "Click to add…" boxes are not shown, as in a slide show
            x, y, w, h = (Emu(int(e[k] * EMU)) for k in ("x", "y", "w", "h"))
            t = e["type"]
            if t == "image" and e.get("media") in deck.media:
                shp = ps.shapes.add_picture(io.BytesIO(deck.media[e["media"]]), x, y, w, h)
            elif t == "line":
                shp = ps.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x, y, Emu(x + w), Emu(y + h))
                shp.line.color.rgb = _rgb(e.get("line") or theme["accent"])
                shp.line.width = Pt(e.get("line_w", 2) * 0.75)
                if e.get("dash"):
                    from pptx.enum.dml import MSO_LINE_DASH_STYLE
                    shp.line.dash_style = MSO_LINE_DASH_STYLE.DASH
                ln = shp.line._get_or_add_ln()
                from pptx.oxml.ns import qn
                for flag, tag in (("arrow_start", "a:headEnd"), ("arrow_end", "a:tailEnd")):
                    if e.get(flag):
                        ln.append(ln.makeelement(qn(tag), {"type": "triangle"}))
            else:
                shp = (ps.shapes.add_textbox(x, y, w, h) if t == "text"
                       else ps.shapes.add_shape(kinds.get(t, MSO_SHAPE.RECTANGLE), x, y, w, h))
                if t != "text" or e.get("fill"):
                    if e.get("fill"):
                        shp.fill.solid(); shp.fill.fore_color.rgb = _rgb(e["fill"])
                    else:
                        shp.fill.background()
                if e.get("line"):
                    shp.line.color.rgb = _rgb(e["line"]); shp.line.width = Pt(e.get("line_w", 2) * 0.75)
                elif t != "text":
                    shp.line.fill.background()
                if e.get("html"):
                    tf = shp.text_frame
                    tf.word_wrap = True
                    first = True
                    for align, bullet, runs in _html_paragraphs(e["html"]):
                        p = tf.paragraphs[0] if first else tf.add_paragraph()
                        first = False
                        p.alignment = aligns[align]
                        if bullet:
                            p.level = 0
                            pPr = p._p.get_or_add_pPr()
                            from pptx.oxml.ns import qn
                            bu = pPr.makeelement(qn("a:buChar"), {"char": "•"})
                            pPr.set("marL", "342900"); pPr.set("indent", "-342900")
                            pPr.append(bu)
                        for text, bold, ital, und, size, col, font in runs:
                            r = p.add_run()
                            r.text = text.replace("\u2028", "\n")
                            r.font.bold, r.font.italic, r.font.underline = bold, ital, und
                            if size:
                                r.font.size = Pt(size)
                            if col:
                                r.font.color.rgb = _rgb(col)
                            if font:
                                r.font.name = font
            if e.get("rot"):
                shp.rotation = float(e["rot"])
            if e.get("role") == "title":
                shp.name = "Title"
        if s.get("notes"):
            ps.notes_slide.notes_text_frame.text = s["notes"]
    prs.core_properties.title = deck.meta.get("title", "")
    prs.save(str(path))


def load_pptx(path: str | Path) -> Deck:
    from .formats.common import FormatError
    from .formats.pptx_in import read
    if not Path(path).stat().st_size:           # "New presentation" in a file manager makes a file with nothing in it
        return Deck.blank()
    try:
        return read(path)
    except FormatError as exc:
        raise DeckError(tr("Could not read the PowerPoint file: {exc}", exc=exc)) from exc
    except (ValueError, KeyError, IndexError, AttributeError, TypeError, RecursionError) as exc:
        raise DeckError(tr("Could not read the PowerPoint file: it is damaged.")) from exc
