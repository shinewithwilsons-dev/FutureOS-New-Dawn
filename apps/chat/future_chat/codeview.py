# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The panel beside a code chat: Plan, Files, Changes, Terminal and Git.

It only draws and asks. What it asks for is done by the window (workspace.py), so everything here can be tested alone.
"""
from __future__ import annotations

import os
import re

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QKeySequence, QShortcut, QTextCursor, QTextFormat
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPlainTextEdit,
                               QScrollArea, QSizePolicy, QSplitter, QTabWidget, QTextEdit, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import approve, checkpoint, highlight
from .widgets import OneLine, push, small, tool
from future_lang import tr

MARKS = {"todo": "○", "doing": "◐", "done": "✓", "skipped": "–"}
AROUND = 3                                       # lines shown before and after a change
MOST_LINES = 400                                 # of one change
KINDS = {"new": "new", "changed": "changed", "deleted": "deleted", "renamed": "renamed", "conflict": "both changed it"}


def words_of(data: list[bytes]) -> str:
    return b"".join(data).decode("utf-8", "replace").replace("\r\n", "\n").rstrip("\n")


class Sheet(QPlainTextEdit):
    """Code to read: fixed letters, no wrapping, lines coloured."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setObjectName("sheet")
        self.setProperty("code", "true")
        self.setReadOnly(True)
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setAccessibleName(tr(name))
        self.ensurePolished()
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)

    def colour(self, first: int, count: int, colour: QColor) -> None:
        marks = self.extraSelections()
        for n in range(first, first + count):
            s = QTextEdit.ExtraSelection()
            s.format.setBackground(colour)
            s.format.setProperty(QTextFormat.FullWidthSelection, True)
            s.cursor = QTextCursor(self.document().findBlockByNumber(n))
            marks.append(s)
        self.setExtraSelections(marks)

    def fit(self) -> None:
        """As high as its lines, with room for the bar that scrolls sideways."""
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFixedHeight(QFontMetrics(self.font()).lineSpacing() * max(self.blockCount(), 1) + 30)

    def changeEvent(self, e) -> None:                         # noqa: N802
        super().changeEvent(e)
        if e.type() in (QEvent.FontChange, QEvent.StyleChange):
            self.setTabStopDistance(QFontMetrics(self.font()).horizontalAdvance(" ") * 4)
            if self.minimumHeight() == self.maximumHeight():
                self.fit()

    def wheelEvent(self, e) -> None:                          # noqa: N802 - up and down belong to the page around it
        if self.verticalScrollBar().maximum() > 0 or e.angleDelta().x():
            super().wheelEvent(e)
        else:
            e.ignore()


