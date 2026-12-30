# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads Word documents (.docx, .docm, .dotx) into a page for Future Write."""
from __future__ import annotations

import posixpath
import re
from urllib.parse import unquote

from .common import document, esc, font_name, FormatError, link_ok, Package, Page, Para, picture_name, seek, seek_all, span, table, Text
from ..i18n import tr as tr_

STRICT = {"http://purl.oclc.org/ooxml/wordprocessingml/main": "w", "http://purl.oclc.org/ooxml/officeDocument/relationships": "r",
          "http://purl.oclc.org/ooxml/drawingml/main": "a"}
SPACES = {"http://schemas.openxmlformats.org/wordprocessingml/2006/main": "w",
          "http://schemas.openxmlformats.org/officeDocument/2006/relationships": "r",
          "http://schemas.openxmlformats.org/drawingml/2006/main": "a",
          "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing": "wp",
          "http://schemas.openxmlformats.org/markup-compatibility/2006": "mc",
          "http://schemas.openxmlformats.org/officeDocument/2006/math": "m",
          "urn:schemas-microsoft-com:vml": "v", **STRICT}
HIGHLIGHT = {"yellow": "#ffff00", "green": "#00ff00", "cyan": "#00ffff", "magenta": "#ff00ff", "blue": "#0000ff", "red": "#ff0000",
             "darkBlue": "#000080", "darkCyan": "#008080", "darkGreen": "#008000", "darkMagenta": "#800080", "darkRed": "#800000",
             "darkYellow": "#808000", "darkGray": "#808080", "lightGray": "#c0c0c0", "black": "#000000", "white": "#ffffff"}
KINDS = {"decimal": ("ol", "1"), "decimalZero": ("ol", "1"), "lowerLetter": ("ol", "a"), "upperLetter": ("ol", "A"),
         "lowerRoman": ("ol", "i"), "upperRoman": ("ol", "I")}
SYMBOL = {0xb7: "•", 0xa7: "▪", 0xfc: "✓", 0xfb: "✗", 0xa8: "◻", 0xfe: "☑", 0x6f: "□", 0xd8: "➢", 0x76: "❖", 0xe0: "→", 0xdf: "←", 0x4a: "☺"}


def tidy(root):
    """Short names (w:p) instead of the long ones, everywhere."""
    def short(t: str) -> str:
        if t.startswith("{"):
            ns, _, n = t[1:].partition("}")
            p = SPACES.get(ns)
            return f"{p}:{n}" if p else n
        return t
    for e in root.iter():
        if isinstance(e.tag, str):
            e.tag = short(e.tag)
            if any(k.startswith("{") for k in e.attrib):
                items = [(short(k), v) for k, v in e.attrib.items()]
                e.attrib.clear()
                e.attrib.update(items)
    return root


def on(e) -> bool:
    return e is not None and e.get("w:val", "true").lower() not in ("0", "false", "off", "none")


def num(v, default=0.0) -> float:
    try:
        s = str(v)
        for unit, k in (("pt", 20), ("mm", 56.6929), ("cm", 566.929), ("in", 1440)):
            if s.endswith(unit):
                return float(s[:-2]) * k
        return float(s)
    except (TypeError, ValueError):
        return default


