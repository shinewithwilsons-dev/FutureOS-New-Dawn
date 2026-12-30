# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads and writes OpenDocument presentations (.odp)."""
from __future__ import annotations

import math
import re
from xml.sax.saxutils import quoteattr

from ..deck import THEMES, Deck, _html_paragraphs, new_element, new_slide
from .common import FormatError
from .odf import Odf, px
from .ods import BAD, XML, XMLNS, package, words_out
from ..i18n import tr as tr_

SHAPES = {"rectangle": "rect", "round-rectangle": "round", "ellipse": "ellipse", "isosceles-triangle": "triangle", "right-arrow": "arrow", "diamond": "diamond",
          "hexagon": "hexagon", "star5": "star", "round-rectangular-callout": "callout", "rectangular-callout": "callout", "parallelogram": "parallelogram",
          "flowchart-process": "rect", "flowchart-decision": "diamond", "flowchart-terminator": "round"}
HOLDERS = {"title": "title", "subtitle": "subtitle", "outline": "body", "text": "body"}


class Reader(Odf):
    def read(self) -> Deck:
        body = self.part("presentation")
        if body is None:
            raise FormatError(tr_("The file is damaged: it has no slides."))
        lost: list[str] = []
        self.lost = lambda w: None if w in lost else lost.append(w)
        self.masters, layouts = {}, {}
        if self.stylesx is not None:
            for pl in self.stylesx.iter("style:page-layout"):
                p = self.props(pl)
                layouts[pl.get("style:name")] = (px(p.get("fo:page-width")), px(p.get("fo:page-height")))
            for m in self.stylesx.iter("style:master-page"):
                self.masters[m.get("style:name")] = m
        pages = body.findall("draw:page")
        size = (1280, 720)
        if pages:
            m = self.masters.get(pages[0].get("draw:master-page-name"))
            w, h = layouts.get(m.get("style:page-layout-name") if m is not None else None, (0, 0))
            if w > 50 and h > 50:
                size = (min(10000, round(w)), min(10000, round(h)))
        self.deck = d = Deck(size=size, theme="Clean", media=self.media)
        for pg in pages:
            s = {"layout": "Blank", "notes": "", "bg": None, "transition": "None", "elements": []}
            m = self.masters.get(pg.get("draw:master-page-name"))
            p = self.look("drawing-page", pg.get("draw:style-name"))
            s["bg"] = self.back(p) or (self.back(self.look("drawing-page", m.get("draw:style-name"))) if m is not None else None) or "#ffffff"
            if m is not None and p.get("pres:background-objects-visible", "true") != "false":
                for e in m:
                    if e.get("pres:class") is None and e.tag != "pres:notes":
                        self.shape(e, s["elements"], (0, 0))
            for e in pg:
                if e.tag == "pres:notes":
                    s["notes"] = "\n".join("".join(t.itertext()) for f in e.iter("draw:frame") if f.get("pres:class", "notes") == "notes" for t in f.iter("text:p")).strip()
                elif e.tag in ("anim:par",) or e.tag.startswith("?:"):
                    continue
                else:
                    self.shape(e, s["elements"], (0, 0))
            d.slides.append(s)
        if not d.slides:
            d.slides.append(new_slide("Blank", d.size, d.theme))
        d.lost = lost
        return d

    def back(self, p: dict) -> str | None:
        k = p.get("draw:fill")
        if k == "solid" and re.fullmatch(r"#[0-9a-fA-F]{6}", p.get("draw:fill-color", "")):
            return p["draw:fill-color"].lower()
        if k in ("bitmap", "gradient"):
            self.lost("picture and gradient backgrounds")
            return p["draw:fill-color"].lower() if re.fullmatch(r"#[0-9a-fA-F]{6}", p.get("draw:fill-color", "")) else None
        return None

    def shape(self, e, els: list, off) -> None:
        n = e.tag
        if n == "draw:g":
            for k in e:
                self.shape(k, els, off)
            return
        if not n.startswith("draw:"):
            return
        family = "presentation" if e.get("pres:style-name") else "graphic"
        p = self.look(family, e.get("pres:style-name") or e.get("draw:style-name"))
        x, y, w, h = (px(e.get(f"svg:{k}")) for k in ("x", "y", "width", "height"))
        kw: dict = {}
        tr = e.get("draw:transform", "")
        m = re.search(r"rotate\s*\(\s*(-?[\d.eE+-]+)\s*\)", tr)
        t = re.search(r"translate\s*\(\s*(\S+)\s+(\S+?)\s*\)", tr)
        if t:
            tx, ty = px(t[1]), px(t[2])
            a = -float(m[1]) if m else 0.0
            # the file turns about the corner; Future Slides turns about the middle
            cx, cy = w / 2 * math.cos(a) - h / 2 * math.sin(a) + tx, w / 2 * math.sin(a) + h / 2 * math.cos(a) + ty
            x, y = cx - w / 2, cy - h / 2
            if m:
                kw["rot"] = round(math.degrees(a), 1)
        if n in ("draw:line", "draw:connector"):
            x, y, x2, y2 = (px(e.get(f"svg:{k}")) for k in ("x1", "y1", "x2", "y2"))
            els.append(new_element("line", x, y, x2 - x, y2 - y, line=self.col(p.get("svg:stroke-color")) or "#404040", line_w=max(1, round(px(p.get("svg:stroke-width"), 1))),
                                   arrow_start=bool(p.get("draw:marker-start")), arrow_end=bool(p.get("draw:marker-end")), **kw))
            return
        cls = e.get("pres:class")
        if e.get("pres:placeholder") == "true":
            return
        if n == "draw:frame":
            for img in e.findall("draw:image"):
                name = self.picture(img)
                if name:
                    els.append(new_element("image", x, y, w, h, media=name, **kw))
                    return
            box = e.find("draw:text-box")
            if box is None:
                if e.find("table:table") is not None:
                    self.grid(e.find("table:table"), x, y, w, h, els)
                elif e.find("draw:object") is not None or e.find("draw:object-ole") is not None:
                    self.lost("charts and other embedded objects")
                elif e.find("draw:plugin") is not None:
                    self.lost("sound and video")
                return
            kind, src = "text", box
        else:
            src = e
            geo = e.find("draw:enhanced-geometry")
            kind = {"draw:rect": "rect", "draw:ellipse": "ellipse", "draw:circle": "ellipse"}.get(n)
            if kind is None and geo is not None:
                kind = SHAPES.get(geo.get("draw:type", ""))
                if kind is None:
                    self.lost("some special shapes (shown as boxes)")
                    kind = "rect"
            if kind is None:
                self.lost("free drawn lines and shapes")
                return
        words = self.text(src, p, cls)
        if p.get("draw:fill", "solid" if kind != "text" else "none") == "solid":
            c = self.col(p.get("draw:fill-color"))
            if c or kind != "text":
                kw["fill"] = c or "#729fcf"
        elif p.get("draw:fill") in ("gradient", "bitmap", "hatch"):
            kw["fill"] = self.col(p.get("draw:fill-color")) or ("#cccccc" if kind != "text" else None)
        if p.get("draw:stroke", "none" if kind == "text" else "solid") != "none":
            kw["line"] = self.col(p.get("svg:stroke-color")) or "#3465a4"
            kw["line_w"] = max(1, round(px(p.get("svg:stroke-width"), 1)))
        if words:
            kw["html"] = words
        elif kind == "text":
            return
        if cls in HOLDERS:
            kw["role"] = HOLDERS[cls]
        if kind == "text" and not h:
            h = px(p.get("fo:min-height") or (e.find("draw:text-box").get("fo:min-height") if e.find("draw:text-box") is not None else None), 40)
        els.append(new_element(kind, x, y, w, h, **kw))

    @staticmethod
    def col(c) -> str | None:
        return c.lower() if c and re.fullmatch(r"#[0-9a-fA-F]{6}", c) else None

    def text(self, src, base: dict, cls) -> str:
        out: list[str] = []
        size = {"title": "36pt", "subtitle": "24pt", "outline": "24pt"}.get(cls, "18pt")
        base = {"fo:font-size": size, **{k: v for k, v in base.items() if k.startswith(self.TEXTY + ("fo:font-size", "fo:text-align")) and k != "fo:background-color"}}

        def para(e, lvl):
            p = dict(base)
            self.over(p, self.look("paragraph", e.get("text:style-name")))
            body = self.inline(e, p) or "&nbsp;"
            al = {"center": "center", "end": "right", "right": "right", "justify": "justify"}.get(p.get("fo:text-align", ""), "left")
            rtl = ' dir="rtl"' if p.get("style:writing-mode", "").startswith("rl") else ""
            if lvl:
                out.append("<ul>" * lvl + f"<li{rtl}>{body}</li>" + "</ul>" * lvl)
            else:
                out.append(f'<p align="{al}"{rtl} style="margin:0">{body}</p>')

        def walk(parent, lvl):
            for e in parent:
                if e.tag in ("text:p", "text:h"):
                    para(e, lvl)
                elif e.tag == "text:list":
                    for it in e:
                        walk(it, min(lvl + 1, 5))
        walk(src, 0)
        plain = re.sub(r"<[^>]+>|&nbsp;|\s", "", "".join(out))
        return "".join(out) if plain else ""

    def grid(self, t, x, y, w, h, els) -> None:
        self.lost("tables as tables (each cell comes in as a text box)")
        cols = [px(self.look("table-column", c.get("table:style-name")).get("style:column-width")) or 1 for c in t.iter("table:table-column")
                for _ in range(min(50, int(c.get("table:number-columns-repeated", "1")) if c.get("table:number-columns-repeated", "1").isdigit() else 1))]
        rows = [r for r in t.iter("table:table-row")]
        k, rh = w / max(1, sum(cols)), h / max(1, len(rows))
        for i, r in enumerate(rows[:100]):
            cx = x
            for j, c in enumerate([c for c in r if c.tag.startswith("table:")][:len(cols)]):
                p = self.look("table-cell", c.get("table:style-name"))
                els.append(new_element("rect", cx, y + i * rh, cols[j] * k, rh, html=self.text(c, p, None), fill=self.col(p.get("draw:fill-color") or p.get("fo:background-color")), line="#808080", line_w=1))
                cx += cols[j] * k


