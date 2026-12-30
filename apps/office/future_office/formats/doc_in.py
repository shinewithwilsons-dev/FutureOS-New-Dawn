# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads Word 97 to 2003 documents (.doc) into a page for Future Write: text, looks, lists, tables, pictures, notes."""
from __future__ import annotations

import re
import struct
from bisect import bisect_right

from . import escher
from .common import FormatError, Page, Para, Text, document, esc, font_name, link_ok, picture_name, span, table
from .ole import Ole
from ..i18n import tr

ICO = [None, "#000000", "#0000ff", "#00ffff", "#00ff00", "#ff00ff", "#ff0000", "#ffff00", "#ffffff", "#000080", "#008080", "#008000", "#800080",
       "#800000", "#808000", "#808080", "#c0c0c0"]
TOGGLE = {0x0835: "b", 0x0836: "i", 0x0837: "s", 0x083A: "small", 0x083B: "caps", 0x083C: "hide"}
NFC = {0: ("ol", "1"), 1: ("ol", "I"), 2: ("ol", "i"), 3: ("ol", "A"), 4: ("ol", "a"), 22: ("ol", "1"), 23: ("ul", "disc"), 255: None}


def sprms(g: bytes):
    i = 0
    while i + 2 <= len(g):
        op = g[i] | g[i + 1] << 8
        i += 2
        k = op >> 13
        if k == 6:
            if op == 0xD608:
                n = struct.unpack_from("<H", g, i)[0] - 1 if i + 2 <= len(g) else 0
                i += 2
            else:
                n = g[i] if i < len(g) else 0
                i += 1
                if op == 0xC615 and n == 255:
                    return
        else:
            n = (1, 1, 2, 4, 2, 2, 0, 3)[k]
        yield op, g[i:i + n]
        i += n


def u(b: bytes) -> int:
    return int.from_bytes(b, "little")


def s16(b: bytes) -> int:
    return int.from_bytes(b[:2], "little", signed=True)