class HunkView(QFrame):
    """One change: before on the left, after on the right."""
    accept = Signal()
    reject = Signal()
    comment = Signal(str)

    def __init__(self, c: checkpoint.Change, h: checkpoint.Hunk, before: list[bytes], after: list[bytes], number: int, dark: bool) -> None:
        super().__init__()
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 10)
        v.setSpacing(6)
        row = QHBoxLayout()
        at = h.b + 1
        head = small(tr("Line {at}", at=at) + (f" to {at + len(h.new) - 1}" if len(h.new) > 1 else "") + f"   +{len(h.new)}  −{len(h.old)}", "note")
        head.setWordWrap(False)
        row.addWidget(head)
        row.addStretch()
        row.addWidget(tool("Comment", self._write, "Tell Ultron what to change here"))
        row.addWidget(tool("Put back", self.reject.emit, tr("Put change {number} back as it was", number=number)))
        row.addWidget(tool("Keep", self.accept.emit, tr("Keep change {number}", number=number)))
        v.addLayout(row)
        start_a, start_b = max(h.a - AROUND, 0), max(h.b - AROUND, 0)
        lead = min(h.a - start_a, h.b - start_b)
        tail_a, tail_b = before[h.a + len(h.old):h.a + len(h.old) + AROUND], after[h.b + len(h.new):h.b + len(h.new) + AROUND]
        sides = QHBoxLayout()
        sides.setSpacing(6)
        red, green, gap = (QColor("#4a2325"), QColor("#1d3f2a"), QColor("#26292e")) if dark else (QColor("#fde7e4"), QColor("#dff3e4"), QColor("#f0f1f4"))
        tall = max(len(h.old), len(h.new))
        self.sheets = []
        both = [x for x in [*before[h.a - lead:h.a], *h.old, *h.new, *tail_a, *tail_b] if x.strip()]      # indentation they all have only takes room
        deep = min((len(x) - len(x.lstrip(b" ")) for x in both), default=0)
        for name, whole, part, first, tail, colour in (("Before", before, h.old, h.a, tail_a, red), ("After", after, h.new, h.b, tail_b, green)):
            if not whole:
                continue
            s = Sheet(tr("{what}, change {number} in {file}", what=name, number=number, file=c.name))
            pad = tall - len(part) if before and after else 0
            shown, blank = part[:MOST_LINES], min(pad, MOST_LINES)
            rows = [words_of([x]) for x in whole[first - lead:first]] + [words_of([x]) for x in shown] + [""] * blank
            rows += [f"… {len(part) - MOST_LINES} more lines"] if len(part) > MOST_LINES else [words_of([x]) for x in tail]
            s.setPlainText("\n".join(x[deep:] if x[:deep].isspace() else x for x in rows))
            s.colour(lead, len(shown), colour)
            if pad:
                s.colour(lead + len(shown), blank, gap)
            s.fit()
            sides.addWidget(s, 1)
            self.sheets.append(s)
        if len(self.sheets) == 2:
            a, b = (x.horizontalScrollBar() for x in self.sheets)
            a.valueChanged.connect(b.setValue)
            b.valueChanged.connect(a.setValue)
        v.addLayout(sides)
        self.write = QLineEdit()
        self.write.setPlaceholderText(tr("What should Ultron change here? Enter adds it"))
        self.write.setAccessibleName(tr("Comment on change {number}", number=number))
        self.write.returnPressed.connect(self._said)
        self.write.hide()
        v.addWidget(self.write)

    def _write(self) -> None:
        self.write.show()
        self.write.setFocus()

    def _said(self) -> None:
        if self.write.text().strip():
            self.comment.emit(self.write.text().strip())
            self.write.clear()
            self.write.hide()


