# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads Excel 97 to 2003 workbooks (.xls): values, formulas, looks, column widths and frozen rows."""
from __future__ import annotations

import re
import struct

from .. import formula as F
from ..workbook import Cell, Sheet, Workbook
from .common import FormatError
from .ole import Ole
from ..i18n import tr

NAMES = {0: "COUNT", 1: "IF", 2: "ISNA", 3: "ISERROR", 4: "SUM", 5: "AVERAGE", 6: "MIN", 7: "MAX", 8: "ROW", 9: "COLUMN", 10: "NA", 11: "NPV", 12: "STDEV", 13: "DOLLAR",
         14: "FIXED", 15: "SIN", 16: "COS", 17: "TAN", 18: "ATAN", 19: "PI", 20: "SQRT", 21: "EXP", 22: "LN", 23: "LOG10", 24: "ABS", 25: "INT", 26: "SIGN", 27: "ROUND",
         28: "LOOKUP", 29: "INDEX", 30: "REPT", 31: "MID", 32: "LEN", 33: "VALUE", 34: "TRUE", 35: "FALSE", 36: "AND", 37: "OR", 38: "NOT", 39: "MOD", 46: "VAR", 48: "TEXT",
         56: "PV", 57: "FV", 58: "NPER", 59: "PMT", 60: "RATE", 61: "MIRR", 62: "IRR", 63: "RAND", 64: "MATCH", 65: "DATE", 66: "TIME", 67: "DAY", 68: "MONTH", 69: "YEAR",
         70: "WEEKDAY", 71: "HOUR", 72: "MINUTE", 73: "SECOND", 74: "NOW", 76: "ROWS", 77: "COLUMNS", 78: "OFFSET", 82: "SEARCH", 97: "ATAN2", 98: "ASIN", 99: "ACOS",
         100: "CHOOSE", 101: "HLOOKUP", 102: "VLOOKUP", 109: "LOG", 111: "CHAR", 112: "LOWER", 113: "UPPER", 114: "PROPER", 115: "LEFT", 116: "RIGHT", 117: "EXACT",
         118: "TRIM", 119: "REPLACE", 120: "SUBSTITUTE", 121: "CODE", 124: "FIND", 126: "ISERR", 127: "ISTEXT", 128: "ISNUMBER", 129: "ISBLANK", 130: "T", 131: "N",
         140: "DATEVALUE", 142: "SLN", 148: "INDIRECT", 162: "CLEAN", 167: "IPMT", 168: "PPMT", 169: "COUNTA", 183: "PRODUCT", 184: "FACT", 190: "ISNONTEXT", 193: "STDEVP",
         194: "VARP", 197: "TRUNC", 198: "ISLOGICAL", 212: "ROUNDUP", 213: "ROUNDDOWN", 216: "RANK", 219: "ADDRESS", 220: "DAYS360", 221: "TODAY", 227: "MEDIAN",
         228: "SUMPRODUCT", 229: "SINH", 230: "COSH", 231: "TANH", 247: "DB", 269: "AVEDEV", 276: "COMBIN", 279: "EVEN", 285: "FLOOR", 288: "CEILING", 298: "ODD",
         299: "PERMUT", 307: "CORREL", 319: "GEOMEAN", 320: "HARMEAN", 321: "SUMSQ", 325: "LARGE", 326: "SMALL", 327: "QUARTILE", 328: "PERCENTILE", 330: "MODE",
         336: "CONCATENATE", 337: "POWER", 342: "RADIANS", 343: "DEGREES", 344: "SUBTOTAL", 345: "SUMIF", 346: "COUNTIF", 347: "COUNTBLANK"}
