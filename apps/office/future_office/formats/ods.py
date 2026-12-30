# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Reads and writes OpenDocument spreadsheets (.ods)."""
from __future__ import annotations

import datetime as _dt
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from .. import formula as F
from ..workbook import Cell, Sheet, Workbook, format_value, parse_literal
from .common import FormatError
from .odf import Odf, px
from .xls_in import keep_text, settle
from ..i18n import tr

MOST_ROWS, MOST_COLS = 1_048_576, 16_384
DAY0 = _dt.datetime(1899, 12, 30)


def from_odf(f: str) -> str | None:
    """of:=SUM([.A1:.B2];1) becomes =SUM(A1:B2,1). None when it holds something Future Sheets has no word for."""
    f = re.sub(r"^(of|oooc|msoxl):", "", f)
    if not f.startswith("="):
        return None
    out, i = ["="], 1

    def ref(m):
        def part(p, first):
            s, _, a = p.rpartition(".")
            s = s.lstrip("$").strip("'").replace("''", "'")
            if not re.fullmatch(r"\$?[A-Za-z]{1,3}\$?\d+", a):
                raise ValueError
            if s and first:
                return (s if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s) else "'" + s.replace("'", "''") + "'") + "!" + a
            return a
        a, _, b = m.partition(":")
        return part(a, True) + (":" + part(b, False) if b else "")
    while i < len(f):
        c = f[i]
        if c == '"':
            m = re.compile(r'"(?:[^"]|"")*"').match(f, i)
            if not m:
                return None
            out.append(m.group()); i = m.end()
        elif c == "[":
            z = f.find("]", i)
            if z < 0:
                return None
            try:
                out.append(ref(f[i + 1:z]))
            except ValueError:
                return None
            i = z + 1
        else:
            if c in "{}|~":
                return None
            out.append("," if c == ";" else c); i += 1
    return re.sub(r"\bCOM\.MICROSOFT\.|\bLEGACY\.", "", "".join(out))


def to_odf(f: str) -> str:
    out, i = [], 1
    while i < len(f):
        m = F.TOKEN.match(f, i)
        if not m:
            return ""
        t, k = m.group(), m.lastgroup
        if k in ("ref", "sheetref"):
            s = ""
            if k == "sheetref":
                s, _, t = t.rpartition("!")
                s = "$" + s
            t = "[" + ":".join((s if n == 0 else "") + "." + p for n, p in enumerate(t.split(":"))) + "]"
        elif t == ",":
            t = ";"
        out.append(t); i = m.end()
    return "of:=" + "".join(out)