class PlanTab(QWidget):
    changed = Signal(list)                       # the steps, edited by the user
    start = Signal()
    aloud = Signal()

    def __init__(self) -> None:
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)
        self.about = small("", "note")
        v.addWidget(self.about)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("The plan"))
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.list.itemChanged.connect(lambda _i: self._send())
        self.list.model().rowsMoved.connect(lambda *_a: self._send())
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.b_add = tool("Add a step", self.add)
        self.b_gone = tool("Remove", self.remove, "Remove the chosen step")
        row.addWidget(self.b_add)
        row.addWidget(self.b_gone)
        row.addStretch()
        self.b_aloud = tool("Read aloud", self.aloud.emit, "Read the plan aloud")
        row.addWidget(self.b_aloud)
        self.b_go = push("Approve and start", self.start.emit, primary=True)
        row.addWidget(self.b_go)
        v.addLayout(row)
        QShortcut(QKeySequence("Delete"), self.list, context=Qt.WidgetShortcut, activated=self.remove)

    def set(self, plan: list[dict], agreed: bool, mode: str, busy: bool) -> None:
        self.list.blockSignals(True)
        at = self.list.currentRow()
        self.list.clear()
        for n, s in enumerate(plan, 1):
            i = QListWidgetItem(f"{MARKS[s['state']]}  {s['text']}")
            i.setData(Qt.UserRole, dict(s))
            i.setData(Qt.AccessibleTextRole, tr("Step {n}, {x}: {s_text}", n=n, x='not started' if s['state'] == 'todo' else s['state'], s_text=s['text']))
            i.setFlags(i.flags() | (Qt.ItemIsEditable if not busy else Qt.NoItemFlags))
            self.list.addItem(i)
        self.list.setCurrentRow(min(at, len(plan) - 1))
        self.list.blockSignals(False)
        done = sum(s["state"] == "done" for s in plan)
        left = any(s["state"] in ("todo", "doing") for s in plan)
        self.about.setText(tr("Ultron's plan will be listed here. Choose “Plan first” at the top, then say what you want done.") if not plan else
                           tr("Read the plan. Double-click a step to change it, or drag it to another place. Nothing is changed until you approve.") if not agreed else
                           tr("{done} of {plan} steps done.", done=done, plan=len(plan)))
        for b in (self.b_add, self.b_gone):
            b.setEnabled(not busy)
        self.b_aloud.setVisible(bool(plan))
        self.b_go.setVisible(bool(plan) and left)
        self.b_go.setText(tr("Go on") if agreed else tr("Approve and start"))
        self.b_go.setEnabled(not busy)

    def _steps(self) -> list[dict]:
        out = []
        for n in range(self.list.count()):
            i = self.list.item(n)
            text = i.text().strip()
            for m in MARKS.values():
                text = text.removeprefix(m).strip() if text.startswith(m + " ") else text
            if text:
                out.append({"text": text, "state": (i.data(Qt.UserRole) or {}).get("state", "todo")})
        return out

    def _send(self) -> None:
        self.changed.emit(self._steps())

    def add(self) -> None:
        self.changed.emit([*self._steps(), {"text": "New step", "state": "todo"}])
        self.list.setCurrentRow(self.list.count() - 1)
        self.list.editItem(self.list.currentItem())

    def remove(self) -> None:
        if self.list.currentRow() >= 0 and self.b_gone.isEnabled():
            self.list.takeItem(self.list.currentRow())
            self._send()


class FilesTab(QWidget):
    mention = Signal(str)
    edit = Signal(str)                           # open in the text editor
    wanted = Signal(str)                         # show this file

    def __init__(self, dark: bool) -> None:
        super().__init__()
        self.dark, self.names, self.now = dark, [], ""
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("Find a file"))
        self.filter.setClearButtonEnabled(True)
        self.filter.setAccessibleName(tr("Find a file"))
        self.filter.textChanged.connect(lambda _t: self._fill())
        v.addWidget(self.filter)
        split = QSplitter(Qt.Vertical)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName(tr("Files"))
        self.tree.itemClicked.connect(self._open)
        self.tree.itemActivated.connect(self._open)
        split.addWidget(self.tree)
        low = QWidget()
        w = QVBoxLayout(low)
        w.setContentsMargins(0, 6, 0, 0)
        row = QHBoxLayout()
        self.name = OneLine()
        row.addWidget(self.name, 1)
        row.addWidget(tool("Mention", lambda: self.mention.emit(self.now), "Add this file to your message, as @name"))
        row.addWidget(tool("Edit", lambda: self.edit.emit(self.now), "Open this file in the text editor"))
        w.addLayout(row)
        self.text = QTextEdit()
        self.text.setObjectName("sheet")
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QTextEdit.NoWrap)
        self.text.setAccessibleName(tr("The file"))
        w.addWidget(self.text, 1)
        split.addWidget(low)
        split.setSizes([300, 400])
        self.low = low
        low.hide()
        v.addWidget(split, 1)

    def set(self, names: list[str]) -> None:
        if names != self.names:
            self.names = names
            self._fill()

    def _fill(self) -> None:
        part = self.filter.text().strip().lower()
        names = [n for n in self.names if part in n.lower()][:3000]
        opened = {self._path(i) for i in self._items() if i.isExpanded()}
        self.tree.clear()
        tops: dict[str, QTreeWidgetItem] = {}

        def folder(path: str) -> QTreeWidgetItem:
            if path not in tops:
                up, _, last = path.rpartition("/")
                tops[path] = i = QTreeWidgetItem(folder(up) if up else self.tree, [last + "/"])
                i.setData(0, Qt.UserRole, path + "/")
                i.setExpanded(bool(part) or path + "/" in opened)
            return tops[path]
        for n in sorted(names, key=lambda n: ([(0, p.lower()) for p in n.split("/")[:-1]] + [(1, n.rpartition("/")[2].lower())])):
            up, _, last = n.rpartition("/")
            QTreeWidgetItem(folder(up) if up else self.tree, [last]).setData(0, Qt.UserRole, n)
        for p, i in tops.items():
            i.setExpanded(bool(part) or p + "/" in opened)

    def _items(self):
        todo = [self.tree.topLevelItem(n) for n in range(self.tree.topLevelItemCount())]
        while todo:
            i = todo.pop()
            yield i
            todo += [i.child(n) for n in range(i.childCount())]

    @staticmethod
    def _path(i: QTreeWidgetItem) -> str:
        return i.data(0, Qt.UserRole) or ""

    def _open(self, i: QTreeWidgetItem, _c: int = 0) -> None:
        if self._path(i).endswith("/"):
            i.setExpanded(not i.isExpanded())
        else:
            self.wanted.emit(self._path(i))

    def show_file(self, name: str, text: str, lang: str, line: int = 0) -> None:
        self.now = name
        self.name.setText(name)
        self.low.show()
        big = len(text) > 300_000
        if big:
            self.text.setPlainText(text[:2_000_000])
        else:
            self.text.setHtml(f'<pre style="font-family:JetBrains Mono,monospace; font-size:12px">{highlight.html(text, lang, self.dark)}</pre>')
        if line:
            c = QTextCursor(self.text.document())
            c.movePosition(QTextCursor.Down, QTextCursor.MoveAnchor, max(line - 1, 0))
            self.text.setTextCursor(c)
            self.text.ensureCursorVisible()


