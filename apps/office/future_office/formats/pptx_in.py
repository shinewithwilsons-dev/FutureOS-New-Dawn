# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads PowerPoint presentations (.pptx, .ppsx, .potx, .pptm): what is on each slide, with the looks it takes from its layout and theme."""
from __future__ import annotations

import colorsys
import math
import posixpath
import re
from urllib.parse import unquote

from ..deck import Deck, new_element, new_slide
from .common import PICTURES, FormatError, Package, esc, font_name, link_ok, seek, seek_all
from ..i18n import tr

EMU = 9525
SPACES = {"http://schemas.openxmlformats.org/presentationml/2006/main": "p", "http://purl.oclc.org/ooxml/presentationml/main": "p",
          "http://schemas.openxmlformats.org/drawingml/2006/main": "a", "http://purl.oclc.org/ooxml/drawingml/main": "a",
          "http://schemas.openxmlformats.org/officeDocument/2006/relationships": "r", "http://purl.oclc.org/ooxml/officeDocument/relationships": "r",
          "http://schemas.openxmlformats.org/markup-compatibility/2006": "mc", "http://schemas.openxmlformats.org/drawingml/2006/diagram": "dgm",
          "http://schemas.microsoft.com/office/drawing/2008/diagram": "p"}      # ready-drawn diagrams use the same words as slides
SHAPES = {"rect": "rect", "roundRect": "round", "ellipse": "ellipse", "triangle": "triangle", "rtTriangle": "triangle", "rightArrow": "arrow", "homePlate": "arrow",
          "chevron": "arrow", "notchedRightArrow": "arrow", "diamond": "diamond", "hexagon": "hexagon", "star5": "star", "parallelogram": "parallelogram",
          "wedgeRoundRectCallout": "callout", "wedgeRectCallout": "callout", "wedgeEllipseCallout": "callout", "round1Rect": "round", "round2SameRect": "round",
          "round2DiagRect": "round", "snip1Rect": "rect", "snip2SameRect": "rect", "plaque": "round", "flowChartProcess": "rect", "flowChartAlternateProcess": "round",
          "flowChartDecision": "diamond", "flowChartTerminator": "round", "flowChartConnector": "ellipse", "flowChartInputOutput": "parallelogram",
          "flowChartPreparation": "hexagon", "flowChartPredefinedProcess": "rect", "frame": "rect", "bevel": "rect", "foldedCorner": "rect"}
LINES = {"line", "straightConnector1", "bentConnector2", "bentConnector3", "bentConnector4", "bentConnector5", "curvedConnector2", "curvedConnector3", "curvedConnector4", "curvedConnector5"}
PRESET = {"black": "000000", "white": "ffffff", "red": "ff0000", "green": "008000", "blue": "0000ff", "yellow": "ffff00", "gray": "808080", "grey": "808080",
          "orange": "ffa500", "purple": "800080", "cyan": "00ffff", "magenta": "ff00ff", "navy": "000080", "silver": "c0c0c0"}
PLAIN_TABLE = "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"             # the look PowerPoint gives a new table


def tidy(root):
    def short(t: str) -> str:
        if t.startswith("{"):
            ns, _, n = t[1:].partition("}")
            return f"{SPACES[ns]}:{n}" if ns in SPACES else n
        return t
    for e in root.iter():
        if isinstance(e.tag, str):
            e.tag = short(e.tag)
            if any(k.startswith("{") for k in e.attrib):
                items = [(short(k), v) for k, v in e.attrib.items()]
                e.attrib.clear()
                e.attrib.update(items)
    return root


def whole(e, k: str, d: int = 0) -> int:
    try:
        return int(float(e.get(k, d))) if e is not None else d
    except (TypeError, ValueError, OverflowError):
        return d


class Part:
    """One page of the package (slide, layout or master) with its links to other parts."""

    def __init__(self, z: Package, name: str) -> None:
        self.name, self.x, self.rels = name, tidy(z.xml(name)), {}
        n = posixpath.join(posixpath.dirname(name), "_rels", posixpath.basename(name) + ".rels")
        if z.has(n):
            for r in z.xml(n):
                t, out = r.get("Target", ""), r.get("TargetMode") == "External"
                if not out:
                    t = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(t))) if not t.startswith("/") else t[1:]
                self.rels[r.get("Id")] = (r.get("Type", "").rsplit("/", 1)[-1], t, out)

    def first(self, kind: str) -> str | None:
        return next((t for k, t, out in self.rels.values() if k == kind and not out), None)


