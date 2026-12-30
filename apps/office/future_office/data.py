# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Data: simple databases. Tables, forms, filters and saved searches. The files are handled in datafile.py."""
from __future__ import annotations

import html
import sys
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence, QPageLayout, QTextDocument
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget,
                               QStyledItemDelegate, QTableView, QTableWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import datafile as DF
from .datafile import DataError, DataFile
from .glasslook import Glass, sheet
from .i18n import install, tr

APP = "Future Data"
EXT = ".mydata"


def kind_names() -> dict:
    return {"text": tr("Words"), "note": tr("Long note"), "number": tr("Number"), "money": tr("Money"), "date": tr("Date"), "yesno": tr("Yes or no"), "choice": tr("Pick from a list"), "link": tr("Link to another table")}


def op_names() -> dict:
    return {"has": tr("has in it"), "is": tr("is"), "isnt": tr("isn't"), "starts": tr("starts with"), "empty": tr("is empty"), "filled": tr("is filled in"), "over": tr("is more than"), "under": tr("is less than"),
            "between": tr("is between"), "after": tr("is after"), "before": tr("is before"), "past": tr("in the last days:"), "coming": tr("in the next days:"), "month": tr("is this month"), "yes": tr("is ticked"), "no": tr("isn't ticked")}


VALUES = {"empty": 0, "filled": 0, "yes": 0, "no": 0, "month": 0, "between": 2}


def button(text: str, do, tip: str = "", name: str = "act") -> QPushButton:
    b = QPushButton(tr(text))
    b.setObjectName(name)
    b.setToolTip(tr(tip) or tr(text))
    b.clicked.connect(lambda _=False: do())
    return b