class ChangesTab(QWidget):
    accept = Signal(object, object)              # change (None: all), hunk (None: the whole file)
    reject = Signal(object, object)
    comment = Signal(object, object, str)
    send = Signal()
    forget = Signal()                            # drop the comments
    back = Signal()                              # undo the last rewind

    def __init__(self, dark: bool) -> None:
        super().__init__()
        self.dark, self.changes, self.read, self.now = dark, [], lambda _ident: b"", ""
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)
        row = QHBoxLayout()
        self.about = small("", "note")
        row.addWidget(self.about, 1)
        self.b_back = push("Undo the rewind", self.back.emit)
        self.b_none = push("Put all back…", lambda: self.reject.emit(None, None))
        self.b_all = push("Keep all", lambda: self.accept.emit(None, None), primary=True)
        for b in (self.b_back, self.b_none, self.b_all):
            row.addWidget(b)
        v.addLayout(row)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Changed files"))
        self.list.currentItemChanged.connect(lambda i, _was: self._show(i.data(Qt.UserRole) if i else ""))
        v.addWidget(self.list)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        v.addWidget(self.area, 1)
        self.said = QFrame()
        self.said.setObjectName("card")
        s = QVBoxLayout(self.said)
        self.said_words = small("", "note")
        s.addWidget(self.said_words)
        row = QHBoxLayout()
        row.addWidget(push("Send to Ultron", self.send.emit, primary=True))
        row.addWidget(push("Drop them", self.forget.emit))
        row.addStretch()
        s.addLayout(row)
        self.said.hide()
        v.addWidget(self.said)

    def set(self, changes: list[checkpoint.Change], read, comments: list[dict], can_go_back: bool, busy: bool) -> None:
        self.read = read
        plus, minus = sum(c.counts[0] for c in changes), sum(c.counts[1] for c in changes)
        self.about.setText(tr("{changes} file{x}, +{plus} −{minus} lines", changes=len(changes), x='s' if len(changes) != 1 else '', plus=plus, minus=minus) if changes else
                           tr("Nothing to review. What Ultron and its commands change is listed here."))
        self.b_all.setVisible(bool(changes))
        self.b_none.setVisible(bool(changes))
        self.b_none.setEnabled(not busy)
        self.b_back.setVisible(can_go_back)
        self.b_back.setEnabled(not busy)
        self.said.setVisible(bool(comments))
        self.said_words.setText("\n".join(tr("{c_file}, line {c_line}: {c_text}", c_file=c['file'], c_line=c['line'], c_text=c['text']) for c in comments))
        same = [(c.name, c.old, c.new) for c in changes] == [(c.name, c.old, c.new) for c in self.changes]
        self.changes = changes
        if same and self.list.count() == len(changes):
            return
        keep = self.now
        self.list.blockSignals(True)
        self.list.clear()
        for c in changes:
            a, b = c.counts
            i = QListWidgetItem(f"{c.name}   " + (KINDS[c.kind] + "  " if c.kind != "changed" else "") + (f"+{a} −{b}" if not c.binary else tr("not text")))
            i.setData(Qt.UserRole, c.name)
            self.list.addItem(i)
            if c.name == keep:
                self.list.setCurrentItem(i)
        if self.list.currentRow() < 0 and changes:
            self.list.setCurrentRow(0)
        self.list.setFixedHeight(min(max(self.list.count(), 1), 5) * max(self.list.sizeHintForRow(0) + 2, 24) + 6)
        self.list.setVisible(bool(changes))
        self.list.blockSignals(False)
        self._show(self.list.currentItem().data(Qt.UserRole) if self.list.currentItem() else "")

    def _show(self, name: str) -> None:
        at = self.area.verticalScrollBar().value() if name == self.now else 0
        self.now = name
        c = next((c for c in self.changes if c.name == name), None)
        page = QWidget()
        page.setObjectName("seen")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 6, 0)
        v.setSpacing(10)
        self.hunks: list[HunkView] = []
        if c:
            row = QHBoxLayout()
            t = QLabel(c.name)
            t.setTextFormat(Qt.PlainText)
            t.setStyleSheet("font-weight: 600")
            t.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            row.addWidget(t, 1)
            row.addWidget(tool("Put file back", lambda: self.reject.emit(c, None), tr("Put {c_name} back as it was", c_name=c.name)))
            row.addWidget(tool("Keep file", lambda: self.accept.emit(c, None), tr("Keep everything in {c_name}", c_name=c.name)))
            v.addLayout(row)
            if c.binary:
                v.addWidget(small("This isn't text, so its changes can't be shown.", "note"))
            before, after = (checkpoint.lines(self.read(x[1])) if x[1] and not c.binary else [] for x in (c.old, c.new))
            for n, h in enumerate(c.hunks[:100], 1):
                w = HunkView(c, h, before, after, n, self.dark)
                w.accept.connect(lambda h=h: self.accept.emit(c, h))
                w.reject.connect(lambda h=h: self.reject.emit(c, h))
                w.comment.connect(lambda t, h=h: self.comment.emit(c, h, t))
                v.addWidget(w)
                self.hunks.append(w)
            if len(c.hunks) > 100:
                v.addWidget(small(f"… and {len(c.hunks) - 100} more changes in this file.", "note"))
        v.addStretch()
        self.area.setWidget(page)
        self.area.verticalScrollBar().setValue(at)