def read(path) -> Deck:
    r = Reader(path)
    with r.z:
        return r.read()


# ---- writing ----------------------------------------------------------------------------
GEO = {"round": ("round-rectangle", "M 0 0 L 21600 0 21600 21600 0 21600 Z N"), "triangle": ("isosceles-triangle", "M 10800 0 L 21600 21600 0 21600 Z N"),
       "arrow": ("right-arrow", "M 0 5400 L 14400 5400 14400 0 21600 10800 14400 21600 14400 16200 0 16200 Z N"), "diamond": ("diamond", "M 10800 0 L 21600 10800 10800 21600 0 10800 Z N"),
       "hexagon": ("hexagon", "M 5400 0 L 16200 0 21600 10800 16200 21600 5400 21600 0 10800 Z N"),
       "star": ("star5", "M 10800 0 L 8278 8256 0 8256 6722 13405 4198 21600 10800 16580 17401 21600 14878 13405 21600 8256 13321 8256 Z N"),
       "callout": ("round-rectangular-callout", "M 0 0 L 21600 0 21600 18000 9000 18000 5400 21600 5400 18000 0 18000 Z N"),
       "parallelogram": ("parallelogram", "M 5400 0 L 21600 0 16200 21600 0 21600 Z N")}


def write(deck: Deck, path) -> None:
    cm = lambda v: f"{v * 2.54 / 96:.4f}cm"
    autos, seen, parts, pages = [], {}, {}, []
    theme = THEMES.get(deck.theme, THEMES["Clean"])

    def auto(family: str, inner: str, extra: str = "") -> str:
        k = (family, inner, extra)
        if k not in seen:
            seen[k] = f"a{len(seen) + 1}"
            autos.append(f'<style:style style:name="{seen[k]}" style:family="{family}"{extra}>{inner}</style:style>')
        return seen[k]

    def text(html: str) -> str:
        out, listed = [], False
        for align, bullet, runs in _html_paragraphs(html):
            ps = auto("paragraph", f'<style:paragraph-properties fo:text-align="{ {"left": "start", "right": "end"}.get(align, align)}"/>')
            o = []
            for t, b, i, u, size, col, font in runs:
                q = "".join((' fo:font-weight="bold"' if b else ' fo:font-weight="normal"', ' fo:font-style="italic"' if i else "",
                             ' style:text-underline-style="solid" style:text-underline-width="auto" style:text-underline-color="font-color"' if u else "",
                             f' fo:font-size="{size:g}pt"' if size else "", f' fo:color="{col}"' if col else "", f" fo:font-family={quoteattr(BAD.sub('', font))}" if font else ""))
                o.append(f'<text:span text:style-name="{auto("text", f"<style:text-properties{q}/>")}">{words_out(t)}</text:span>')
            p = f'<text:p text:style-name="{ps}">{"".join(o)}</text:p>'
            if bullet and not listed:
                out.append('<text:list text:style-name="L1">'); listed = True
            elif not bullet and listed:
                out.append("</text:list>"); listed = False
            out.append(f"<text:list-item>{p}</text:list-item>" if bullet else p)
        return "".join(out) + ("</text:list>" if listed else "")
    for num, s in enumerate(deck.slides, 1):
        bg = s.get("bg") or theme["bg"]
        dp = auto("drawing-page", f'<style:drawing-page-properties draw:fill="solid" draw:fill-color="{bg}" presentation:background-visible="true"/>')
        o = [f'<draw:page draw:name="page{num}" draw:style-name="{dp}" draw:master-page-name="Default">']
        for e in s["elements"]:
            if e.get("hint"):
                continue
            t, x, y, w, h = e["type"], e["x"], e["y"], e["w"], e["h"]
            words = text(e["html"]) if e.get("html") else ""
            stroke = (f' draw:stroke="{"dash" if e.get("dash") else "solid"}" svg:stroke-width="{cm(e.get("line_w", 2))}" svg:stroke-color="{e.get("line") or theme["accent"]}"' if e.get("line") or t == "line" else ' draw:stroke="none"')
            if e.get("dash"):
                stroke += ' draw:stroke-dash="Dash"'
            fill = f' draw:fill="solid" draw:fill-color="#{e["fill"][-6:]}"' + (f' draw:opacity="{int(e["fill"][1:3], 16) * 100 // 255}%"' if len(e["fill"]) == 9 else "") if e.get("fill") and t != "line" else ' draw:fill="none"'
            ends = "".join(f' draw:marker-{b}="Arrow" draw:marker-{b}-width="0.35cm"' for a, b in (("arrow_start", "start"), ("arrow_end", "end")) if e.get(a))
            middle = ' draw:textarea-vertical-align="middle"' if t not in ("text", "image", "line") else ""
            st = auto("graphic", f'<style:graphic-properties{stroke}{fill}{ends}{middle} draw:auto-grow-height="false" fo:wrap-option="wrap"/>')
            rot = float(e.get("rot") or 0)
            if rot:
                a = math.radians(rot)
                tx, ty = x + w / 2 - (w / 2 * math.cos(a) - h / 2 * math.sin(a)), y + h / 2 - (w / 2 * math.sin(a) + h / 2 * math.cos(a))
                at = f'svg:width="{cm(w)}" svg:height="{cm(h)}" draw:transform="rotate ({-a:.6f}) translate ({cm(tx)} {cm(ty)})"'
            else:
                at = f'svg:x="{cm(x)}" svg:y="{cm(y)}" svg:width="{cm(w)}" svg:height="{cm(h)}"'
            if t == "line":
                o.append(f'<draw:line draw:style-name="{st}" svg:x1="{cm(x)}" svg:y1="{cm(y)}" svg:x2="{cm(x + w)}" svg:y2="{cm(y + h)}"/>')
            elif t == "image" and e.get("media") in deck.media:
                n = "Pictures/" + e["media"]
                parts[n] = deck.media[e["media"]]
                o.append(f'<draw:frame draw:style-name="{st}" {at}><draw:image xlink:href={quoteattr(n)} xlink:type="simple" xlink:show="embed" xlink:actuate="onLoad"/></draw:frame>')
            elif t == "text":
                cls = {"title": "title", "subtitle": "subtitle"}.get(e.get("role"))
                o.append(f'<draw:frame draw:style-name="{st}" {at}{f" presentation:class={quoteattr(cls)}" if cls else ""}><draw:text-box>{words}</draw:text-box></draw:frame>')
            elif t in ("rect", "ellipse"):
                o.append(f'<draw:{t} draw:style-name="{st}" {at}>{words}</draw:{t}>')
            elif t in GEO:
                k, d = GEO[t]
                o.append(f'<draw:custom-shape draw:style-name="{st}" {at}>{words}<draw:enhanced-geometry svg:viewBox="0 0 21600 21600" draw:type="{k}" draw:enhanced-path="{d}"/></draw:custom-shape>')
        if s.get("notes"):
            o.append('<presentation:notes><draw:frame svg:x="2cm" svg:y="14cm" svg:width="17cm" svg:height="12cm" presentation:class="notes"><draw:text-box>'
                     + "".join(f"<text:p>{words_out(x)}</text:p>" for x in s["notes"].split("\n")) + "</draw:text-box></draw:frame></presentation:notes>")
        o.append("</draw:page>")
        pages.append("".join(o))
    bullet = ('<text:list-style style:name="L1"><text:list-level-style-bullet text:level="1" text:bullet-char="•"><style:list-level-properties text:min-label-width="0.8cm"/></text:list-level-style-bullet></text:list-style>')
    w, h = deck.size
    content = XML + (f'<office:document-content {XMLNS} office:version="1.2"><office:automatic-styles>{"".join(autos)}{bullet}</office:automatic-styles>'
                     f'<office:body><office:presentation>{"".join(pages)}</office:presentation></office:body></office:document-content>')
    styles = XML + (f'<office:document-styles {XMLNS} office:version="1.2"><office:styles><draw:marker draw:name="Arrow" svg:viewBox="0 0 20 30" svg:d="M10 0 L0 30 L20 30 Z"/>'
                    '<draw:stroke-dash draw:name="Dash" draw:style="rect" draw:dots1="1" draw:dots1-length="0.2cm" draw:distance="0.15cm"/></office:styles>'
                    f'<office:automatic-styles><style:page-layout style:name="PM"><style:page-layout-properties fo:page-width="{cm(w)}" fo:page-height="{cm(h)}" fo:margin="0cm" style:print-orientation="{"landscape" if w > h else "portrait"}"/></style:page-layout>'
                    '<style:style style:name="dp" style:family="drawing-page"/></office:automatic-styles>'
                    '<office:master-styles><style:master-page style:name="Default" style:page-layout-name="PM" draw:style-name="dp"/></office:master-styles></office:document-styles>')
    package(path, "application/vnd.oasis.opendocument.presentation", {"content.xml": content, "styles.xml": styles, **parts})