class Rows(QAbstractTableModel):
    """The rows on show, with an empty one at the end to type a new row into."""

    def __init__(self, win: "Data") -> None:
        super().__init__(win)
        self.win = win
        self.rows: list[tuple] = []
        self.fields: list[dict] = []
        self.links: dict[str, dict] = {}
        self.table = ""

    def load(self) -> None:
        self.beginResetModel()
        w = self.win
        self.table = w.table
        self.fields = w.file.fields(w.table) if w.table else []
        self.links = {f["name"]: w.file.link_names(f.get("to", "")) for f in self.fields if f["kind"] == "link"}
        self.rows = w.file.rows(w.table, w.filters, w.sort, w.match, w.search.text()) if w.table else []
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int: return 0 if parent.isValid() or not self.table else len(self.rows) + 1
    def columnCount(self, parent=QModelIndex()) -> int: return 0 if parent.isValid() else len(self.fields)

    def words(self, r: int, c: int) -> str:
        f, v = self.fields[c], self.rows[r][c + 1]
        return self.links[f["name"]].get(v, "") if f["kind"] == "link" else DF.shown(f["kind"], v, self.win.file.meta["money"])

    def data(self, i, role=Qt.DisplayRole):
        if not i.isValid():
            return None
        f, new = self.fields[i.column()], i.row() == len(self.rows)
        if role == Qt.DisplayRole:
            return (tr("New row…") if i.column() == 0 else "") if new else "" if f["kind"] == "yesno" else self.words(i.row(), i.column()).replace("\n", " ")
        if role == Qt.ForegroundRole and new:
            return self.win.palette().placeholderText()
        if role == Qt.CheckStateRole and f["kind"] == "yesno" and not new:
            return Qt.Checked if self.rows[i.row()][i.column() + 1] else Qt.Unchecked
        if role == Qt.TextAlignmentRole and f["kind"] in ("number", "money"):
            return Qt.AlignRight | Qt.AlignVCenter
        if role == Qt.EditRole:
            return "" if new else DF.shown(f["kind"], self.rows[i.row()][i.column() + 1], "") if f["kind"] != "link" else self.rows[i.row()][i.column() + 1]
        if role == Qt.AccessibleTextRole and f["kind"] == "yesno" and not new:
            return tr("ticked") if self.rows[i.row()][i.column() + 1] else tr("not ticked")
        return None

    def headerData(self, n, way, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and way == Qt.Horizontal and n < len(self.fields):
            name = self.fields[n]["name"]
            return name + next((" ▼" if d else " ▲" for s, d in self.win.sort if s == name), "")
        if role == Qt.DisplayRole and way == Qt.Vertical:
            return "＋" if n == len(self.rows) else str(n + 1)
        return None

    def flags(self, i):
        f = super().flags(i)
        if i.isValid():
            f |= Qt.ItemIsUserCheckable if self.fields[i.column()]["kind"] == "yesno" and i.row() < len(self.rows) else Qt.ItemIsEditable
        return f

    def setData(self, i, v, role=Qt.EditRole) -> bool:
        if role == Qt.CheckStateRole:
            v = Qt.CheckState(v) == Qt.Checked
        name = self.fields[i.column()]["name"]
        new = i.row() == len(self.rows)
        if new and (v is None or v == ""):
            return False
        try:
            if new:
                rid = self.win.file.add(self.table, {name: v})
                self.beginInsertRows(QModelIndex(), i.row(), i.row())
                r = self.win.file.row(self.table, rid)
                self.rows.append(tuple(r.values()))
                self.endInsertRows()
            else:
                rid = self.rows[i.row()][0]
                self.win.file.set(self.table, rid, name, v)
                self.rows[i.row()] = tuple(self.win.file.row(self.table, rid).values())
                self.dataChanged.emit(i, i)
        except DataError as exc:
            QTimer.singleShot(0, lambda m=str(exc): self.win.say(m, True))
            return False
        self.win.status()
        return True


class Cells(QStyledItemDelegate):
    """The right way to type each kind of field."""

    def createEditor(self, parent, opt, i):
        m: Rows = i.model()
        f = m.fields[i.column()]
        if f["kind"] in ("choice", "link"):
            return self.box(QComboBox(parent), f, m.win.file)
        e = QLineEdit(parent)
        if f["kind"] == "date":
            e.setPlaceholderText(tr("day/month/year"))
        return e

    @staticmethod
    def box(c: QComboBox, f: dict, file: DataFile) -> QComboBox:
        c.addItem("", None)
        if f["kind"] == "link":
            for k, n in sorted(file.link_names(f.get("to", "")).items(), key=lambda x: x[1].lower()):
                c.addItem(n, k)
        else:
            for n in f.get("choices", []):
                c.addItem(n, n)
            c.setEditable(True)
        return c

    def setEditorData(self, e, i) -> None:
        v = i.data(Qt.EditRole)
        if isinstance(e, QComboBox):
            self.show(e, v)
        else:
            e.setText(v or "")

    @staticmethod
    def show(c: QComboBox, v) -> None:
        k = c.findData(v) if v not in (None, "") else 0
        if k < 0 and c.isEditable():
            c.setEditText(str(v))
        else:
            c.setCurrentIndex(max(k, 0))

    @staticmethod
    def value(c: QComboBox):
        return c.currentText() if c.isEditable() else c.currentData()

    def setModelData(self, e, model, i) -> None:
        model.setData(i, self.value(e) if isinstance(e, QComboBox) else e.text())


class Fields(QDialog):
    """Makes or changes a table: its name and its fields."""

    def __init__(self, win: "Data", table: str = "") -> None:
        super().__init__(win)
        self.win, self.table = win, table
        self.setWindowTitle(tr("Fields of {table}", table=table) if table else tr("New table"))
        self.resize(640, 460)
        v = QVBoxLayout(self)
        h = QHBoxLayout()
        self.name = QLineEdit(table)
        self.name.setPlaceholderText(tr("Name of the table, such as Customers"))
        h.addWidget(QLabel(tr("Table name")))
        h.addWidget(self.name, 1)
        v.addLayout(h)
        self.grid = QTableWidget(0, 3)
        self.grid.setHorizontalHeaderLabels([tr("Field"), tr("What it holds"), tr("Choices (with commas between) or table")])
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.grid.setAccessibleName(tr("Fields"))
        v.addWidget(self.grid, 1)
        h = QHBoxLayout()
        for t, f in ((tr("Add field"), lambda: self.line()), (tr("Remove"), self.remove), (tr("Move up"), lambda: self.move_by(-1)), (tr("Move down"), lambda: self.move_by(1))):
            b = QPushButton(t)
            b.clicked.connect(lambda _=False, f=f: f())
            h.addWidget(b)
        h.addStretch()
        v.addLayout(h)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.done_)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        for f in win.file.fields(table) if table else [{"name": tr("Name"), "kind": "text"}]:
            self.line(f)

    def line(self, f: dict | None = None, at: int | None = None) -> None:
        r = self.grid.rowCount() if at is None else at
        self.grid.insertRow(r)
        n = QLineEdit(f["name"] if f else "")
        n.setProperty("was", (f or {}).get("was", f["name"] if f and self.table else ""))
        k = QComboBox()
        for a, b in kind_names().items():
            k.addItem(b, a)
        k.setCurrentIndex(k.findData(f["kind"] if f else "text"))
        m = QStackedWidget()
        words, to = QLineEdit(", ".join((f or {}).get("choices", []))), QComboBox()
        words.setPlaceholderText(tr("New, Sent, Paid"))
        to.addItems([t for t in self.win.file.tables])
        to.setCurrentText((f or {}).get("to", ""))
        for w in (QWidget(), words, to):
            m.addWidget(w)
        show = lambda: m.setCurrentIndex({"choice": 1, "link": 2}.get(k.currentData(), 0))
        k.currentIndexChanged.connect(show)
        show()
        for c, w in enumerate((n, k, m)):
            self.grid.setCellWidget(r, c, w)
        self.grid.setRowHeight(r, 36)
        if not f:
            n.setFocus()

    def read(self, r: int) -> dict:
        n, k, m = (self.grid.cellWidget(r, c) for c in range(3))
        d = {"name": n.text().strip(), "kind": k.currentData(), "was": n.property("was") or ""}
        if d["kind"] == "choice":
            d["choices"] = [x.strip() for x in m.widget(1).text().split(",") if x.strip()]
        if d["kind"] == "link":
            d["to"] = m.widget(2).currentText()
        return d

    def here(self) -> int:
        w = QApplication.focusWidget()
        for r in range(self.grid.rowCount()):
            for c in range(3):
                x = self.grid.cellWidget(r, c)
                if w is x or w is not None and x.isAncestorOf(w):
                    return r
        return self.grid.currentRow()

    def remove(self) -> None:
        r = self.here()
        self.grid.removeRow(r if r >= 0 else self.grid.rowCount() - 1)

    def move_by(self, d: int) -> None:
        r = self.here()
        if 0 <= r and 0 <= r + d < self.grid.rowCount():
            f = self.read(r)
            self.grid.removeRow(r)
            self.line(f, r + d)
            self.grid.setCurrentCell(r + d, 0)

    def done_(self) -> None:
        fs = [f for f in (self.read(r) for r in range(self.grid.rowCount())) if f["name"]]
        file = self.win.file
        try:
            if not fs:
                raise DataError(tr("A table needs at least one field"))
            more = lambda f: f.get("choices") if f["kind"] == "choice" else f.get("to")
            if not self.table:
                self.table = file.add_table(self.name.text(), [(f["name"], f["kind"], more(f)) for f in fs])
                return self.accept()
            gone = [f["name"] for f in file.fields(self.table) if f["name"] not in [x["was"] for x in fs]]
            if gone and QMessageBox.question(self, APP, tr("Remove {fields} and everything typed in it? This can't be undone.", fields=", ".join(gone))) != QMessageBox.Yes:
                return
            bad = 0
            with file.together():
                # new names go in by way of a spare name, so two fields can swap
                for i, f in enumerate(fs):
                    if f["was"] and f["was"] != f["name"]:
                        file.change_field(self.table, f["was"], f"\u2060{i}")
                        f["was"] = f"\u2060{i}"
                for f in fs:
                    if f["was"]:
                        bad += file.change_field(self.table, f["was"], f["name"], f["kind"], more(f))
                    elif f["name"].lower() not in (g.lower() for g in gone):
                        file.add_field(self.table, f["name"], f["kind"], more(f))
                for g in gone:
                    file.drop_field(self.table, g)
                for f in fs:
                    if not f["was"] and f["name"] not in [x["name"] for x in file.fields(self.table)]:
                        file.add_field(self.table, f["name"], f["kind"], more(f))
                file.order_fields(self.table, [f["name"] for f in fs])
                if self.name.text().strip() != self.table:
                    file.rename_table(self.table, self.name.text())
                    self.table = DF.clean_name(self.name.text())
            if bad:
                QMessageBox.information(self, APP, tr("{n} entries didn't fit the new kind of field and are now empty.", n=bad))
            self.accept()
        except DataError as exc:
            QMessageBox.warning(self, APP, tr(str(exc)))


