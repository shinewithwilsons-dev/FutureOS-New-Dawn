# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads PowerPoint 97 to 2003 presentations (.ppt): text with its looks, pictures, simple shapes, backgrounds and notes."""
from __future__ import annotations

import struct

from ..deck import Deck, new_element, new_slide
from . import escher
from .common import FormatError, esc, font_name
from .ole import Ole
from ..i18n import tr

PX = 96 / 576                                   # the file measures in 576ths of an inch
SHAPES = {1: "rect", 2: "round", 3: "ellipse", 4: "diamond", 5: "triangle", 7: "parallelogram", 9: "hexagon", 12: "star", 13: "arrow", 20: "line", 32: "line",
          62: "callout", 61: "callout", 63: "callout", 202: "text", 75: "image", 0: "text"}


class Reader:
    def __init__(self, path) -> None:
        o = Ole(path)
        if not o.has("PowerPoint Document"):
            raise FormatError(tr("This isn't a PowerPoint presentation."))
        self.d = o.read("PowerPoint Document")
        self.pics = o.read("Pictures") if o.has("Pictures") else b""
        self.user = o.read("Current User") if o.has("Current User") else b""
        self.lost: list[str] = []
        self.deck = Deck()
        self.fonts: list[str] = []
        self.blips: list = []
        self.names: dict[int, str | None] = {}

    def miss(self, w: str) -> None:
        if w not in self.lost:
            self.lost.append(w)

    def rec(self, at: int):
        return next(iter(escher.records(self.d, at)), None)

    def directory(self) -> int:
        """Where each part is now. Every save may add an edit at the end; the newest wins."""
        self.where: dict[int, int] = {}
        at = struct.unpack_from("<I", self.user, 16)[0] if len(self.user) >= 20 else 0
        if len(self.user) >= 16 and struct.unpack_from("<I", self.user, 12)[0] == 0xF3D1C4DF:
            raise FormatError(tr("This presentation has a password. Take the password off in PowerPoint, then try again."))
        doc, seen = None, set()
        while at not in seen:
            seen.add(at)
            r = self.rec(at)
            if r is None or r[0] != 0x0FF5:
                break
            _, _, last, where, ref = struct.unpack_from("<IIIII", self.d, r[3])
            doc = ref if doc is None else doc
            p = self.rec(where)
            if p and p[0] == 0x1772:
                i = p[3]
                while i + 4 <= p[4]:
                    v = struct.unpack_from("<I", self.d, i)[0]; i += 4
                    first, n = v & 0xFFFFF, v >> 20
                    for k in range(n):
                        if i + 4 <= p[4]:
                            self.where.setdefault(first + k, struct.unpack_from("<I", self.d, i)[0]); i += 4
            if not last:
                break
            at = last
        if doc is None or doc not in self.where:
            raise FormatError(tr("The file is damaged: its slides can't be found."))
        return self.where[doc]

    def read(self) -> Deck:
        r = self.rec(self.directory())
        if r is None or r[0] != 0x03E8:
            raise FormatError(tr("The file is damaged: its slides can't be found."))
        slides, notes = [], {}
        for t, inst, box, a, z in escher.records(self.d, r[3], r[4]):
            if t == 0x03E9:
                w, h = struct.unpack_from("<ii", self.d, a)
                self.deck.size = (max(100, min(10000, round(w * PX))), max(100, min(10000, round(h * PX))))
            elif t == 0x03F2:
                for f in escher.find(self.d, {0x0FB7}, a, z):
                    self.fonts.append(font_name(self.d[f[3]:f[3] + 64].decode("utf-16-le", "replace").split("\0")[0]))
            elif t == 0x040B:
                for b in escher.find(self.d, {0xF007}, a, z):
                    self.blips.append(struct.unpack_from("<I", self.d, b[3] + 28)[0] if b[4] - b[3] >= 36 else None)
            elif t == 0x0FF0:
                cur = None
                for q, _, _, x, y in escher.records(self.d, a, z):
                    if q == 0x03F3:
                        cur = {"ref": struct.unpack_from("<I", self.d, x)[0], "id": struct.unpack_from("<i", self.d, x + 12)[0], "texts": []}
                        (slides if inst == 0 else notes.setdefault("all", []) if inst == 2 else []).append(cur)
                    elif cur is not None:
                        self.gather(cur["texts"], q, x, y)
        for s in slides:
            self.slide(s)
        for n in notes.get("all", []):
            self.note(n, slides)
        if not self.deck.slides:
            self.deck.slides.append(new_slide("Blank", self.deck.size, self.deck.theme))
        self.deck.lost = self.lost
        return self.deck

    # ---- text ---------------------------------------------------------------------
    def gather(self, texts: list, t: int, a: int, z: int) -> None:
        if t == 0x0F9F:
            texts.append({"kind": struct.unpack_from("<I", self.d, a)[0], "text": "", "style": b""})
        elif t in (0x0FA0, 0x0FA8) and texts:
            texts[-1]["text"] = self.d[a:z].decode("utf-16-le" if t == 0x0FA0 else "latin-1", "replace")
        elif t == 0x0FA1 and texts:
            texts[-1]["style"] = self.d[a:z]

    def runs(self, text: str, b: bytes, scheme: list):
        """Two lists: looks of paragraphs and of letters, each with how many letters it covers."""
        paras, chars, i, n = [], [], 0, len(text) + 1
        u16 = lambda: struct.unpack_from("<H", b, i)[0]
        try:
            left = n
            while left > 0 and i + 10 <= len(b):
                k, lvl, m = struct.unpack_from("<IHI", b, i); i += 10
                p = {"n": k, "lvl": lvl}
                if m & 0xF:
                    v = u16(); i += 2
                    if m & 1:
                        p["bullet"] = bool(v & 1)
                for bit in (0x80, 0x10, 0x40):
                    if m & bit:
                        i += 2
                if m & 0x20:
                    i += 4
                if m & 0x800:
                    p["align"] = {1: "center", 2: "right", 3: "justify"}.get(u16(), "left"); i += 2
                for bit in (0x1000, 0x2000, 0x4000, 0x100, 0x400, 0x8000):
                    if m & bit:
                        i += 2
                if m & 0x100000:
                    i += 2 + 4 * u16()
                if m & 0x10000:
                    i += 2
                if m & 0xE0000:
                    i += 2
                if m & 0x200000:
                    p["rtl"] = u16() == 1; i += 2
                paras.append(p); left -= k
                if not k:
                    break
            left = n
            while left > 0 and i + 8 <= len(b):
                k, m = struct.unpack_from("<II", b, i); i += 8
                c = {"n": k}
                if m & 0xFFFF:
                    v = u16(); i += 2
                    for bit, w in ((1, "b"), (2, "i"), (4, "u")):
                        if m & bit:
                            c[w] = bool(v & bit)
                if m & 0x10000:
                    f = u16(); i += 2
                    c["font"] = self.fonts[f] if f < len(self.fonts) else ""
                for bit in (0x200000, 0x400000, 0x800000):
                    if m & bit:
                        i += 2
                if m & 0x20000:
                    c["size"] = u16(); i += 2
                if m & 0x40000:
                    r, g, bl, x = b[i:i + 4]; i += 4
                    c["color"] = "#%02x%02x%02x" % (r, g, bl) if x == 0xFE else scheme[x] if x < len(scheme) else None
                if m & 0x80000:
                    v = struct.unpack_from("<h", b, i)[0]; i += 2
                    c["va"] = "super" if v > 0 else "sub" if v < 0 else ""
                chars.append(c); left -= k
                if not k:
                    break
        except (struct.error, ValueError):
            pass
        return paras or [{"n": n, "lvl": 0}], chars or [{"n": n}]

    def html(self, t: dict, scheme: list) -> str:
        text = t["text"]
        paras, chars = self.runs(text, t["style"], scheme)
        title = t["kind"] in (0, 6)
        size0 = {0: 36, 6: 44, 1: 24, 5: 24, 7: 20, 8: 18, 4: 18}.get(t["kind"], 18)
        ink = scheme[3 if title else 1] if len(scheme) > 3 else None
        marks = []                               # looks for every letter
        for c in chars:
            marks += [c] * min(c["n"], len(text) + 1 - len(marks))
        marks += [chars[-1]] * (len(text) + 1 - len(marks))
        looks = []
        for p in paras:
            looks += [p] * min(p["n"], len(text) + 1 - len(looks))
        looks += [paras[-1]] * (len(text) + 1 - len(looks))
        out, at = [], 0
        for line in text.split("\r"):
            p = looks[at]
            spans, i = [], 0
            while i < len(line):
                c, k = marks[at + i], i
                while k < len(line) and marks[at + k] is c:
                    k += 1
                st = [f"font-size:{c.get('size') or size0}pt"]
                if c.get("b"):
                    st.append("font-weight:700")
                if c.get("i"):
                    st.append("font-style:italic")
                if c.get("u"):
                    st.append("text-decoration:underline")
                if c.get("color") or ink:
                    st.append(f"color:{c.get('color') or ink}")
                if c.get("font"):
                    st.append(f"font-family:'{c['font']}'")
                if c.get("va"):
                    st.append(f"vertical-align:{c['va']}")
                spans.append(f'<span style="{";".join(st)}">' + esc(line[i:k]).replace("\x0b", "<br />") + "</span>")
                i = k
            bullet = p.get("bullet", t["kind"] in (1, 7, 8)) and line.strip()
            al = p.get("align") or ("center" if t["kind"] in (0, 5, 6) else "left")
            d = ' dir="rtl"' if p.get("rtl") else ""
            body = "".join(spans) or "&nbsp;"
            lv = min(p.get("lvl", 0), 4)
            if bullet:
                out.append("<ul>" * (lv + 1) + f"<li{d}>{body}</li>" + "</ul>" * (lv + 1))
            else:
                out.append(f'<p align="{al}"{d} style="margin:0">{body}</p>')
            at += len(line) + 1
        return "".join(out)

    # ---- slides ---------------------------------------------------------------------
    def media(self, n: int) -> str | None:
        if n not in self.names:
            self.names[n] = None
            at = self.blips[n - 1] if 0 < n <= len(self.blips) else None
            r = next(iter(escher.records(self.pics, at)), None) if at is not None and at < len(self.pics) else None
            got = escher.blip(self.pics, r[0], r[1], r[3], r[4]) if r else None
            if got:
                self.names[n] = self.deck.add_media(*got)
            elif r:
                self.miss("drawings in Windows' own picture format (WMF or EMF)")
        return self.names[n]

    @staticmethod
    def colour(v: int, scheme: list) -> str | None:
        if v >> 24 == 8:
            i = v & 0xFF
            return scheme[i] if i < len(scheme) else None
        return "#%02x%02x%02x" % (v & 255, v >> 8 & 255, v >> 16 & 255) if v >> 24 == 0 else None

    def scheme(self, a: int, z: int) -> list:
        for t, inst, _, x, y in escher.records(self.d, a, z):
            if t == 0x07F0 and inst == 1 and y - x >= 32:
                return ["#%02x%02x%02x" % tuple(self.d[x + 4 * i:x + 4 * i + 3]) for i in range(8)]
        return []

    def box(self, a: int, z: int):
        r = self.rec(a) if a else None
        return r

    def slide(self, s: dict) -> None:
        r = self.rec(self.where.get(s["ref"], len(self.d)))
        if r is None or r[0] != 0x03EE:
            return
        a, z = r[3], r[4]
        out = {"layout": "Blank", "notes": "", "bg": None, "transition": "None", "elements": []}
        scheme, master, follow = self.scheme(a, z), None, 7
        for t, _, _, x, y in escher.records(self.d, a, z):
            if t == 0x03EF and y - x >= 22:
                master, _, follow = struct.unpack_from("<IIH", self.d, x + 12)
        m = self.master(master)
        if (follow & 2 or not scheme) and m:
            scheme = m["scheme"] or scheme
        if m and follow & 1:
            out["elements"] += [dict(e) for e in m["art"]]
        els, bg = self.drawing(a, z, scheme, s["texts"], m["places"] if m else {})
        out["elements"] += els
        out["bg"] = (bg if not follow & 4 else None) or (m["bg"] if m else None) or (scheme[0] if scheme else None)
        self.deck.slides.append(out)
        s["out"] = out

    masters = None

    def master(self, i):
        if self.masters is None:
            self.masters = {}
            r = self.rec(self.directory())
            for t, inst, _, a, z in escher.records(self.d, r[3], r[4]):
                if t == 0x0FF0 and inst == 1:
                    for q, _, _, x, _ in escher.records(self.d, a, z):
                        if q == 0x03F3:
                            ref, = struct.unpack_from("<I", self.d, x)
                            mid, = struct.unpack_from("<I", self.d, x + 12)
                            m = self.rec(self.where.get(ref, len(self.d)))
                            if m and m[0] in (0x03F8, 0x03EE):
                                sch = self.scheme(m[3], m[4])
                                els, bg = self.drawing(m[3], m[4], sch, [], {}, True)
                                self.masters[mid] = {"scheme": sch, "bg": bg, "art": [e for e in els if not e.get("_place")],
                                                     "places": {e["_place"]: (e["x"], e["y"], e["w"], e["h"]) for e in els if e.get("_place")}}
        return self.masters.get(i)

    def drawing(self, a: int, z: int, scheme: list, texts: list, places: dict, master: bool = False):
        els, bg = [], None
        for t, _, _, x, y in escher.records(self.d, a, z):
            if t != 0x040C:
                continue
            for q, _, _, x2, y2 in escher.records(self.d, x, y):
                if q == 0xF002:
                    for k, _, _, x3, y3 in escher.records(self.d, x2, y2):
                        if k == 0xF003:
                            self.group(x3, y3, None, scheme, texts, places, master, els, 0)
                        elif k == 0xF004:
                            bg = self.fill(x3, y3, scheme)
        return els, bg

    def fill(self, a: int, z: int, scheme: list):
        for t, inst, _, x, y in escher.records(self.d, a, z):
            if t == 0xF00B:
                o = escher.options(self.d, x, y, inst)
                if o.get(0x180, 0) in (2, 3):
                    self.miss("picture backgrounds")
                if 0x181 in o:
                    return self.colour(o[0x181], scheme)
        return None

    def group(self, a, z, fit, scheme, texts, places, master, els, deep) -> None:
        first = True
        for t, _, _, x, y in escher.records(self.d, a, z):
            if t == 0xF003 and deep < 20:
                self.group(x, y, fit, scheme, texts, places, master, els, deep + 1)
            elif t == 0xF004:
                if first:
                    first = False
                    if deep:                            # the group's own box: how its inside is scaled
                        rs = {r[0]: r for r in escher.records(self.d, x, y)}
                        if 0xF009 in rs:
                            l, tp, r_, b = struct.unpack_from("<4i", self.d, rs[0xF009][3])
                            o = self.place(rs, fit)
                            if o and r_ > l and b > tp:
                                fit = (l, tp, o[2] / (r_ - l), o[3] / (b - tp), o[0], o[1])
                    continue
                self.shape(x, y, fit, scheme, texts, places, master, els)

    def place(self, rs: dict, fit):
        if 0xF010 in rs:
            _, _, _, x, y = rs[0xF010]
            t, l, r, b = struct.unpack_from("<4h", self.d, x) if y - x < 16 else struct.unpack_from("<4i", self.d, x)
            return l * PX, t * PX, (r - l) * PX, (b - t) * PX
        if 0xF00F in rs:
            l, t, r, b = struct.unpack_from("<4i", self.d, rs[0xF00F][3])
            if fit:
                return fit[4] + (l - fit[0]) * fit[2], fit[5] + (t - fit[1]) * fit[3], (r - l) * fit[2], (b - t) * fit[3]
            return l * PX, t * PX, (r - l) * PX, (b - t) * PX
        return None

    def shape(self, a, z, fit, scheme, texts, places, master, els) -> None:
        rs = {r[0]: r for r in escher.records(self.d, a, z)}
        if 0xF00A not in rs:
            return
        kind = rs[0xF00A][1]
        flags = struct.unpack_from("<I", self.d, rs[0xF00A][3] + 4)[0]
        if flags & 8:                                   # deleted
            return
        o = escher.options(self.d, rs[0xF00B][3], rs[0xF00B][4], rs[0xF00B][1]) if 0xF00B in rs else {}
        ph = None
        if 0xF011 in rs:
            for t, _, _, x, y in escher.records(self.d, rs[0xF011][3], rs[0xF011][4]):
                if t == 0x0BC3 and y - x >= 5:
                    ph = self.d[x + 4]
        t = None
        if 0xF00D in rs:
            mine: list = []
            for q, _, _, x, y in escher.records(self.d, rs[0xF00D][3], rs[0xF00D][4]):
                if q == 0x0F9E:
                    i = struct.unpack_from("<i", self.d, x)[0]
                    t = texts[i] if 0 <= i < len(texts) else None
                else:
                    self.gather(mine, q, x, y)
            t = mine[0] if mine else t
        group = {1: "title", 3: "title", 13: "title", 15: "title", 2: "body", 4: "body", 5: "body", 14: "body", 16: "body", 6: "body", 0x11: "body", 0x12: "body"}.get(ph, "")
        box = self.place(rs, fit) or places.get(group)
        if box is None:
            return
        x, y, w, h = box
        kw = {}
        rot = struct.unpack("<i", struct.pack("<I", o.get(4, 0)))[0] / 65536
        if rot:
            kw["rot"] = round(rot, 1)
            if 45 <= abs(rot) % 180 < 135:
                x, y, w, h = x + w / 2 - h / 2, y + h / 2 - w / 2, h, w
        if master and ph is not None:
            els.append(new_element("text", x, y, w, h, _place=group or f"other{ph}"))
            return
        pib = o.get(0x4104, o.get(0x104, 0))
        pic = self.media(pib & 0xFFFF) if pib else None
        if pic:
            els.append(new_element("image", x, y, w, h, media=pic, **kw))
            return
        what = SHAPES.get(kind)
        if kind == 2 and o.get(0x147, 3600) < 400:        # round corners too small to see
            what = "rect"
        if what is None:
            what = "rect"
            if not (t and t["text"].strip()):
                self.miss("some special shapes (shown as boxes)")
        if what == "image":
            return
        filled = o.get(0x1BF, 0x100010 if what not in ("text", "line") else 0)
        lined = o.get(0x1FF, 0x80008 if what != "text" else 0)
        if what != "line" and filled & 0x10 and (0x181 in o or what != "text"):
            kw["fill"] = self.colour(o.get(0x181, 0x08000004), scheme)
        if lined & 8:
            kw["line"] = self.colour(o.get(0x1C0, 0x08000001), scheme) or "#000000"
            kw["line_w"] = max(1, round(o.get(0x1CB, 9525) / 9525))
        if what == "line":
            kw.setdefault("line", "#404040")
            if flags & 0x40:
                x, w = x + w, -w
            if flags & 0x80:
                y, h = y + h, -h
            for k, w2 in ((0x1D0, "arrow_start"), (0x1D1, "arrow_end")):
                if o.get(k):
                    kw[w2] = True
        words = bool(t and t["text"].strip())
        if words:
            kw["html"] = self.html(t, scheme)
            if t["kind"] in (0, 6):
                kw["role"] = "title"
        elif what == "text":
            return
        els.append(new_element(what, x, y, w, h, **kw))

    def note(self, n: dict, slides: list) -> None:
        r = self.rec(self.where.get(n["ref"], len(self.d)))
        if r is None or r[0] != 0x03F0:
            return
        owner = None
        for t, _, _, x, y in escher.records(self.d, r[3], r[4]):
            if t == 0x03F1:
                owner = struct.unpack_from("<i", self.d, x)[0]
        said = []
        texts: list = list(n["texts"])
        for q in escher.find(self.d, {0x0F9F, 0x0FA0, 0x0FA8}, r[3], r[4]):
            self.gather(texts, q[0], q[3], q[4])
        words = lambda kinds: [t["text"].replace("\r", "\n").replace("\x0b", "\n").strip() for t in texts if t["kind"] in kinds]
        said = [x for x in words((2,)) if x] or [x for x in words((4,)) if x not in ("", "*")]       # * stands for a number or a date
        for s in slides:
            if s["id"] == owner and "out" in s:
                s["out"]["notes"] = "\n".join(x for x in said if x)


def read(path) -> Deck:
    try:
        return Reader(path).read()
    except (struct.error, IndexError, UnicodeError, RecursionError) as exc:
        raise FormatError(tr("The file is damaged: {exc}", exc=exc)) from exc