class Reader(Odf):
    def kind(self, style) -> dict:
        """fmt and decimals from the number style."""
        n = self.info("table-cell", style, "data")
        e = self.numbers.get(n)
        if e is None:
            return {}
        k = {"number:number-style": "number", "number:currency-style": "currency", "number:percentage-style": "percent", "number:date-style": "date"}.get(e.tag)
        x = e.find("number:number")
        d = {}
        if k == "number" and (x is None or x.get("number:decimal-places") in (None,) and x.get("number:grouping") != "true"):
            return {}
        if k:
            d["fmt"] = k
            sym = "".join(e.find("number:currency-symbol").itertext()).strip() if k == "currency" and e.find("number:currency-symbol") is not None else ""
            if sym and sym not in ("£", "GBP"):
                d["sym"] = {"USD": "$", "EUR": "€"}.get(sym, sym)[:4]
            if x is not None and k != "date" and (x.get("number:decimal-places") or "").isdigit():
                d["decimals"] = int(x.get("number:decimal-places"))
        return d

    def read(self) -> Workbook:
        body = self.part("spreadsheet")
        if body is None:
            raise FormatError(tr("The file is damaged: it has no sheets."))
        lost: list[str] = []
        self.lost = lambda w: None if w in lost else lost.append(w)
        self.numbers = {}
        for root in (self.stylesx, self.content):
            for e in root.iter() if root is not None else ():
                if isinstance(e.tag, str) and e.tag.startswith("number:") and e.tag.endswith("-style"):
                    # a style with conditions points at the real one through a map
                    self.numbers[e.get("style:name")] = e
        wb = Workbook()
        wb.sheets, plan, looks = [], [], {}

        def look(name):
            if name not in looks:
                p, st = self.look("table-cell", name), {}
                if p.get("fo:font-weight") == "bold":
                    st["bold"] = True
                if p.get("fo:font-style") == "italic":
                    st["italic"] = True
                if p.get("style:text-underline-style", "none") != "none":
                    st["underline"] = True
                for a, b in (("fo:color", "fg"), ("fo:background-color", "bg")):
                    v = p.get(a, "").lower()
                    if re.fullmatch(r"#[0-9a-f]{6}", v) and not (b == "fg" and v == "#000000"):
                        st[b] = v
                al = {"center": "center", "end": "right", "right": "right", "start": "left", "left": "left"}.get(p.get("fo:text-align", ""))
                if al and p.get("style:text-align-source") != "value-type":
                    st["align"] = al
                st.update(self.kind(name))
                looks[name] = st
            return looks[name]
        g = lambda e, k: int(e.get(k, "1")) if e.get(k, "1").isdigit() else 1
        for t in body.findall("table:table"):
            s = Sheet(t.get("table:name") or f"Sheet{len(wb.sheets) + 1}")
            si = len(wb.sheets)
            wb.sheets.append(s)
            col, defaults = 0, []
            for c in t.iter("table:table-column"):
                n = min(g(c, "table:number-columns-repeated"), MOST_COLS - col)
                w = px(self.look("table-column", c.get("table:style-name")).get("style:column-width"))
                if n <= 60 and w:
                    for k in range(n):
                        s.col_widths[col + k] = max(12, round(w))
                defaults += [c.get("table:default-cell-style-name")] * n
                col += n
            r = 0
            for row in self.rows(t):
                again = g(row, "table:number-rows-repeated")
                c, line = 0, []
                for e in row:
                    if e.tag not in ("table:table-cell", "table:covered-table-cell"):
                        continue
                    n = g(e, "table:number-columns-repeated")
                    st = look(e.get("table:style-name") or row.get("table:default-cell-style-name") or (defaults[c] if c < len(defaults) else None))
                    raw, v = self.cell(e, st)
                    f = e.get("table:formula")
                    if (raw != "" or f or st.get("bg")) and (n < 200 or raw != ""):
                        line += [(c + k, raw, v, f, st) for k in range(min(n, MOST_COLS - c))]
                    if g(e, "table:number-columns-spanned") > 1 or g(e, "table:number-rows-spanned") > 1:
                        self.lost("joined cells (their text is in the first cell)")
                    if e.find("office:annotation") is not None:
                        self.lost("cell comments")
                    c += n
                if line and (again < 1000 or any(x[1] for x in line)):
                    for k in range(min(again, MOST_ROWS - r)):
                        for c, raw, v, f, st in line:
                            s.cells[(r + k, c)] = Cell(raw, dict(st))
                            if f and k == 0:
                                q = from_odf(f)
                                if q:
                                    s.cells[(r, c)].raw = q
                                plan.append((si, r, c, raw, v, q or ""))
                r += again
            if t.find("table:shapes") is not None or next(t.iter("draw:frame"), None) is not None:
                self.lost("charts, pictures and drawn shapes on the sheets")
        if not wb.sheets:
            wb.sheets.append(Sheet("Sheet1"))
        self.freeze(wb)
        settle(wb, plan, self.lost)
        wb.lost = lost
        return wb

    @staticmethod
    def rows(t):
        for e in t:
            if e.tag == "table:table-row":
                yield e
            elif e.tag in ("table:table-header-rows", "table:table-rows", "table:table-row-group"):
                yield from Reader.rows(e)

    def cell(self, e, st: dict):
        """(as typed, the value a formula gave)"""
        k = e.get("office:value-type") or e.get("table:value-type")
        text = "\n".join(self.words(p) for p in e.findall("text:p"))
        if k in ("float", "percentage", "currency"):
            try:
                v = float(e.get("office:value", "0"))
            except ValueError:
                return keep_text(text), text
            return repr(v)[:-2] if repr(v).endswith(".0") else repr(v), v
        if k == "date":
            d = e.get("office:date-value", "")
            try:
                x = (_dt.datetime.fromisoformat(d.rstrip("Z")).replace(tzinfo=None) - DAY0).total_seconds() / 86400
            except ValueError:
                return keep_text(text), text
            st.setdefault("fmt", "date")
            return F.fmt_general(x) if x != int(x) else str(int(x)), x
        if k == "time":
            m = re.fullmatch(r"-?PT(\d+)H(\d+)M([\d.]+)S", e.get("office:time-value", ""))
            if m:
                x = (int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])) / 86400
                if not e.get("table:formula"):
                    return keep_text(text), text        # Future Sheets has no look for times, so the time stays readable
                return keep_text(text), x
        if k == "boolean":
            v = "TRUE" if e.get("office:boolean-value") == "true" else "FALSE"
            return v, v
        return (keep_text(text) if text else ""), text

    @staticmethod
    def words(p) -> str:
        s = re.sub(r"[ \t\r\n]+", " ", p.text or "")
        for c in p:
            if c.tag == "text:s":
                s += " " * (int(c.get("text:c", "1")) if c.get("text:c", "1").isdigit() else 1)
            elif c.tag == "text:tab":
                s += "\t"
            elif c.tag == "text:line-break":
                s += "\n"
            elif c.tag != "office:annotation":
                s += Reader.words(c)
            s += re.sub(r"[ \t\r\n]+", " ", c.tail or "")
        return s

    def freeze(self, wb: Workbook) -> None:
        if not self.z.has("settings.xml"):
            return
        ns = "{urn:oasis:names:tc:opendocument:xmlns:config:1.0}"
        by = {s.name: s for s in wb.sheets}
        for e in self.z.xml("settings.xml").iter(ns + "config-item-map-entry"):
            s = by.get(e.get(ns + "name"))
            if s is None:
                continue
            v = {i.get(ns + "name"): i.text or "" for i in e.findall(ns + "config-item")}
            if v.get("VerticalSplitMode") == "2" and v.get("VerticalSplitPosition", "").isdigit():
                s.freeze_rows = int(v["VerticalSplitPosition"])