class Filter(QDialog):
    def __init__(self, win: "Data") -> None:
        super().__init__(win)
        self.win = win
        self.setWindowTitle(tr("Show only some rows"))
        self.setMinimumWidth(620)
        v = QVBoxLayout(self)
        self.match = QComboBox()
        self.match.addItem(tr("Rows that fit all of these"), "all")
        self.match.addItem(tr("Rows that fit any of these"), "any")
        self.match.setCurrentIndex(win.match == "any")
        v.addWidget(self.match)
        self.box = QVBoxLayout()
        v.addLayout(self.box)
        self.lines: list = []
        b = QPushButton(tr("Add another"))
        b.clicked.connect(lambda: self.line())
        v.addWidget(b, 0, Qt.AlignLeft)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        clear = bb.addButton(tr("Show everything"), QDialogButtonBox.ResetRole)
        clear.clicked.connect(self.everything)
        bb.accepted.connect(self.done_)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        for f in win.filters or [None]:
            self.line(f)

    def line(self, f=None) -> None:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        name, op, a, b = QComboBox(), QComboBox(), QLineEdit(), QLineEdit()
        for x, n in ((name, tr("Field")), (op, tr("Test")), (a, tr("Value")), (b, tr("Second value"))):
            x.setAccessibleName(n)
        fs = {x["name"]: x for x in self.win.file.fields(self.win.table)}
        name.addItems(list(fs))
        ops = op_names()

        def pick_field():
            op.blockSignals(True)
            op.clear()
            for o in DF.OPS[fs[name.currentText()]["kind"]]:
                op.addItem(ops[o], o)
            op.blockSignals(False)
            pick_op()

        def pick_op():
            n = VALUES.get(op.currentData(), 1)
            a.setVisible(n > 0)
            b.setVisible(n > 1)
        name.currentIndexChanged.connect(pick_field)
        op.currentIndexChanged.connect(pick_op)
        if f:
            name.setCurrentText(f[0])
        pick_field()
        if f:
            op.setCurrentIndex(max(0, op.findData(f[1])))
            for e, x in zip((a, b), f[2:]):
                e.setText(str(x))
        x = QPushButton("✕")
        x.setAccessibleName(tr("Remove this line"))
        x.setFixedWidth(34)
        item = (w, name, op, a, b)
        x.clicked.connect(lambda: (self.lines.remove(item), w.deleteLater()))
        for q, s in ((name, 3), (op, 3), (a, 3), (b, 2), (x, 0)):
            h.addWidget(q, s)
        self.lines.append(item)
        self.box.addWidget(w)

    def everything(self) -> None:
        self.win.filters = []
        self.accept()

    def done_(self) -> None:
        out = [[n.currentText(), o.currentData(), *[e.text() for e in (a, b)][:VALUES.get(o.currentData(), 1)]] for _, n, o, a, b in self.lines]
        out = [f for f in out if VALUES.get(f[1], 1) == 0 or any(f[2:])]
        try:
            self.win.file.rows(self.win.table, out, (), self.match.currentData())
        except DataError as exc:
            QMessageBox.warning(self, APP, tr(str(exc)))
            return
        self.win.filters, self.win.match = out, self.match.currentData()
        self.accept()


