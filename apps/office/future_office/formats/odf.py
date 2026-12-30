# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""What the three OpenDocument readers share: short names, styles and text."""
from __future__ import annotations

import posixpath
import re

from .common import Package, esc, font_name, link_ok, picture_name, span

NS = {"urn:oasis:names:tc:opendocument:xmlns:%s:1.0" % k: v for k, v in
      (("office", "office"), ("text", "text"), ("table", "table"), ("style", "style"), ("drawing", "draw"), ("xsl-fo-compatible", "fo"),
       ("svg-compatible", "svg"), ("presentation", "pres"), ("datastyle", "number"), ("meta", "meta"), ("manifest", "manifest"), ("chart", "chart"))}
NS.update({"http://www.w3.org/1999/xlink": "xlink", "http://purl.org/dc/elements/1.1/": "dc", "http://www.w3.org/1998/Math/MathML": "math"})


def tidy(root):
    def short(t):
        if t.startswith("{"):
            ns, _, n = t[1:].partition("}")
            return f"{NS[ns]}:{n}" if ns in NS else "?:" + n
        return t
    for e in root.iter():
        if isinstance(e.tag, str):
            e.tag = short(e.tag)
            items = [(short(k), v) for k, v in e.attrib.items()]
            e.attrib.clear()
            e.attrib.update(items)
    return root


def px(s, default=0.0) -> float:
    """A length such as 2.5cm in pixels at 96 dpi."""
    m = re.match(r"\s*(-?[\d.]+)\s*(cm|mm|in|pt|pc|px|)", s or "")
    if not m:
        return default
    try:
        return float(m[1]) * {"cm": 96 / 2.54, "mm": 96 / 25.4, "in": 96, "pt": 96 / 72, "pc": 16, "px": 1, "": 1}[m[2]]
    except ValueError:
        return default