def read(path) -> Workbook:
    r = Reader(path)
    with r.z:
        return r.read()


# ---- writing -------------------------------------------------------------------------
XMLNS = " ".join(f'xmlns:{k}="{v}"' for k, v in {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0", "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0", "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "fo": "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0", "number": "urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0",
    "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0", "svg": "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0",
    "presentation": "urn:oasis:names:tc:opendocument:xmlns:presentation:1.0", "config": "urn:oasis:names:tc:opendocument:xmlns:config:1.0",
    "of": "urn:oasis:names:tc:opendocument:xmlns:of:1.2", "xlink": "http://www.w3.org/1999/xlink"}.items())
XML = '<?xml version="1.0" encoding="UTF-8"?>\n'
BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")


def words_out(s: str) -> str:
    """Text for a paragraph, with its spaces, tabs and line ends kept."""
    s = escape(BAD.sub("", s))
    s = re.sub(r"^ |  +", lambda m: (m.group()[0] if m.start() else "") + f'<text:s text:c="{len(m.group()) - (1 if m.start() else 0)}"/>', s)
    return s.replace("\t", "<text:tab/>").replace("\u2028", "<text:line-break/>").replace("\n", "<text:line-break/>")


def package(path, mime: str, parts: dict[str, str | bytes]) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    kinds = {"xml": "text/xml", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "bmp": "image/bmp", "svg": "image/svg+xml", "webp": "image/webp"}
    man = (XML + '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
           f'<manifest:file-entry manifest:full-path="/" manifest:version="1.2" manifest:media-type="{mime}"/>'
           + "".join(f'<manifest:file-entry manifest:full-path={quoteattr(n)} manifest:media-type="{kinds.get(n.rsplit(".", 1)[-1], "")}"/>' for n in parts) + "</manifest:manifest>")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), mime, compress_type=zipfile.ZIP_STORED)
        for n, d in parts.items():
            z.writestr(n, d)
        z.writestr("META-INF/manifest.xml", man)
    tmp.replace(path)