class Form(QWidget):
    """One row at a time, with a box for each field."""

    def __init__(self, win: "Data") -> None:
        super().__init__()
        self.win = win
        self.setObjectName("clear")
        self.names: list[str] = []
        self.at = 0
        self.parts: dict[str, QWidget] = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        v.addWidget(self.area, 1)
        h = QHBoxLayout()
        for t, d, s in (("⏮", "first", tr("First row")), ("◀", "back", tr("Row before")), ("▶", "next", tr("Next row")), ("⏭", "last", tr("Last row"))):
            b = button(t, lambda d=d: self.step(d), s)
            b.setAccessibleName(s)
            h.addWidget(b)
        self.where = QLabel()
        h.addWidget(self.where)
        h.addStretch()
        h.addWidget(button(tr("New row"), lambda: self.step("new"), name="go"))
        v.addLayout(h)

    def build(self, names: list[str], title: str = "") -> None:
        file, m = self.win.file, self.win.model
        self.names = names or [f["name"] for f in m.fields]
        w = QFrame()
        w.setObjectName("pane")
        f = QFormLayout(w)
        f.setContentsMargins(26, 20, 26, 22)
        f.setVerticalSpacing(12)
        f.setHorizontalSpacing(18)
        if title:
            t = QLabel(tr(title))
            t.setObjectName("head")
            f.addRow(t)
        self.parts = {}
        for x in m.fields:
            if x["name"] not in self.names:
                continue
            k = x["kind"]
            if k == "note":
                e = QPlainTextEdit()
                e.setMaximumHeight(110)
                e.setTabChangesFocus(True)
                e.installEventFilter(self)
            elif k == "yesno":
                e = QCheckBox()
                e.clicked.connect(lambda _=False, n=x["name"]: self.keep(n))
            elif k in ("choice", "link"):
                e = Cells.box(QComboBox(), x, file)
                e.activated.connect(lambda _=0, n=x["name"]: self.keep(n))
                if e.isEditable():
                    e.lineEdit().editingFinished.connect(lambda n=x["name"]: self.keep(n))
            else:
                e = QLineEdit()
                e.setObjectName("field")
                e.editingFinished.connect(lambda n=x["name"]: self.keep(n))
                if k == "date":
                    e.setPlaceholderText(tr("day/month/year"))
            e.setAccessibleName(x["name"])
            self.parts[x["name"]] = e
            f.addRow(x["name"], e)
        self.area.setWidget(w)
        self.fill()

    def eventFilter(self, o, e) -> bool:
        if e.type() == QEvent.FocusOut:
            for n, w in self.parts.items():
                if w is o:
                    self.keep(n)
        return False

    def fill(self) -> None:
        m = self.win.model
        self.at = max(0, min(self.at, len(m.rows)))
        new = self.at == len(m.rows)
        self.where.setText(tr("New row") if new else tr("Row {n} of {all}", n=self.at + 1, all=len(m.rows)))
        for i, f in enumerate(m.fields):
            w = self.parts.get(f["name"])
            if w is None:
                continue
            v = None if new else m.rows[self.at][i + 1]
            w.blockSignals(True)
            if isinstance(w, QCheckBox):
                w.setChecked(bool(v))
            elif isinstance(w, QComboBox):
                Cells.show(w, v)
            elif isinstance(w, QPlainTextEdit):
                w.setPlainText(v or "")
            else:
                w.setText(DF.shown(f["kind"], v, ""))
            w.blockSignals(False)

    def keep(self, name: str) -> None:
        m, w = self.win.model, self.parts.get(name)
        c = next((i for i, f in enumerate(m.fields) if f["name"] == name), None)
        if w is None or c is None:
            return
        v = w.isChecked() if isinstance(w, QCheckBox) else Cells.value(w) if isinstance(w, QComboBox) else w.toPlainText() if isinstance(w, QPlainTextEdit) else w.text()
        i = m.index(self.at, c)
        was = "" if self.at == len(m.rows) else m.rows[self.at][c + 1] if isinstance(w, (QCheckBox, QComboBox)) else i.data(Qt.EditRole)
        if (v or None) == (was or None):
            return
        if not m.setData(i, v):
            self.fill()
        else:
            self.where.setText(tr("Row {n} of {all}", n=self.at + 1, all=len(m.rows)))

    def step(self, d: str) -> None:
        w = QApplication.focusWidget()
        if w is not None and self.area.isAncestorOf(w):
            w.clearFocus()
        n = len(self.win.model.rows)
        self.at = {"first": 0, "back": self.at - 1, "next": min(self.at + 1, max(0, n - 1)), "last": n - 1, "new": n}[d]
        self.fill()
        if d == "new" and self.parts:
            next(iter(self.parts.values())).setFocus()


