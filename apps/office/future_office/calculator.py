# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Calculator: standard, scientific, programmer, unit converter and graphs. The maths is in calcmath.py."""
from __future__ import annotations

import json
import math
import os
import re
import sys
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QLocale, QPointF, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QPushButton, QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from . import calcmath as C
from .glasslook import Glass, sheet
from .i18n import install, tr

APP = "Future Calculator"
MODES = ["standard", "scientific", "programmer", "convert", "graph"]
LINES = ["#f26b3a", "#2f7de1", "#1f9d63", "#a34fd0"]


class Entry(QLineEdit):
    """The line a sum is typed on."""
    equals, clear_all, older, newer, copy_answer = Signal(), Signal(), Signal(), Signal(), Signal()
    typed = Signal(str)

    def keyPressEvent(self, e) -> None:
        k = e.key()
        if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Equal) and not e.modifiers() & Qt.ControlModifier:
            self.equals.emit()
        elif k == Qt.Key_Escape:
            self.clear_all.emit()
        elif k == Qt.Key_Up:
            self.older.emit()
        elif k == Qt.Key_Down:
            self.newer.emit()
        elif e.matches(QKeySequence.Copy) and not self.hasSelectedText():
            self.copy_answer.emit()
        else:
            if e.text() and e.text().isprintable() and not e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
                self.typed.emit(e.text())
            super().keyPressEvent(e)


class Graph(QWidget):
    """y = f(x) for up to four sums. Drag to move, wheel or + and − to zoom, arrow keys to move, 0 to go back."""

    def __init__(self, dark: bool) -> None:
        super().__init__()
        self.dark = dark
        self.fs: list = [None] * len(LINES)
        self.home()
        self.at = None
        self.drag = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(320, 260)
        self.setAccessibleName(tr("Graph"))
        self.setAccessibleDescription(tr("Arrow keys move the graph, plus and minus zoom, 0 goes back to the middle."))

    def home(self) -> None:
        self.cx = self.cy = 0.0
        self.per = 1 / 40                               # how much one pixel is worth
        self.update()

    def to_x(self, px: float) -> float: return self.cx + (px - self.width() / 2) * self.per
    def to_px(self, x: float) -> float: return (x - self.cx) / self.per + self.width() / 2
    def to_py(self, y: float) -> float: return self.height() / 2 - (y - self.cy) / self.per

    def zoom(self, k: float, px=None, py=None) -> None:
        if not 1e-9 < self.per * k < 1e9:
            return
        px = self.width() / 2 if px is None else px
        py = self.height() / 2 if py is None else py
        dx, dy = px - self.width() / 2, self.height() / 2 - py
        self.cx += dx * self.per * (1 - k)
        self.cy += dy * self.per * (1 - k)
        self.per *= k
        self.update()

    def step(self) -> float:
        want = 70 * self.per
        p = 10 ** math.floor(math.log10(want))
        return next(m * p for m in (1, 2, 5, 10) if m * p >= want * .999)

    def curve(self, f) -> QPainterPath:
        path, on, last = QPainterPath(), False, None
        h = self.height()
        n = self.width() * 2
        for i in range(n + 1):
            y = f(self.to_x(i / 2))
            if y is None:
                on = False
                continue
            py = self.to_py(y)
            if on and abs(py - last) > h and (py < 0 or py > h) != (last < 0 or last > h) or on and (py < 0 < h < last or last < 0 < h < py):
                on = False                              # tan and 1/x jump: don't join the ends
            q = QPointF(i / 2, max(-3.0 * h, min(4.0 * h, py)))
            path.lineTo(q) if on else path.moveTo(q)
            on, last = True, py
        return path

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        box = QPainterPath()
        box.addRoundedRect(QRectF(.5, .5, w - 1, h - 1), 16, 16)
        p.setClipPath(box)
        p.fillPath(box, QColor(18, 22, 30, 215) if self.dark else QColor(255, 255, 255, 225))
        ink = QColor("#e8ecf2" if self.dark else "#1b2027")
        s = self.step()
        faint, font = QColor(ink), QFont(self.font())
        faint.setAlphaF(.14)
        font.setPixelSize(12)
        p.setFont(font)
        ox, oy = min(max(self.to_px(0), 0), w), min(max(self.to_py(0), 0), h)
        for k in range(math.floor(self.to_x(0) / s), math.ceil(self.to_x(w) / s) + 1):
            x = self.to_px(k * s)
            p.setPen(QPen(faint if k else ink, 1))
            p.drawLine(QPointF(x, 0), QPointF(x, h))
            if k:
                p.setPen(ink)
                p.drawText(QRectF(x - 40, min(oy + 3, h - 18), 80, 16), Qt.AlignCenter, f"{k * s:.10g}".replace("-", "−"))
        top, bottom = self.cy + h / 2 * self.per, self.cy - h / 2 * self.per
        for k in range(math.floor(bottom / s), math.ceil(top / s) + 1):
            y = self.to_py(k * s)
            p.setPen(QPen(faint if k else ink, 1))
            p.drawLine(QPointF(0, y), QPointF(w, y))
            if k:
                p.setPen(ink)
                p.drawText(QRectF(max(ox - 64, 2) if ox > 66 else ox + 4, y - 8, 60, 16), Qt.AlignVCenter | (Qt.AlignRight if ox > 66 else Qt.AlignLeft), f"{k * s:.10g}".replace("-", "−"))
        for f, c in zip(self.fs, LINES):
            if f:
                p.setPen(QPen(QColor(c).lighter(130) if self.dark else QColor(c), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(self.curve(f))
        if self.at is not None:
            x, said = self.to_x(self.at.x()), []
            for f, c in zip(self.fs, LINES):
                y = f(x) if f else None
                if y is not None:
                    p.setBrush(QColor(c))
                    p.setPen(QPen(Qt.white, 1.5))
                    if -9 < self.to_py(y) < h + 9:
                        p.drawEllipse(QPointF(self.at.x(), self.to_py(y)), 5, 5)
                    said.append(f"y = {y:.6g}".replace("-", "−"))
            if said:
                t = f"x = {x:.6g}   ".replace("-", "−") + "   ".join(said)
                r = QRectF(p.fontMetrics().boundingRect(t)).adjusted(-10, -5, 10, 5)
                r.moveTo(10, 10)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 190))
                p.drawRoundedRect(r, 9, 9)
                p.setPen(Qt.white)
                p.drawText(r, Qt.AlignCenter, t)
        p.end()

    def wheelEvent(self, e) -> None:
        self.zoom(.85 if e.angleDelta().y() > 0 else 1 / .85, e.position().x(), e.position().y())

    def mousePressEvent(self, e) -> None:
        self.drag = e.position()

    def mouseReleaseEvent(self, _e) -> None:
        self.drag = None

    def mouseMoveEvent(self, e) -> None:
        if self.drag is not None:
            d = e.position() - self.drag
            self.drag = e.position()
            self.cx -= d.x() * self.per
            self.cy += d.y() * self.per
        self.at = e.position()
        self.update()

    def leaveEvent(self, _e) -> None:
        self.at = None
        self.update()

    def keyPressEvent(self, e) -> None:
        k, m = e.key(), 40 * self.per
        if k in (Qt.Key_Left, Qt.Key_Right):
            self.cx += m if k == Qt.Key_Right else -m
        elif k in (Qt.Key_Up, Qt.Key_Down):
            self.cy += m if k == Qt.Key_Up else -m
        elif k in (Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus):
            return self.zoom(1 / .8 if k == Qt.Key_Minus else .8)
        elif k == Qt.Key_0:
            return self.home()
        else:
            return super().keyPressEvent(e)
        self.update()


