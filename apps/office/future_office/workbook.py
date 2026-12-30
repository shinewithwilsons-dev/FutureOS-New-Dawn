# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Sheets data model: workbook, sheets, cells, recalculation, files.

.mysheet is a ZIP (like .mydoc): mimetype, meta.json, sheets.json.
Also reads/writes .xlsx (openpyxl) and .csv.
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import re
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import formula as F
from .i18n import tr

MIMETYPE = "application/x-future-mysheet"
VERSION = 1
MAX_MEMBER = 200 * 1024 * 1024


class SheetFileError(Exception):
    pass


@dataclass
class Cell:
    raw: str = ""
    style: dict = field(default_factory=dict)   # bold, italic, underline, fg, bg, align, fmt, decimals, size


@dataclass
class Sheet:
    name: str
    cells: dict[tuple[int, int], Cell] = field(default_factory=dict)
    col_widths: dict[int, int] = field(default_factory=dict)
    row_heights: dict[int, int] = field(default_factory=dict)
    freeze_rows: int = 0

    def extent(self) -> tuple[int, int]:
        """(rows, cols) actually used."""
        if not self.cells:
            return 0, 0
        return max(r for r, _ in self.cells) + 1, max(c for _, c in self.cells) + 1


def parse_literal(raw: str) -> Any:
    """What a typed (non-formula) entry means: number, percent, bool, date, or text."""
    s = raw.strip()
    if s == "":
        return None
    if s.startswith("'"):
        return s[1:]
    up = s.upper()
    if up in ("TRUE", "FALSE"):
        return up == "TRUE"
    t = s.replace(",", "")
    for sym in ("£", "$", "€"):
        t = t.replace(sym, "")
    try:
        if t.endswith("%"):
            return float(t[:-1]) / 100
        return float(t)
    except ValueError:
        pass
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%y"):
        try:
            d = _dt.datetime.strptime(s, fmt).date()
            return float((d - _dt.date(1899, 12, 30)).days)
        except ValueError:
            pass
    return raw