class Data(QMainWindow):
    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        self.setWindowIcon(QIcon.fromTheme("future-data"))
        self.set = QSettings("Future OS", "Future Data")
        self.file: DataFile | None = None
        self.table, self.filters, self.sort, self.match, self.form_now = "", [], [], "all", None
        root = Glass(_look.user_dark())
        root.setStyleSheet(sheet(_look.user_dark(), _look.colours()["accent"]))
        self.setCentralWidget(root)
        out = QVBoxLayout(root)
        out.setContentsMargins(14, 12, 14, 8)
        top = QHBoxLayout()
        self.file_btn = button(tr("File"), lambda: None)
        self.file_btn.setMenu(self.file_menu())
        top.addWidget(self.file_btn)
        self.undo_btn, self.redo_btn = button("↶", self.undo, tr("Undo (Ctrl+Z)")), button("↷", self.redo, tr("Redo (Ctrl+Y)"))
        for b, n in ((self.undo_btn, tr("Undo")), (self.redo_btn, tr("Redo"))):
            b.setAccessibleName(n)
            top.addWidget(b)
        top.addStretch()
        self.search = QLineEdit()
        self.search.setObjectName("field")
        self.search.setPlaceholderText(tr("Search this table"))
        self.search.setAccessibleName(tr("Search this table"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(270)
        self.wait = QTimer(self, singleShot=True, interval=180, timeout=self.reload)
        self.search.textChanged.connect(lambda: self.wait.start())
        top.addWidget(self.search)
        self.top = top
        out.addLayout(top)
        self.pages = QStackedWidget()
        out.addWidget(self.pages, 1)
        self.start = self._start()
        self.work = self._work()
        self.pages.addWidget(self.start)
        self.pages.addWidget(self.work)
        self.foot = QLabel(" ")
        self.foot.setObjectName("note")
        out.addWidget(self.foot)
        for k, f in (("Ctrl+Z", self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo), ("Ctrl+F", self.search.setFocus), ("Ctrl+N", self.new), ("Ctrl+O", self.open), ("Ctrl+P", self.print_)):
            a = QAction(self)
            a.setShortcut(QKeySequence(k))
            a.triggered.connect(lambda _=False, f=f: f())
            self.addAction(a)
        self.resize(self.set.value("size", QSize(1080, 700)))
        self.setAcceptDrops(True)
        if path:
            self.open_path(Path(path))
        self.dress()

    # ---- parts
    def file_menu(self) -> QMenu:
        m = QMenu(self)
        for t, f in ((tr("New…"), self.new), (tr("New from template…"), self.from_template), (tr("Open…"), self.open), (None, None), (tr("Bring in a file (CSV, .odb, Excel)…"), self.bring_in), (tr("Send this table out as CSV…"), self.send_csv),
                     (tr("Send this table out as PDF…"), self.pdf), (tr("Print…"), self.print_), (None, None), (tr("Save a copy…"), self.copy), (tr("Save as template…"), self.as_template), (tr("Money sign…"), self.money)):
            m.addAction(t, f) if t else m.addSeparator()
        return m

    def _start(self) -> QWidget:
        w = QFrame()
        w.setObjectName("pane")
        v = QVBoxLayout(w)
        v.setContentsMargins(34, 28, 34, 28)
        v.setSpacing(12)
        t = QLabel(tr("Future Data"))
        t.setObjectName("head")
        v.addWidget(t)
        s = QLabel(tr("Keep lists that belong together: customers and orders, books, recipes, things you own. Everything is saved as you type."))
        s.setWordWrap(True)
        v.addWidget(s)
        h = QHBoxLayout()
        for n, f, k in ((tr("New from template"), self.from_template, "go"), (tr("New, empty"), self.new, "act"), (tr("Open"), self.open, "act"), (tr("Bring in a file"), self.bring_in, "act")):
            h.addWidget(button(n, f, name=k))
        h.addStretch()
        v.addLayout(h)
        self.recent = QVBoxLayout()
        v.addLayout(self.recent)
        v.addStretch()
        old = [Path(p) for p in (self.set.value("recent") or []) if Path(p).is_file()] if isinstance(self.set.value("recent"), list) else [Path(p) for p in [self.set.value("recent")] if p and Path(p).is_file()]
        if old:
            v.insertWidget(3, QLabel(tr("Used lately")))
        for p in old[:8]:
            b = button(f"{p.stem}   ·   {p.parent}", lambda p=p: self.open_path(p))
            b.setStyleSheet("text-align:left;")
            self.recent.addWidget(b)
        return w

    def _work(self) -> QWidget:
        w = QWidget()
        w.setObjectName("clear")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        side = QFrame()
        side.setObjectName("pane")
        side.setFixedWidth(220)
        sv = QVBoxLayout(side)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.tree.setAccessibleName(tr("Tables, searches and forms"))
        self.tree.itemClicked.connect(self.choose)
        self.tree.itemActivated.connect(self.choose)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.tree_menu)
        sv.addWidget(self.tree)
        sv.addWidget(button(tr("＋ New table"), self.new_table))
        h.addWidget(side)
        v = QVBoxLayout()
        bar = QHBoxLayout()
        self.head = QLabel()
        self.head.setObjectName("head")
        bar.addWidget(self.head)
        bar.addStretch()
        self.as_form = button(tr("As a form"), self.flip)
        for b in (self.as_form, button(tr("Filter…"), self.filter), button(tr("Keep this search…"), self.keep_search), button(tr("Fields…"), self.edit_fields), button(tr("Delete row"), self.delete), button(tr("New row"), self.new_row, name="go")):
            bar.addWidget(b)
        v.addLayout(bar)
        self.model = Rows(self)
        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setItemDelegate(Cells(self.view))
        self.view.setAlternatingRowColors(True)
        self.view.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.view.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed)
        self.view.horizontalHeader().setStretchLastSection(True)
        self.view.horizontalHeader().sectionClicked.connect(self.sort_by)
        self.view.horizontalHeader().setSectionsClickable(True)
        self.view.verticalHeader().setDefaultSectionSize(32)
        self.view.setAccessibleName(tr("Rows"))
        self.view.installEventFilter(self)
        self.form = Form(self)
        self.shows = QStackedWidget()
        self.shows.addWidget(self.view)
        self.shows.addWidget(self.form)
        v.addWidget(self.shows, 1)
        h.addLayout(v, 1)
        return w

    def eventFilter(self, o, e) -> bool:
        if o is self.view and e.type() == QEvent.KeyPress:
            if e.key() == Qt.Key_Delete:
                self.empty_cells()
                return True
            if e.matches(QKeySequence.Copy):
                self.copy_cells()
                return True
            if e.matches(QKeySequence.Paste):
                self.paste_cells()
                return True
        return False

    def dress(self) -> None:
        self.pages.setCurrentWidget(self.work if self.file else self.start)
        for w in (self.search, self.undo_btn, self.redo_btn):
            w.setVisible(self.file is not None)
        self.setWindowTitle(f"{self.file.path.stem} — {tr('Future Data')}" if self.file else tr("Future Data"))

    def say(self, t: str, bad: bool = False) -> None:
        self.foot.setText(("⚠ " if bad else "") + tr(t))
        if bad:
            QTimer.singleShot(6000, self.status)

    def status(self) -> None:
        if not self.file or not self.table:
            return self.foot.setText(tr("Everything is saved as you type."))
        r = self.model.rows
        t = [tr("{n} rows", n=f"{len(r):,}")]
        kinds = {f["name"]: f["kind"] for f in self.model.fields}
        t += [f"{tr('Total')} {n}: {DF.shown(kinds[n], x, self.file.meta['money'])}" for n, x in list(self.file.totals(self.table, r).items())[:4]]
        if self.filters or self.search.text().strip():
            t.append(tr("some rows are hidden"))
        self.foot.setText("   ·   ".join(t))
        self.undo_btn.setEnabled(bool(self.file.undo_steps))
        self.redo_btn.setEnabled(bool(self.file.redo_steps))

    # ---- what is on show
    def fill_tree(self) -> None:
        self.tree.clear()
        for what, name, items in (("table", tr("Tables"), self.file.tables), ("searches", tr("Searches"), [s["name"] for s in self.file.meta["searches"]]), ("forms", tr("Forms"), [s["name"] for s in self.file.meta["forms"]])):
            if not items and what != "table":
                continue
            top = QTreeWidgetItem([name])
            top.setFlags(Qt.ItemIsEnabled)
            f = top.font(0)
            f.setBold(True)
            top.setFont(0, f)
            self.tree.addTopLevelItem(top)
            for i in items:
                it = QTreeWidgetItem([i])
                it.setData(0, Qt.UserRole, (what, i))
                top.addChild(it)
                if what == "table" and i == self.table:
                    self.tree.setCurrentItem(it)
        self.tree.expandAll()

    def choose(self, it, _c=0) -> None:
        d = it.data(0, Qt.UserRole)
        if d:
            self.show_(*d)

    def show_(self, what: str, name: str) -> None:
        self.form_now, self.filters, self.sort, self.match, head = None, [], [], "all", name
        if what == "table":
            self.table = name
        else:
            s = next(s for s in self.file.meta[what] if s["name"] == name)
            self.table = s["table"]
            if what == "searches":
                self.filters, self.sort, self.match = [list(f) for f in s["filters"]], [list(x) for x in s["sort"]], s["match"]
            else:
                self.form_now = s
        self.head.setText(head)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.reload()
        self.view.resizeColumnsToContents()
        for c in range(self.model.columnCount()):
            self.view.setColumnWidth(c, max(90, min(280, self.view.columnWidth(c) + 18)))
        if what == "forms":
            self.shows.setCurrentWidget(self.form)
        elif what == "table" or self.shows.currentWidget() is self.form:
            self.shows.setCurrentWidget(self.view)
        self.form.at = 0
        self.form.build(self.form_now["fields"] if self.form_now else [], self.form_now["title"] if self.form_now else "")
        self.as_form.setText(tr("As a table") if self.shows.currentWidget() is self.form else tr("As a form"))

    def reload(self) -> None:
        if self.file is None:
            return
        try:
            self.model.load()
        except DataError as exc:
            return self.say(str(exc), True)
        self.status()
        if self.shows.currentWidget() is self.form:
            self.form.fill()

    def flip(self) -> None:
        if not self.table:
            return
        on = self.shows.currentWidget() is self.view
        if on:
            self.form.at = max(0, self.view.currentIndex().row())
            self.form.build(self.form_now["fields"] if self.form_now else [], self.form_now["title"] if self.form_now else self.table)
        self.shows.setCurrentWidget(self.form if on else self.view)
        self.as_form.setText(tr("As a table") if on else tr("As a form"))

    def sort_by(self, c: int) -> None:
        n = self.model.fields[c]["name"]
        now = next((d for s, d in self.sort if s == n), None)
        self.sort = [[n, False]] if now is None else [[n, True]] if now is False else []
        self.reload()

    def filter(self) -> None:
        if self.table and Filter(self).exec():
            self.reload()

    def keep_search(self) -> None:
        if not self.table:
            return
        n, ok = QInputDialog.getText(self, tr("Keep this search"), tr("Name for this search"), text=self.head.text() if self.head.text() != self.table else "")
        if ok and self.doing(lambda: self.file.save_search(n, self.table, self.filters, self.sort, self.match)):
            self.head.setText(n.strip())
            self.fill_tree()

    def doing(self, f):
        """Runs f and shows its mistake, if any. True when it worked."""
        try:
            f()
            return True
        except (DataError, OSError) as exc:
            QMessageBox.warning(self, APP, tr(str(exc)))
            return False

    def tree_menu(self, at) -> None:
        it = self.tree.itemAt(at)
        d = it.data(0, Qt.UserRole) if it else None
        if not d:
            return
        what, name = d
        m = QMenu(self)
        if what == "table":
            m.addAction(tr("Fields…"), lambda: (self.show_("table", name), self.edit_fields()))
            m.addAction(tr("Make a form…"), lambda: self.make_form(name))
            m.addAction(tr("Delete this table…"), lambda: self.drop(name))
        else:
            m.addAction(tr("Delete"), lambda: (self.file.forget_saved(what, name), self.fill_tree()))
        m.exec(self.tree.viewport().mapToGlobal(at))

    # ---- tables
    def new_table(self) -> None:
        d = Fields(self)
        if d.exec():
            self.table = d.table
            self.fill_tree()
            self.show_("table", d.table)

    def edit_fields(self) -> None:
        if not self.table:
            return self.new_table()
        d = Fields(self, self.table)
        if d.exec():
            self.table = d.table
            self.fill_tree()
            self.show_("table", d.table)

    def drop(self, name: str) -> None:
        n = len(self.file.rows(name))
        if QMessageBox.question(self, APP, tr("Delete the table {name} and its {n} rows? This can't be undone.", name=name, n=n)) == QMessageBox.Yes and self.doing(lambda: self.file.drop_table(name)):
            self.table = ""
            self.fill_tree()
            self.first()

    def make_form(self, table: str) -> None:
        d = QDialog(self)
        d.setWindowTitle(tr("New form"))
        v = QVBoxLayout(d)
        n = QLineEdit(tr("{table} form", table=table))
        v.addWidget(QLabel(tr("Name of the form")))
        v.addWidget(n)
        v.addWidget(QLabel(tr("Fields to show")))
        ticks = [QCheckBox(f["name"]) for f in self.file.fields(table)]
        for t in ticks:
            t.setChecked(True)
            v.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        v.addWidget(bb)
        if d.exec() and self.doing(lambda: self.file.save_form(n.text(), table, [t.text() for t in ticks if t.isChecked()])):
            self.fill_tree()
            self.show_("forms", n.text().strip())

    def first(self) -> None:
        if self.file.tables:
            self.show_("table", self.file.tables[0])
            self.fill_tree()
        else:
            self.table = ""
            self.head.setText(tr("Start with a new table"))
            self.model.load()
            self.status()

    # ---- rows
    def new_row(self) -> None:
        if not self.table:
            return self.new_table()
        if self.shows.currentWidget() is self.form:
            return self.form.step("new")
        i = self.model.index(len(self.model.rows), 0)
        self.view.setCurrentIndex(i)
        self.view.scrollTo(i)
        self.view.edit(i)

    def delete(self) -> None:
        if not self.table:
            return
        rs = {self.form.at} if self.shows.currentWidget() is self.form else {i.row() for i in self.view.selectionModel().selectedIndexes()}
        ids = [self.model.rows[r][0] for r in rs if r < len(self.model.rows)]
        if ids and self.doing(lambda: self.file.delete(self.table, ids)):
            self.reload()
            self.foot.setText(tr("{n} rows deleted. Ctrl+Z brings them back.", n=len(ids)))

    def picked(self):
        return sorted((i for i in self.view.selectionModel().selectedIndexes() if i.row() < len(self.model.rows)), key=lambda i: (i.row(), i.column()))

    def empty_cells(self) -> None:
        by: dict[int, dict] = {}
        for i in self.picked():
            by.setdefault(self.model.rows[i.row()][0], {})[self.model.fields[i.column()]["name"]] = None
        if by and self.doing(lambda: self.file.change(self.table, list(by.items()))):
            self.reload()

    def copy_cells(self) -> None:
        by: dict[int, list] = {}
        for i in self.picked():
            k = self.model.fields[i.column()]["kind"]
            by.setdefault(i.row(), []).append(self.model.words(i.row(), i.column()).replace("\t", " ").replace("\n", " ") if k != "yesno" else tr("yes") if self.model.rows[i.row()][i.column() + 1] else tr("no"))
        QApplication.clipboard().setText("\n".join("\t".join(r) for r in by.values()))

    def paste_cells(self) -> None:
        i = self.view.currentIndex()
        lines = [x.split("\t") for x in QApplication.clipboard().text().rstrip("\n").split("\n")]
        if not i.isValid() or not lines:
            return
        ch, fs, n = [], self.model.fields, len(self.model.rows)
        fresh = (self.file.run(f"SELECT ifnull(max(id),0) FROM {DF.q(self.table)}").fetchone()[0]) + 1
        for r, line in enumerate(lines, i.row()):
            v = {}
            for f, x in zip(fs[i.column():], line):
                if f["kind"] == "link":
                    x = next((k for k, w in self.model.links[f["name"]].items() if w.lower() == x.strip().lower()), None)
                v[f["name"]] = x
            ch.append((self.model.rows[r][0] if r < n else fresh + r - n, v))
        if self.doing(lambda: self.file.change(self.table, ch)):
            self.reload()

    def undo(self) -> None:
        if self.file and self.file.undo():
            self.reload()

    def redo(self) -> None:
        if self.file and self.file.redo():
            self.reload()

    # ---- files
    def ask_where(self, title: str, name: str) -> Path | None:
        docs = Path.home() / "Documents"
        p, _ = QFileDialog.getSaveFileName(self, tr(title), str((docs if docs.is_dir() else Path.home()) / (name + EXT)), tr("Future Data file (*.mydata)"))
        if not p:
            return None
        return Path(p) if p.lower().endswith(EXT) else Path(p + EXT)

    def use(self, file: DataFile) -> None:
        if self.file:
            self.file.close()
        self.file, self.table = file, ""
        old = self.set.value("recent") or []
        old = [old] if isinstance(old, str) else list(old)
        me = str(file.path.resolve())
        self.set.setValue("recent", [me] + [p for p in old if p != me][:11])
        self.fill_tree()
        self.first()
        self.dress()

    def open_path(self, p: Path) -> bool:
        if p.suffix.lower() in (".odb", ".csv", ".tsv", ".xlsx", ".ods", ".xls"):
            return self.bring_in(p)
        if not p.is_file():
            QMessageBox.warning(self, APP, tr("{name} isn't there any more.", name=p.name))
            return False
        return self.doing(lambda: self.use(DataFile(p)))

    def open(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, tr("Open"), str(Path.home() / "Documents"), tr("Databases (*.mydata *.odb *.sqlite *.sqlite3 *.db);;All files (*)"))
        if p:
            self.open_path(Path(p))

    def new(self) -> bool:
        p = self.ask_where(tr("Where to keep the new database"), tr("My data"))
        if p is None:
            return False

        def go():
            if self.file and self.file.path.exists() and p.exists() and p.samefile(self.file.path):
                raise DataError(tr("That file is open now. Choose another name."))
            p.unlink(missing_ok=True)                   # the save window has asked about replacing it
            self.use(DataFile(p))
        return self.doing(go)

    def from_template(self) -> None:
        from .gallery import choose
        t = choose(self, "data")
        if t is None:
            return
        p = self.ask_where(tr("Where to keep the new database"), t.name)
        if p is None:
            return

        def go():
            if self.file and self.file.path.exists() and p.exists() and p.samefile(self.file.path):
                raise DataError(tr("That file is open now. Choose another name."))
            p.unlink(missing_ok=True)
            t.make(p)
            self.use(DataFile(p))
        self.doing(go)

    def bring_in(self, p: Path | None = None) -> bool:
        if p is None:
            s, _ = QFileDialog.getOpenFileName(self, tr("Bring in a file"), str(Path.home() / "Documents"), tr("Lists and databases (*.csv *.tsv *.odb *.xlsx *.ods *.xls)"))
            if not s:
                return False
            p = Path(s)
        if self.file is None:
            to = self.ask_where(tr("Where to keep the new database"), p.stem)
            if to is None:
                return False
            if not self.doing(lambda: (to.unlink(missing_ok=True), self.use(DataFile(to)))):
                return False
        said = []

        def go():
            from .formats import FormatError
            try:
                if p.suffix.lower() == ".odb":
                    from .formats.odb import read
                    tables, lost = read(p)
                    for name, heads, kinds, rows in tables:
                        said.append(self.file.import_rows(name, heads, rows, kinds))
                    if lost:
                        from . import formats_note
                        formats_note.show(self, APP, p.name, lost)
                elif p.suffix.lower() in (".csv", ".tsv", ".txt"):
                    said.append(self.file.import_csv(p))
                else:
                    from .formats import read_sheet
                    from .workbook import Workbook
                    wb = Workbook.load(p) if p.suffix.lower() == ".xlsx" else read_sheet(p)
                    for si, s in enumerate(wb.sheets):
                        r, c = s.extent()
                        rows = [[("" if v is None else wb.display(si, a, b) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)) for b in range(c) for v in [wb.value(si, a, b)]] for a in range(r)]
                        rows = [x for x in rows if any(x)]
                        if len(rows) > 1:
                            said.append(self.file.import_rows(s.name, rows[0], rows[1:]))
            except FormatError as exc:
                raise DataError(str(exc)) from exc
            if not said:
                raise DataError(tr("There was nothing to bring in."))
        ok = self.doing(go)
        if said:
            self.fill_tree()
            self.show_("table", said[0][0])
            self.foot.setText(tr("Brought in: {what}", what=", ".join(tr("{table} ({n} rows)", table=t, n=n) for t, n in said)))
        return ok

    def out_name(self, ext: str) -> str:
        return str(Path.home() / "Documents" / (self.head.text().replace("/", "-") + ext))

    def send_csv(self) -> None:
        if self.table:
            p, _ = QFileDialog.getSaveFileName(self, tr("Send out as CSV"), self.out_name(".csv"), "CSV (*.csv)")
            if p and self.doing(lambda: self.file.export_csv(p, self.table, self.model.rows)):
                self.foot.setText(tr("Saved {name}", name=p))

    def page(self) -> QTextDocument:
        m, e = self.model, html.escape
        d = QTextDocument()
        head = "".join(f"<th align='left' bgcolor='#eeeeee'>{e(f['name'])}</th>" for f in m.fields)
        num = ("number", "money")
        rows = "".join("<tr>" + "".join(f"<td align='{'right' if f['kind'] in num else 'left'}'>{e(m.words(r, c))}</td>" for c, f in enumerate(m.fields)) + "</tr>" for r in range(len(m.rows)))
        d.setHtml(f"<h2>{e(self.head.text())}</h2><table border='0' cellspacing='0' cellpadding='4' width='100%' style='font-size:9pt'><thead><tr>{head}</tr></thead>{rows}</table>")
        return d

    def pdf(self) -> None:
        if self.table:
            p, _ = QFileDialog.getSaveFileName(self, tr("Send out as PDF"), self.out_name(".pdf"), "PDF (*.pdf)")
            if p:
                self.write_pdf(p)
                self.foot.setText(tr("Saved {name}", name=p))

    def write_pdf(self, p: str) -> None:
        from PySide6.QtPrintSupport import QPrinter
        pr = QPrinter(QPrinter.HighResolution)
        pr.setOutputFormat(QPrinter.PdfFormat)
        pr.setOutputFileName(p)
        pr.setPageOrientation(QPageLayout.Landscape if len(self.model.fields) > 5 else QPageLayout.Portrait)
        self.page().print_(pr)

    def print_(self) -> None:
        if self.table:
            from PySide6.QtPrintSupport import QPrintDialog, QPrinter
            pr = QPrinter(QPrinter.HighResolution)
            if QPrintDialog(pr, self).exec() == QDialog.Accepted:
                self.page().print_(pr)

    def copy(self) -> None:
        if self.file:
            p = self.ask_where(tr("Save a copy"), self.file.path.stem + " " + tr("copy"))
            if p and self.doing(lambda: self._not_me(p) or self.file.copy_to(p)):
                self.foot.setText(tr("Saved {name}", name=p))

    def _not_me(self, p: Path) -> None:
        if p.exists() and p.samefile(self.file.path):
            raise DataError(tr("That file is open now. Choose another name."))

    def as_template(self) -> None:
        if self.file:
            from .gallery import save_as_template
            save_as_template(self, "data", self.file.path.stem, self.file.copy_to)

    def money(self) -> None:
        if self.file:
            s, ok = QInputDialog.getItem(self, tr("Money sign"), tr("Show money with"), ["£", "€", "$", "¥", "₹", "zł ", tr("CHF ")], 0, True)
            if ok:
                self.file.meta["money"] = s[:5]
                self.file.keep()
                self.reload()

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        for u in e.mimeData().urls()[:1]:
            if u.isLocalFile():
                self.open_path(Path(u.toLocalFile()))

    def closeEvent(self, e) -> None:
        w = QApplication.focusWidget()
        if w is not None:
            w.clearFocus()                              # keeps what is still being typed
        self.set.setValue("size", self.size())
        if self.file:
            self.file.close()
        super().closeEvent(e)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("future-data")
    _look.apply(app, None)
    install(app)
    w = Data(next((a for a in app.arguments()[1:] if not a.startswith("--")), None))
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