class Calculator(QMainWindow):
    def __init__(self, start: str = "") -> None:
        super().__init__()
        self.setWindowTitle(tr("Future Calculator"))
        self.setWindowIcon(QIcon.fromTheme("future-calculator"))
        self.set = QSettings("Future OS", "Future Calculator")
        self.dark = _look.user_dark()
        self.accent = _look.colours()["accent"]
        self.point = QLocale().decimalPoint() if QLocale().decimalPoint() in ".," else "."
        self.gap = QLocale().groupSeparator() if self.point == "," else ","
        self.angle = self.set.value("angle", "deg")
        self.memory = None
        self.ans = None
        self.carry = ""             # the answer as it stands on the line, so the next sum uses it exactly
        self.done = False
        self.hist: list[dict] = []
        self.hi = -1
        self.keys: dict[str, QPushButton] = {}
        root = Glass(self.dark)
        root.setStyleSheet(sheet(self.dark, self.accent))
        self.setCentralWidget(root)
        out = QVBoxLayout(root)
        out.setContentsMargins(14, 12, 14, 14)
        out.setSpacing(10)
        out.addLayout(self._tabs())
        mid = QHBoxLayout()
        mid.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(10)
        self.screen = self._screen()
        left.addWidget(self.screen)
        self.pages = QStackedWidget()
        self.built: dict[str, QWidget] = {}
        left.addWidget(self.pages, 1)
        mid.addLayout(left, 1)
        self.side = self._history()
        mid.addWidget(self.side)
        out.addLayout(mid, 1)
        for i, m in enumerate(MODES):
            a = QAction(self)
            a.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            a.triggered.connect(lambda _=False, m=m: self.go(m))
            self.addAction(a)
        for keys, f in (("Ctrl+H", self.flip_history), ("Ctrl+M", lambda: self.mem("M+")), ("Ctrl+R", lambda: self.mem("MR")), ("Ctrl+L", lambda: self.mem("MC"))):
            a = QAction(self)
            a.setShortcut(QKeySequence(keys))
            a.triggered.connect(f)
            self.addAction(a)
        self.go(self.set.value("mode", "standard"))
        self.resize(self.set.value("size", QSize(430, 640)))
        self.load_history()
        if start:
            self.entry.setText(start)
            QTimer.singleShot(0, self.equals)
        self.entry.setFocus()

    # ---- parts of the window
    def _tabs(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(6)
        self.group = QButtonGroup(self)
        names = [tr("Standard"), tr("Scientific"), tr("Programmer"), tr("Converter"), tr("Graph")]
        for i, (m, n) in enumerate(zip(MODES, names)):
            b = QToolButton()
            b.setObjectName("tab")
            b.setText(n)
            b.setCheckable(True)
            b.setToolTip(tr("{n} (Ctrl+{i_1})", n=n, i_1=i + 1))
            b.clicked.connect(lambda _=False, m=m: self.go(m))
            self.group.addButton(b, i)
            row.addWidget(b)
        row.addStretch()
        self.hbtn = QToolButton()
        self.hbtn.setObjectName("tab")
        self.hbtn.setText(tr("History"))
        self.hbtn.setCheckable(True)
        self.hbtn.setToolTip(tr("Show or hide the history (Ctrl+H)"))
        self.hbtn.clicked.connect(self.flip_history)
        row.addWidget(self.hbtn)
        return row

    def _screen(self) -> QFrame:
        f = QFrame()
        f.setObjectName("pane")
        f.setLayoutDirection(Qt.LeftToRight)            # sums read left to right in every language
        v = QVBoxLayout(f)
        v.setContentsMargins(16, 10, 16, 10)
        v.setSpacing(2)
        self.note = QLabel(" ")
        self.note.setObjectName("note")
        self.entry = Entry()
        self.entry.setObjectName("entry")
        self.entry.setAlignment(Qt.AlignRight)
        self.entry.setAccessibleName(tr("Sum"))
        self.entry.setPlaceholderText("0")
        self.entry.setMaxLength(5000)
        self.answer = QLabel("0")
        self.answer.setObjectName("answer")
        self.answer.setAlignment(Qt.AlignRight)
        self.answer.setMinimumHeight(50)
        self.answer.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.answer.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.answer.setAccessibleName(tr("Answer"))
        for w in (self.note, self.entry, self.answer):
            v.addWidget(w)
        self.entry.equals.connect(self.equals)
        self.entry.clear_all.connect(self.clear)
        self.entry.older.connect(lambda: self.walk(1))
        self.entry.newer.connect(lambda: self.walk(-1))
        self.entry.copy_answer.connect(self.copy)
        self.entry.typed.connect(self.first_key)
        self.entry.textChanged.connect(self.preview)
        return f

    def _history(self) -> QFrame:
        f = QFrame()
        f.setObjectName("pane")
        f.setFixedWidth(250)
        v = QVBoxLayout(f)
        h = QHBoxLayout()
        t = QLabel(tr("History"))
        t.setStyleSheet("font-weight:bold; font-size:15px;")
        c = QToolButton()
        c.setObjectName("tab")
        c.setText(tr("Clear"))
        c.setToolTip(tr("Forget every sum in the list"))
        c.clicked.connect(self.forget)
        h.addWidget(t)
        h.addStretch()
        h.addWidget(c)
        v.addLayout(h)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setAccessibleName(tr("Earlier sums"))
        self.list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.hist_menu)
        self.list.itemActivated.connect(lambda it: self.reuse(it, "a"))
        self.list.itemDoubleClicked.connect(lambda it: self.reuse(it, "s"))
        v.addWidget(self.list)
        tip = QLabel(tr("Double-click to use a sum again. Right-click to copy."))
        tip.setObjectName("note")
        tip.setWordWrap(True)
        v.addWidget(tip)
        f.setVisible(self.set.value("history", "0") == "1")
        self.hbtn.setChecked(self.set.value("history", "0") == "1")
        return f

    def key(self, label: str, kind: str, do, spoken: str = "", tip: str = "") -> QPushButton:
        b = QPushButton("\u200e" + tr(label) if len(label) == 2 and label[0] == "M" else tr(label))      # M+, not +M, in Arabic
        b.setLayoutDirection(Qt.LeftToRight)            # or "(" is drawn as ")" in Arabic
        b.setObjectName(kind)
        b.setFocusPolicy(Qt.TabFocus)                   # a click leaves the typing line ready
        b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        b.setMinimumSize(38, 34)
        if spoken:
            b.setAccessibleName(spoken)
        if tip or spoken:
            b.setToolTip(tr(tip) or spoken)
        b.clicked.connect(do if callable(do) else lambda _=False, t=do: self.put(t))
        self.keys[label] = b
        return b

    def pad(self, rows) -> QGridLayout:
        g = QGridLayout()
        g.setSpacing(7)
        for r, line in enumerate(rows):
            for c, k in enumerate(line):
                if k is not None:
                    g.addWidget(self.key(*k), r, c)
        return g

    def digits(self):
        n = lambda d: (d, "key", d)
        o = lambda s, w: (s, "op", s, w)
        return [[("C", "fn", self.clear, tr("Clear"), tr("Clear (Esc)")), ("⌫", "fn", self.back, tr("Delete the last letter")), ("%", "fn", "%", tr("Per cent")), o("÷", tr("Divide"))],
                [n("7"), n("8"), n("9"), o("×", tr("Multiply"))], [n("4"), n("5"), n("6"), o("−", tr("Take away"))], [n("1"), n("2"), n("3"), o("+", tr("Add"))],
                [("±", "key", self.flip_sign, tr("Change the sign")), n("0"), (self.point, "key", self.point, tr("Decimal point")), ("=", "eq", self.equals, tr("Equals"), tr("Equals (Enter)"))]]

    def memory_row(self) -> QHBoxLayout:
        h = QHBoxLayout()
        h.setSpacing(7)
        for m, w in (("MC", tr("Clear the memory")), ("MR", tr("Put the memory on the line")), ("M+", tr("Add the answer to the memory")), ("M−", tr("Take the answer from the memory")), ("MS", tr("Keep the answer in the memory"))):
            b = self.key(m, "fn", lambda _=False, m=m: self.mem(m), w)
            b.setMaximumHeight(36)
            h.addWidget(b)
        return h

    def make_standard(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.addLayout(self.memory_row())
        top = self.pad([[("(", "fn", "(", tr("Open bracket")), (")", "fn", ")", tr("Close bracket")), ("√", "fn", "√", tr("Square root")), ("x²", "fn", "²", tr("Squared"))]])
        v.addLayout(top, 1)
        v.addLayout(self.pad(self.digits()), 5)
        return w

    def make_scientific(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.angles = {}
        for a, n, s in (("deg", tr("Deg"), tr("Degrees")), ("rad", tr("Rad"), tr("Radians")), ("grad", tr("Grad"), tr("Gradians"))):
            b = self.key(n, "fn", lambda _=False, a=a: self.set_angle(a), s)
            b.setCheckable(True)
            b.setChecked(a == self.angle)
            b.setMaximumHeight(34)
            self.angles[a] = b
            top.addWidget(b)
        v.addLayout(top)
        v.addLayout(self.memory_row())
        h = QHBoxLayout()
        h.setSpacing(12)
        f = lambda n, s, t=None: (n, "fn", t or n + "(", s)
        sci = [[f("sin", tr("Sine")), f("cos", tr("Cosine")), f("tan", tr("Tangent")), ("π", "fn", "π", tr("Pi"))],
               [f("sin⁻¹", tr("Inverse sine")), f("cos⁻¹", tr("Inverse cosine")), f("tan⁻¹", tr("Inverse tangent")), ("e", "fn", "e", tr("Euler's number"))],
               [f("sinh", tr("Hyperbolic sine")), f("cosh", tr("Hyperbolic cosine")), f("tanh", tr("Hyperbolic tangent")), ("|x|", "fn", "abs(", tr("Size without the sign"))],
               [f("ln", tr("Natural log")), f("log", tr("Log to base 10")), ("log₂", "fn", "log2(", tr("Log to base 2")), ("n!", "fn", "!", tr("Factorial"))],
               [("xʸ", "fn", "^", tr("To the power of")), ("x³", "fn", "³", tr("Cubed")), ("∛", "fn", "∛", tr("Cube root")), ("ʸ√x", "fn", "root(", tr("Any root: root(number; which root)"))],
               [("1/x", "fn", self.one_over, tr("One divided by this")), ("nCr", "fn", "nCr(", tr("Ways to choose: nCr(5; 2)")), ("mod", "fn", " mod ", tr("What is left after dividing")), ("ans", "fn", "ans", tr("The last answer"))]]
        h.addLayout(self.pad(sci), 1)
        r = QVBoxLayout()
        r.addLayout(self.pad([[("(", "fn", "(", tr("Open bracket")), (")", "fn", ")", tr("Close bracket")), ("√", "fn", "√", tr("Square root")), ("x²", "fn", "²", tr("Squared"))]]), 1)
        r.addLayout(self.pad(self.digits()), 5)
        h.addLayout(r, 1)
        v.addLayout(h, 1)
        return w

    def make_programmer(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.base, self.bits, self.signed = int(self.set.value("base", 10)), int(self.set.value("bits", 64)), self.set.value("signed", "1") == "1"
        g = QGridLayout()
        g.setSpacing(6)
        self.bases, self.based = {}, {}
        for i, (n, b, s) in enumerate((("HEX", 16, tr("Hexadecimal")), ("DEC", 10, tr("Decimal")), ("OCT", 8, tr("Octal")), ("BIN", 2, tr("Binary")))):
            k = self.key(n, "fn", lambda _=False, b=b: self.set_base(b), s)
            k.setCheckable(True)
            k.setFixedSize(64, 28)
            lab = QLabel("0")
            lab.setStyleSheet("font-family:monospace; font-size:13px;")
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            lab.setWordWrap(b == 2)
            lab.setAccessibleName(s)
            self.bases[b], self.based[b] = k, lab
            g.addWidget(k, i, 0)
            g.addWidget(lab, i, 1)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        h = QHBoxLayout()
        self.sizes = {}
        for n in (8, 16, 32, 64):
            k = self.key(tr("{n} bit", n=n), "fn", lambda _=False, n=n: self.set_bits(n))
            k.setCheckable(True)
            k.setFixedHeight(30)
            self.sizes[n] = k
            h.addWidget(k)
        self.sign = self.key("±", "fn", lambda: self.set_signed(not self.signed), tr("Numbers can be below zero"))
        self.sign.setText(tr("Signed"))
        self.sign.setCheckable(True)
        self.sign.setFixedHeight(30)
        h.addWidget(self.sign)
        v.addLayout(h)
        n = lambda d: (d, "key", d)
        o = lambda s, t, w: (s, "fn", f" {t} ", w)
        v.addLayout(self.pad([[o("AND", "AND", tr("Both bits on")), o("OR", "OR", tr("Either bit on")), o("XOR", "XOR", tr("One bit on, not both")), ("NOT", "fn", "NOT ", tr("Turn every bit over")), ("C", "fn", self.clear, tr("Clear")), ("⌫", "fn", self.back, tr("Delete the last letter"))],
                              [o("NAND", "NAND", tr("Not both bits on")), o("NOR", "NOR", tr("Neither bit on")), o("«", "<<", tr("Move the bits left")), o("»", ">>", tr("Move the bits right")), o("RoL", "ROL", tr("Turn the bits left")), o("RoR", "ROR", tr("Turn the bits right"))],
                              [n("A"), n("B"), n("7"), n("8"), n("9"), ("÷", "op", "÷", tr("Divide"))], [n("C "), n("D"), n("4"), n("5"), n("6"), ("×", "op", "×", tr("Multiply"))],
                              [n("E"), n("F"), n("1"), n("2"), n("3"), ("−", "op", "−", tr("Take away"))], [("(", "fn", "(", tr("Open bracket")), (")", "fn", ")", tr("Close bracket")), ("mod", "fn", " mod ", tr("What is left after dividing")), n("0"), ("=", "eq", self.equals, tr("Equals")), ("+", "op", "+", tr("Add"))]]), 1)
        self.pkeys = {d: b for d, b in ((b.text().strip(), b) for b in w.findChildren(QPushButton) if b.objectName() == "key")}
        self.programmer_look()
        return w

    def make_convert(self) -> QWidget:
        w = QFrame()
        w.setObjectName("pane")
        g = QGridLayout(w)
        g.setContentsMargins(18, 18, 18, 18)
        g.setVerticalSpacing(12)
        self.kind = QComboBox()
        self.kind.setAccessibleName(tr("What to convert"))
        for k in C.UNIT:
            self.kind.addItem(tr(k), k)
        self.kind.setMaxVisibleItems(20)
        self.ca, self.cb = QComboBox(), QComboBox()
        self.va, self.vb = QLineEdit("1"), QLineEdit()
        for x, n in ((self.ca, tr("From")), (self.cb, tr("To")), (self.va, tr("Number to convert")), (self.vb, tr("Converted number"))):
            x.setAccessibleName(n)
        for x in (self.va, self.vb):
            x.setObjectName("field")
            x.setLayoutDirection(Qt.LeftToRight)
        self.vb.setReadOnly(True)
        swap = self.key("⇅", "fn", self.swap, tr("Swap them round"))
        swap.setFixedSize(54, 38)
        self.all = QLabel()
        self.all.setObjectName("note")
        self.all.setWordWrap(True)
        self.all.setTextInteractionFlags(Qt.TextSelectableByMouse)
        g.addWidget(self.kind, 0, 0, 1, 2)
        g.addWidget(self.va, 1, 0)
        g.addWidget(self.ca, 1, 1)
        g.addWidget(swap, 2, 0, 1, 2, Qt.AlignCenter)
        g.addWidget(self.vb, 3, 0)
        g.addWidget(self.cb, 3, 1)
        g.addWidget(self.all, 4, 0, 1, 2)
        g.setRowStretch(5, 1)
        self.kind.currentIndexChanged.connect(self.fill_units)
        for c in (self.ca, self.cb):
            c.currentIndexChanged.connect(self.converted)
        self.va.textChanged.connect(self.converted)
        self.fill_units()
        return w

    def make_graph(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        self.graph = Graph(self.dark)
        g = QGridLayout()
        g.setSpacing(6)
        self.fx = []
        for i, c in enumerate(LINES):
            e = QLineEdit(self.set.value(f"graph{i}", "sin(x)" if i == 0 else ""))
            e.setObjectName("field")
            e.setLayoutDirection(Qt.LeftToRight)
            e.setPlaceholderText(("x^2", "2x+1", "1/x", "√x")[i])
            e.setAccessibleName(tr("Line {n}: y equals", n=i + 1))
            e.setStyleSheet(f"border-left:6px solid {c};")
            e.textChanged.connect(self.draw)
            self.fx.append(e)
            g.addWidget(e, i // 2, i % 2)
        v.addLayout(g)
        self.gnote = QLabel(" ")
        self.gnote.setObjectName("note")
        v.addWidget(self.gnote)
        v.addWidget(self.graph, 1)
        h = QHBoxLayout()
        for t, f, s in (("−", lambda: self.graph.zoom(1.25), tr("Zoom out")), ("+", lambda: self.graph.zoom(.8), tr("Zoom in")), ("⌂", self.graph.home, tr("Back to the middle"))):
            b = self.key(t, "fn", f, s)
            b.setFixedHeight(34)
            h.addWidget(b)
        v.addLayout(h)
        self.draw()
        return w

    # ---- moving about
    def go(self, mode: str) -> None:
        if mode not in MODES:
            mode = "standard"
        self.mode = mode
        if mode not in self.built:
            w = getattr(self, "make_" + mode)()
            if mode != "convert":
                w.setLayoutDirection(Qt.LeftToRight)
            self.built[mode] = w
            self.pages.addWidget(w)
        self.pages.setCurrentWidget(self.built[mode])
        self.group.button(MODES.index(mode)).setChecked(True)
        self.screen.setVisible(mode in ("standard", "scientific", "programmer"))
        need = {"standard": 430, "scientific": 700, "programmer": 560, "convert": 470, "graph": 640}[mode] + (262 if self.side.isVisible() else 0)
        if self.width() < need:
            self.resize(need, self.height())
        self.set.setValue("mode", mode)
        self.clear()
        if self.screen.isVisible():
            self.entry.setFocus()

    def flip_history(self) -> None:
        on = not self.side.isVisibleTo(self)
        self.side.setVisible(on)
        self.hbtn.setChecked(on)
        self.set.setValue("history", "1" if on else "0")
        if not self.isMaximized():
            self.resize(self.width() + (262 if on else -262), self.height())

    # ---- typing
    def put(self, t: str) -> None:
        t = t if t.strip() and t not in ("C ",) else t.strip()
        t = "C" if t == "C " else t
        self.first_key(t)
        self.entry.insert(t)
        self.entry.setFocus()

    def first_key(self, t: str) -> None:
        """After an answer, a number starts again and a sign carries on with the answer."""
        if self.done:
            self.done = False
            if re.match(r"[\w.,(√∛π]", t.strip()) and t.strip().lower() not in ("and", "or", "xor", "nand", "nor", "mod", "rol", "ror"):
                self.entry.clear()
                self.carry = ""

    def back(self) -> None:
        self.done = False
        self.entry.backspace()
        self.entry.setFocus()

    def clear(self) -> None:
        self.done, self.carry, self.hi = False, "", -1
        self.entry.clear()
        self.preview()

    def flip_sign(self) -> None:
        t = self.entry.text()
        m = re.fullmatch(r"−\((.*)\)", t)
        plain = re.fullmatch(r"[-−]?[\d.,]+", t)
        self.done = False
        self.entry.setText(m[1] if m and m[1].count("(") == m[1].count(")") else (t[1:] if t[:1] in "-−" else "−" + t) if plain else f"−({t})" if t else "−")

    def one_over(self) -> None:
        t = self.entry.text()
        self.done = False
        self.entry.setText(f"1/({t})" if t else "1/")

    # ---- working out
    def reading(self, t: str) -> str:
        """What is on the line, in the form the maths reads."""
        if self.carry and t.startswith(self.carry) and not re.match(r"[\d.,eE]", t[len(self.carry):]):
            t = "(ans)" + t[len(self.carry):]
        if self.point == ",":
            t = re.sub(r"(?<=\d)[.\u202f\u00a0](?=\d{3}(?!\d))", "", t).replace(",", ".")
        return t

    def shown(self, v, digits: int = 16) -> str:
        return C.show(v, digits, self.gap, self.point)

    def value(self, t: str):
        if self.mode == "programmer":
            return self.prog().work_out(t)
        r = self.reading(t)
        names = {"ans": self.ans if self.ans is not None else C.Fraction(0)}
        try:
            return C.work_out(r, self.angle, names)
        except C.CalcError:
            w = C.words(r)
            if w == r.strip():
                raise
            return C.work_out(w, self.angle, names)

    def prog(self) -> C.Programmer:
        return C.Programmer(self.base, self.bits, self.signed)

    def say(self, t: str, small: bool = False) -> None:
        self.answer.setText(t)
        f = QFont(self.answer.font())
        for px in (17,) if small else (38, 32, 27, 22, 18, 15):
            f.setPixelSize(px)
            from PySide6.QtGui import QFontMetrics
            if QFontMetrics(f).horizontalAdvance(t) < max(120, self.answer.width() - 4):
                break
        self.answer.setStyleSheet(f"font-size:{px}px;")

    def preview(self) -> None:
        t = self.entry.text()
        self.note.setText({"standard": "", "scientific": {"deg": tr("Degrees"), "rad": tr("Radians"), "grad": tr("Gradians")}.get(self.angle, ""), "programmer": ""}.get(self.mode, "") + ("   M" if self.memory is not None else "") or " ")
        if self.mode in ("convert", "graph"):
            return
        if not t.strip():
            self.say("0")
            if self.mode == "programmer":
                self.show_bases(0)
            return
        try:
            v = self.value(t)
        except C.CalcError:
            return                                      # not finished yet: keep the last answer on show
        self.say(self.prog().show(v) if self.mode == "programmer" else self.shown(v))
        if self.mode == "programmer":
            self.show_bases(v)
        else:
            q = C.fraction(v)
            if q:
                self.note.setText(f"{self.note.text().strip()}   = {q}".strip())

    def equals(self) -> None:
        t = self.entry.text().strip()
        if not t:
            return
        try:
            v = self.value(t)
        except C.CalcError as exc:
            self.say(tr(str(exc)), True)
            self.speak(tr(str(exc)))
            return
        if self.mode == "programmer":
            a, plain = self.prog().show(v), self.prog().show(v, group=False)
            self.show_bases(v)
        else:
            a, plain = self.shown(v), C.plain(v).replace(".", self.point)
            self.ans = v
        self.say(a)
        self.speak(a)
        self.remember(t, a, plain)
        self.entry.setText(plain)
        self.carry = plain if self.mode != "programmer" else ""
        self.done = True
        self.hi = -1

    def speak(self, t: str) -> None:
        """Lets a screen reader say the answer."""
        self.answer.setAccessibleDescription(t)
        try:
            from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent
            QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self.answer, t))
        except (ImportError, TypeError):
            pass

    def copy(self) -> None:
        t = self.answer.text().replace("−", "-")
        if self.gap and self.mode != "programmer":
            t = t.replace(self.gap, "")
        QApplication.clipboard().setText(t.replace(" ", "") if self.mode == "programmer" else t)
        self.note.setText(tr("Copied"))

    def mem(self, m: str) -> None:
        if self.mode not in ("standard", "scientific"):
            return
        if m == "MC":
            self.memory = None
        elif m == "MR":
            if self.memory is not None:
                self.put(C.plain(self.memory).replace(".", self.point))
        else:
            try:
                v = self.value(self.entry.text())
            except C.CalcError as exc:
                return self.say(tr(str(exc)), True)
            old = self.memory if self.memory is not None else C.Fraction(0)
            self.memory = v if m == "MS" else C.add(old, v) if m == "M+" else C.sub(old, v)
        self.preview()

    def set_angle(self, a: str) -> None:
        self.angle = a
        self.set.setValue("angle", a)
        for k, b in self.angles.items():
            b.setChecked(k == a)
        self.preview()

    # ---- programmer
    def programmer_look(self) -> None:
        for b, k in self.bases.items():
            k.setChecked(b == self.base)
        for n, k in self.sizes.items():
            k.setChecked(n == self.bits)
        self.sign.setChecked(self.signed)
        for d, b in self.pkeys.items():
            b.setEnabled(int(d, 16) < self.base)

    def show_bases(self, v: int) -> None:
        p = self.prog()
        for b, lab in self.based.items():
            lab.setText(p.show(v, b))

    def _change(self, **k) -> None:
        try:
            v = self.value(self.entry.text())
        except C.CalcError:
            v = None
        for a, b in k.items():
            setattr(self, a, b)
            self.set.setValue(a, ("1" if b else "0") if isinstance(b, bool) else b)
        self.programmer_look()
        if v is not None:
            self.entry.setText(self.prog().show(self.prog().fit(v), group=False))
        self.preview()

    def set_base(self, b: int) -> None: self._change(base=b)
    def set_bits(self, n: int) -> None: self._change(bits=n)
    def set_signed(self, on: bool) -> None: self._change(signed=on)

    # ---- converter
    def fill_units(self) -> None:
        k = self.kind.currentData()
        for c, i in ((self.ca, 0), (self.cb, 1)):
            c.blockSignals(True)
            c.clear()
            for u in C.UNIT[k]:
                c.addItem(tr(u), u)
            c.setCurrentIndex(i)
            c.blockSignals(False)
        self.converted()

    def swap(self) -> None:
        a, b = self.ca.currentIndex(), self.cb.currentIndex()
        self.ca.setCurrentIndex(b)
        self.cb.setCurrentIndex(a)

    def converted(self) -> None:
        k, a, b = self.kind.currentData(), self.ca.currentData(), self.cb.currentData()
        try:
            v = C.work_out(self.reading(self.va.text()))
            self.vb.setText(self.shown(C.convert(v, k, a, b), 12))
            rest = [u for u in C.UNIT[k] if u not in (a, b)][:8]
            self.all.setText("\n".join(f"= {self.shown(C.convert(v, k, a, u), 8)} {tr(u)}" for u in rest))
        except C.CalcError as exc:
            self.vb.setText("")
            self.all.setText(tr(str(exc)))

    # ---- graph
    def draw(self) -> None:
        note = " "
        for i, e in enumerate(self.fx):
            t = e.text().strip()
            self.set.setValue(f"graph{i}", t)
            self.graph.fs[i] = None
            if t:
                try:
                    self.graph.fs[i] = C.plot(self.reading(t), "rad")
                except C.CalcError as exc:
                    note = tr("Line {n}: {why}", n=i + 1, why=tr(str(exc)))
        self.gnote.setText(tr(note))
        self.graph.update()

    # ---- history
    @property
    def store(self) -> Path:
        return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "future-calculator" / "history.json"

    def load_history(self) -> None:
        try:
            h = json.loads(self.store.read_text(encoding="utf-8"))
            self.hist = [x for x in h if isinstance(x, dict) and all(isinstance(x.get(k), str) for k in ("s", "a", "p"))][:200]
        except (OSError, ValueError, TypeError):
            self.hist = []
        for x in self.hist:
            self.list.addItem(self.item(x))

    def item(self, x: dict) -> QListWidgetItem:
        it = QListWidgetItem(f"{x['s']}\n= {x['a']}")
        it.setTextAlignment(Qt.AlignRight)
        it.setData(Qt.UserRole, x)
        return it

    def remember(self, s: str, a: str, plain: str) -> None:
        x = {"s": s, "a": a, "p": plain}
        if s.replace("−", "-") == plain or self.hist and self.hist[0] == x:
            return
        self.hist.insert(0, x)
        self.list.insertItem(0, self.item(x))
        while len(self.hist) > 200:
            self.hist.pop()
            self.list.takeItem(self.list.count() - 1)
        self.save_history()

    def save_history(self) -> None:
        try:
            self.store.parent.mkdir(parents=True, exist_ok=True)
            t = self.store.with_suffix(".tmp")
            t.write_text(json.dumps(self.hist, ensure_ascii=False), encoding="utf-8")
            t.replace(self.store)
        except OSError:
            pass

    def forget(self) -> None:
        self.hist = []
        self.list.clear()
        self.save_history()

    def walk(self, by: int) -> None:
        n = self.hi + by
        if -1 <= n < len(self.hist):
            self.hi = n
            self.done, self.carry = False, ""
            self.entry.setText(self.hist[n]["s"] if n >= 0 else "")

    def reuse(self, it, what: str) -> None:
        x = it.data(Qt.UserRole)
        if self.mode in ("convert", "graph"):
            self.go("standard")
        self.done, self.carry = False, ""
        if what == "s":
            self.entry.setText(x["s"])
        else:
            self.entry.insert(x["p"])
        self.entry.setFocus()

    def hist_menu(self, at) -> None:
        it = self.list.itemAt(at)
        if it is None:
            return
        x, m = it.data(Qt.UserRole), QMenu(self)
        m.addAction(tr("Copy the answer"), lambda: QApplication.clipboard().setText(x["p"]))
        m.addAction(tr("Copy the sum and answer"), lambda: QApplication.clipboard().setText(f"{x['s']} = {x['a']}"))
        m.addAction(tr("Use the answer"), lambda: self.reuse(it, "a"))
        m.addAction(tr("Use the sum again"), lambda: self.reuse(it, "s"))
        m.exec(self.list.mapToGlobal(at))

    # ---- window
    def keyPressEvent(self, e) -> None:
        if self.screen.isVisible() and e.text() and e.text().isprintable() and not self.entry.hasFocus():
            self.entry.setFocus()
            self.entry.keyPressEvent(e)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.screen.isVisible():
            self.equals()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e) -> None:
        self.set.setValue("size", self.size())
        super().closeEvent(e)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setDesktopFileName("future-calculator")
    _look.apply(app, None)
    install(app)
    w = Calculator(" ".join(a for a in app.arguments()[1:] if not a.startswith("--")))
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