ARGS = {2: 1, 3: 1, 10: 0, 15: 1, 16: 1, 17: 1, 18: 1, 19: 0, 20: 1, 21: 1, 22: 1, 23: 1, 24: 1, 25: 1, 26: 1, 27: 2, 30: 2, 31: 3, 32: 1, 33: 1, 34: 0, 35: 0, 38: 1, 39: 2, 48: 2,
        61: 3, 63: 0, 65: 3, 66: 3, 67: 1, 68: 1, 69: 1, 71: 1, 72: 1, 73: 1, 74: 0, 76: 1, 77: 1, 97: 2, 98: 1, 99: 1, 111: 1, 112: 1, 113: 1, 114: 1, 117: 2, 118: 1, 119: 4, 121: 1,
        126: 1, 127: 1, 128: 1, 129: 1, 130: 1, 131: 1, 140: 1, 142: 3, 162: 1, 184: 1, 190: 1, 198: 1, 212: 2, 213: 2, 221: 0, 229: 1, 230: 1, 231: 1, 276: 2, 279: 1,
        285: 2, 288: 2, 298: 1, 299: 2, 307: 2, 325: 2, 326: 2, 327: 2, 328: 2, 337: 2, 342: 1, 343: 1, 346: 2, 347: 1}
OPS = {3: "+", 4: "-", 5: "*", 6: "/", 7: "^", 8: "&", 9: "<", 10: "<=", 11: "=", 12: ">=", 13: ">", 14: "<>"}
RANK = {"^": 6, "*": 5, "/": 5, "+": 4, "-": 4, "&": 3, "<": 2, "<=": 2, "=": 2, ">=": 2, ">": 2, "<>": 2}
ERR = {0: "#NULL!", 7: "#DIV/0!", 15: "#VALUE!", 23: "#REF!", 29: "#NAME?", 36: "#NUM!", 42: "#N/A"}
PALETTE = ["000000", "ffffff", "ff0000", "00ff00", "0000ff", "ffff00", "ff00ff", "00ffff"] * 2 + (
    "800000 008000 000080 808000 800080 008080 c0c0c0 808080 9999ff 993366 ffffcc ccffff 660066 ff8080 0066cc ccccff 000080 ff00ff ffff00 00ffff 800080 800000 008080 0000ff "
    "00ccff ccffff ccffcc ffff99 99ccff ff99cc cc99ff ffcc99 3366ff 33cccc 99cc00 ffcc00 ff9900 ff6600 666699 969696 003366 339966 003300 333300 993300 993366 333399 333333").split()


class Unknown(Exception):
    pass


def short(b: bytes, at: int, wide_count: bool) -> tuple[str, int]:
    """A short string: its length, one flag byte, the letters."""
    n = struct.unpack_from("<H", b, at)[0] if wide_count else b[at]
    at += 2 if wide_count else 1
    fl = b[at]
    at += 1
    rich = ext = 0
    if fl & 8:
        rich = struct.unpack_from("<H", b, at)[0]; at += 2
    if fl & 4:
        ext = struct.unpack_from("<I", b, at)[0]; at += 4
    if fl & 1:
        s, at = b[at:at + 2 * n].decode("utf-16-le", "replace"), at + 2 * n
    else:
        s, at = b[at:at + n].decode("latin-1"), at + n
    return s, at + 4 * rich + ext


def rk(v: int) -> float:
    x = float(struct.unpack("<i", struct.pack("<I", v))[0] >> 2) if v & 2 else struct.unpack("<d", b"\0\0\0\0" + struct.pack("<I", v & 0xFFFFFFFC))[0]
    return x / 100 if v & 1 else x


