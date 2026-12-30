# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads rich text (.rtf) into a page for Future Write."""
from __future__ import annotations

import html
import re

from .common import FormatError, Page, Para, Text, document, esc, font_name, link_ok, picture_name, span, table
from ..i18n import tr

TOKEN = re.compile(rb"\\([a-zA-Z]{1,32})(-?\d{1,10})? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|[\r\n]+|([^\\{}\r\n]+)")
SKIP = {"stylesheet", "info", "generator", "colortbl", "fonttbl", "listtable", "listoverridetable", "rsidtbl", "themedata", "colorschememapping",
        "latentstyles", "datastore", "xmlnstbl", "header", "footer", "headerl", "headerr", "headerf", "footerl", "footerr", "footerf", "nonshppict",
        "bkmkstart", "bkmkend", "pntext", "listtext", "pnseclvl", "fldinst", "object", "objdata", "filetbl", "revtbl", "annotation", "atnid", "atnauthor",
        "footnote", "sp", "sn", "sv", "shpinst", "mmathPr", "wgrffmtfilter", "userprops", "defchp", "defpap", "pgdsctbl", "docvar", "ftnsep", "ftnsepc", "aftnsep", "aftnsepc"}
CHARS = {"emdash": "—", "endash": "–", "lquote": "‘", "rquote": "’", "ldblquote": "“", "rdblquote": "”", "bullet": "•", "emspace": "\u2003", "enspace": "\u2002",
         "qmspace": "\u2005", "zwj": "\u200d", "zwnj": "\u200c", "ltrmark": "\u200e", "rtlmark": "\u200f"}
CODE = {0: "cp1252", 2: "cp1252", 77: "mac-roman", 128: "cp932", 129: "cp949", 134: "gb18030", 136: "big5", 161: "cp1253", 162: "cp1254", 163: "cp1258", 177: "cp1255", 178: "cp1256",
        186: "cp1257", 204: "cp1251", 222: "cp874", 238: "cp1250"}
PLAIN = {"b": False, "i": False, "u": False, "s": False, "fs": 24, "cf": 0, "cb": 0, "f": None, "va": "", "v": False, "caps": False}
PARD = {"q": "", "li": 0, "ri": 0, "fi": 0, "sb": 0, "sa": 0, "sl": 0, "slm": 1, "tbl": False, "ls": 0, "ilvl": 0, "rtl": False, "pb": False, "out": None, "pn": ""}


def codec(page) -> str:
    n = "utf-8" if page == 65001 else f"cp{page}"
    try:
        "".encode(n)
        return n
    except LookupError:
        return "cp1252"