class Workbook:
    def __init__(self) -> None:
        self.sheets: list[Sheet] = [Sheet("Sheet1")]
        self.meta: dict = {}
        self._cache: dict[tuple[int, int, int], Any] = {}
        self._ast: dict[str, Any] = {}
        self._busy: set[tuple[int, int, int]] = set()

    # ---- sheets ----------------------------------------------------------
    def sheet_index(self, name: str | None, default: int) -> int:
        if name is None:
            return default
        for i, s in enumerate(self.sheets):
            if s.name.lower() == name.lower():
                return i
        raise F.FormulaError("#REF!")

    def add_sheet(self, name: str | None = None) -> Sheet:
        n = len(self.sheets) + 1
        names = {s.name for s in self.sheets}
        while name is None or name in names:
            name = f"Sheet{n}"
            n += 1
        s = Sheet(name)
        self.sheets.append(s)
        self.changed()
        return s

    # ---- cells -----------------------------------------------------------
    def raw(self, si: int, r: int, c: int) -> str:
        cell = self.sheets[si].cells.get((r, c))
        return cell.raw if cell else ""

    def style(self, si: int, r: int, c: int) -> dict:
        cell = self.sheets[si].cells.get((r, c))
        return cell.style if cell else {}

    def set_raw(self, si: int, r: int, c: int, raw: str) -> None:
        cells = self.sheets[si].cells
        cell = cells.get((r, c))
        if raw == "" and (cell is None or not cell.style):
            cells.pop((r, c), None)
        else:
            if cell is None:
                cell = cells[(r, c)] = Cell()
            cell.raw = raw
        self.changed()

    def set_style(self, si: int, r: int, c: int, **kw) -> None:
        cell = self.sheets[si].cells.setdefault((r, c), Cell())
        for k, v in kw.items():
            if v is None:
                cell.style.pop(k, None)
            else:
                cell.style[k] = v
        if not cell.raw and not cell.style:
            self.sheets[si].cells.pop((r, c), None)

    def changed(self) -> None:
        self._cache.clear()

    def value(self, si: int, r: int, c: int) -> Any:
        key = (si, r, c)
        if key in self._cache:
            return self._cache[key]
        raw = self.raw(si, r, c)
        if raw.startswith("=") and len(raw) > 1:
            if key in self._busy:
                return "#CIRC!"
            self._busy.add(key)
            try:
                ast = self._ast.get(raw)
                if ast is None:
                    try:
                        ast = F.parse(raw[1:])
                    except F.FormulaError as e:
                        ast = F.Err(e.code)
                    self._ast[raw] = ast

                def get(sheet, rr, cc, _si=si):
                    j = self.sheet_index(sheet, _si)
                    v = self.value(j, rr, cc)
                    if v == "#CIRC!" and (j, rr, cc) in self._busy:
                        raise F.FormulaError("#CIRC!")
                    return v
                v = F.Evaluator(get).run(ast)
            finally:
                self._busy.discard(key)
        else:
            v = parse_literal(raw)
        self._cache[key] = v
        return v

    def display(self, si: int, r: int, c: int) -> str:
        v = self.value(si, r, c)
        return format_value(v, self.style(si, r, c))

    # ---- structure -------------------------------------------------------
    def insert_rows(self, si: int, at: int, n: int = 1) -> None:
        self._fix_refs(si, "row", at, n)
        self._move(si, lambda r, c: (r + n, c) if r >= at else (r, c))

    def delete_rows(self, si: int, at: int, n: int = 1) -> None:
        self._fix_refs(si, "row", at, -n)
        cells = self.sheets[si].cells
        for k in [k for k in cells if at <= k[0] < at + n]:
            del cells[k]
        self._move(si, lambda r, c: (r - n, c) if r >= at + n else (r, c))

    def insert_cols(self, si: int, at: int, n: int = 1) -> None:
        self._fix_refs(si, "col", at, n)
        self._move(si, lambda r, c: (r, c + n) if c >= at else (r, c))

    def delete_cols(self, si: int, at: int, n: int = 1) -> None:
        self._fix_refs(si, "col", at, -n)
        cells = self.sheets[si].cells
        for k in [k for k in cells if at <= k[1] < at + n]:
            del cells[k]
        self._move(si, lambda r, c: (r, c - n) if c >= at + n else (r, c))

    def _fix_refs(self, target: int, axis: str, at: int, n: int) -> None:
        """Keep every formula pointing at the same cells after rows/columns move."""
        name = self.sheets[target].name
        for i, sh in enumerate(self.sheets):
            for cell in sh.cells.values():
                if cell.raw.startswith("="):
                    cell.raw = F.adjust_refs(cell.raw, name, i == target, axis, at, n)
        self._ast.clear()

    def _move(self, si: int, fn) -> None:
        sh = self.sheets[si]
        sh.cells = {fn(*k): v for k, v in sh.cells.items()}
        self.changed()

    def sort_rows(self, si: int, r1: int, r2: int, c1: int, c2: int, key_col: int, descending: bool = False) -> None:
        sh = self.sheets[si]
        rows = [[sh.cells.get((r, c)) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]

        def k(row):
            cell = row[key_col - c1]
            val = parse_literal(cell.raw) if cell and not cell.raw.startswith("=") else None
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return (0, float(val), "")
            if val in (None, ""):
                return (2, 0.0, "")
            return (1, 0.0, str(val).lower())
        rows.sort(key=k, reverse=descending)
        if descending:      # keep blanks at the bottom
            rows.sort(key=lambda row: k(row)[0] == 2)
        for i, row in enumerate(rows):
            for j, cell in enumerate(row):
                if cell is None:
                    sh.cells.pop((r1 + i, c1 + j), None)
                else:
                    sh.cells[(r1 + i, c1 + j)] = cell
        self.changed()

    # ---- files -----------------------------------------------------------
    def to_json(self) -> dict:
        return {"format": "mysheet", "version": VERSION, "sheets": [
            {"name": s.name,
             "cells": {F.addr(r, c): ({"v": cell.raw, "s": cell.style} if cell.style else {"v": cell.raw})
                       for (r, c), cell in sorted(s.cells.items())},
             "col_widths": {F.num_to_col(c): w for c, w in s.col_widths.items()},
             "row_heights": {str(r + 1): h for r, h in s.row_heights.items()},
             "freeze_rows": s.freeze_rows} for s in self.sheets]}

    @classmethod
    def from_json(cls, data: dict) -> "Workbook":
        wb = cls()
        wb.sheets = []
        for sd in data.get("sheets", []):
            s = Sheet(str(sd.get("name", f"Sheet{len(wb.sheets) + 1}")))
            for a, cd in sd.get("cells", {}).items():
                r, c = F.parse_addr(a)
                s.cells[(r, c)] = Cell(str(cd.get("v", "")), dict(cd.get("s", {})))
            s.col_widths = {F.col_to_num(k): int(v) for k, v in sd.get("col_widths", {}).items()}
            s.row_heights = {int(k) - 1: int(v) for k, v in sd.get("row_heights", {}).items()}
            s.freeze_rows = int(sd.get("freeze_rows", 0))
            wb.sheets.append(s)
        if not wb.sheets:
            wb.sheets.append(Sheet("Sheet1"))
        return wb

    def save(self, path: str | Path) -> None:
        path = Path(path)
        ext = path.suffix.lower()
        if ext == ".csv":
            return self.save_csv(path, 0)
        if ext == ".xlsx":
            return self.save_xlsx(path)
        meta = {"format": "mysheet", "version": VERSION, "created": time.strftime("%Y-%m-%dT%H:%M:%S"), **self.meta}
        meta["modified"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        tmp = path.with_suffix(path.suffix + ".tmp")
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr(zipfile.ZipInfo("mimetype"), MIMETYPE, compress_type=zipfile.ZIP_STORED)
            z.writestr("meta.json", json.dumps(meta, indent=2), compress_type=zipfile.ZIP_DEFLATED)
            z.writestr("sheets.json", json.dumps(self.to_json()), compress_type=zipfile.ZIP_DEFLATED)
        tmp.replace(path)

    @classmethod
    def load(cls, path: str | Path) -> "Workbook":
        path = Path(path)
        ext = path.suffix.lower()
        if ext in (".csv", ".tsv", ".txt"):
            return cls.load_csv(path)
        if ext in (".xlsx", ".xlsm", ".xltx", ".xltm"):
            return cls.load_xlsx(path)
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise SheetFileError(tr("Not a .mysheet file: {exc}", exc=exc)) from exc
        with z:
            if "mimetype" not in z.namelist() or z.read("mimetype").decode(errors="replace") != MIMETYPE:
                raise SheetFileError(tr("Not a .mysheet file"))
            for info in z.infolist():
                if info.file_size > MAX_MEMBER:
                    raise SheetFileError(tr("{info_filename} is too large", info_filename=info.filename))
            data = json.loads(z.read("sheets.json"))
            if int(data.get("version", 1)) > VERSION:
                raise SheetFileError(tr("This file was made by a newer Future Sheets"))
            wb = cls.from_json(data)
            if "meta.json" in z.namelist():
                wb.meta = json.loads(z.read("meta.json"))
        return wb

    # CSV
    def save_csv(self, path: Path, si: int) -> None:
        rows, cols = self.sheets[si].extent()
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            for r in range(rows):
                w.writerow([self.display(si, r, c) for c in range(cols)])

    @classmethod
    def load_csv(cls, path: Path) -> "Workbook":
        text = Path(path).read_bytes().decode("utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        wb = cls()
        wb.sheets[0].name = Path(path).stem[:31] or "Sheet1"
        for r, row in enumerate(csv.reader(io.StringIO(text), dialect)):
            for c, v in enumerate(row):
                if v != "":
                    wb.sheets[0].cells[(r, c)] = Cell(v)
        return wb

    # XLSX
    def save_xlsx(self, path: Path) -> None:
        from openpyxl import Workbook as XWB
        from openpyxl.styles import Alignment, Font, PatternFill
        x = XWB()
        x.remove(x.active)
        for s in self.sheets:
            ws = x.create_sheet(s.name[:31])
            for (r, c), cell in s.cells.items():
                v = parse_literal(cell.raw) if not cell.raw.startswith("=") else cell.raw
                xc = ws.cell(row=r + 1, column=c + 1, value=v)
                if isinstance(v, str) and not cell.raw.startswith("="):
                    xc.data_type = "s"                  # words that begin with = are still words
                st = cell.style
                if st.get("bold") or st.get("italic") or st.get("fg") or st.get("underline") or st.get("size"):
                    xc.font = Font(bold=st.get("bold", False), italic=st.get("italic", False),
                                   underline="single" if st.get("underline") else None,
                                   color=st["fg"].lstrip("#").upper() if st.get("fg") else None,
                                   size=st.get("size"))
                if st.get("bg"):
                    xc.fill = PatternFill("solid", fgColor=st["bg"].lstrip("#").upper())
                if st.get("align"):
                    xc.alignment = Alignment(horizontal=st["align"])
                fmt = st.get("fmt")
                d = int(st.get("decimals", 2))
                if fmt == "number":
                    xc.number_format = "#,##0" + ("." + "0" * d if d else "")
                elif fmt == "currency":
                    xc.number_format = f'"{st.get("sym", "£")}"#,##0' + ("." + "0" * d if d else "")
                elif fmt == "percent":
                    xc.number_format = "0" + ("." + "0" * d if d else "") + "%"
                elif fmt == "date":
                    xc.number_format = "DD/MM/YYYY"
            for c, w in s.col_widths.items():
                ws.column_dimensions[F.num_to_col(c)].width = max(1, (w - 5) / 7)
            for r, h in s.row_heights.items():
                ws.row_dimensions[r + 1].height = h * .75
            if s.freeze_rows:
                ws.freeze_panes = f"A{s.freeze_rows + 1}"
        x.save(path)

    @classmethod
    def load_xlsx(cls, path: Path) -> "Workbook":
        if not Path(path).stat().st_size:       # "New sheet" in a file manager makes a file with nothing in it
            return cls()
        from openpyxl import load_workbook
        from .formats.xls_in import keep_text, number_look, settle
        try:
            x = load_workbook(path, data_only=False)
        except Exception as exc:     # openpyxl raises many kinds
            raise SheetFileError(tr("Could not read {path_name}: {exc}", path_name=Path(path).name, exc=exc)) from exc
        wb = cls()
        wb.sheets, plan, lost = [], [], []
        miss = lambda w: None if w in lost else lost.append(w)
        for ws in x.worksheets:
            s = Sheet(ws.title)
            for d in ws.column_dimensions.values():
                if d.width and d.customWidth:
                    for c in range(d.min or 1, min(d.max or d.min or 1, 400) + 1):
                        s.col_widths[c - 1] = max(12, round(d.width * 7 + 5))
            for r, d in ws.row_dimensions.items():
                if d.height and d.customHeight:
                    s.row_heights[r - 1] = max(8, round(d.height / .75))
            for there, words in ((ws._charts, "charts"), (ws._images, "pictures"), (len(ws.conditional_formatting), "colours that depend on the numbers"),
                                 (ws.merged_cells.ranges, "joined cells (shown side by side)")):
                if there:
                    miss(words)
            for row in ws.iter_rows():
                for xc in row:
                    if xc.value is None:
                        continue
                    v = xc.value
                    if hasattr(v, "text") and isinstance(v.text, str):      # a formula that fills several cells
                        v = v.text if v.text.startswith("=") else "=" + v.text
                    if xc.data_type == "f" and isinstance(v, str):
                        raw = re.sub(r"_xlfn\.(?:_xlws\.)?|_xlpm\.", "", v)
                        plan.append((len(wb.sheets), xc.row - 1, xc.column - 1))
                    elif isinstance(v, _dt.time):
                        raw = f"{(v.hour * 3600 + v.minute * 60 + v.second) / 86400:.10g}"
                        miss("times of day (shown as part of a day)")
                    elif isinstance(v, str):
                        raw = keep_text(v)
                    elif isinstance(v, (_dt.datetime, _dt.date)):
                        d = v.date() if isinstance(v, _dt.datetime) else v
                        raw = d.strftime("%d/%m/%Y")
                    elif isinstance(v, bool):
                        raw = "TRUE" if v else "FALSE"
                    elif isinstance(v, float):
                        raw = F.fmt_general(v)
                    else:
                        raw = str(v)
                    st = {}
                    if xc.font is not None:
                        if xc.font.b:
                            st["bold"] = True
                        if xc.font.i:
                            st["italic"] = True
                        if xc.font.u:
                            st["underline"] = True
                        rgb = getattr(xc.font.color, "rgb", None) if xc.font.color else None
                        if isinstance(rgb, str) and len(rgb) >= 6 and rgb[-6:] != "000000":
                            st["fg"] = "#" + rgb[-6:].lower()
                    fill = xc.fill
                    if fill is not None and fill.fill_type == "solid":
                        rgb = getattr(fill.fgColor, "rgb", None)
                        if isinstance(rgb, str) and len(rgb) >= 6:
                            st["bg"] = "#" + rgb[-6:].lower()
                    nf = xc.number_format or ""
                    st.update(number_look(0, "" if nf == "General" else nf))
                    if isinstance(v, (_dt.datetime, _dt.date)):
                        st["fmt"] = "date"
                    al = {"center": "center", "centerContinuous": "center", "right": "right", "left": "left"}.get(xc.alignment.horizontal if xc.alignment else None)
                    if al:
                        st["align"] = al
                    if xc.font is not None and xc.font.sz and abs(xc.font.sz - 11) > 1.1:
                        st["size"] = xc.font.sz
                    s.cells[(xc.row - 1, xc.column - 1)] = Cell(raw, st)
            fp = ws.freeze_panes
            if fp:
                s.freeze_rows = max(0, F.parse_addr(fp)[0])
            wb.sheets.append(s)
        if not wb.sheets:
            wb.sheets.append(Sheet("Sheet1"))
        if plan:                                        # check our answers against the ones kept in the file
            y = load_workbook(path, data_only=True, read_only=False)
            old, checks = {ws.title: ws for ws in y.worksheets}, []
            for si, r, c in plan:
                v = old[wb.sheets[si].name].cell(row=r + 1, column=c + 1).value
                if v is None:
                    continue
                if isinstance(v, (_dt.datetime, _dt.date)):
                    q = v if isinstance(v, _dt.datetime) else _dt.datetime(v.year, v.month, v.day)
                    v = (q - _dt.datetime(1899, 12, 30)).total_seconds() / 86400
                elif isinstance(v, _dt.time):
                    v = (v.hour * 3600 + v.minute * 60 + v.second) / 86400
                elif isinstance(v, bool):
                    v = "TRUE" if v else "FALSE"
                if isinstance(v, (int, float)):
                    v = float(v)
                    raw = F.fmt_general(v)
                else:
                    raw = v if v in ("TRUE", "FALSE") or v.startswith("#") else keep_text(v)
                checks.append((si, r, c, raw, v, wb.sheets[si].cells[(r, c)].raw))
            settle(wb, checks, miss)
        wb.lost = lost
        return wb


def format_value(v: Any, style: dict) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, str):
        return v
    fmt = style.get("fmt", "general")
    d = int(style.get("decimals", 2))
    if fmt == "number":
        return f"{v:,.{d}f}"
    if fmt == "currency":
        sign = "-" if v < 0 else ""
        return f"{sign}{style.get('sym', '£')}{abs(v):,.{d}f}"
    if fmt == "percent":
        return f"{v * 100:.{d}f}%"
    if fmt == "date":
        try:
            return (_dt.date(1899, 12, 30) + _dt.timedelta(days=int(v))).strftime("%d/%m/%Y")
        except (OverflowError, ValueError):
            return "#####"
    return F.fmt_general(v)