def write(wb: Workbook, path) -> None:
    styles, cols, out = {}, {}, []
    auto, nums = [], []

    def style(st: dict) -> str:
        key = tuple(sorted((k, v) for k, v in st.items() if k in ("bold", "italic", "underline", "fg", "bg", "align", "fmt", "decimals", "size", "sym")))
        if not key:
            return ""
        if key not in styles:
            n = styles[key] = f"c{len(styles) + 1}"
            k, d = st.get("fmt"), int(st.get("decimals", 2))
            data = ""
            digits = f'<number:number number:decimal-places="{d}" number:min-decimal-places="{d}" number:min-integer-digits="1"{{}}/>'
            if k == "number":
                nums.append(f'<number:number-style style:name="n{n}">{digits.format(" number:grouping=" + quoteattr("true"))}</number:number-style>')
            elif k == "currency":
                nums.append(f'<number:currency-style style:name="n{n}"><number:currency-symbol>{escape(st.get("sym", "£"))}</number:currency-symbol>{digits.format(" number:grouping=" + quoteattr("true"))}</number:currency-style>')
            elif k == "percent":
                nums.append(f'<number:percentage-style style:name="n{n}">{digits.format("")}<number:text>%</number:text></number:percentage-style>')
            elif k == "date":
                nums.append(f'<number:date-style style:name="n{n}"><number:day number:style="long"/><number:text>/</number:text><number:month number:style="long"/><number:text>/</number:text><number:year number:style="long"/></number:date-style>')
            if k in ("number", "currency", "percent", "date"):
                data = f' style:data-style-name="n{n}"'
            tp = "".join(x for x in (' fo:font-weight="bold"' if st.get("bold") else "", ' fo:font-style="italic"' if st.get("italic") else "",
                                     ' style:text-underline-style="solid" style:text-underline-width="auto" style:text-underline-color="font-color"' if st.get("underline") else "",
                                     f' fo:color="{st["fg"]}"' if st.get("fg") else "", f' fo:font-size="{st["size"]}pt"' if st.get("size") else ""))
            cp = (f' fo:background-color="{st["bg"]}"' if st.get("bg") else "") + (' style:text-align-source="fix"' if st.get("align") else "")
            al = {"left": "start", "right": "end", "center": "center"}.get(st.get("align"))
            auto.append(f'<style:style style:name="{n}" style:family="table-cell" style:parent-style-name="Default"{data}>'
                        + (f"<style:table-cell-properties{cp}/>" if cp else "") + (f'<style:paragraph-properties fo:text-align="{al}"/>' if al else "")
                        + (f"<style:text-properties{tp}/>" if tp else "") + "</style:style>")
        return f' table:style-name="{styles[key]}"'
    for si, s in enumerate(wb.sheets):
        rows, ncol = s.extent()
        ncol = max(ncol, max(s.col_widths, default=-1) + 1, 1)
        out.append(f"<table:table table:name={quoteattr(BAD.sub('', s.name))}>")
        for c in range(ncol):
            w = s.col_widths.get(c)
            if w and w not in cols:
                cols[w] = f"co{len(cols) + 1}"
            out.append(f'<table:table-column{f" table:style-name={quoteattr(cols[w])}" if w else ""}/>')
        blank = 0
        by: dict[int, list] = {}
        for (r, c), cell in s.cells.items():
            by.setdefault(r, []).append((c, cell))
        for r in range(rows):
            line = sorted(by.get(r, ()), key=lambda x: x[0])
            if not line:
                blank += 1
                continue
            if blank:
                out.append(f'<table:table-row table:number-rows-repeated="{blank}"><table:table-cell/></table:table-row>'); blank = 0
            out.append("<table:table-row>")
            at = 0
            for c, cell in line:
                if c > at:
                    out.append(f'<table:table-cell table:number-columns-repeated="{c - at}"/>')
                at = c + 1
                v = wb.value(si, r, c)
                a = style(cell.style)
                if cell.raw.startswith("=") and len(cell.raw) > 1:
                    f = to_odf(cell.raw)
                    a += f" table:formula={quoteattr(f)}" if f else ""
                shown = format_value(v, cell.style)
                if isinstance(v, bool):
                    a += f' office:value-type="boolean" office:boolean-value="{str(v).lower()}"'
                elif isinstance(v, (int, float)):
                    k = cell.style.get("fmt")
                    if k == "date" and 0 <= v < 2_900_000:
                        d = DAY0 + _dt.timedelta(days=v)
                        a += f' office:value-type="date" office:date-value="{d.date().isoformat() if v == int(v) else d.isoformat(timespec="seconds")}"'
                    else:
                        a += f' office:value-type="{"percentage" if k == "percent" else "float"}" office:value="{v!r}"'
                elif v not in (None, ""):
                    a += ' office:value-type="string"'
                if v in (None, ""):
                    out.append(f"<table:table-cell{a}/>")
                else:
                    out.append(f"<table:table-cell{a}>" + "".join(f"<text:p>{words_out(x)}</text:p>" for x in str(shown).split("\n")) + "</table:table-cell>")
            out.append("</table:table-row>")
        if not rows:
            out.append("<table:table-row><table:table-cell/></table:table-row>")
        out.append("</table:table>")
    wide = "".join(f'<style:style style:name="{n}" style:family="table-column"><style:table-column-properties style:column-width="{w * 0.0264583:.4f}cm"/></style:style>' for w, n in cols.items())
    froze = "".join(f'<config:config-item-map-entry config:name={quoteattr(s.name)}><config:config-item config:name="VerticalSplitMode" config:type="short">2</config:config-item>'
                    f'<config:config-item config:name="VerticalSplitPosition" config:type="int">{s.freeze_rows}</config:config-item><config:config-item config:name="ActiveSplitRange" config:type="short">2</config:config-item>'
                    f'<config:config-item config:name="PositionTop" config:type="int">0</config:config-item><config:config-item config:name="PositionBottom" config:type="int">{s.freeze_rows}</config:config-item></config:config-item-map-entry>'
                    for s in wb.sheets if s.freeze_rows)
    parts = {"content.xml": XML + f'<office:document-content {XMLNS} office:version="1.2"><office:automatic-styles>{"".join(nums)}{wide}{"".join(auto)}</office:automatic-styles>'
                                  f'<office:body><office:spreadsheet>{"".join(out)}</office:spreadsheet></office:body></office:document-content>',
             "styles.xml": XML + f'<office:document-styles {XMLNS} office:version="1.2"><office:styles><style:default-style style:family="table-cell"><style:text-properties style:font-name="Carlito" fo:font-size="11pt"/></style:default-style>'
                                 '<style:style style:name="Default" style:family="table-cell"/></office:styles></office:document-styles>'}
    if froze:
        parts["settings.xml"] = XML + (f'<office:document-settings {XMLNS} office:version="1.2"><office:settings><config:config-item-set config:name="ooo:view-settings" xmlns:ooo="http://openoffice.org/2004/office">'
                                       '<config:config-item-map-indexed config:name="Views"><config:config-item-map-entry><config:config-item config:name="ViewId" config:type="string">view1</config:config-item><config:config-item-map-named config:name="Tables">'
                                       + froze + "</config:config-item-map-named></config:config-item-map-entry></config:config-item-map-indexed></config:config-item-set></office:settings></office:document-settings>")
    package(path, "application/vnd.oasis.opendocument.spreadsheet", parts)