class TerminalTab(QWidget):
    run = Signal(str)
    stop = Signal()
    net = Signal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.past, self.at = [], 0
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)
        v.addWidget(small("Commands run in a closed box: they can only change this folder, and can't write to its git.", "note"))
        self.quick = QHBoxLayout()
        self.quick.addStretch()
        v.addLayout(self.quick)
        self.out = Sheet("What the commands said")
        self.out.setMaximumBlockCount(5000)
        v.addWidget(self.out, 1)
        row = QHBoxLayout()
        self.line = QLineEdit()
        self.line.setPlaceholderText(tr("Type a command"))
        self.line.setAccessibleName(tr("Command"))
        self.line.returnPressed.connect(self._go)
        self.line.installEventFilter(self)
        row.addWidget(self.line, 1)
        self.b = push("Run", self._go)
        row.addWidget(self.b)
        v.addLayout(row)
        self.internet = QCheckBox(tr("Commands may use the internet in this chat"))
        self.internet.setToolTip(tr("Needed to download packages. Future Shield checks what a command downloaded when the command ends."))
        self.internet.toggled.connect(self.net)
        v.addWidget(self.internet)
        self.busy = False

    def eventFilter(self, _o, e) -> bool:                     # noqa: N802
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Up, Qt.Key_Down) and self.past:
            self.at = max(0, min(len(self.past), self.at + (-1 if e.key() == Qt.Key_Up else 1)))
            self.line.setText(self.past[self.at] if self.at < len(self.past) else "")
            return True
        return False

    def _go(self) -> None:
        if self.busy:
            self.stop.emit()
        elif self.line.text().strip():
            c = self.line.text().strip()
            self.past = [x for x in self.past if x != c] + [c]
            self.at = len(self.past)
            self.line.clear()
            self.run.emit(c)

    def commands(self, names: list[str]) -> None:
        if names == getattr(self, "_names", None):
            return
        self._names = names
        while self.quick.count() > 1:
            w = self.quick.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        for n, c in enumerate(names[:4]):
            self.quick.insertWidget(n, push(c, lambda c=c: self.run.emit(c)))

    def write(self, text: str) -> None:
        bar = self.out.verticalScrollBar()
        stay = bar.value() < bar.maximum() - 4
        was = bar.value()
        c = QTextCursor(self.out.document())
        c.movePosition(QTextCursor.End)
        c.insertText(re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text.replace("\r\n", "\n").replace("\r", "\n")))
        bar.setValue(was if stay else bar.maximum())

    def began(self, command: str, by: str) -> None:
        self.write(("" if self.out.document().isEmpty() else "\n") + f"{by} ▸ {command}\n")
        self.busy = True
        self.b.setText(tr("Stop"))

    def ended(self, words: str) -> None:
        self.write(words + "\n")
        self.busy = False
        self.b.setText(tr("Run"))