class Reader:
    def __init__(self, data: bytes) -> None:
        self.d = data
        self.t = Text()
        self.page = Page()
        self.fonts, self.sets, self.colours, self.level_kind = {}, {}, [], {}
        self.enc = "cp1252"
        self.notes: list[str] = []
        self.cells: list[dict] = []
        self.rows: list[list[dict]] = []
        self.cellx: list[int] = []
        self.shade: list = []
        self.cur: list[str] = []
        self.cell = Page()

    # ---- groups that hold settings ------------------------------------------
    def group(self, start: int) -> int:
        """Where the group that starts at start ends."""
        depth, i, d = 0, start, self.d
        while i < len(d):
            m = TOKEN.match(d, i)
            if not m:
                i += 1
                continue
            if m[1] == b"bin":
                i = m.end() + max(0, int(m[2] or 0))
                continue
            if m[5] == b"{":
                depth += 1
            elif m[5] == b"}":
                depth -= 1
                if depth == 0:
                    return m.end()
            i = m.end()
        return len(d)

    def tables(self) -> None:
        d = self.d
        m = re.search(rb"\\ansicpg(\d+)", d[:4096])
        if m:
            self.enc = codec(int(m[1]))
        elif re.search(rb"\\mac\b", d[:200]):
            self.enc = "mac-roman"
        m = re.search(rb"\{\\fonttbl", d)
        if m:
            g = d[m.start():self.group(m.start())]
            for f in re.finditer(rb"\\f(\d+)((?:\\[a-z]+-?\d* ?|\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}|[\r\n])*)([^;{}\\]*)", g):
                c = re.search(rb"\\fcharset(\d+)", f[2])
                self.sets[int(f[1])] = CODE.get(int(c[1]) if c else 0, self.enc) if not c or int(c[1]) != 1 else self.enc
                self.fonts[int(f[1])] = font_name(f[3].decode(self.enc, "replace"))
        m = re.search(rb"\{\\colortbl", d)
        if m:
            g = d[m.start() + 10:self.group(m.start()) - 1]
            for c in g.split(b";")[:-1]:
                v = {k: int(n) & 255 for k, n in re.findall(rb"\\(red|green|blue)(\d+)", c)}
                self.colours.append("#%02x%02x%02x" % tuple(v.get(k, 0) for k in (b"red", b"green", b"blue")) if v else None)
        lists = {}
        m = re.search(rb"\{\\\*\\listtable", d)
        if m:
            g = d[m.start():self.group(m.start())]
            for l in re.split(rb"\{\\list(?=\\)", g)[1:]:
                i = re.search(rb"\\listid(-?\d+)", l)
                lists[i[1] if i else b""] = [int(x) for x in re.findall(rb"\\levelnfc(\d+)", l)]
        for a, b in re.findall(rb"\\listoverride\\listid(-?\d+)[^{}]*?\\ls(\d+)", d):
            self.level_kind[int(b)] = lists.get(a, [])
        for k in ("paperw", "paperh", "margl"):
            m = re.search(rb"\\" + k.encode() + rb"(\d+)", d)
            if m:
                self.t.page[{"paperw": "w_mm", "paperh": "h_mm", "margl": "margin_mm"}[k]] = int(m[1]) / 56.6929
        for tag in ("header", "footer"):
            m = re.search(rb"\{\\" + tag.encode() + rb"r?(?![a-z])", d)
            if m:
                setattr(self.t, tag, self.small(d[m.start():self.group(m.start())]))
        for w in ("title", "author"):
            m = re.search(rb"\{\\" + w.encode() + rb" ([^{}]*)\}", d)
            if m:
                r = Reader(b"{\\rtf1 " + m[1] + b"}")
                r.enc = self.enc
                r.walk()
                setattr(self.t, w, html.unescape(re.sub(r"<[^>]+>", "", "".join(r.cur) + r.page.html())).strip()[:300])
        self.heads = {}
        m = re.search(rb"\{\\stylesheet", d)
        if m:
            for s in re.split(rb"\{(?=\\s\d)", d[m.start():self.group(m.start())])[1:]:
                k = re.match(rb"\\s(\d+)", s)
                o = re.search(rb"\\outlinelevel(\d)", s) or re.search(rb"heading (\d);", s)
                if o:
                    self.heads[int(k[1])] = int(o[1]) - (0 if o[0].startswith(b"\\outline") else 1)

    def small(self, g: bytes) -> str:
        g = re.sub(rb"\{\\field.*?\\fldinst[^}]*?\b(NUMPAGES|PAGE)\b.*?\}\s*\}?\{\\fldrslt.*?\}\s*\}", lambda m: b"\x01" if m[1] == b"PAGE" else b"\x02", g, flags=re.S)
        g = g.replace(b"\\chpgn", b"\x01")
        r = Reader(b"{\\rtf1" + re.sub(rb"^\{\\(header|footer)r?", b"", g))
        r.enc, r.sets = self.enc, self.sets
        r.walk()
        if r.cur:
            r.end_para(dict(PARD), r.page)
        s = re.sub(r"<br />|</p>", "  ", r.page.html().replace("\x01", "{page}").replace("\x02", "{pages}"))
        return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()[:300]

    # ---- the text -------------------------------------------------------------
    def style(self, c: dict) -> dict:
        d = {}
        f = self.fonts.get(c["f"])
        if f:
            d["font-family"] = f"'{f}'"
        d["font-size"] = f"{c['fs'] / 2:g}pt"
        if c["b"]:
            d["font-weight"] = "700"
        if c["i"]:
            d["font-style"] = "italic"
        u = " ".join(w for k, w in (("u", "underline"), ("s", "line-through")) if c[k])
        if u:
            d["text-decoration"] = u
        for k, w in (("cf", "color"), ("cb", "background-color")):
            if 0 < c[k] < len(self.colours) and self.colours[c[k]]:
                d[w] = self.colours[c[k]]
        if c["va"]:
            d["vertical-align"] = c["va"]
        if c["caps"]:
            d["text-transform"] = "uppercase"
        return d

    def end_para(self, p: dict, target: Page) -> None:
        body = "".join(self.cur)
        self.cur = []
        st = {}
        for k, w in (("sb", "margin-top"), ("sa", "margin-bottom"), ("li", "margin-left"), ("ri", "margin-right"), ("fi", "text-indent")):
            if p[k]:
                st[w] = f"{p[k] / 15:.0f}px"
        if p["slm"] == 1 and p["sl"] and abs(p["sl"] - 240) > 2:
            st["line-height"] = f"{abs(p['sl']) / 2.4:.0f}%"
        if p["pb"]:
            st["page-break-before"] = "always"
            p["pb"] = False
        q = Para(body, st, p["q"], p["out"] + 1 if p["out"] is not None and p["out"] < 6 else 0, p["rtl"])
        kinds = self.level_kind.get(p["ls"], [])
        k = kinds[p["ilvl"]] if p["ilvl"] < len(kinds) else 23
        if (p["ls"] or p["pn"]) and body and not q.head and k != 255:       # 255: a list without marks
            mk = {0: ("ol", "1"), 1: ("ol", "I"), 2: ("ol", "i"), 3: ("ol", "A"), 4: ("ol", "a")}.get(k, ("ul", "disc"))
            if p["pn"]:
                mk = ("ol", "1") if p["pn"] == "body" else ("ul", "disc")
            q.level, q.mark, q.kind, q.list_id, q.head = min(p["ilvl"], 8), mk[0], mk[1], p["ls"] or "pn", 0
        target.para(q)

    def end_table(self) -> None:
        if self.rows:
            edges = sorted({x for r in self.rows for c in r for x in (c["a"], c["z"])})
            for r in self.rows:
                for c in r:
                    c["colspan"] = max(1, sum(1 for e in edges if c["a"] < e <= c["z"]))
            self.page.raw(table(self.rows, self.border))
            self.rows = []

    border = False
    heads: dict = {}

    def shape(self, g: bytes) -> str | None:
        """The picture in a drawn shape, if that is what the shape is."""
        m = re.search(rb"\{\\sn pib\}\s*\{\\sv\s*(?=\{\\pict)", g)
        if not m:
            return None
        v = {k: int(n) for k, n in re.findall(rb"\\shp(left|top|right|bottom)(-?\d+)", g)}
        w, h = (v.get(b"right", 0) - v.get(b"left", 0)) / 15, (v.get(b"bottom", 0) - v.get(b"top", 0)) / 15
        img = self.pict(g[m.end():][:Reader(g[m.end():]).group(0)])
        return re.sub(r' (width|height)="\d+"', "", img).replace(" />", f' width="{w:.0f}" height="{h:.0f}" />') if img and w > 0 and h > 0 else img or None

    def walk(self) -> None:
        d, i, n = self.d, 0, len(self.d)
        ch, pa = dict(PLAIN), dict(PARD)
        stack: list = []
        uc, skip, high = 1, 0, 0
        link: list = []
        while i < n:
            m = TOKEN.match(d, i)
            if not m:
                i += 1
                continue
            i = m.end()
            if m[5] == b"{":
                if len(stack) > 2000:
                    raise FormatError(tr("The file is damaged: it is nested too deeply."))
                stack.append((dict(ch), dict(pa), uc, len(link)))
                g = re.match(rb"\{(\\\*)?\s*\\([a-zA-Z]+)", d[m.start():m.start() + 60])
                if g:
                    w = g[2].decode()
                    if w == "footnote":
                        end = self.group(m.start())
                        r = Reader(b"{\\rtf1 " + d[m.start() + g.end():end])
                        r.fonts, r.sets, r.colours, r.enc = self.fonts, self.sets, self.colours, self.enc
                        r.walk()
                        if r.cur:                       # the last line needs no end mark
                            r.end_para(dict(PARD), r.page)
                        self.notes.append(re.sub(r"</?p[^>]*>|<br />", " ", r.page.html()).strip())
                        self.cur.append(f"<sup>{len(self.notes)}</sup>")
                        i = end; stack.pop()
                    elif w == "pict":
                        end = self.group(m.start())
                        self.cur.append(self.pict(d[m.start():end]))
                        i = end; stack.pop()
                    elif w == "field":
                        end = self.group(m.start())
                        u = re.search(rb'HYPERLINK\s+(?:\\+l\s+)?"([^"]*)"', d[m.start():end])
                        url = u[1].decode(self.enc, "replace").replace("\\\\", "\\") if u else ""
                        if url and link_ok(url):
                            self.cur.append(f'<a href="{esc(url)}">')
                            link.append(end)
                    elif w == "pn":
                        end = self.group(m.start())
                        pa["pn"] = "body" if b"\\pnlvlbody" in d[m.start():end] else "blt"
                        i = end; stack.pop()
                        for s in stack[-1:]:
                            s[1]["pn"] = pa["pn"]
                    elif w in SKIP or g[1] and w not in ("shppict", "fldinst"):
                        if w == "shpinst":
                            img = self.shape(d[m.start():self.group(m.start())])
                            if img:
                                self.cur.append(img)
                            else:
                                self.t.miss("drawn shapes")
                        elif w in ("object",):
                            self.t.miss("an embedded object")
                        i = self.group(m.start()); stack.pop()
                continue
            if m[5] == b"}":
                if stack:
                    ch, pa2, uc, k = stack.pop()
                    pa = pa2
                while link and i >= link[-1]:
                    self.cur.append("</a>")
                    link.pop()
                continue
            if m[3]:
                if skip:
                    skip -= 1
                    continue
                raw = bytes([int(m[3], 16)])
                enc = self.sets.get(ch["f"], self.enc)
                if enc in ("cp932", "cp949", "gb18030", "big5", "utf-8"):        # letters made of more than one byte
                    while True:
                        k = TOKEN.match(d, i)
                        if not k or not k[3]:
                            break
                        raw += bytes([int(k[3], 16)]); i = k.end()
                self.say(raw.decode(enc, "replace"), ch)
                continue
            if m[4]:
                c = m[4]
                if skip and c not in (b"*", b"\r", b"\n"):
                    skip -= 1
                    continue
                if c == b"~":
                    self.say("\u00a0", ch)
                elif c == b"_":
                    self.say("\u2011", ch)
                elif c == b"-":
                    self.say("\u00ad", ch)
                elif c in b"{}\\":
                    self.say(c.decode(), ch)
                elif c in b"\r\n":
                    self.end_para(pa, self.cell if pa["tbl"] else self.page)
                continue
            if m[6]:
                raw = m[6]
                if skip:
                    raw, skip = raw[skip:], max(0, skip - len(raw))
                self.say(raw.decode(self.sets.get(ch["f"], self.enc), "replace"), ch)
                continue
            if not m[1]:
                continue
            w = m[1].decode()
            v = int(m[2]) if m[2] else None
            flag = v != 0
            if w == "u" and v is not None:
                v &= 0xffff
                skip = uc
                if 0xd800 <= v < 0xdc00:
                    high = v
                elif 0xdc00 <= v < 0xe000:
                    if high:
                        self.say(chr(0x10000 + ((high - 0xd800) << 10) + v - 0xdc00), ch)
                    high = 0
                else:
                    self.say(chr(v - 0xf000 if 0xf020 <= v <= 0xf0ff else v), ch)
                continue
            skip = 0
            if w == "bin":
                i += max(0, v or 0)
            elif w in CHARS:
                self.say(CHARS[w], ch)
            elif w == "tab":
                self.cur.append('<span style="white-space:pre">\t</span>')
            elif w == "line":
                self.cur.append("<br />")
            elif w in ("par", "sect"):
                if not pa["tbl"]:
                    self.end_table()
                self.end_para(pa, self.cell if pa["tbl"] else self.page)
                if w == "sect":
                    pa["pb"] = True
            elif w == "page":
                if self.cur:
                    self.end_para(pa, self.page)
                pa["pb"] = True
            elif w in ("cell", "nestcell"):
                if self.cur or not self.cell.out:
                    self.end_para(pa, self.cell)
                self.cells.append({"html": self.cell.html()})
                self.cell = Page()
            elif w == "row":
                x = self.cellx + [(self.cellx[-1] if self.cellx else 0) + 1440 * (k + 1) for k in range(len(self.cells) - len(self.cellx))]
                a = 0
                for k, c in enumerate(self.cells):
                    c.update(a=a, z=max(x[k], a + 1), bg=self.shade[k] if k < len(self.shade) else None)
                    a = c["z"]
                if self.cells:
                    self.rows.append(self.cells)
                self.cells = []
            elif w == "trowd":
                self.cellx, self.shade, self._sh = [], [], None
            elif w == "cellx":
                self.cellx.append(v or 0); self.shade.append(self._sh); self._sh = None
            elif w == "clcbpat":
                self._sh = self.colours[v] if v and v < len(self.colours) else None
            elif w.startswith("clbrdr") or w.startswith("trbrdr"):
                self.border = True
            elif w == "intbl":
                pa["tbl"] = True
            elif w == "pard":
                keep = pa["pb"]
                pa = dict(PARD); pa["pb"] = keep
            elif w == "plain":
                ch = dict(PLAIN)
            elif w in ("ql", "qr", "qc", "qj"):
                pa["q"] = {"l": "left", "r": "right", "c": "center", "j": "justify"}[w[1]]
            elif w in ("li", "ri", "fi", "sb", "sa", "sl"):
                pa[w] = v or 0
            elif w == "slmult":
                pa["slm"] = v or 0
            elif w in ("ls", "ilvl"):
                pa[w] = max(0, v or 0)
            elif w == "s" and v is not None:
                pa["out"] = self.heads.get(v)
            elif w == "outlinelevel":
                pa["out"] = v
            elif w == "rtlpar":
                pa["rtl"] = True
            elif w == "ltrpar":
                pa["rtl"] = False
            elif w == "pagebb":
                pa["pb"] = flag
            elif w in ("b", "i", "v", "caps"):
                ch[w] = flag
            elif w in ("ul", "uld", "uldb", "uldash", "ulth", "ulw", "ulwave"):
                ch["u"] = flag
            elif w == "ulnone":
                ch["u"] = False
            elif w in ("strike", "striked"):
                ch["s"] = flag
            elif w == "fs":
                ch["fs"] = min(3276, max(2, v or 24))
            elif w in ("f", "cf"):
                ch[w] = v or 0
            elif w in ("cb", "highlight", "chcbpat"):
                ch["cb"] = v or 0
            elif w == "super":
                ch["va"] = "super" if flag else ""
            elif w == "sub":
                ch["va"] = "sub" if flag else ""
            elif w == "nosupersub":
                ch["va"] = ""
            elif w == "deff" and ch["f"] is None:
                PLAIN_F = v or 0
                ch["f"] = PLAIN_F
            elif w == "uc":
                uc = max(0, v if v is not None else 1)
            elif w == "deleted":
                ch["v"] = flag

    def say(self, s: str, ch: dict) -> None:
        if ch["v"] or not s:
            return
        look = self.style(ch)
        if self.cur and self.said and self.said[0] == look and self.said[1] is self.cur[-1]:    # letters that look the same stay together
            s = self.said[2] + s
            self.cur.pop()
        self.cur.append(span(esc(s), look))
        self.said = (look, self.cur[-1], s)

    said = None

    def pict(self, g: bytes) -> str:
        kind = "png" if b"\\pngblip" in g else "jpg" if b"\\jpegblip" in g else None
        if not kind:
            self.t.miss("a drawing in Windows' own picture format (WMF or EMF)")
            return ""
        b = re.search(rb"\\bin(\d+) ?", g)
        if b:
            data = g[b.end():b.end() + int(b[1])]
        else:
            h = re.sub(rb"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", b"", g[1:-1])
            h = re.sub(rb"\\[a-z*]+-?\d* ?", b"", h)
            h = re.sub(rb"[^0-9a-fA-F]", b"", h)
            data = bytes.fromhex(h[:len(h) // 2 * 2].decode())
        name = picture_name(self.t.media, data, kind)
        g1 = lambda k: int(m[1]) if (m := re.search(rb"\\" + k + rb"(\d+)", g)) else 0
        w = g1(b"picwgoal") / 15 * (g1(b"picscalex") or 100) / 100
        h = g1(b"pichgoal") / 15 * (g1(b"picscaley") or 100) / 100
        return f'<img src="media/{name}"' + (f' width="{w:.0f}"' if w else "") + (f' height="{h:.0f}"' if h else "") + " />"

    _sh = None

    def read(self) -> Text:
        self.tables()
        self.walk()
        self.end_table()
        if self.cur:
            self.end_para(dict(PARD), self.page)
        if self.notes:
            self.page.raw("<hr />")
            for i, x in enumerate(self.notes, 1):
                self.page.para(Para(f"<sup>{i}</sup> {x}", {"font-size": "9pt"}))
        self.t.html = document(self.page.html())
        return self.t


def read(path) -> Text:
    with open(path, "rb") as f:
        data = f.read(300 * 1024 * 1024)
    return Reader(data).read()