class Odf:
    def __init__(self, path) -> None:
        self.z = Package(path)
        self.content = tidy(self.z.xml("content.xml"))
        self.stylesx = tidy(self.z.xml("styles.xml")) if self.z.has("styles.xml") else None
        self.fonts, self.st, self.defaults, self.lists = {}, {}, {}, {}
        for root in (self.stylesx, self.content):
            if root is None:
                continue
            for f in root.iter("style:font-face"):
                self.fonts[f.get("style:name")] = font_name((f.get("svg:font-family") or f.get("style:name") or "").split(",")[0])
            for s in root.iter("style:default-style"):
                self.defaults[s.get("style:family")] = self.props(s)
            for s in root.iter("style:style"):
                self.st[(s.get("style:family"), s.get("style:name"))] = {"parent": s.get("style:parent-style-name"), "p": self.props(s), "name": s.get("style:display-name") or s.get("style:name") or "",
                                                                         "list": s.get("style:list-style-name"), "level": s.get("style:default-outline-level"), "data": s.get("style:data-style-name"),
                                                                         "master": s.get("style:master-page-name")}
            for l in root.iter("text:list-style"):
                self.lists[l.get("style:name")] = {int(x.get("text:level", "1")): x for x in l if x.get("text:level")}
        self.media: dict[str, bytes] = {}
        self.notes: list[str] = []
        self.lost = lambda words: None

    def part(self, kind: str):
        body = self.content.find("office:body")
        return body.find("office:" + kind) if body is not None else None

    @staticmethod
    def props(s) -> dict:
        d = {}
        for e in s:
            if e.tag.startswith("style:") and e.tag.endswith("-properties"):
                d.update(e.attrib)
                for k in e:
                    if k.tag == "style:background-image" and k.get("xlink:href"):
                        d["bgimage"] = k.get("xlink:href")
        return d

    @staticmethod
    def over(d: dict, new: dict) -> None:
        """Lays one set of looks over another. A colour chosen here beats "automatic" further up."""
        if "fo:color" in new and "style:use-window-font-color" not in new:
            d.pop("style:use-window-font-color", None)
        d.update(new)

    def look(self, family: str, name) -> dict:
        d, chain, seen = dict(self.defaults.get(family, {})), [], set()
        while (family, name) in self.st and name not in seen:
            seen.add(name)
            chain.append(self.st[(family, name)])
            name = chain[-1]["parent"]
        for s in reversed(chain):
            self.over(d, {k: v for k, v in s["p"].items() if not (k == "fo:font-size" and v.endswith("%"))})
        return d

    def info(self, family, name, key):
        seen = set()
        while (family, name) in self.st and name not in seen:
            seen.add(name)
            if self.st[(family, name)][key]:
                return self.st[(family, name)][key]
            name = self.st[(family, name)]["parent"]
        return None

    def css(self, p: dict) -> dict:
        d = {}
        f = self.fonts.get(p.get("style:font-name")) or font_name((p.get("fo:font-family") or "").split(",")[0])
        if f:
            d["font-family"] = f"'{f}'"
        if p.get("fo:font-size", "").endswith("pt"):
            d["font-size"] = p["fo:font-size"]
        w = p.get("fo:font-weight")
        if w:
            d["font-weight"] = "700" if w == "bold" or w.isdigit() and int(w) >= 600 else "400"
        if p.get("fo:font-style") in ("italic", "oblique"):
            d["font-style"] = "italic"
        deco = [w for w, k in (("underline", "style:text-underline-style"), ("line-through", "style:text-line-through-style")) if p.get(k, "none") != "none"]
        if deco:
            d["text-decoration"] = " ".join(deco)
        for a, b in (("fo:color", "color"), ("fo:background-color", "background-color")):
            if re.fullmatch(r"#[0-9a-fA-F]{6}", p.get(a, "")) and not (a == "fo:color" and p.get("style:use-window-font-color") == "true"):
                d[b] = p[a].lower()
        pos = p.get("style:text-position", "").split()
        if pos and pos[0] not in ("0%",) and (len(pos) < 2 or pos[1] != "100%"):
            d["vertical-align"] = "sub" if pos[0] == "sub" or pos[0].startswith("-") else "super"
        if p.get("fo:text-transform") == "uppercase":
            d["text-transform"] = "uppercase"
        if p.get("fo:font-variant") == "small-caps":
            d["font-variant"] = "small-caps"
        return d

    TEXTY = ("fo:color", "fo:font", "style:font-name", "style:text-", "fo:text-transform", "fo:background-color", "style:use-window")

    def inline(self, e, base: dict) -> str:
        """The words inside a paragraph, with their looks."""
        out = []

        def say(s):
            if s:
                out.append(span(esc(re.sub(r"[ \t\r\n]+", " ", s)), self.css(base)))
        say(e.text)
        for c in e:
            n = c.tag
            if n == "text:span":
                p = dict(base)
                self.over(p, {k: v for k, v in self.look("text", c.get("text:style-name")).items() if k.startswith(self.TEXTY)})
                out.append(self.inline(c, p))
            elif n == "text:s":
                try:
                    k = min(1000, int(c.get("text:c", "1")))
                except ValueError:
                    k = 1
                out.append(span("\u00a0" * k, self.css(base)))
            elif n == "text:tab":
                out.append('<span style="white-space:pre">\t</span>')
            elif n == "text:line-break":
                out.append("<br />")
            elif n == "text:a":
                u = c.get("xlink:href", "")
                inner = self.inline(c, base)
                out.append(f'<a href="{esc(u)}">{inner}</a>' if link_ok(u) else inner)
            elif n == "text:note":
                b = c.find("text:note-body")
                self.notes.append("")
                i = len(self.notes)
                self.notes[i - 1] = " ".join(self.inline(p, {}) for p in b.iter("text:p")) if b is not None else ""
                out.append(f"<sup>{i}</sup>")
            elif n in ("text:bookmark", "text:bookmark-start") and c.get("text:name"):
                out.append(f'<a name="{esc(c.get("text:name"))}"></a>')
            elif n in ("office:annotation", "office:annotation-end", "text:tracked-changes", "text:ruby-text"):
                if n == "office:annotation":
                    self.lost("comments")
            elif n.startswith("draw:"):
                out.append(self.drawing(c))
            else:
                out.append(self.inline(c, base))
            say(c.tail)
        return "".join(out)

    boxes = None

    def drawing(self, c) -> str:
        if c.tag == "draw:a":
            return "".join(self.drawing(k) for k in c if k.tag.startswith("draw:"))
        if c.tag == "draw:frame":
            for img in c.findall("draw:image"):
                name = self.picture(img)
                if name:
                    w, h = px(c.get("svg:width")), px(c.get("svg:height"))
                    return f'<img src="media/{name}"' + (f' width="{w:.0f}"' if w else "") + (f' height="{h:.0f}"' if h else "") + " />"
            box = c.find("draw:text-box")
            if box is not None:
                if self.boxes is not None:
                    self.boxes.append(box)
                return ""
            if c.find("draw:object") is not None:
                self.lost("a chart, equation or other embedded object")
            return ""
        text = [self.inline(p, {}) for p in c.iter("text:p")]
        if any(text):
            return " ".join(text)
        if c.tag not in ("draw:g",):
            self.lost("drawn shapes")
        return ""

    def picture(self, img):
        href = img.get("xlink:href", "")
        ext = href.rsplit(".", 1)[-1]
        if href and not re.match(r"[a-z]+:", href):
            n = posixpath.normpath(href)
            if self.z.has(n):
                r = picture_name(self.media, self.z.read(n), ext)
                if r is None:
                    self.lost("a drawing in a format that can't be shown (WMF, EMF or SVM)")
                return r
        b = img.find("office:binary-data")
        if b is not None and b.text:
            import base64
            try:
                return picture_name(self.media, base64.b64decode(b.text), "png")
            except ValueError:
                return None
        if href:
            self.lost("a picture kept outside the file")
        return None