class GitTab(QWidget):
    stage = Signal(str, bool)
    commit = Signal(str)
    push_ = Signal()
    page = Signal()
    branch = Signal(str)                         # switch to it; "" asks for a new one
    init = Signal()
    bring = Signal()
    drop = Signal()

    def __init__(self) -> None:
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)
        self.none = QWidget()
        n = QVBoxLayout(self.none)
        n.setContentsMargins(0, 0, 0, 0)
        n.addWidget(small("This folder doesn't use git yet. Git keeps its history, and sessions side by side need it. Rewind and review work without it.", "note"))
        n.addWidget(push("Start using git here", self.init.emit), 0, Qt.AlignLeft)
        v.addWidget(self.none)
        self.rest = QWidget()
        r = QVBoxLayout(self.rest)
        r.setContentsMargins(0, 0, 0, 0)
        r.setSpacing(8)
        self.copy = QFrame()
        self.copy.setObjectName("card")
        c = QVBoxLayout(self.copy)
        self.copy_words = small("", "note")
        c.addWidget(self.copy_words)
        row = QHBoxLayout()
        row.addWidget(push("Bring it back…", self.bring.emit, primary=True))
        row.addWidget(push("Remove this copy…", self.drop.emit))
        row.addStretch()
        c.addLayout(row)
        r.addWidget(self.copy)
        row = QHBoxLayout()
        self.b_branch = QToolButton()
        self.b_branch.setPopupMode(QToolButton.InstantPopup)
        self.b_branch.setMenu(QMenu(self.b_branch))
        self.b_branch.setToolTip(tr("The branch you are on"))
        self.b_branch.setAccessibleName(tr("Branch"))
        row.addWidget(self.b_branch)
        row.addStretch()
        r.addLayout(row)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Changed files. Tick those that belong to the next commit"))
        self.list.itemChanged.connect(lambda i: self.stage.emit(i.data(Qt.UserRole), i.checkState() == Qt.Checked))
        r.addWidget(self.list, 1)
        self.words = QPlainTextEdit()
        self.words.setObjectName("words")
        self.words.setPlaceholderText(tr("What does this commit change?"))
        self.words.setAccessibleName(tr("Commit message"))
        self.words.setTabChangesFocus(True)
        self.words.setFixedHeight(74)
        r.addWidget(self.words)
        row = QHBoxLayout()
        self.b_commit = push("Commit", lambda: self.commit.emit(self.words.toPlainText()), primary=True)
        self.b_push = push("Push…", self.push_.emit)
        self.b_page = push("Pull request page", self.page.emit)
        for b in (self.b_commit, self.b_push, self.b_page):
            row.addWidget(b)
        row.addStretch()
        r.addLayout(row)
        v.addWidget(self.rest, 1)
        v.addStretch()

    def set(self, d: dict) -> None:
        """d: repo, branch, branches, status, remote, page, main (the folder this is a copy of)."""
        self.none.setVisible(not d["repo"])
        self.rest.setVisible(d["repo"])
        if not d["repo"]:
            return
        self.copy.setVisible(bool(d["main"]))
        self.copy_words.setText(tr("This session works in a copy of its own. Bring it back to put what is new into {x}.", x=approve.short(d['main'])))
        self.b_branch.setText((d["branch"] or tr("no branch")) + " ▾")
        m = self.b_branch.menu()
        m.clear()
        for b in d["branches"][:30]:
            a = m.addAction(b, lambda b=b: self.branch.emit(b))
            a.setCheckable(True)
            a.setChecked(b == d["branch"])
        m.addSeparator()
        m.addAction(tr("New branch…"), lambda: self.branch.emit(""))
        self.list.blockSignals(True)
        self.list.clear()
        for f in d["status"][:2000]:
            i = QListWidgetItem(f"{f['name']}   {KINDS[f['kind']]}")
            i.setData(Qt.UserRole, f["name"])
            i.setFlags(i.flags() | Qt.ItemIsUserCheckable)
            i.setCheckState(Qt.PartiallyChecked if f["staged"] and f["more"] else Qt.Checked if f["staged"] else Qt.Unchecked)
            self.list.addItem(i)
        if not d["status"]:
            i = QListWidgetItem(tr("Everything is committed."))
            i.setFlags(Qt.NoItemFlags)
            self.list.addItem(i)
        self.list.blockSignals(False)
        self.b_push.setVisible(bool(d["remote"]))
        self.b_page.setVisible(bool(d["page"]))