class Reader:
    def __init__(self, path) -> None:
        self.z = Package(path)
        self.t = Text()
        main = "word/document.xml"
        if self.z.has("_rels/.rels"):
            for r in self.z.xml("_rels/.rels"):
                if r.get("Type", "").endswith("/officeDocument"):
                    main = r.get("Target", main).lstrip("/")
        self.main, self.dir = main, posixpath.dirname(main)
        self.theme_fonts, self.theme_colours = {}, {}
        self.styles, self.default_p, self.default_r, self.base_style = {}, [], {}, None
        self.nums, self.abstract = {}, {}
        self.notes: list[tuple[str, str]] = []
        self.depth = 0

    # ---- parts -----------------------------------------------------------
    def rels(self, part: str) -> dict:
        n = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
        out = {}
        if self.z.has(n):
            for r in self.z.xml(n):
                t = r.get("Target", "")
                if r.get("TargetMode") != "External":
                    t = posixpath.normpath(posixpath.join(posixpath.dirname(part), unquote(t))) if not t.startswith("/") else t[1:]
                out[r.get("Id")] = (r.get("Type", "").rsplit("/", 1)[-1], t, r.get("TargetMode") == "External")
        return out

    def part(self, rels, kind: str):
        for k, t, ext in rels.values():
            if k == kind and not ext and self.z.has(t):
                return tidy(self.z.xml(t))
        return None

    def read(self) -> Text:
        doc = tidy(self.z.xml(self.main))
        rels = self.rel = self.rels(self.main)
        self.read_theme(self.part(rels, "theme"))
        self.read_styles(self.part(rels, "styles"))
        self.read_numbers(self.part(rels, "numbering"))
        self.foot = {k: self.note_parts(self.part(rels, k + "s")) for k in ("footnote", "endnote")}
        body = doc.find("w:body")
        if body is None:
            raise FormatError(tr_("The file is damaged: it has no text part."))
        page = Page()
        self.blocks(body, page)
        if self.notes:
            page.raw("<hr />")
            for mark, inner in self.notes:
                page.para(Para(f"<sup>{mark}</sup> {inner}", {"font-size": "9pt"}))
        rf = self.default_r
        self.t.html = document(page.html(), rf.get("font", ""), rf.get("size", 0) or 10)
        self.read_section(body)
        if self.z.has("docProps/core.xml"):
            try:
                for e in self.z.xml("docProps/core.xml"):
                    n = e.tag.rsplit("}", 1)[-1]
                    if n == "title":
                        self.t.title = (e.text or "").strip()
                    elif n == "creator":
                        self.t.author = (e.text or "").strip()
            except FormatError:
                pass
        return self.t

    def read_theme(self, th) -> None:
        if th is None:
            return
        for which in ("major", "minor"):
            e = seek(th, f".//a:{which}Font/a:latin")
            if e is not None:
                self.theme_fonts[which] = font_name(e.get("typeface", ""))
        sch = seek(th, ".//a:clrScheme")
        for e in sch if sch is not None else ():
            for c in e:
                self.theme_colours[e.tag.split(":")[-1]] = c.get("val") if c.tag == "a:srgbClr" else c.get("lastClr")
        for a, b in (("text1", "dk1"), ("background1", "lt1"), ("text2", "dk2"), ("background2", "lt2"), ("dark1", "dk1"), ("light1", "lt1"),
                     ("dark2", "dk2"), ("light2", "lt2"), ("hyperlink", "hlink"), ("followedHyperlink", "folHlink")):
            if b in self.theme_colours:
                self.theme_colours[a] = self.theme_colours[b]

    def read_styles(self, st) -> None:
        if st is None:
            return
        d = seek(st, "w:docDefaults/w:rPrDefault/w:rPr")
        self.default_r = self.run_props(d) if d is not None else {}
        d = seek(st, "w:docDefaults/w:pPrDefault/w:pPr")
        self.default_pp = self.para_props(d) if d is not None else {}
        for s in st.findall("w:style"):
            i = s.get("w:styleId")
            b, n = s.find("w:basedOn"), s.find("w:name")
            self.styles[i] = {"base": b.get("w:val") if b is not None else None, "name": (n.get("w:val") if n is not None else i or "").lower(),
                              "type": s.get("w:type"), "p": self.para_props(s.find("w:pPr")), "r": self.run_props(s.find("w:rPr"))}
            if s.get("w:type") == "paragraph" and s.get("w:default") in ("1", "true"):
                self.base_style = i

    def read_numbers(self, nb) -> None:
        if nb is None:
            return
        for a in nb.findall("w:abstractNum"):
            self.abstract[a.get("w:abstractNumId")] = {int(num(l.get("w:ilvl"))): self.level(l) for l in a.findall("w:lvl")}
        for n in nb.findall("w:num"):
            a = n.find("w:abstractNumId")
            lv = dict(self.abstract.get(a.get("w:val"), {})) if a is not None else {}
            for o in n.findall("w:lvlOverride"):
                i = int(num(o.get("w:ilvl")))
                if o.find("w:lvl") is not None:
                    lv[i] = self.level(o.find("w:lvl"))
                s = o.find("w:startOverride")
                if s is not None and i in lv:
                    lv[i] = {**lv[i], "start": int(num(s.get("w:val"), 1))}
            self.nums[n.get("w:numId")] = lv

    @staticmethod
    def level(l) -> dict:
        g = lambda n, d="": l.find(n).get("w:val", d) if l.find(n) is not None else d
        return {"fmt": g("w:numFmt", "decimal"), "text": g("w:lvlText"), "start": int(num(g("w:start", "1"), 1))}

    @staticmethod
    def note_parts(root) -> dict:
        return {n.get("w:id"): n for n in root if n.get("w:type") in (None, "normal")} if root is not None else {}

    # ---- looks -----------------------------------------------------------
    def colour(self, e, val="w:val", theme="w:themeColor", tint="w:themeTint", shade="w:themeShade"):
        if e is None:
            return None
        c = e.get(val)
        t = self.theme_colours.get(e.get(theme, ""))
        if (not c or c == "auto") and t:
            c = t
            try:
                rgb = [int(t[i:i + 2], 16) for i in (0, 2, 4)]
                if e.get(tint):
                    k = int(e.get(tint), 16) / 255
                    rgb = [round(255 - (255 - x) * k) for x in rgb]
                elif e.get(shade):
                    k = int(e.get(shade), 16) / 255
                    rgb = [round(x * k) for x in rgb]
                c = "%02x%02x%02x" % tuple(rgb)
            except ValueError:
                pass
        if c and len(c) == 6 and all(x in "0123456789abcdefABCDEF" for x in c):
            return "#" + c.lower()
        return None

    def run_props(self, rp) -> dict:
        d: dict = {}
        if rp is None:
            return d
        for e in rp:
            n = e.tag
            if n in ("w:b", "w:i", "w:strike", "w:dstrike", "w:caps", "w:smallCaps", "w:vanish", "w:rtl"):
                d[n[2:]] = on(e)
            elif n == "w:u":
                d["u"] = e.get("w:val", "single") != "none"
            elif n == "w:sz":
                d["size"] = num(e.get("w:val")) / 2
            elif n == "w:color":
                d["color"] = self.colour(e)
            elif n == "w:highlight":
                d["bg"] = HIGHLIGHT.get(e.get("w:val"))
            elif n == "w:shd":
                c = self.colour(e, "w:fill", "w:themeFill", "w:themeFillTint", "w:themeFillShade")
                if c:
                    d["bg"] = c
            elif n == "w:rFonts":
                th = e.get("w:asciiTheme") or e.get("w:hAnsiTheme")
                f = self.theme_fonts.get("major" if (th or "").startswith("major") else "minor") if th else None
                f = f or font_name(e.get("w:ascii") or e.get("w:hAnsi") or "")
                if f:
                    d["font"] = f
            elif n == "w:vertAlign":
                d["va"] = {"superscript": "super", "subscript": "sub"}.get(e.get("w:val"))
            elif n == "w:rStyle":
                d["style"] = e.get("w:val")
        return d

    def para_props(self, pp) -> dict:
        d: dict = {}
        if pp is None:
            return d
        for e in pp:
            n = e.tag
            if n == "w:jc":
                d["align"] = {"center": "center", "right": "right", "end": "right", "both": "justify", "distribute": "justify"}.get(e.get("w:val"), "left")
            elif n == "w:spacing":
                for k, a in (("before", "w:before"), ("after", "w:after")):
                    if e.get(a) is not None:
                        d[k] = num(e.get(a)) / 20
                    if e.get(a + "Autospacing") in ("1", "true"):
                        d[k] = 14
                if e.get("w:line"):
                    d["line"] = (e.get("w:lineRule", "auto"), num(e.get("w:line")))
            elif n == "w:ind":
                v = e.get("w:left", e.get("w:start"))
                if v is not None:
                    d["left"] = num(v) / 20
                v = e.get("w:right", e.get("w:end"))
                if v is not None:
                    d["right"] = num(v) / 20
                if e.get("w:hanging") is not None:
                    d["first"] = -num(e.get("w:hanging")) / 20
                elif e.get("w:firstLine") is not None:
                    d["first"] = num(e.get("w:firstLine")) / 20
            elif n == "w:pStyle":
                d["style"] = e.get("w:val")
            elif n == "w:numPr":
                a, b = e.find("w:numId"), e.find("w:ilvl")
                if a is not None:
                    d["num"] = a.get("w:val")
                if b is not None:
                    d["lvl"] = int(num(b.get("w:val")))
            elif n == "w:pageBreakBefore":
                d["newpage"] = on(e)
            elif n == "w:contextualSpacing":
                d["tight"] = on(e)
            elif n == "w:outlineLvl":
                d["outline"] = int(num(e.get("w:val"), 9))
            elif n == "w:bidi":
                d["rtl"] = on(e)
            elif n == "w:shd":
                d["bg"] = self.colour(e, "w:fill", "w:themeFill", "w:themeFillTint", "w:themeFillShade")
        return d

    def chain(self, sid) -> list[dict]:
        out, seen = [], set()
        while sid in self.styles and sid not in seen:
            seen.add(sid)
            out.append(self.styles[sid])
            sid = self.styles[sid]["base"]
        return out[::-1]

    def css(self, r: dict) -> dict:
        d = {}
        if r.get("font"):
            d["font-family"] = f"'{r['font']}'"
        if r.get("size"):
            d["font-size"] = f"{r['size']:g}pt"
        if "b" in r:
            d["font-weight"] = "700" if r["b"] else "400"
        if r.get("i"):
            d["font-style"] = "italic"
        deco = " ".join(w for k, w in (("u", "underline"), ("strike", "line-through"), ("dstrike", "line-through")) if r.get(k))
        if deco:
            d["text-decoration"] = deco
        if r.get("color"):
            d["color"] = r["color"]
        if r.get("bg"):
            d["background-color"] = r["bg"]
        if r.get("va"):
            d["vertical-align"] = r["va"]
        if r.get("caps"):
            d["text-transform"] = "uppercase"
        elif r.get("smallCaps"):
            d["font-variant"] = "small-caps"
        return d

    # ---- text ------------------------------------------------------------
    def blocks(self, parent, page: Page) -> None:
        self.depth += 1
        if self.depth > 40:
            raise FormatError(tr_("The file is damaged: its tables are nested too deeply."))
        kids = list(parent)
        for i, e in enumerate(kids):
            if e.tag == "w:p":
                self.paragraph(e, page)
            elif e.tag == "w:tbl":
                page.raw(self.table(e))
            elif e.tag in ("w:sdt", "w:customXml", "w:ins", "w:moveTo", "w:smartTag"):
                c = e.find("w:sdtContent") if e.tag == "w:sdt" else e
                if c is not None:
                    self.blocks(c, page)
            elif e.tag == "w:altChunk":
                self.t.miss("a part made by another program")
        self.depth -= 1

    def paragraph(self, p, page: Page) -> None:
        own = self.para_props(p.find("w:pPr"))
        sid = own.get("style", self.base_style)
        chain = self.chain(sid)
        pp = dict(getattr(self, "default_pp", {}))
        rp = dict(self.default_r)
        for s in chain:
            pp.update(s["p"])
            rp.update({k: v for k, v in s["r"].items() if v is not None})
        pp.update(own)
        name = chain[-1]["name"] if chain else ""
        head = 0
        if name.startswith("heading ") and name[8:9].isdigit():
            head = min(int(name[8]), 6)
        elif pp.get("outline", 9) < 6 and "outline" not in own:
            head = pp["outline"] + 1
        self.boxes: list = []
        self.field = []
        body, breaks = self.runs(p, rp, bool(head)), 0
        pieces = body.split("\f")
        for i, piece in enumerate(pieces):
            st: dict = {}
            if pp.get("before"):
                st["margin-top"] = f"{pp['before'] * 96 / 72:.0f}px"
            if pp.get("after"):
                st["margin-bottom"] = f"{pp['after'] * 96 / 72:.0f}px"
            if pp.get("left"):
                st["margin-left"] = f"{pp['left'] * 96 / 72:.0f}px"
            if pp.get("right"):
                st["margin-right"] = f"{pp['right'] * 96 / 72:.0f}px"
            if pp.get("first"):
                st["text-indent"] = f"{pp['first'] * 96 / 72:.0f}px"
            rule, line = pp.get("line", ("auto", 240))
            if rule == "auto" and line and abs(line - 240) > 2:
                st["line-height"] = f"{line / 2.4:.0f}%"
            if pp.get("bg"):
                st["background-color"] = pp["bg"]
            if i or pp.get("newpage"):
                st["page-break-before"] = "always"
            if rp.get("size") and not piece:
                st["font-size"] = f"{rp['size']:g}pt"
            if i and not piece and i < len(pieces) - 1:
                pass
            out = Para(piece, st, pp.get("align", ""), head, bool(pp.get("rtl")))
            lv = self.nums.get(pp.get("num"), {}).get(pp.get("lvl", 0)) if pp.get("num") not in (None, "0") else None
            if lv and lv["fmt"] != "none" and i == 0 and (piece or len(pieces) == 1):
                mark, kind = KINDS.get(lv["fmt"], ("ol", "1"))
                if lv["fmt"] == "bullet":
                    mark, kind = "ul", ("disc", "circle", "square")[pp.get("lvl", 0) % 3]
                if head:                       # numbered headings stay headings, with their number written in
                    out.body = esc(self.number(pp["num"], pp.get("lvl", 0), lv)) + piece
                else:
                    if pp.get("tight"):
                        st["margin-bottom"] = "0px"
                    out.level, out.mark, out.kind = min(pp.get("lvl", 0), 8), mark, kind
                    out.start, out.list_id = lv["start"], pp["num"]
            page.para(out)
        for b in self.boxes:
            page.raw(table([[{"html": b}]]))

    def number(self, n, lvl: int, lv: dict) -> str:
        c = self.__dict__.setdefault("heads", {}).setdefault(n, {})
        for k in [k for k in c if k > lvl]:
            del c[k]
        c[lvl] = c.get(lvl, lv["start"] - 1) + 1
        s = lv["text"]
        for k in range(9):
            s = s.replace(f"%{k + 1}", str(c.get(k, 1)))
        return s + " " if s.strip() else ""

    def runs(self, parent, rp: dict, head: bool = False, link: str = "") -> str:
        out: list[str] = []
        for e in parent:
            n = e.tag
            if n == "w:r":
                out.append(self.run(e, rp, link))
            elif n == "w:hyperlink":
                k, t, ext = self.rel.get(e.get("r:id"), ("", "", False))
                url = t if ext and link_ok(t) else ("#" + e.get("w:anchor") if e.get("w:anchor") else "")
                inner = self.runs(e, rp, head, url)
                out.append(f'<a href="{esc(url)}">{inner}</a>' if url and "\f" not in inner else inner)
            elif n in ("w:ins", "w:moveTo", "w:smartTag", "w:sdt", "w:fldSimple", "w:customXml", "w:dir", "w:bdo"):
                c = e.find("w:sdtContent") if n == "w:sdt" else e
                if c is not None:
                    out.append(self.runs(c, rp, head, link))
            elif n in ("m:oMath", "m:oMathPara"):
                self.t.miss("the layout of equations (their letters and numbers are kept)")
                out.append(esc("".join(x.text or "" for x in e.iter("m:t"))))
            elif n == "w:bookmarkStart" and e.get("w:name") and not e.get("w:name").startswith("_GoBack"):
                out.append(f'<a name="{esc(e.get("w:name"))}"></a>')
        return "".join(out)

    def run(self, r, rp: dict, link: str) -> str:
        own = self.run_props(r.find("w:rPr"))
        d = dict(rp)
        for s in self.chain(own.get("style")):
            d.update({k: v for k, v in s["r"].items() if v is not None})
        d.update({k: v for k, v in own.items() if v is not None or k in ("va", "bg")})
        if own.get("color", 1) is None:
            d.pop("color", None)
        text: list[str] = []
        for e in r:
            n = e.tag
            if n == "w:fldChar":
                k = e.get("w:fldCharType")
                if k == "begin":
                    self.field.append("code")
                elif k == "separate" and self.field:
                    self.field[-1] = "shown"
                elif k == "end" and self.field:
                    self.field.pop()
                continue
            if "code" in self.field:
                continue
            if n == "w:t":
                text.append(esc(e.text or ""))
            elif n == "w:tab":
                text.append("\t")
            elif n in ("w:br", "w:cr"):
                text.append("\f" if e.get("w:type") == "page" else "<br />")
            elif n == "w:noBreakHyphen":
                text.append("\u2011")
            elif n == "w:softHyphen":
                text.append("\u00ad")
            elif n == "w:sym":
                c = int(num("0")) if not e.get("w:char") else int(e.get("w:char"), 16) & 0xff
                text.append(SYMBOL.get(c, chr(c) if c >= 32 else ""))
            elif n in ("w:footnoteReference", "w:endnoteReference"):
                text.append(self.note(n[2:-9], e.get("w:id")))
            elif n in ("w:drawing", "w:pict", "w:object"):
                text.append(self.drawing(e))
            elif n == "mc:AlternateContent":
                c = e.find("mc:Choice")
                f = e.find("mc:Fallback")
                got = self.drawing(c) if c is not None else ""
                text.append(got or (self.drawing(f) if f is not None and not self.boxed else ""))
        if d.get("vanish"):
            return ""
        body = "".join(text)
        if "\t" in body:
            body = body.replace("\t", '<span style="white-space:pre">\t</span>') if "<img" not in body else body.replace("\t", "\u2003")
        st = self.css(d)
        return "\f".join(span(x, st) for x in body.split("\f"))

    def note(self, kind: str, i) -> str:
        n = self.foot.get(kind, {}).get(i)
        if n is None:
            return ""
        mark = str(len(self.notes) + 1)
        slot = len(self.notes)
        self.notes.append((mark, ""))
        keep, self.field = self.field, []
        self.notes[slot] = (mark, " ".join(self.runs(p, self.default_r) for p in n.iter("w:p")).replace("\f", " ").strip())
        self.field = keep
        return f"<sup>{mark}</sup>"

    boxed = False

    def drawing(self, e) -> str:
        out = []
        self.boxed = False
        for box in e.iter("w:txbxContent"):
            self.boxed = True
            keep, kf = self.boxes, self.field
            pg = Page()
            self.blocks(box, pg)
            self.boxes, self.field = keep, kf
            if re.sub(r"<[^>]*>|&nbsp;|\s", "", pg.html()) or "<img" in pg.html():
                self.boxes.append(pg.html())
            break
        if self.boxed or any(x.tag in ("wps:wsp", "v:rect", "v:roundrect", "v:oval", "v:line", "v:polyline", "v:group") or x.tag == "wsp" for x in e.iter()):
            self.t.miss("drawn shapes and where text boxes sit (their words come in between the other text)")
        ext = seek(e, ".//wp:extent")
        w = h = 0
        if ext is not None:
            w, h = (round(num(ext.get(k)) / 9525) for k in ("cx", "cy"))
        shape = seek(e, ".//v:shape")
        if shape is not None:
            st = dict(x.split(":", 1) for x in shape.get("style", "").split(";") if ":" in x)
            w, h = (round(num(st.get(k, "0")) / 20 * 96 / 72) if st.get(k, "").endswith(("pt", "in")) else 0 for k in ("width", "height"))
        ids = [b.get("r:embed") for b in e.iter("a:blip")] + [b.get("r:id") for b in e.iter("v:imagedata")]
        for i in ids:
            k, t, external = self.rel.get(i, ("", "", True))
            if external or not self.z.has(t):
                if i:
                    self.t.miss("a picture kept outside the file")
                continue
            name = picture_name(self.t.media, self.z.read(t), t.rsplit(".", 1)[-1])
            if name is None:
                self.t.miss("a drawing in Windows' own picture format (WMF or EMF)")
                continue
            size = (f' width="{w}"' if w else "") + (f' height="{h}"' if h else "")
            out.append(f'<img src="media/{name}"{size} />')
        if not out and not self.boxed and seek(e, ".//a:graphicData") is not None:
            uri = seek(e, ".//a:graphicData").get("uri", "")
            if uri.endswith("/chart"):
                name = self.chart(next((x for x in e.iter() if x.tag == "chart"), None), w or 480, h or 280)
                if name:
                    out.append(f'<img src="media/{name}" width="{w or 480}" height="{h or 280}" />')
                self.t.miss("charts as charts (each one comes in as a picture)" if name else "a chart")
            elif uri.endswith("/diagram"):
                self.t.miss("a SmartArt diagram")
        return "".join(out)

    def chart(self, c, w: float, h: float) -> str | None:
        from types import SimpleNamespace
        from . import chart_in, pptx_in
        _, name, external = self.rel.get(c.get("r:id"), ("", "", True)) if c is not None else ("", "", True)
        if external or not self.z.has(name):
            return None
        th = SimpleNamespace(scheme={k: v for k, v in self.theme_colours.items() if v} | {a: self.theme_colours.get(b) or d for a, b, d in (("tx1", "dk1", "000000"), ("bg1", "lt1", "ffffff"), ("tx2", "dk2", "000000"), ("bg2", "lt2", "ffffff"))})
        data = chart_in.picture(pptx_in.tidy(self.z.xml(name)), w, h, lambda box: pptx_in.Reader.colour(th, box), "#404040", ["#" + th.scheme[k] for k in (f"accent{i}" for i in range(1, 7)) if k in th.scheme])
        return picture_name(self.t.media, data, "png") if data else None

    def table(self, t) -> str:
        borders = True
        b = seek(t, "w:tblPr/w:tblBorders")
        ts = seek(t, "w:tblPr/w:tblStyle")
        if b is not None:
            borders = any(x.get("w:val") not in ("nil", "none") for x in b)
        elif ts is None or ts.get("w:val", "").lower() in ("tablenormal", ""):
            borders = seek(t, ".//w:tcBorders") is not None
        jc = seek(t, "w:tblPr/w:jc")
        grid = [num(g.get("w:w")) for g in seek_all(t, "w:tblGrid/w:gridCol")]
        total = sum(grid)
        rows: list[list[dict]] = []
        above: dict[int, dict] = {}
        for tr in self.rows(t):
            row, col = [], 0
            gb = seek(tr, "w:trPr/w:gridBefore")
            if gb is not None:
                n = int(num(gb.get("w:val")))
                row.append({"html": "", "colspan": n}); col = n
            for tc in self.cells(tr):
                pr = tc.find("w:tcPr")
                g = lambda n: pr.find(n) if pr is not None else None
                sp = max(1, int(num(g("w:gridSpan").get("w:val"), 1))) if g("w:gridSpan") is not None else 1
                vm = g("w:vMerge")
                if vm is not None and vm.get("w:val", "continue") == "continue" and col in above:
                    above[col]["rowspan"] = above[col].get("rowspan", 1) + 1
                    col += sp
                    continue
                pg = Page()
                self.blocks(tc, pg)
                cell = {"html": pg.html(), "colspan": sp}
                if g("w:shd") is not None:
                    cell["bg"] = self.colour(g("w:shd"), "w:fill", "w:themeFill", "w:themeFillTint", "w:themeFillShade")
                if g("w:vAlign") is not None:
                    cell["valign"] = {"center": "middle", "bottom": "bottom"}.get(g("w:vAlign").get("w:val"))
                if total and not rows:
                    cell["width"] = f"{100 * sum(grid[col:col + sp]) / total:.0f}%"
                if vm is not None:
                    above[col] = cell
                else:
                    above.pop(col, None)
                row.append(cell)
                col += sp
            rows.append(row)
        room = 9026
        width = "100%" if not total or total > room * 0.93 else f"{100 * total / room:.0f}%"
        return table(rows, borders, width, align={"center": "center", "right": "right", "end": "right"}.get(jc.get("w:val") if jc is not None else "", ""))

    @staticmethod
    def rows(t):
        for e in t:
            if e.tag == "w:tr":
                yield e
            elif e.tag in ("w:sdt", "w:ins", "w:customXml"):
                yield from e.iter("w:tr")

    @staticmethod
    def cells(tr):
        for e in tr:
            if e.tag == "w:tc":
                yield e
            elif e.tag in ("w:sdt", "w:ins", "w:customXml"):
                yield from e.iter("w:tc")

    # ---- page, header, footer --------------------------------------------
    def read_section(self, body) -> None:
        s = body.find("w:sectPr")
        if s is None:
            s = next(body.iter("w:sectPr"), None)
        if s is None:
            return
        z, m = s.find("w:pgSz"), s.find("w:pgMar")
        if z is not None:
            self.t.page.update(w_mm=num(z.get("w:w")) / 56.6929, h_mm=num(z.get("w:h")) / 56.6929)
        if m is not None:
            self.t.page["margin_mm"] = num(m.get("w:left", m.get("w:start")), 1440) / 56.6929
        c = s.find("w:cols")
        if c is not None and num(c.get("w:num"), 1) > 1:
            self.t.miss("text columns (the text runs in one column)")
        for which in ("header", "footer"):
            refs = {r.get("w:type", "default"): r.get("r:id") for r in s.findall(f"w:{which}Reference")}
            _, t, _ = self.rel.get(refs.get("default") or next(iter(refs.values()), None), ("", "", 0))
            if t and self.z.has(t):
                setattr(self.t, which, self.plain(tidy(self.z.xml(t))))

    def plain(self, root) -> str:
        """A header or footer as one line, with Future Write's own {page} and {pages}."""
        lines = []
        for p in root.iter("w:p"):
            out, code, state = [], "", ""
            for e in p.iter():
                if e.tag == "w:fldChar":
                    state = {"begin": "code", "separate": "shown"}.get(e.get("w:fldCharType"), "")
                    if state == "code":
                        code = ""
                    elif state == "shown" or code:
                        w = code.split()[0].upper() if code.split() else ""
                        if w in ("PAGE", "NUMPAGES", "SECTIONPAGES"):
                            out.append("{page}" if w == "PAGE" else "{pages}")
                            state, code = "skip" if state == "shown" else "", ""
                elif e.tag == "w:fldSimple":
                    w = (e.get("w:instr") or " ").split()[:1]
                    if w and w[0].upper() in ("PAGE", "NUMPAGES"):
                        out.append("{page}" if w[0].upper() == "PAGE" else "{pages}")
                        for x in e.iter("w:t"):
                            x.text = ""
                elif e.tag == "w:instrText":
                    code += e.text or ""
                elif e.tag == "w:t" and state in ("", "shown"):
                    out.append(e.text or "")
                elif e.tag == "w:tab" and out:
                    out.append("  ")
            s = "".join(out).strip()
            if s and s not in lines:
                lines.append(s)
        return "  ".join(lines)[:300]


def read(path) -> Text:
    r = Reader(path)
    with r.z:
        return r.read()