class Reader:
    def __init__(self, path) -> None:
        o = Ole(path)
        if not o.has("WordDocument"):
            raise FormatError(tr("This isn't a Word document."))
        self.w = w = o.read("WordDocument")
        if len(w) < 0x2F2:
            raise FormatError(tr("The file is damaged."))
        if u(w[0:2]) != 0xA5EC or u(w[2:4]) < 193:
            raise FormatError(tr("This document was made by Word 95 or older. Future Write can't open those yet."))
        fl = u(w[10:12])
        if fl & 0x100:
            raise FormatError(tr("This document has a password. Take the password off in Word, then try again."))
        self.title, self.author = o.details()
        self.tb = o.read("1Table" if fl & 0x200 else "0Table")
        self.data = o.read("Data") if o.has("Data") else b""
        self.t = Text()
        self.notes: list[str] = []
        self.lengths = struct.unpack_from("<3i", w, 0x4C)

    def part(self, i: int) -> bytes:
        a, n = struct.unpack_from("<II", self.w, 0x9A + 8 * i)
        return self.tb[a:a + n] if n else b""

    def plc(self, i: int, size: int):
        b = self.part(i)
        n = (len(b) - 4) // (4 + size) if len(b) >= 4 else 0
        return list(struct.unpack_from(f"<{n + 1}I", b, 0)) if n > 0 else [], [b[4 * (n + 1) + size * k:4 * (n + 1) + size * (k + 1)] for k in range(max(0, n))]

    # ---- where everything is -------------------------------------------------
    def load(self) -> None:
        clx, i = self.part(33), 0
        while i < len(clx) and clx[i] == 1:
            i += 3 + u(clx[i + 1:i + 3])
        if i >= len(clx) or clx[i] != 2:
            raise FormatError(tr("The file is damaged: its text can't be found."))
        b = clx[i + 5:i + 5 + u(clx[i + 1:i + 5])]
        n = (len(b) - 4) // 12
        cps = struct.unpack_from(f"<{n + 1}I", b, 0)
        chars, self.fcs = [], []                  # fcs: (first cp, first fc, bytes per letter)
        for k in range(n):
            fc = u(b[4 * (n + 1) + 8 * k + 2:4 * (n + 1) + 8 * k + 6])
            m = cps[k + 1] - cps[k]
            if m <= 0 or m > len(self.w):
                continue
            if fc & 0x40000000:
                a = (fc & 0x3FFFFFFF) // 2
                raw = self.w[a:a + m].decode("cp1252", "replace")
                self.fcs.append((cps[k], a, 1))
            else:
                a = fc
                raw = self.w[a:a + 2 * m]
                raw = "".join(map(chr, struct.unpack(f"<{len(raw) // 2}H", raw[:len(raw) // 2 * 2])))
                self.fcs.append((cps[k], a, 2))
            chars.append(raw.ljust(m, " "))
        self.text = "".join(chars)
        self.starts = [x[0] for x in self.fcs]
        self.chp = self.pages(12, False)
        self.pap = self.pages(13, True)
        self.read_fonts()
        self.read_styles()
        self.read_lists()

    def pages(self, idx: int, para: bool):
        ends, props = [], []
        for pn in self.plc(idx, 4)[1]:
            p = (u(pn) & 0x3FFFFF) * 512
            g = self.w[p:p + 512]
            if len(g) < 512:
                continue
            n = g[511]
            if 4 * (n + 1) > 511:
                continue
            fc = struct.unpack_from(f"<{n + 1}I", g, 0)
            for k in range(n):
                at = g[4 * (n + 1) + k * (13 if para else 1)] * 2
                x = b""
                if at:
                    c = g[at]
                    if para:
                        x = g[at + 2:at + 2 + 2 * g[at + 1]] if c == 0 else g[at + 1:at + 2 * c]
                    else:
                        x = g[at + 1:at + 1 + c]
                ends.append(fc[k + 1]); props.append((fc[k], x))
        order = sorted(range(len(ends)), key=ends.__getitem__)
        return [ends[i] for i in order], [props[i] for i in order]

    @staticmethod
    def at(tab, fc: int):
        ends, props = tab
        i = bisect_right(ends, fc)
        if i < len(ends) and props[i][0] <= fc:
            return ends[i], props[i][1]
        return None, b""

    def fc(self, cp: int):
        i = bisect_right(self.starts, cp) - 1
        c0, f0, size = self.fcs[max(0, i)]
        return f0 + (cp - c0) * size, size

    def read_fonts(self) -> None:
        b, self.fonts, i = self.part(15), [], 4
        for _ in range(u(b[:2]) if len(b) > 4 else 0):
            if i >= len(b):
                break
            n = b[i]
            nm = b[i + 40:i + 1 + n]
            self.fonts.append(font_name(nm[:len(nm) // 2 * 2].decode("utf-16-le", "replace").split("\0")[0]))
            i += n + 1

    def read_styles(self) -> None:
        b, self.sty = self.part(1), {}
        if len(b) < 6:
            return
        i = 2 + u(b[:2])
        n, base = u(b[2:4]), u(b[4:6])
        for k in range(n):
            size = u(b[i:i + 2])
            d = b[i + 2:i + 2 + size]
            i += 2 + size
            if size < base + 2 or base < 10:
                continue
            sti, x, y = u(d[0:2]) & 0xFFF, u(d[2:4]), u(d[4:6])
            j = base + 2 + 2 * u(d[base:base + 2]) + 2
            ups = []
            for _ in range(y & 15):
                m = u(d[j:j + 2])
                ups.append(d[j + 2:j + 2 + m])
                j += 2 + m + (m & 1)
            kind = x & 15
            pap = ups[0][2:] if kind == 1 and ups else b""
            chp = ups[1] if kind == 1 and len(ups) > 1 else ups[0] if kind == 2 and ups else b""
            self.sty[k] = {"base": x >> 4, "head": sti if 1 <= sti <= 9 else 0, "p": pap, "c": chp}

    def read_lists(self) -> None:
        self.lfo, self.lst = [], {}
        a, n = struct.unpack_from("<II", self.w, 0x9A + 8 * 73)
        if n:
            b = self.tb[a:]
            c = u(b[:2])
            i = 2 + 28 * c
            for k in range(c):
                h = b[2 + 28 * k:30 + 28 * k]
                if len(h) < 28:
                    break
                lv = []
                for _ in range(1 if h[26] & 1 else 9):
                    f = b[i:i + 28]
                    if len(f) < 28:
                        break
                    i += 28 + f[24] + f[25]
                    m = u(b[i:i + 2])
                    lv.append((f[4], max(0, u(f[:4])) & 0x7FFF, b[i + 2:i + 2 + 2 * m]))
                    i += 2 + 2 * m
                self.lst[u(h[:4])] = lv
        b = self.part(74)
        for k in range(u(b[:4]) if len(b) >= 4 else 0):
            e = b[4 + 16 * k:20 + 16 * k]
            if len(e) < 16:
                break
            self.lfo.append(u(e[:4]))

    # ---- looks -----------------------------------------------------------------
    def chain(self, k: int) -> list[dict]:
        out, seen = [], set()
        while k in self.sty and k not in seen:
            seen.add(k)
            out.append(self.sty[k])
            k = self.sty[k]["base"]
        return out[::-1]

    def char(self, d: dict, g: bytes, base: dict | None = None) -> dict:
        for op, v in sprms(g):
            if op in TOGGLE and v:
                k = TOGGLE[op]
                d[k] = (base or {}).get(k, False) if v[0] == 0x80 else not (base or {}).get(k, False) if v[0] == 0x81 else bool(v[0])
            elif op == 0x2A3E and v:
                d["u"] = v[0] not in (0, 255)
            elif op == 0x4A43:
                d["size"] = u(v) / 2
            elif op == 0x2A42 and v:
                d["color"] = ICO[v[0]] if v[0] < len(ICO) else None
            elif op == 0x6870 and len(v) == 4:
                d["color"] = None if v[3] == 0xFF else "#%02x%02x%02x" % tuple(v[:3])
            elif op == 0x4A4F:
                d["font"] = self.fonts[u(v)] if u(v) < len(self.fonts) else ""
            elif op == 0x2A48 and v:
                d["va"] = {1: "super", 2: "sub"}.get(v[0], "")
            elif op == 0x2A0C and v:
                d["bg"] = ICO[v[0]] if v[0] < len(ICO) else None
            elif op == 0x4866:                          # shading: a pattern of one colour on another
                k = u(v) >> 5 & 31
                d["bg"] = ICO[k] if k < len(ICO) else None
            elif op == 0xCA71 and len(v) >= 10:
                d["bg"] = None if v[7] == 0xFF else "#%02x%02x%02x" % tuple(v[4:7])
            elif op == 0x0855 and v:
                d["spec"] = bool(v[0])
            elif op == 0x6A03:
                d["pic"] = u(v)
            elif op == 0x0800 and v:
                d["gone"] = bool(v[0])
            elif op == 0x6A09 and len(v) == 4:
                d["sym"] = u(v[2:]) & 0xFF
            elif op == 0x4A30:
                for s in self.chain(u(v)):
                    self.char(d, s["c"], dict(d))
        return d

    @staticmethod
    def css(d: dict) -> dict:
        c = {}
        if d.get("font"):
            c["font-family"] = f"'{d['font']}'"
        c["font-size"] = f"{d.get('size') or 10:g}pt"
        if d.get("b"):
            c["font-weight"] = "700"
        if d.get("i"):
            c["font-style"] = "italic"
        x = " ".join(w for k, w in (("u", "underline"), ("s", "line-through")) if d.get(k))
        if x:
            c["text-decoration"] = x
        if d.get("color"):
            c["color"] = d["color"]
        if d.get("bg"):
            c["background-color"] = d["bg"]
        if d.get("va"):
            c["vertical-align"] = d["va"]
        if d.get("caps"):
            c["text-transform"] = "uppercase"
        elif d.get("small"):
            c["font-variant"] = "small-caps"
        return c

    @staticmethod
    def para(p: dict, g: bytes) -> dict:
        for op, v in sprms(g):
            if op in (0x2403, 0x2461) and v:
                p["jc"] = {1: "center", 2: "right", 3: "justify", 4: "justify"}.get(v[0], "")
            elif op in (0x840F, 0x845E):
                p["left"] = s16(v)
            elif op in (0x840E, 0x845D):
                p["right"] = s16(v)
            elif op in (0x8411, 0x8460):
                p["first"] = s16(v)
            elif op == 0xA413:
                p["before"] = u(v)
            elif op == 0xA414:
                p["after"] = u(v)
            elif op == 0x6412 and len(v) == 4:
                p["line"] = s16(v) if u(v[2:]) else 0
            elif op == 0x2416 and v:
                p["tbl"] = bool(v[0])
            elif op == 0x2417 and v:
                p["ttp"] = bool(v[0])
            elif op == 0x6649:
                p["deep"] = u(v)
            elif op == 0x244B and v:
                p["incell"] = bool(v[0])
            elif op == 0x244C and v:
                p["inttp"] = bool(v[0])
            elif op == 0x260A and v:
                p["lvl"] = v[0]
            elif op == 0x460B:
                p["lfo"] = u(v)
            elif op == 0x2407 and v:
                p["newpage"] = bool(v[0])
            elif op == 0x2441 and v:
                p["rtl"] = bool(v[0])
            elif op == 0xD608:
                p["def"] = v
        return p

    # ---- the text ----------------------------------------------------------------
    def story(self, a: int, z: int, page: Page) -> None:
        """Letters a to z, paragraph by paragraph."""
        cell, cells, rows, inner = Page(), [], [], []
        start = a
        while start < z:
            m = re.compile("[\r\x07\x0c]").search(self.text, start, z)
            end = m.end() if m else z
            mark = m.group() if m else "\r"
            fc, _ = self.fc(end - 1)
            g = self.at(self.pap, fc)[1]
            k = u(g[:2]) if len(g) >= 2 else 0
            ch = self.chain(k)
            p: dict = {}
            for s in ch:
                self.para(p, s["p"])
            self.para(p, g[2:])
            intable = p.get("tbl") and a == 0
            if not intable and rows:
                page.raw(self.rows(rows)); rows = []
            if intable and p.get("ttp") and mark == "\x07":
                if cells:
                    rows.append((cells, p.get("def", b"")))
                cells, start = [], end
                continue
            c: dict = {}
            for s in ch:
                self.char(c, s["c"], dict(c))
            head = min(6, ch[-1]["head"]) if ch else 0
            q = self.paragraph(start, end - (1 if m else 0), p, c, head)
            if p.get("inttp"):
                start = end
                continue
            target = cell if intable else page
            target.para(q)
            if mark == "\x0c":
                self.breaks = True
            if intable and (mark == "\x07"):
                cells.append(cell.html())
                cell = Page()
            start = end
        if cells:
            rows.append((cells, b""))
        if rows:
            page.raw(self.rows(rows))
        elif cell.out:
            page.raw(cell.html())

    breaks = False

    def rows(self, rows) -> str:
        shape = []
        for cells, d in rows:
            n = d[0] if d else 0
            if n and len(d) >= 1 + 2 * (n + 1):
                x = struct.unpack_from(f"<{n + 1}h", d, 1)
                tc = d[1 + 2 * (n + 1):]
                fl = [u(tc[20 * i:20 * i + 2]) if len(tc) >= 20 * i + 2 else 0 for i in range(n)]
            else:
                x, fl = [1500 * i for i in range(len(cells) + 1)], [0] * len(cells)
            shape.append((cells, x, fl))
        edges = sorted({round(e / 20) for _, x, _ in shape for e in x})
        out, above = [], {}
        for cells, x, fl in shape:
            row = []
            for i, body in enumerate(cells[:len(fl)]):
                f = fl[i]
                if f & 2 and row:                       # joined to the cell on its left
                    row[-1]["colspan"] += max(1, sum(1 for e in edges if round(x[i] / 20) < e <= round(x[i + 1] / 20)))
                    continue
                key = round(x[i] / 20)
                span_ = max(1, sum(1 for e in edges if key < e <= round(x[i + 1] / 20)))
                if f & 0x20 and not f & 0x40 and key in above:
                    above[key]["rowspan"] += 1
                    continue
                c = {"html": body, "colspan": span_, "rowspan": 1}
                if f & 0x20:
                    above[key] = c
                else:
                    above.pop(key, None)
                row.append(c)
            out.append(row)
        return table(out)

    def paragraph(self, a: int, z: int, p: dict, base: dict, head: int) -> Para:
        out, fields, i = [], [], a
        while i < z:
            fc, size = self.fc(i)
            end, g = self.at(self.chp, fc)
            k = bisect_right(self.starts, i)
            stop = min(z, self.starts[k] if k < len(self.starts) else z, i + max(1, (end - fc) // size) if end else z)
            d = self.char(dict(base), g, base)
            piece, i0, i = self.text[i:stop], i, stop
            css = self.css(d)
            buf = []

            def flush():
                if buf:
                    out.append(span(esc("".join(buf)), css))
                    buf.clear()
            for j, x in enumerate(piece):
                if x == "\x13":
                    flush(); fields.append(["", True, False])
                elif x == "\x14":
                    flush()
                    if fields:
                        f = fields[-1]
                        f[1] = False
                        m = re.search(r'HYPERLINK\s+(\\l\s+)?"([^"]+)"', f[0])
                        url = ("#" if m and m[1] else "") + m[2] if m else ""
                        if url and link_ok(url):
                            out.append(f'<a href="{esc(url)}">'); f[2] = True
                elif x == "\x15":
                    flush()
                    if fields and fields.pop()[2]:
                        out.append("</a>")
                elif any(f[1] for f in fields):
                    if fields[-1][1]:
                        fields[-1][0] += x
                elif d.get("hide") or d.get("gone"):
                    continue
                elif x == "\x01":
                    flush()
                    if "pic" in d:
                        out.append(self.picture(d["pic"]))
                elif x == "\x02" and d.get("spec"):
                    flush()
                    n = self.refs.get(i0 + j)
                    if n:
                        out.append(f"<sup>{n}</sup>")
                elif x == "\x08":
                    flush(); out.append(self.floating(i0 + j))
                elif x == "\x0b":
                    flush(); out.append("<br />")
                elif x == "\t":
                    flush(); out.append('<span style="white-space:pre">\t</span>')
                elif x == "\x1e":
                    buf.append("\u2011")
                elif x == "\x1f":
                    buf.append("\u00ad")
                elif x == "(" and d.get("spec") and "sym" in d:
                    from .docx_in import SYMBOL
                    buf.append(SYMBOL.get(d["sym"], chr(d["sym"])))
                elif x >= " ":
                    buf.append(x)
            flush()
        for f in fields:
            if f[2]:
                out.append("</a>")
        st = {}
        for k, w in (("before", "margin-top"), ("after", "margin-bottom"), ("left", "margin-left"), ("right", "margin-right"), ("first", "text-indent")):
            if p.get(k):
                st[w] = f"{p[k] / 15:.0f}px"
        if p.get("line") and abs(p["line"] - 240) > 2:
            st["line-height"] = f"{p['line'] / 2.4:.0f}%"
        if p.get("newpage") or self.breaks:
            st["page-break-before"] = "always"
            self.breaks = False
        body = "".join(out)
        body = body.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
        if not body:
            st["font-size"] = f"{base.get('size') or 10:g}pt"
        q = Para(body, st, p.get("jc", ""), head, bool(p.get("rtl")))
        n = p.get("lfo", 0)
        if 0 < n <= len(self.lfo) and body and not head:
            lv = self.lst.get(self.lfo[n - 1], [])
            l = min(p.get("lvl", 0), 8)
            f, begin, _ = lv[min(l, len(lv) - 1)] if lv else (23, 1, b"")
            mk = NFC.get(f, ("ol", "1"))
            if mk:
                q.level, q.mark, q.kind, q.start, q.list_id = l, mk[0], mk[1], begin or 1, n
        return q

    def picture(self, at: int) -> str:
        d = self.data
        if at + 68 > len(d):
            return ""
        n, hdr = struct.unpack_from("<iH", d, at)
        w, h, sx, sy = struct.unpack_from("<hhHH", d, at + 28)
        end = min(len(d), at + max(0, n))
        i = at + hdr
        if struct.unpack_from("<h", d, at + 6)[0] == 0x66 and i < len(d):
            i += 1 + d[i]
        for t, inst, box, a, z in escher.find(d, escher.BLIPS | {0xF007}, i, end):
            if t == 0xF007:
                r = next(iter(escher.records(d, a + 36 + (d[a + 33] if a + 33 < len(d) else 0), z)), None)
                if r is None:
                    continue
                t, inst, box, a, z = r
            got = escher.blip(d, t, inst, a, z)
            if got:
                name = picture_name(self.t.media, *got)
                return f'<img src="media/{name}" width="{w * (sx or 1000) / 15000:.0f}" height="{h * (sy or 1000) / 15000:.0f}" />'
            self.t.miss("a drawing in Windows' own picture format (WMF or EMF)")
            return ""
        return ""

    drawn = None

    def floating(self, cp: int) -> str:
        """A picture that floats over the page: it is put where it is tied to the text."""
        if self.drawn is None:
            self.drawn = {}
            cps, spots = self.plc(40, 26)
            g = self.part(50)
            head = next(iter(escher.records(g, 0)), None)
            store, shapes = [], {}
            if head:
                store = [r for r in escher.find(g, {0xF007}, head[3], head[4])]
                at = head[4] + 1
                while at + 8 < len(g):
                    r = next(iter(escher.records(g, at)))
                    for q in escher.find(g, {0xF004}, r[3], r[4]):
                        parts = {x[0]: x for x in escher.records(g, q[3], q[4])}
                        if 0xF00A in parts and 0xF00B in parts:
                            o = parts[0xF00B]
                            shapes[struct.unpack_from("<I", g, parts[0xF00A][3])[0]] = escher.options(g, o[3], o[4], o[1])
                    at = r[4] + 1
            for c, s in zip(cps, spots):
                i, l, t, r, b = struct.unpack_from("<I4i", s, 0)
                o = shapes.get(i, {})
                n = o.get(0x4104, o.get(0x104, 0))
                self.drawn[c] = (store[n - 1] if 0 < n <= len(store) else None, (r - l) / 15, (b - t) / 15)
            self.drawing = g
        rec, w, h = self.drawn.get(cp, (None, 0, 0))
        if rec is None or w <= 0 or h <= 0:
            self.t.miss("drawn shapes and text boxes")
            return ""
        g, a, z = self.drawing, rec[3], rec[4]
        spot = struct.unpack_from("<I", g, a + 28)[0]
        inside = a + 36 + g[a + 33]
        src, at = (g, inside) if inside + 8 < z else (self.w, spot)
        r = next(iter(escher.records(src, at)), None) if at < len(src) else None
        got = escher.blip(src, r[0], r[1], r[3], r[4]) if r else None
        if not got:
            self.t.miss("a drawing in Windows' own picture format (WMF or EMF)")
            return ""
        return f'<img src="media/{picture_name(self.t.media, *got)}" width="{w:.0f}" height="{h:.0f}" />'

    def read(self) -> Text:
        self.load()
        self.t.title, self.t.author = self.title, self.author
        body, feet, hdd = (max(0, x) for x in self.lengths)
        cps, _ = self.plc(2, 2)
        self.refs = {c: i + 1 for i, c in enumerate(cps[:-1])}
        page = Page()
        self.story(0, min(body, len(self.text)), page)
        b = self.part(3)
        ends = struct.unpack_from(f"<{len(b) // 4}I", b, 0) if b else ()
        if len(self.refs) and len(ends) > 1:
            page.raw("<hr />")
            refs, self.refs = self.refs, {}
            for i in range(min(len(refs), len(ends) - 1)):
                pg = Page()
                a, z = body + ends[i], min(body + ends[i + 1], len(self.text))
                self.story(a, z - 1 if self.text[z - 1:z] == "\r" else z, pg)
                page.para(Para(f"<sup>{i + 1}</sup> " + re.sub(r"</?p[^>]*>|<br />", " ", pg.html()).strip(), {"font-size": "9pt"}))
        b = self.part(11)
        cp = struct.unpack_from(f"<{len(b) // 4}I", b, 0) if b else ()
        for tag, i in (("header", 7), ("footer", 9)):
            if i + 1 < len(cp) and cp[i + 1] > cp[i]:
                x = self.text[body + feet + cp[i]:body + feet + cp[i + 1]]
                x = re.sub("\x13[^\x13\x14\x15]*\\bNUMPAGES\\b[^\x15]*\x15", "{pages}", x)
                x = re.sub("\x13[^\x13\x14\x15]*\\bPAGE\\b[^\x15]*\x15", "{page}", x)
                x = re.sub("\x13[^\x14\x15]*\x14?|\x15", "", x)
                setattr(self.t, tag, re.sub(r"[\x00-\x1f]+", "  ", x).strip()[:300])
        for e in self.plc(6, 12)[1][-1:]:
            a = struct.unpack_from("<i", e, 2)[0]
            if 0 < a < len(self.w) - 2:
                for op, v in sprms(self.w[a + 2:a + 2 + u(self.w[a:a + 2])]):
                    k = {0xB01F: "w_mm", 0xB020: "h_mm", 0xB021: "margin_mm"}.get(op)
                    if k:
                        self.t.page[k] = u(v) / 56.6929
        self.t.html = document(page.html())
        return self.t


def read(path) -> Text:
    try:
        return Reader(path).read()
    except (struct.error, IndexError, UnicodeError, RecursionError) as exc:
        raise FormatError(tr("The file is damaged: {exc}", exc=exc)) from exc