class CodePanel(QFrame):
    closed = Signal()

    def __init__(self, dark: bool) -> None:
        super().__init__()
        self.setObjectName("context")
        self.setMinimumWidth(400)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 8, 0, 6)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.setContentsMargins(14, 0, 8, 0)
        self.where = OneLine()
        top.addWidget(self.where, 1)
        top.addWidget(tool("✕", self.closed.emit, "Hide this panel"))
        v.addLayout(top)
        self.limits = small("", "note")
        self.limits.setContentsMargins(14, 4, 14, 6)
        self.limits.hide()
        v.addWidget(self.limits)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.plan, self.files, self.changes, self.terminal, self.git = PlanTab(), FilesTab(dark), ChangesTab(dark), TerminalTab(), GitTab()
        for w, name in ((self.plan, "Plan"), (self.files, "Files"), (self.changes, "Changes"), (self.terminal, "Terminal"), (self.git, "Git")):
            self.tabs.addTab(w, tr(name))
        v.addWidget(self.tabs, 1)
        self.facts = OneLine()
        self.facts.setContentsMargins(14, 0, 14, 0)
        v.addWidget(self.facts)
        self.pc = OneLine()
        self.pc.setContentsMargins(14, 0, 14, 0)
        v.addWidget(self.pc)

    def go(self, w: QWidget) -> None:
        self.tabs.setCurrentWidget(w)

    def folder(self, path: str) -> None:
        home = os.path.expanduser("~")
        self.where.setText("~" + path[len(home):] if path.startswith(home + "/") else path)
