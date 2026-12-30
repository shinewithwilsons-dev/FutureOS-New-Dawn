# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads OpenDocument text (.odt, .ott) into a page for Future Write."""
from __future__ import annotations

import re

from .common import FormatError, Page, Para, Text, document, esc, table
from .odf import Odf, px
from ..i18n import tr

FORMATS = {"1": "1", "a": "a", "A": "A", "i": "i", "I": "I"}
BULLETS = {"•": "disc", "●": "disc", "◦": "circle", "○": "circle", "▪": "square", "■": "square"}


class Reader(Odf):
    def __init__(self, path) -> None:
        super().__init__(path)
        self.t = Text(media=self.media)
        self.lost = self.t.miss
        self.depth = 0
        self.ids = 0

    def read(self) -> Text:
        body = self.part("text")
        if body is None:
            raise FormatError(tr("The file is damaged: it has no text part."))
        page = Page()
        if body.find("text:tracked-changes") is not None:
            self.lost("the record of tracked changes (the document opens with the changes made)")
        self.blocks(body, page)
        if self.notes:
            page.raw("<hr />")
            for i, n in enumerate(self.notes, 1):
                page.para(Para(f"<sup>{i}</sup> {n}", {"font-size": "9pt"}))
        d = self.css(self.look("paragraph", "Standard"))
        self.t.html = document(page.html(), d.get("font-family", "").strip("'"), float(d["font-size"][:-2]) if d.get("font-size") else 12)
        self.layout()
        if self.z.has("meta.xml"):
            for e in self.z.xml("meta.xml").iter():
                n = e.tag.rsplit("}", 1)[-1]
                if n == "title":
                    self.t.title = (e.text or "").strip()
                elif n in ("initial-creator", "creator") and not self.t.author:
                    self.t.author = (e.text or "").strip()
        return self.t

    def blocks(self, parent, page: Page) -> None:
        self.depth += 1
        if self.depth > 60:
            raise FormatError(tr("The file is damaged: it is nested too deeply."))
        for e in parent:
            n = e.tag
            if n in ("text:p", "text:h"):
                self.paragraph(e, page)
            elif n == "text:list":
                self.list(e, page, 0, None, None)
            elif n == "table:table":
                page.raw(self.table(e))
            elif n in ("text:section", "text:index-body", "text:table-of-content", "text:alphabetical-index", "text:illustration-index",
                       "text:table-index", "text:user-index", "text:bibliography", "text:index-title", "text:numbered-paragraph"):
                self.blocks(e, page)
            elif n in ("draw:frame", "draw:a"):
                self.boxes = []
                s = self.drawing(e)
                if s:
                    page.para(Para(s))
                self.flush(page)
        self.depth -= 1

    def flush(self, page: Page) -> None:
        boxes, self.boxes = self.boxes or [], None
        for b in boxes:
            pg = Page()
            self.blocks(b, pg)
            page.raw(table([[{"html": pg.html()}]]))

    def paragraph(self, e, page: Page, level: int = -1, mark=("ul", "disc", 1), lid=None) -> None:
        sn = e.get("text:style-name")
        p = self.look("paragraph", sn)
        self.boxes = []
        body = self.inline(e, p)
        st = {}
        for a, b in (("fo:margin-top", "margin-top"), ("fo:margin-bottom", "margin-bottom"), ("fo:margin-left", "margin-left"),
                     ("fo:margin-right", "margin-right"), ("fo:text-indent", "text-indent")):
            v = px(p.get(a) or (p.get("fo:margin") if a.startswith("fo:margin") else None))
            if v:
                st[b] = f"{v:.0f}px"
        lh = p.get("fo:line-height", "")
        if lh.endswith("%") and lh != "100%":
            st["line-height"] = lh
        if re.fullmatch(r"#[0-9a-fA-F]{6}", p.get("fo:background-color", "")):
            st["background-color"] = p["fo:background-color"]
        if p.get("fo:break-before") == "page" or self.info("paragraph", sn, "master") and page.out:
            st["page-break-before"] = "always"
        if not body and p.get("fo:font-size", "").endswith("pt"):
            st["font-size"] = p["fo:font-size"]
        al = {"center": "center", "end": "right", "right": "right", "justify": "justify"}.get(p.get("fo:text-align", ""), "")
        head = 0
        if e.tag == "text:h":
            lv = e.get("text:outline-level", "1")
            head = min(6, int(lv)) if lv.isdigit() and int(lv) else 1
            level = -1
        page.para(Para(body, st, al, head, p.get("style:writing-mode", "").startswith("rl"), level, mark[0], mark[1], mark[2], lid))
        self.flush(page)

    def list(self, l, page: Page, level: int, style, lid) -> None:
        style = l.get("text:style-name") or style
        if lid is None:
            self.ids += 1
            go = l.get("text:continue-numbering") == "true" and self.ids > 1
            lid = self.last if go else self.ids
            self.last = lid
        spec = self.lists.get(style, {}).get(level + 1)
        mark = ("ul", "disc", 1)
        if spec is not None and spec.tag == "text:list-level-style-number" and spec.get("style:num-format"):
            sv = spec.get("text:start-value", "1")
            mark = ("ol", FORMATS.get(spec.get("style:num-format"), "1"), int(sv) if sv.isdigit() else 1)
        elif spec is not None and spec.tag == "text:list-level-style-bullet":
            mark = ("ul", BULLETS.get(spec.get("text:bullet-char", ""), "disc"), 1)
        for it in l:
            first = it.tag == "text:list-item"
            for e in it:
                if e.tag == "text:list":
                    self.list(e, page, min(level + 1, 8), style, lid)
                elif e.tag in ("text:p", "text:h"):
                    if first:
                        self.paragraph(e, page, level, mark, lid)
                        first = False
                    else:
                        self.paragraph(e, page)
                elif e.tag == "table:table":
                    page.raw(self.table(e))

    def table(self, t) -> str:
        cols = []
        for c in t.iter("table:table-column"):
            n = c.get("table:number-columns-repeated", "1")
            cols += [px(self.look("table-column", c.get("table:style-name")).get("style:column-width"))] * min(200, int(n) if n.isdigit() else 1)
        total = sum(cols)
        rows, border = [], False
        for r in self.rows(t):
            row, col = [], 0
            for c in r:
                if c.tag == "table:covered-table-cell":
                    n = c.get("table:number-columns-repeated", "1")
                    col += int(n) if n.isdigit() else 1
                    continue
                if c.tag != "table:table-cell":
                    continue
                pg = Page()
                self.blocks(c, pg)
                p = self.look("table-cell", c.get("table:style-name"))
                border = border or any(p.get(k, "none") not in ("none", "") for k in ("fo:border", "fo:border-left", "fo:border-top", "fo:border-bottom", "fo:border-right"))
                g = lambda k: int(c.get(k, "1")) if c.get(k, "1").isdigit() else 1
                cell = {"html": pg.html(), "colspan": g("table:number-columns-spanned"), "rowspan": g("table:number-rows-spanned")}
                if re.fullmatch(r"#[0-9a-fA-F]{6}", p.get("fo:background-color", "")):
                    cell["bg"] = p["fo:background-color"]
                cell["valign"] = p.get("style:vertical-align")
                if total and not rows:
                    cell["width"] = f"{100 * sum(cols[col:col + cell['colspan']]) / total:.0f}%"
                for _ in range(min(200, g("table:number-columns-repeated"))):
                    row.append(cell)
                    col += 1
            n = r.get("table:number-rows-repeated", "1")
            rows += [row] * min(1000, int(n) if n.isdigit() else 1)
        return table(rows, border)

    @staticmethod
    def rows(t):
        for e in t:
            if e.tag == "table:table-row":
                yield e
            elif e.tag in ("table:table-header-rows", "table:table-rows", "table:table-row-group"):
                yield from Reader.rows(e)

    def layout(self) -> None:
        if self.stylesx is None:
            return
        ms = list(self.stylesx.iter("style:master-page"))
        m = next((x for x in ms if x.get("style:name") == "Standard"), ms[0] if ms else None)
        if m is None:
            return
        for pl in self.stylesx.iter("style:page-layout"):
            if pl.get("style:name") == m.get("style:page-layout-name"):
                p = self.props(pl)
                self.t.page = {"w_mm": px(p.get("fo:page-width")) * 25.4 / 96, "h_mm": px(p.get("fo:page-height")) * 25.4 / 96,
                               "margin_mm": px(p.get("fo:margin-left") or p.get("fo:margin")) * 25.4 / 96}
        for tag in ("header", "footer"):
            h = m.find(f"style:{tag}")
            if h is not None:
                setattr(self.t, tag, "  ".join(x for x in (self.plain(p) for p in h.iter("text:p")) if x)[:300])

    def plain(self, e) -> str:
        s = re.sub(r"\s+", " ", e.text or "")
        for c in e:
            s += {"text:page-number": "{page}", "text:page-count": "{pages}", "text:tab": "  ", "text:s": " ", "text:line-break": "  "}.get(c.tag) or self.plain(c)
            s += re.sub(r"\s+", " ", c.tail or "")
        return s if e.tag != "text:p" else s.strip()


def read(path) -> Text:
    r = Reader(path)
    with r.z:
        return r.read()