class Reader:
    def __init__(self, path) -> None:
        o = Ole(path)
        name = next((n for n in ("Workbook", "Book") if o.has(n)), None)
        if name is None:
            raise FormatError(tr("This isn't an Excel workbook."))
        self.b = o.read(name)
        self.fonts, self.formats, self.xf, self.sst, self.names, self.tabs = [], {}, [], [], [], []
        self.books, self.ext = [], []
        self.pal = list(PALETTE)
        self.kept = 0
        self.lost: list[str] = []

    def records(self, at: int):
        b, n = self.b, len(self.b)
        while at + 4 <= n:
            t, z = struct.unpack_from("<HH", b, at)
            yield t, b[at + 4:at + 4 + z], at
            at += 4 + z

    # ---- what the whole workbook shares ----------------------------------------
    def shared(self) -> None:
        first = True
        texts = None
        for t, d, _ in self.records(0):
            if first:
                if t & 0xFF != 9 or len(d) < 4 or struct.unpack_from("<H", d)[0] != 0x600:
                    raise FormatError(tr("This workbook was made by Excel 95 or older. Future Sheets can't open those yet."))
                first = False
            if texts is not None:
                if t == 0x3C:
                    texts.append(d)
                    continue
                self.strings(texts)
                texts = None
            if t == 0x2F:
                raise FormatError(tr("This workbook has a password. Take the password off in Excel, then try again."))
            elif t == 0x0A:
                break
            elif t == 0x85:
                self.tabs.append((struct.unpack_from("<I", d)[0], d[5] & 15, short(d, 6, False)[0]))
            elif t == 0x31:
                h, fl, ci, w, _, u = struct.unpack_from("<HHHHHB", d)
                self.fonts.append({"bold": w >= 600, "italic": bool(fl & 2), "underline": bool(u), "ci": ci, "size": h / 20})
            elif t == 0x41E:
                self.formats[struct.unpack_from("<H", d)[0]] = short(d, 2, True)[0]
            elif t == 0xE0 and len(d) >= 20:
                f, n = struct.unpack_from("<HH", d)
                self.xf.append({"font": f, "num": n, "align": {1: "left", 2: "center", 3: "right"}.get(d[6] & 7), "solid": struct.unpack_from("<I", d, 14)[0] >> 26 == 1,
                                "bg": struct.unpack_from("<H", d, 18)[0] & 0x7F})
            elif t == 0x92:
                for i in range(min(56, struct.unpack_from("<H", d)[0], (len(d) - 2) // 4)):
                    self.pal[8 + i] = d[2 + 4 * i:5 + 4 * i].hex()
            elif t == 0x22:
                self.shift = 1462 if d[:2] == b"\1\0" else 0
            elif t == 0xFC:
                texts = [d]
            elif t == 0x1AE:
                self.books.append(d[2:4] == b"\x01\x04")
            elif t == 0x17:
                self.ext = [struct.unpack_from("<Hhh", d, 2 + 6 * i) for i in range(struct.unpack_from("<H", d)[0]) if 8 + 6 * i <= len(d)]
            elif t == 0x18:
                n = d[3]
                try:
                    s = d[15:15 + 2 * n].decode("utf-16-le") if d[14] & 1 else d[15:15 + n].decode("latin-1")
                    z = struct.unpack_from("<H", d, 4)[0]
                    a = 15 + n * (2 if d[14] & 1 else 1)
                    self.names.append((s, d[a:a + z]))
                except (UnicodeError, IndexError, struct.error):
                    self.names.append(("", b""))

    shift = 0

    def strings(self, parts: list[bytes]) -> None:
        """The table of texts. One text may run on into the next record, where its letters can change width."""
        n = struct.unpack_from("<I", parts[0], 4)[0]
        k, at = 0, 8

        def more():
            nonlocal k, at
            while at >= len(parts[k]):
                at -= len(parts[k])
                k += 1
                if k >= len(parts):
                    raise IndexError

        def take(m):
            nonlocal at
            out = b""
            while m:
                more()
                c = parts[k][at:at + m]
                out += c; at += len(c); m -= len(c)
            return out
        try:
            for _ in range(n):
                left, = struct.unpack("<H", take(2))
                fl = take(1)[0]
                rich = struct.unpack("<H", take(2))[0] if fl & 8 else 0
                ext = struct.unpack("<I", take(4))[0] if fl & 4 else 0
                wide, s = fl & 1, []
                while left:
                    if at >= len(parts[k]):
                        k += 1; at = 0
                        wide = parts[k][0] & 1; at = 1
                    m = min(left, (len(parts[k]) - at) // (2 if wide else 1))
                    raw = parts[k][at:at + m * (2 if wide else 1)]
                    s.append(raw.decode("utf-16-le", "replace") if wide else raw.decode("latin-1"))
                    at += len(raw); left -= m
                    if not m and left:
                        at = len(parts[k])
                self.sst.append("".join(s))
                take(4 * rich + ext)
        except (IndexError, struct.error):
            self.sst += [""] * (n - len(self.sst) if n < 5_000_000 else 0)

    def style(self, i: int) -> dict:
        if i >= len(self.xf):
            return {}
        x, st = self.xf[i], {}
        k = x["font"] - (1 if x["font"] > 4 else 0)
        if k < len(self.fonts):
            f = self.fonts[k]
            st.update({n: True for n in ("bold", "italic", "underline") if f[n]})
            if 8 <= f["ci"] < 64 and self.pal[f["ci"]] != "000000":
                st["fg"] = "#" + self.pal[f["ci"]]
        if x["align"]:
            st["align"] = x["align"]
        if x["solid"] and 8 <= x["bg"] < 64:
            st["bg"] = "#" + self.pal[x["bg"]]
        st.update(number_look(x["num"], self.formats.get(x["num"], "")))
        return st

    # ---- formulas -----------------------------------------------------------------
    def ref(self, r: int, c: int, base) -> str:
        if base:                                    # a shared formula: counted from the cell it is in
            if c & 0x8000:
                r = (base[0] + r) & 0xFFFF
            if c & 0x4000:
                c = (c & 0xC000) | ((base[1] + (c & 0xFF)) & 0xFF)
        return ("" if c & 0x4000 else "$") + F.num_to_col(c & 0xFF) + ("" if c & 0x8000 else "$") + str(r + 1)

    def sheet(self, i: int) -> str:
        if i >= len(self.ext):
            raise Unknown
        b, a, z = self.ext[i]
        if a != z or not 0 <= a < len(self.tabs) or not (b < len(self.books) and self.books[b]):
            raise Unknown
        n = self.tabs[a][2]
        return (n if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n) else "'" + n.replace("'", "''") + "'") + "!"

    def formula(self, d: bytes, base=None, deep: int = 0) -> str:
        st: list[tuple[str, int]] = []
        i = 0
        if deep > 8:
            raise Unknown
        while i < len(d):
            p = d[i]; i += 1
            q = p if p < 0x20 else (p & 0x1F) | 0x20
            if p in OPS:
                (b, rb), (a, ra) = st.pop(), st.pop()
                o = OPS[p]; r = RANK[o]
                st.append(((f"({a})" if ra < r else a) + o + (f"({b})" if rb <= r else b), r))
            elif p in (0x12, 0x13):
                a, r = st.pop()
                st.append((("+" if p == 0x12 else "-") + (f"({a})" if r < 7 else a), 6))
            elif p == 0x14:
                a, r = st.pop()
                st.append(((f"({a})" if r < 7 else a) + "%", 7))
            elif p == 0x15:
                st.append((f"({st.pop()[0]})", 9))
            elif p == 0x16:
                st.append(("", 9))
            elif p == 0x17:
                s, i = short(d, i, False)
                st.append(('"' + s.replace('"', '""') + '"', 9))
            elif p == 0x19:
                a = d[i]
                w = struct.unpack_from("<H", d, i + 1)[0]
                i += 3
                if a & 0x04:
                    i += 2 * (w + 1)
                elif a & 0x10:
                    st.append((f"SUM({st.pop()[0]})", 9))
            elif p == 0x1C:
                st.append((ERR.get(d[i], "#N/A"), 9)); i += 1
            elif p == 0x1D:
                st.append(("TRUE" if d[i] else "FALSE", 9)); i += 1
            elif p == 0x1E:
                st.append((str(struct.unpack_from("<H", d, i)[0]), 9)); i += 2
            elif p == 0x1F:
                st.append((F.fmt_general(struct.unpack_from("<d", d, i)[0]), 9)); i += 8
            elif q in (0x24, 0x2C):
                r, c = struct.unpack_from("<HH", d, i); i += 4
                st.append((self.ref(r, c, base if q == 0x2C else None), 9))
            elif q in (0x25, 0x2D):
                r, r2, c, c2 = struct.unpack_from("<HHHH", d, i); i += 8
                b = base if q == 0x2D else None
                st.append((self.ref(r, c, b) + ":" + self.ref(r2, c2, b), 9))
            elif q == 0x3A:
                x, r, c = struct.unpack_from("<HHH", d, i); i += 6
                st.append((self.sheet(x) + self.ref(r, c, None), 9))
            elif q == 0x3B:
                x, r, r2, c, c2 = struct.unpack_from("<HHHHH", d, i); i += 10
                st.append((self.sheet(x) + self.ref(r, c, None) + ":" + self.ref(r2, c2, None), 9))
            elif q == 0x23:
                n = struct.unpack_from("<H", d, i)[0]; i += 4
                if not 0 < n <= len(self.names):
                    raise Unknown
                st.append((self.formula(self.names[n - 1][1], None, deep + 1), 9))
            elif q in (0x21, 0x22):
                if q == 0x21:
                    f = struct.unpack_from("<H", d, i)[0]; i += 2
                    n = ARGS.get(f)
                else:
                    n, f = d[i] & 0x7F, struct.unpack_from("<H", d, i + 1)[0] & 0x7FFF; i += 3
                if f not in NAMES or n is None or n > len(st):
                    raise Unknown
                a = [x for x, _ in st[len(st) - n:]]
                del st[len(st) - n:]
                st.append((f"{NAMES[f]}({','.join(a)})", 9))
            else:
                raise Unknown
        if len(st) != 1:
            raise Unknown
        return st[0][0]

    # ---- one sheet ------------------------------------------------------------------
    def one(self, at: int, name: str, checks: list, si: int) -> Sheet:
        s = Sheet(name)
        wait = None
        shared: dict = {}
        frozen = False
        depth = 0

        def put(r, c, raw, x):
            if raw != "" or self.style(x).get("bg"):
                st = self.style(x)
                s.cells[(r, c)] = Cell(raw, st)
        for t, d, _ in self.records(at):
            if t & 0xFF == 9 and t >= 9 and t in (0x809,):
                depth += 1
                continue
            if t == 0x0A:
                depth -= 1
                if depth <= 0:
                    break
                continue
            if depth > 1:
                continue                                    # a chart inside the sheet
            if t == 0xFD:
                r, c, x, i = struct.unpack_from("<HHHI", d)
                put(r, c, keep_text(self.sst[i]) if i < len(self.sst) else "", x)
            elif t in (0x204, 0xD6):
                r, c, x = struct.unpack_from("<HHH", d)
                put(r, c, keep_text(short(d, 6, True)[0]), x)
            elif t == 0x203:
                r, c, x, v = struct.unpack_from("<HHHd", d)
                put(r, c, self.number(v, x), x)
            elif t == 0x27E:
                r, c, x, v = struct.unpack_from("<HHHI", d)
                put(r, c, self.number(rk(v), x), x)
            elif t == 0xBD:
                r, c = struct.unpack_from("<HH", d)
                for i in range((len(d) - 6) // 6):
                    x, v = struct.unpack_from("<HI", d, 4 + 6 * i)
                    put(r, c + i, self.number(rk(v), x), x)
            elif t == 0x201:
                r, c, x = struct.unpack_from("<HHH", d)
                put(r, c, "", x)
            elif t == 0xBE:
                r, c = struct.unpack_from("<HH", d)
                for i in range((len(d) - 6) // 2):
                    put(r, c + i, "", struct.unpack_from("<H", d, 4 + 2 * i)[0])
            elif t == 0x205:
                r, c, x = struct.unpack_from("<HHH", d)
                put(r, c, ERR.get(d[6], "#N/A") if d[7] else ("TRUE" if d[6] else "FALSE"), x)
            elif t == 0x4BC:
                r1, r2, c1, c2 = struct.unpack_from("<HHBB", d)
                n = struct.unpack_from("<H", d, 8)[0]
                shared[(r1, r2, c1, c2)] = d[10:10 + n]
            elif t in (0x06, 0x406):
                r, c, x = struct.unpack_from("<HHH", d)
                n = struct.unpack_from("<H", d, 20)[0]
                if d[12:14] == b"\xff\xff":
                    v = {0: None, 1: "TRUE" if d[8] else "FALSE", 2: ERR.get(d[8], "#N/A"), 3: ""}.get(d[6], "")
                else:
                    v = struct.unpack_from("<d", d, 6)[0]
                wait = (r, c)
                checks.append([si, r, c, v, d[22:22 + n], x])
            elif t == 0x207 and wait:
                checks[-1][3] = short(d, 0, True)[0]
            elif t == 0x7D:
                a, z, w = struct.unpack_from("<HHH", d)
                for c in range(a, min(z, 255) + 1 if z - a < 60 else a):
                    s.col_widths[c] = max(12, round(w / 256 * 7 + 5))
            elif t == 0x23E:
                frozen = bool(struct.unpack_from("<H", d)[0] & 8)
            elif t == 0x41 and frozen:
                s.freeze_rows = struct.unpack_from("<HH", d)[1]
            elif t in (0xEC, 0x5D):
                self.miss("charts, pictures and drawn shapes on the sheets")
            elif t == 0xE5:
                self.miss("joined cells (their text is in the first cell)")
            elif t == 0x1C:
                self.miss("cell comments")
        for row in checks:
            if row[0] == si and row[4][:1] == b"\x01":
                r, c = row[1:3]
                row.append(next((b for (a, z, l, h), b in shared.items() if a <= r <= z and l <= c <= h), None))
        return s

    def miss(self, w: str) -> None:
        if w not in self.lost:
            self.lost.append(w)

    def number(self, v: float, x: int) -> str:
        if self.shift and self.style(x).get("fmt") == "date":
            v += self.shift
        return F.fmt_general(v) if abs(v) < 1e15 and F.fmt_general(v) and abs(float(repr(v)) - v) == 0 and _same(F.fmt_general(v), v) else repr(v)

    def read(self) -> Workbook:
        self.shared()
        wb = Workbook()
        wb.sheets = []
        checks: list = []
        where = {}
        for i, (at, kind, name) in enumerate(self.tabs):
            if kind:
                self.miss("chart sheets and macro sheets")
                continue
            where[i] = len(wb.sheets)
            wb.sheets.append(self.one(at, name, checks, len(wb.sheets)))
        if not wb.sheets:
            wb.sheets.append(Sheet("Sheet1"))
        plan = []
        for row in checks:
            si, r, c, v, code, x = row[:6]
            base = None
            if len(row) > 6:
                code, base = row[6], (r, c)
            text = ""
            try:
                if code is not None:
                    text = "=" + self.formula(code, base)
            except (Unknown, IndexError, struct.error, F.FormulaError):
                pass
            plan.append((si, r, c, self.number(v, x) if isinstance(v, float) else keep_text(v or "") if isinstance(v, str) and v not in ("TRUE", "FALSE") and not v.startswith("#") else v or "", v, text))
            wb.sheets[si].cells[(r, c)] = Cell(text or plan[-1][3], self.style(x))
        settle(wb, plan, self.miss)
        wb.lost = self.lost
        return wb


def _same(text: str, v: float) -> bool:
    try:
        return float(text) == v
    except ValueError:
        return False


def keep_text(s: str) -> str:
    """Text that looks like a number or a formula stays text."""
    from ..workbook import parse_literal
    if s and (s[0] in "='" or not isinstance(parse_literal(s), str)):
        return "'" + s
    return s


def settle(wb: Workbook, plan, miss) -> None:
    """plan: (sheet, row, column, last result as typed text, last result, formula). A formula Future Sheets can't work out,
    or works out differently, is replaced by the last result, so nobody is shown a wrong number."""
    volatile = re.compile(r"\b(NOW|TODAY|RAND|RANDBETWEEN)\(", re.I)
    changed = True
    rounds = 0
    left = [p for p in plan if p[5]]
    if any(not p[5] for p in plan):
        miss("some formulas (their last results are kept as plain values)")
    while changed and rounds < 4:
        changed, rounds = False, rounds + 1
        wb.changed()
        keep = []
        for si, r, c, raw, v, text in left:
            got = wb.value(si, r, c)
            if volatile.search(text):
                ok = not (isinstance(got, str) and got.startswith("#"))
            elif isinstance(v, float):
                ok = isinstance(got, (int, float)) and abs(got - v) <= max(1e-9, abs(v) * 1e-9)
            elif v is None or v == "":
                ok = got in ("", None)
            elif v in ("TRUE", "FALSE"):
                ok = got is (v == "TRUE") or got == v
            else:
                ok = got == v
            if ok:
                keep.append((si, r, c, raw, v, text))
            else:
                wb.sheets[si].cells[(r, c)].raw = raw
                miss("some formulas (their last results are kept as plain values)")
                changed = True
        left = keep
    wb.changed()


def number_kind(i: int, f: str) -> tuple[str | None, int | None]:
    f = f or {1: "0", 2: "0.00", 3: "#,##0", 4: "#,##0.00", 9: "0%", 10: "0.00%", 14: "d/m/yy", 15: "d-mmm-yy", 16: "d-mmm", 17: "mmm-yy", 22: "d/m/yy h:mm",
              5: "£#,##0", 6: "£#,##0", 7: "£#,##0.00", 8: "£#,##0.00", 37: "#,##0", 38: "#,##0", 39: "#,##0.00", 40: "#,##0.00", 41: "#,##0", 42: "£#,##0", 43: "#,##0.00", 44: "£#,##0.00"}.get(i, "")
    f = f.split(";")[0]
    bare = re.sub(r'"[^"]*"|\\.|_.|\*.', "", f)
    m = re.search(r"\.([0#?]+)", bare)
    n = len(m[1]) if m else 0
    if "%" in bare:
        return "percent", n
    if re.search(r"[£$€]", re.sub(r"\[\$-[^\]]*\]", "", f)):
        return "currency", n
    bare = re.sub(r"\[[^\]]*\]", "", bare)
    if re.search(r"[dy]", bare, re.I) and "general" not in bare.lower():
        return "date", None
    if "," in bare or m:
        return "number", n
    return None, None


def number_look(i: int, f: str) -> dict:
    """The same as style settings, with the money sign when it isn't a pound."""
    kind, places = number_kind(i, f)
    st = {"fmt": kind} if kind else {}
    if places is not None and kind and kind != "date":
        st["decimals"] = places
    m = re.search(r"[£$€]", re.sub(r"\[\$-[^\]]*\]", "", re.sub(r"\[\$([^\]-]+)[^\]]*\]", r"\1", f)))
    if kind == "currency" and m and m[0] != "£":
        st["sym"] = m[0]
    return st


def read(path) -> Workbook:
    try:
        return Reader(path).read()
    except (struct.error, IndexError, UnicodeError, RecursionError) as exc:
        raise FormatError(tr("The file is damaged: {exc}", exc=exc)) from exc