class Reader:
    def __init__(self, path) -> None:
        self.z = Package(path)
        self.lost: list[str] = []
        self.deck = Deck(theme="Clean")
        self.parts: dict[str, Part] = {}
        self.themes: dict[str, tuple[dict, dict]] = {}
        self.scheme: dict[str, str] = {}
        self.fonts: dict[str, str] = {}
        self.pics: dict[tuple, str | None] = {}

    def miss(self, w: str) -> None:
        if w not in self.lost:
            self.lost.append(w)

    def part(self, name: str | None) -> Part | None:
        if not name or not self.z.has(name):
            return None
        if name not in self.parts:
            self.parts[name] = Part(self.z, name)
        return self.parts[name]

    # ---- the whole file ------------------------------------------------------------
    def read(self) -> Deck:
        main = "ppt/presentation.xml"
        if self.z.has("_rels/.rels"):
            main = next((r.get("Target", main).lstrip("/") for r in self.z.xml("_rels/.rels") if r.get("Type", "").endswith("/officeDocument")), main)
        p = self.part(main)
        if p is None:
            raise FormatError(tr("The file is damaged: its slides can't be found."))
        s = p.x.find("p:sldSz")
        self.size = (whole(s, "cx", 12192000) or 12192000, whole(s, "cy", 6858000) or 6858000)
        self.deck.size = tuple(max(100, min(10000, round(v / EMU))) for v in self.size)
        self.plain = p.x.find("p:defaultTextStyle")
        for i in seek_all(p.x, "p:sldIdLst/p:sldId"):
            q = self.part(p.rels.get(i.get("r:id"), ("", None, False))[1])
            if q is not None:
                self.slide(q)
        if self.z.has("docProps/core.xml"):
            try:
                for e in self.z.xml("docProps/core.xml"):
                    if e.tag.endswith("}title"):
                        self.deck.meta["title"] = (e.text or "").strip()
            except FormatError:
                pass
        if not self.deck.slides:
            self.deck.slides.append(new_slide("Blank", self.deck.size, self.deck.theme))
        self.deck.lost = self.lost
        return self.deck

    def theme(self, master: Part | None, *maps) -> None:
        """Sets the colours and letters that names like "accent1" stand for on this slide."""
        name = master.first("theme") if master else None
        if name not in self.themes:
            colours, fonts = {}, {}
            t = self.part(name)
            if t is not None:
                for e in seek(t.x, ".//a:clrScheme") if seek(t.x, ".//a:clrScheme") is not None else ():
                    for c in e:
                        colours[e.tag[2:]] = (c.get("lastClr") if c.tag == "a:sysClr" else c.get("val")) or "000000"
                for w in ("major", "minor"):
                    f = seek(t.x, f".//a:{w}Font")
                    f = f.find("a:latin") if f is not None else None
                    fonts[w] = font_name(f.get("typeface", "")) if f is not None else ""
            self.themes[name] = (colours, fonts)
        colours, self.fonts = self.themes[name]
        self.scheme = dict(colours)
        names = {"bg1": "lt1", "tx1": "dk1", "bg2": "lt2", "tx2": "dk2"}
        for m in maps:
            if m is not None:
                names.update({k: v for k, v in m.attrib.items() if v in colours})
        self.scheme.update({k: colours[v] for k, v in names.items() if v in colours})

    # ---- colours --------------------------------------------------------------------
    def colour(self, box, ph: str | None = None, clear: bool = False) -> str | None:
        """The colour written inside box. clear: keep how see-through it is (#AARRGGBB)."""
        for c in box if box is not None else ():
            if c.tag == "a:srgbClr":
                v = c.get("val")
            elif c.tag == "a:sysClr":
                v = c.get("lastClr") or "000000"
            elif c.tag == "a:prstClr":
                v = PRESET.get(c.get("val", ""), "808080")
            elif c.tag == "a:schemeClr":
                v = (ph or "").lstrip("#")[-6:] if c.get("val") == "phClr" else self.scheme.get(c.get("val", ""))
            elif c.tag == "a:scrgbClr":
                v = "".join("%02x" % max(0, min(255, round(255 * (whole(c, k) / 100000) ** (1 / 2.2)))) for k in "rgb")
            elif c.tag == "a:hslClr":
                v = "".join("%02x" % round(255 * x) for x in colorsys.hls_to_rgb(whole(c, "hue") / 21600000 % 1, min(1, whole(c, "lum") / 100000), min(1, whole(c, "sat") / 100000)))
            else:
                continue
            if not v or not re.fullmatch(r"[0-9a-fA-F]{6}", v):
                return None
            rgb = [int(v[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            alpha = 1.0
            for m in c:
                k, a = m.tag[2:], whole(m, "val", 100000) / 100000
                if k == "alpha":
                    alpha = max(0, min(1, a))
                elif k in ("lumMod", "lumOff", "satMod"):
                    h, l, s = colorsys.rgb_to_hls(*rgb)
                    l, s = (l * a, s) if k == "lumMod" else (l + a, s) if k == "lumOff" else (l, s * a)
                    rgb = list(colorsys.hls_to_rgb(h, max(0, min(1, l)), max(0, min(1, s))))
                elif k == "tint":
                    rgb = [1 - (1 - x) * a for x in rgb]
                elif k == "shade":
                    rgb = [x * a for x in rgb]
            out = "".join("%02x" % round(255 * x) for x in rgb)
            return f"#{round(255 * alpha):02x}{out}" if clear and alpha < .995 else "#" + out
        return None

    def fill(self, pr, ph=None):
        """("none", None), ("one", colour), ("picture", its element) or None when nothing is said."""
        for e in pr if pr is not None else ():
            if e.tag == "a:noFill":
                return "none", None
            if e.tag == "a:solidFill":
                return "one", self.colour(e, ph, True)
            if e.tag == "a:gradFill":
                got = [c for c in (self.colour(g, ph) for g in e.iter("a:gs")) if c]
                if got:
                    self.miss("colours that fade into each other (shown as one colour)")
                    return "one", "#" + "".join("%02x" % round(sum(int(c[i:i + 2], 16) for c in got) / len(got)) for i in (1, 3, 5))
            if e.tag == "a:pattFill":
                return "one", self.colour(e.find("a:fgClr"), ph)
            if e.tag == "a:blipFill":
                return "picture", e
        return None

    # ---- slides ---------------------------------------------------------------------
    def slide(self, p: Part) -> None:
        layout = self.part(p.first("slideLayout"))
        master = self.part(layout.first("slideMaster")) if layout else None
        over = [seek(q.x, "p:clrMapOvr/a:overrideClrMapping") if q else None for q in (layout, p)]
        self.theme(master, master.x.find("p:clrMap") if master else None, *over)
        self.master, self.layout = master, layout
        s = {"layout": "Blank", "notes": "", "bg": None, "transition": "None", "elements": []}
        els = s["elements"]
        for q in (p, layout, master):
            bg = seek(q.x, "p:cSld/p:bg") if q else None
            if bg is None:
                continue
            pr, ref = bg.find("p:bgPr"), bg.find("p:bgRef")
            got = self.fill(pr) if pr is not None else ("one", self.colour(ref))
            if got and got[0] == "one":
                s["bg"] = (got[1] or "#ffffff").replace("#", "")[-6:]
                s["bg"] = "#" + s["bg"]
            elif got and got[0] == "picture":
                n = self.picture(q, got[1])
                if n:
                    els.append(new_element("image", 0, 0, *self.deck.size, media=n))
            break
        if s["bg"] is None:
            s["bg"] = "#" + self.scheme.get("bg1", "ffffff")
        show = p.x.get("showMasterSp", "1") not in ("0", "false")
        for q in (master if layout is not None and layout.x.get("showMasterSp", "1") not in ("0", "false") else None, layout):
            if q is not None and show:
                self.tree(q, seek(q.x, "p:cSld/p:spTree"), (1, 0, 1, 0), els, True)
        self.tree(p, seek(p.x, "p:cSld/p:spTree"), (1, 0, 1, 0), els, False)
        if p.x.find("p:timing") is not None or p.x.find("p:transition") is not None:
            self.miss("movement and changes between slides")
        n = self.part(p.first("notesSlide"))
        if n is not None:
            said, other = [], []
            for sp in n.x.iter("p:sp"):
                ph = seek(sp, "p:nvSpPr/p:nvPr/p:ph")
                w = "\n".join("".join("\n" if r.tag == "a:br" else r.text or "" for r in t.iter() if r.tag in ("a:t", "a:br")) for t in sp.iter("a:p")).strip()
                if ph is None:
                    other.append(w)
                elif ph.get("type", "body") == "body":
                    said.append(w)
            s["notes"] = "\n".join(w for w in said if w) or "\n".join(w for w in other if w)
        self.deck.slides.append(s)

    def tree(self, part: Part, box, fit, els: list, art: bool, deep: int = 0) -> None:
        """art: things drawn on the layout behind every slide; its places for text are left out."""
        if deep > 20:
            return
        for e in box if box is not None else ():
            if e.tag == "mc:AlternateContent":
                pick = e.find("mc:Fallback")
                if pick is None or not len(pick):
                    pick = e.find("mc:Choice")
                self.tree(part, pick, fit, els, art, deep + 1)
            elif e.tag == "p:grpSp":
                x = seek(e, "p:grpSpPr/a:xfrm")
                f = fit
                if x is not None:
                    o, c, co, ce = (x.find(f"a:{k}") for k in ("off", "ext", "chOff", "chExt"))
                    kx = whole(c, "cx") / (whole(ce, "cx") or whole(c, "cx") or 1)
                    ky = whole(c, "cy") / (whole(ce, "cy") or whole(c, "cy") or 1)
                    f = (fit[0] * kx, fit[0] * (whole(o, "x") - whole(co, "x") * kx) + fit[1], fit[2] * ky, fit[2] * (whole(o, "y") - whole(co, "y") * ky) + fit[3])
                    if whole(x, "rot"):
                        self.miss("turned groups (shown straight)")
                self.tree(part, e, f, els, art, deep + 1)
            elif e.tag in ("p:sp", "p:cxnSp"):
                self.shape(part, e, fit, els, art)
            elif e.tag == "p:pic":
                pr = e.find("p:spPr")
                b = self.box(pr, fit)
                if b is None:
                    at = self.inherit(e)
                    b = next((x for x in (self.box(q.find("p:spPr"), fit) for q in at) if x), None)
                g = seek(pr, "a:prstGeom") if pr is not None else None
                g = g if g is not None else next((x for x in (seek(q, "p:spPr/a:prstGeom") for q in self.inherit(e)) if x is not None), None)
                n = self.picture(part, e.find("p:blipFill"), g.get("prst", "rect") if g is not None else "rect", b[2] / b[3] if b[3] else 1) if b else None
                if n:
                    els.append(new_element("image", *b[:4], media=n, rot=b[4]))
                if seek(e, ".//a:videoFile") is not None or seek(e, ".//a:audioFile") is not None:
                    self.miss("films and sounds")
            elif e.tag == "p:graphicFrame":
                self.frame(part, e, fit, els, art, deep)

    def box(self, pr, fit):
        """(x, y, w, h, turn, flipped sideways, flipped over)"""
        x = pr.find("a:xfrm") if pr is not None else None
        if x is None:
            x = pr.find("p:xfrm") if pr is not None else None
        o, c = (x.find("a:off"), x.find("a:ext")) if x is not None else (None, None)
        if o is None or c is None:
            return None
        a, b, k, d = fit
        lim = lambda v: max(-50000, min(50000, v / EMU))
        rot = whole(x, "rot") / 60000
        return (lim(whole(o, "x") * a + b), lim(whole(o, "y") * k + d), lim(whole(c, "cx") * a), lim(whole(c, "cy") * k), round((rot + 180) % 360 - 180, 1) if rot else 0,
                x.get("flipH") in ("1", "true"), x.get("flipV") in ("1", "true"))

    def inherit(self, e) -> list:
        """The same place on the layout and on the master: nearest first."""
        ph = next((x for k in ("p:nvSpPr", "p:nvPicPr", "p:nvGraphicFramePr") for x in [seek(e, f"{k}/p:nvPr/p:ph")] if x is not None), None)
        if ph is None:
            return []
        kind, idx, out = ph.get("type", "obj"), ph.get("idx"), []
        same = {"ctrTitle": "title", "subTitle": "body", "obj": "body", "pic": "body", "tbl": "body", "chart": "body", "dgm": "body", "media": "body", "clipArt": "body"}
        for q, by_idx in ((self.layout, True), (self.master, False)):
            best = None
            for sp in q.x.iter("p:sp") if q is not None else ():
                h = seek(sp, "p:nvSpPr/p:nvPr/p:ph")
                if h is None:
                    continue
                t = h.get("type", "obj")
                if by_idx and idx is not None and h.get("idx") == idx or by_idx and idx is None and t == kind:
                    best = sp
                    break
                if best is None and same.get(t, t) == same.get(kind, kind) and (not by_idx or idx is None):
                    best = sp
            if best is not None:
                out.append(best)
        return out

    def shape(self, part: Part, e, fit, els: list, art: bool) -> None:
        nv = next((x for x in e if x.tag in ("p:nvSpPr", "p:nvCxnSpPr")), None)
        ph = seek(nv, "p:nvPr/p:ph") if nv is not None else None
        c = nv.find("p:cNvPr") if nv is not None else None
        if art and ph is not None or c is not None and c.get("hidden") in ("1", "true"):
            return
        pr, at = e.find("p:spPr"), self.inherit(e) if ph is not None else []
        chain = [pr] + [q.find("p:spPr") for q in at]
        b = next((x for i, x in enumerate(self.box(q, fit if not i else (1, 0, 1, 0)) for i, q in enumerate(chain)) if x), None)
        if b is None:
            return
        x, y, w, h, rot, fh, fv = b
        style = e.find("p:style")
        refs = {k: style.find(f"a:{k}Ref") for k in ("fill", "ln", "font")} if style is not None else {}
        geo = next((q.find("a:prstGeom").get("prst", "rect") for q in chain if q is not None and q.find("a:prstGeom") is not None), "rect")
        own = pr.find("a:custGeom") if pr is not None else None
        ln = next((q.find("a:ln") for q in chain if q is not None and q.find("a:ln") is not None), None)
        lf = self.fill(ln)
        line = "#" + lf[1][-6:] if lf and lf[0] == "one" and lf[1] else None
        r = refs.get("ln")
        if lf is None and r is not None and r.get("idx", "0") != "0":
            line = self.colour(r)
        wide = max(1, round(whole(ln, "w", 9525 if r is None else 12700) / EMU))
        if e.tag == "p:cxnSp" or geo in LINES and own is None:
            if geo.startswith(("bent", "curved")):
                self.miss("bent lines (shown straight)")
            end = lambda k: ln is not None and ln.find(k) is not None and ln.find(k).get("type", "none") != "none"
            if line:
                els.append(new_element("line", x + (w if fh else 0), y + (h if fv else 0), -w if fh else w, -h if fv else h, line=line, line_w=wide, rot=rot,
                                       arrow_start=end("a:headEnd"), arrow_end=end("a:tailEnd")))
            return
        got = next((g for g in (self.fill(q) for q in chain) if g), None)
        r = refs.get("fill")
        if got is None and r is not None and r.get("idx", "0") != "0":
            got = "one", self.colour(r, None, True)
        fill = got[1] if got and got[0] == "one" else None
        kind = "text" if fill is None and line is None and own is None else SHAPES.get(geo)
        body = e.find("p:txBody")
        up = next((v for v in (bp.get("vert") for bp in (seek(q, "p:txBody/a:bodyPr") for q in [e] + at) if bp is not None) if v), "horz")
        turn = {"vert270": -90, "vert": 90, "eaVert": 90}.get(up, 0) if body is not None else 0
        if turn and any(r.text for r in body.iter("a:t")):              # sideways words get a box of their own
            if fill or line:
                els.append(new_element(SHAPES.get(geo) or "rect", x, y, w, h, fill=fill, line=line, line_w=wide, rot=rot))
                fill = line = None
            kind, rot, x, y, w, h = "text", rot + turn, x + w / 2 - h / 2, y + h / 2 - w / 2, h, w
        elif geo in ("downArrow", "upArrow", "leftArrow") and own is None and (fill or line):
            q = {"downArrow": 90, "upArrow": -90, "leftArrow": 180}[geo]
            els.append(new_element("arrow", *((x + w / 2 - h / 2, y + h / 2 - w / 2, h, w) if q != 180 else (x, y, w, h)), fill=fill, line=line, line_w=wide, rot=rot + q))
            fill, line, kind = None, None, "text"
        html, tall = self.text(part, e, body, at, ph, self.colour(refs.get("font")), w) if body is not None else ("", 0)
        if got and got[0] == "picture":
            n = self.picture(part, got[1])
            if n:
                els.append(new_element("image", x, y, w, h, media=n, rot=rot))
                fill, kind = None, "text" if line is None else kind
        if own is not None and (fill or line):
            n = self.freeform(own, w, h, fill, line, wide, fh, fv)
            if n:
                els.append(new_element("image", x, y, w, h, media=n, rot=rot))
                fill = line = None
                kind = "text"
        if kind is None or own is not None and kind != "text":
            kind = "rect"
            self.miss("some special shapes (shown as boxes)")
        if kind == "text":
            if not html:
                return
            hang = next((v for v in (bp.get("anchor") for bp in [seek(q, "p:txBody/a:bodyPr") for q in [e] + at] if bp is not None) if v), "t")
            if hang in ("b", "ctr") and tall < h - 4:           # our boxes start at the top, so the box itself moves down
                k = (h - tall) * (1 if hang == "b" else .5)
                y, h = y + k, h - k
        t = ph.get("type", "") if ph is not None else ""
        els.append(new_element(kind, x, y, w, h, fill=fill, line=line, line_w=wide, html=html, rot=rot, role="title" if t in ("title", "ctrTitle") and html else None))

    # ---- text -----------------------------------------------------------------------
    def looks(self, p: dict, c: dict, e) -> None:
        """Lays what one style says over what is known: p for the paragraph, c for its letters."""
        if e is None:
            return
        if e.tag != "a:rPr":
            if e.get("algn"):
                p["align"] = {"ctr": "center", "r": "right", "just": "justify", "dist": "justify"}.get(e.get("algn"), "left")
            if e.get("rtl"):
                p["rtl"] = e.get("rtl") in ("1", "true")
            for k in e:
                if k.tag in ("a:buNone", "a:buChar", "a:buAutoNum", "a:buBlip"):
                    p["mark"] = {"a:buNone": "", "a:buAutoNum": "ol"}.get(k.tag, "ul")
                    if k.tag == "a:buAutoNum":
                        p["kind"] = {"al": "a", "ro": "i"}.get(k.get("type", "")[:2], "1")
                        if k.get("type", "").endswith(("UcPeriod", "UcParenR", "UcParenBoth")):
                            p["kind"] = p["kind"].upper()
                        p["start"] = whole(k, "startAt", 1)
                elif k.tag == "a:spcBef" and k.find("a:spcPts") is not None:
                    p["before"] = whole(k.find("a:spcPts"), "val") / 75
                elif k.tag == "a:spcBef" and k.find("a:spcPct") is not None:
                    p["before%"] = whole(k.find("a:spcPct"), "val") / 100000
            e = e.find("a:defRPr")
            if e is None:
                return
        if e.get("sz"):
            c["size"] = whole(e, "sz", 1800) / 100
        for k in ("b", "i"):
            if e.get(k):
                c[k] = e.get(k) in ("1", "true")
        if e.get("u"):
            c["u"] = e.get("u") != "none"
        if e.get("strike"):
            c["s"] = e.get("strike") != "noStrike"
        if e.get("baseline"):
            v = whole(e, "baseline")
            c["va"] = "super" if v > 0 else "sub" if v < 0 else ""
        if e.get("cap"):
            c["caps"] = e.get("cap") == "all"
        f = self.fill(e)
        if f and f[0] == "one" and f[1]:
            c["color"] = "#" + f[1][-6:]
        f = e.find("a:latin")
        if f is not None and f.get("typeface"):
            n = f.get("typeface")
            c["font"] = self.fonts.get("major" if n.startswith("+mj") else "minor", "") if n.startswith("+m") else font_name(n)

    def text(self, part: Part, e, body, at: list, ph, ink: str | None, w: float) -> tuple[str, float]:
        """The page text and about how tall it is."""
        kind = ph.get("type", "obj") if ph is not None else ""
        group = "titleStyle" if kind in ("title", "ctrTitle") else "bodyStyle" if ph is not None and kind not in ("dt", "ftr", "sldNum") else "otherStyle"
        base = [self.plain] if group == "otherStyle" else []
        if self.master is not None:
            base.append(seek(self.master.x, f"p:txStyles/p:{group}"))
        base += [seek(q, "p:txBody/a:lstStyle") for q in reversed(at)] + [body.find("a:lstStyle")]
        base = [s for s in base if s is not None]
        bp = body.find("a:bodyPr")
        fit = bp.find("a:normAutofit") if bp is not None else None
        scale = whole(fit, "fontScale", 100000) / 100000 or 1
        out: list[tuple[str, str, int, str]] = []            # list kind, number style, level, words
        tall, any_words = 0.0, False
        for q in body.findall("a:p"):
            pp = q.find("a:pPr")
            lvl = max(0, min(8, whole(pp, "lvl")))
            p, c = {}, {"size": 18}
            if ink:
                c["color"] = ink
            for s in base:
                self.looks(p, c, s.find("a:defPPr"))
                self.looks(p, c, s.find(f"a:lvl{lvl + 1}pPr"))
            self.looks(p, c, pp)
            words, count = [], 0
            big, ink_now = c["size"] * scale, c.get("color") or "#" + self.scheme.get("tx1", "000000")
            for r in q:
                if r.tag == "a:br":
                    words.append("<br />"); count = (int(count / max(1, w)) + 1) * w
                    continue
                if r.tag not in ("a:r", "a:fld"):
                    continue
                t = r.find("a:t")
                if t is None or not t.text:
                    continue
                d = dict(c)
                self.looks({}, d, r.find("a:rPr"))
                k = seek(r, "a:rPr/a:hlinkClick")
                url = part.rels.get(k.get("r:id"), ("", "", False)) if k is not None else ("", "", False)
                url = url[1] if url[2] and link_ok(url[1]) else ""
                if url:
                    d.setdefault("u", True)
                    if "hlink" in self.scheme and seek(r, "a:rPr/a:solidFill") is None:
                        d["color"] = "#" + self.scheme["hlink"]
                size = max(1, min(400, d["size"] * scale))
                st = [f"font-size:{size:g}pt"]
                st += [x for x, on in (("font-weight:700", d.get("b")), ("font-style:italic", d.get("i"))) if on]
                deco = " ".join(x for x, on in (("underline", d.get("u")), ("line-through", d.get("s"))) if on)
                st += [f"text-decoration:{deco}"] if deco else []
                st += [f"color:{d['color'] if d.get('color') else '#' + self.scheme.get('tx1', '000000')}"]
                st += [f"font-family:'{d['font']}'"] if d.get("font") else []
                st += [f"vertical-align:{d['va']}"] if d.get("va") else []
                s = esc(t.text.upper() if d.get("caps") else t.text).replace("\x0b", "<br />")
                x = f'<span style="{";".join(st)}">{s}</span>'
                words.append(f'<a href="{esc(url)}">{x}</a>' if url else x)
                count += len(t.text) * size * .67
                big = max(big if words[:-1] else 0, size)
                any_words = any_words or bool(t.text.strip())
            gap = p.get("before", p.get("before%", 0) * big * 1.6) if out else 0
            tall += (int(count / max(20, w - 20)) + 1) * big * 1.6 + gap
            rtl = ' dir="rtl"' if p.get("rtl") else ""
            line = "".join(words)
            if p.get("mark") and line:
                out.append((p["mark"], f' type="{p["kind"]}"' + (f' start="{p["start"]}"' if p.get("start", 1) != 1 else "") if p["mark"] == "ol" else "", lvl, f'<li{rtl} style="font-size:{max(1, big):g}pt; color:{ink_now}">{line}</li>'))
            else:
                empty = f'<span style="font-size:{max(1, big):g}pt">&nbsp;</span>'
                al = p.get("align") or "left"
                out.append(("", "", 0, f'<p align="{al}"{rtl} style="margin:{gap:.0f}px 0 0 0">{line or empty}</p>'))
        if not any_words:
            return "", 0
        page, now = [], []                                      # now: the lists that are open
        for mark, look, lvl, s in out:
            want = lvl + 1 if mark else 0
            while len(now) > want or now and mark and len(now) == want and now[-1] != mark:
                page.append(f"</{now.pop()}>")
            while len(now) < want:
                page.append(f"<{mark}{look}>")
                now.append(mark)
            page.append(s)
        page += [f"</{m}>" for m in reversed(now)]
        return "".join(page), self.height("".join(page), w) or tall + 8

    @staticmethod
    def height(html: str, w: float) -> float:
        """How high the text really is, when there is a screen to ask (0 without one)."""
        try:
            from PySide6.QtGui import QGuiApplication, QTextDocument
        except ImportError:
            return 0
        if QGuiApplication.instance() is None:
            return 0
        d = QTextDocument()
        d.setDocumentMargin(6)
        d.setHtml(html)
        d.setTextWidth(max(10, w))
        return d.size().height()

    # ---- pictures, tables and drawings -------------------------------------------------
    def picture(self, part: Part, fill, outline: str = "rect", wide: float = 1) -> str | None:
        b = fill.find("a:blip") if fill is not None else None
        kind, name, out = part.rels.get(b.get("r:embed"), ("", "", True)) if b is not None else ("", "", True)
        if out or not self.z.has(name):
            if b is not None and b.get("r:link"):
                self.miss("pictures kept in other files")
            return None
        r = fill.find("a:srcRect")
        cut = tuple(whole(r, k) / 100000 for k in "ltrb") if r is not None else (0, 0, 0, 0)
        outline = outline if outline in ("ellipse", "roundRect") else "rect"
        key = (name, cut, outline)
        if key not in self.pics:
            ext = posixpath.splitext(name)[1].lower().lstrip(".")
            if ext not in PICTURES:
                self.miss("drawings in Windows' own picture format (WMF or EMF)" if ext in ("wmf", "emf") else "some pictures")
                self.pics[key] = None
                return None
            data = self.z.read(name)
            if (any(abs(v) > .002 for v in cut) or outline != "rect") and ext != "svg":
                data, ext = self.crop(data, cut, outline, wide) or (data, ext)
            self.pics[key] = self.deck.add_media(data, ext)
        return self.pics[key]

    @staticmethod
    def crop(data: bytes, cut, outline: str, wide: float) -> tuple[bytes, str] | None:
        try:
            from PySide6.QtCore import QBuffer, QByteArray, QRectF, Qt
            from PySide6.QtGui import QImage, QPainter, QPainterPath
        except ImportError:
            return None
        i = QImage.fromData(data)
        l, t, r, b = cut
        w, h = i.width(), i.height()
        x, y, x2, y2 = round(l * w), round(t * h), round((1 - r) * w), round((1 - b) * h)
        if i.isNull() or x2 - x < 1 or y2 - y < 1 or x2 - x > 12000 or y2 - y > 12000:
            return None
        a = QByteArray(); f = QBuffer(a); f.open(QBuffer.WriteOnly)
        i = i.copy(x, y, x2 - x, y2 - y)
        if outline != "rect":
            o = QImage(i.size(), QImage.Format_ARGB32_Premultiplied)
            o.fill(Qt.transparent)
            path, r = QPainterPath(), QRectF(0, 0, i.width(), i.height())
            if outline == "ellipse":
                path.addEllipse(r)
            else:                                               # the picture is stretched to its box, so the corners are too
                k = .1667 * min(1, abs(wide) or 1)
                path.addRoundedRect(r, r.width() * k / (abs(wide) or 1), r.height() * k)
            p = QPainter(o)
            p.setRenderHint(QPainter.Antialiasing)
            p.setClipPath(path)
            p.drawImage(0, 0, i)
            p.end()
            i = o
        i.save(f, "PNG")
        return bytes(a), "png"

    def freeform(self, g, w, h, fill, line, wide, fh, fv) -> str | None:
        """Draws a shape made of its own lines and curves as a picture."""
        try:
            from PySide6.QtCore import QBuffer, QByteArray, QRectF, Qt
            from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
        except ImportError:
            return None
        k = min(2.0, 2400 / max(w, h, 1))
        size = max(1, math.ceil(w * k)), max(1, math.ceil(h * k))
        img = QImage(*size, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        named = {"w": w * EMU, "h": h * EMU, "l": 0, "t": 0, "r": w * EMU, "b": h * EMU, "hc": w * EMU / 2, "vc": h * EMU / 2}

        def num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return named.get(v, 0)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        if fh or fv:
            p.translate(size[0] if fh else 0, size[1] if fv else 0)
            p.scale(-1 if fh else 1, -1 if fv else 1)
        for path in g.iter("a:path"):
            sx, sy = size[0] / (whole(path, "w") or w * EMU or 1), size[1] / (whole(path, "h") or h * EMU or 1)
            q = QPainterPath()
            for c in path:
                pts = [(num(t.get("x")) * sx, num(t.get("y")) * sy) for t in c.iter("a:pt")]
                if c.tag == "a:moveTo" and pts:
                    q.moveTo(*pts[0])
                elif c.tag == "a:lnTo" and pts:
                    q.lineTo(*pts[0])
                elif c.tag == "a:cubicBezTo" and len(pts) == 3:
                    q.cubicTo(*pts[0], *pts[1], *pts[2])
                elif c.tag == "a:quadBezTo" and len(pts) == 2:
                    q.quadTo(*pts[0], *pts[1])
                elif c.tag == "a:arcTo":
                    rx, ry, a, d = num(c.get("wR")) * sx, num(c.get("hR")) * sy, num(c.get("stAng")) / 60000, num(c.get("swAng")) / 60000
                    at = q.currentPosition()
                    t = math.radians(a)
                    q.arcTo(QRectF(at.x() - rx * math.cos(t) - rx, at.y() - ry * math.sin(t) - ry, 2 * rx, 2 * ry), -a, -d)
                elif c.tag == "a:close":
                    q.closeSubpath()
            p.setPen(QPen(QColor(line), wide * k) if line and path.get("stroke", "1") not in ("0", "false") else Qt.NoPen)
            p.setBrush(QColor(fill) if fill and path.get("fill", "norm") != "none" else Qt.NoBrush)
            p.drawPath(q)
        p.end()
        a = QByteArray(); f = QBuffer(a); f.open(QBuffer.WriteOnly)
        img.save(f, "PNG")
        return self.deck.add_media(bytes(a), "png")

    def frame(self, part: Part, e, fit, els: list, art: bool, deep: int) -> None:
        b = self.box(e, fit)
        t = seek(e, ".//a:tbl")
        if t is not None and b:
            return self.table(part, t, b, els)
        ids = seek(e, ".//dgm:relIds")
        if ids is not None and b:                                   # a diagram: PowerPoint keeps a drawing of it beside the data
            data = self.part(part.rels.get(ids.get("r:dm"), ("", None, False))[1])
            ext = next((x for x in data.x.iter() if isinstance(x.tag, str) and x.tag.endswith("dataModelExt")), None) if data is not None else None
            d = self.part(part.rels.get(ext.get("relId"), ("", None, False))[1]) if ext is not None else None
            if d is not None:
                o = e.find("p:xfrm").find("a:off")
                self.tree(d, seek(d.x, ".//p:spTree"), (fit[0], fit[0] * whole(o, "x") + fit[1], fit[2], fit[2] * whole(o, "y") + fit[3]), els, art, deep + 1)
                return
        pic = seek(e, ".//p:pic")
        if pic is not None and b:                                    # something from another program, with its picture
            n = self.picture(part, pic.find("p:blipFill"))
            if n:
                els.append(new_element("image", *b[:4], media=n))
                return
        c = next((x for x in e.iter() if isinstance(x.tag, str) and x.tag == "chart"), None)
        q = self.part(part.rels.get(c.get("r:id"), ("", None, False))[1]) if c is not None else None
        if q is not None and b:
            from .chart_in import picture
            data = picture(q.x, abs(b[2]), abs(b[3]), self.colour, "#" + self.scheme.get("tx1", "404040"), ["#" + self.scheme[k] for k in (f"accent{i}" for i in range(1, 7)) if k in self.scheme])
            if data:
                els.append(new_element("image", *b[:4], media=self.deck.add_media(data, "png")))
                self.miss("charts as charts (each one comes in as a picture)")
                return
        self.miss("charts" if c is not None else "things made by other programs")

    def table(self, part: Part, t, b, els: list) -> None:
        self.miss("tables as tables (each cell comes in as a text box)")
        x0, y0, w, _ = b[:4]
        cols = [whole(c, "w", 1) or 1 for c in t.iter("a:gridCol")][:100]
        k = w / max(1, sum(cols))
        pr = t.find("a:tblPr")
        sid = pr.find("a:tableStyleId") if pr is not None else None
        usual = sid is not None and (sid.text or "").strip() == PLAIN_TABLE
        head = usual and pr.get("firstRow") == "1"
        a1 = "#" + self.scheme.get("accent1", "4472c4")
        soft = lambda q: "#" + "".join("%02x" % round(255 - (255 - int(a1[i:i + 2], 16)) * q) for i in (1, 3, 5))
        y, trs = y0, t.findall("a:tr")[:300]
        made, high = {}, []                                    # what each cell says, and how high its row must be
        for i, r in enumerate(trs):
            h = whole(r, "h") / EMU
            for j, c in enumerate(r.findall("a:tc")[:len(cols)]):
                body = c.find("a:txBody")
                n = max(1, whole(c, "rowSpan", 1))
                html, tall = self.text(part, c, body, [], None, "#ffffff" if head and i == 0 else None, sum(cols[j:j + max(1, whole(c, "gridSpan", 1))]) * k) if body is not None else ("", 0)
                made[i, j] = html
                h = max(h, tall if n == 1 else 0)
            high.append(h)
        for i, r in enumerate(trs):
            h, x = high[i], x0
            for j, c in enumerate(r.findall("a:tc")[:len(cols)]):
                cw = cols[j] * k
                if c.get("hMerge") not in ("1", "true") and c.get("vMerge") not in ("1", "true"):
                    sw = sum(cols[j:j + max(1, whole(c, "gridSpan", 1))]) * k
                    sh = sum(high[i:i + max(1, whole(c, "rowSpan", 1))])
                    got = self.fill(c.find("a:tcPr"))
                    first = head and i == 0
                    fill = got[1] if got and got[0] == "one" else None if got else a1 if first else (soft(.4) if (i + (not head)) % 2 else soft(.2)) if usual and pr.get("bandRow") == "1" else None
                    html = made[i, j]
                    if first:
                        html = html.replace('<span style="', '<span style="font-weight:700;')
                    els.append(new_element("rect", x, y, sw, sh, fill=fill, line="#ffffff" if usual else "#808080", line_w=1, html=html))
                x += cw
            y += h


def read(path) -> Deck:
    r = Reader(path)
    with r.z:
        return r.read()
