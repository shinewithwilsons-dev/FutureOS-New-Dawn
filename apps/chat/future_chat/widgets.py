# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The pieces of the chat window: messages, code blocks, action cards, attachments and the box you type in."""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QGuiApplication, QKeyEvent, QPixmap, QTextOption
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSizePolicy, QTextEdit, QToolButton,
                               QVBoxLayout, QWidget)

from . import approve, highlight, markdown
from .store import Message
from future_lang import tr


def style(c: dict, dark: bool, tick: str = "") -> str:
    """On top of the shared FutureOS New Dawn look."""
    return f"""
    #side {{ background: {c['surface']}; border: none; border-right: 1px solid {c['line']}; }}
    #context {{ background: {c['surface']}; border: none; border-left: 1px solid {c['line']}; }}
    #side QListWidget, #context QListWidget {{ border: none; background: transparent; }}
    #context QScrollArea, #seen {{ background: transparent; border: none; }}
    #seen QCheckBox {{ font-size: 13px; }}
    #seen QCheckBox::indicator {{ width: 15px; height: 15px; }}
    #thread {{ background: {c['bg']}; }}
    #asked {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 14px; }}
    #answer {{ background: transparent; border: none; }}
    #who {{ font-weight: 700; }}
    #faint, #facts {{ color: {c['muted']}; font-size: 12px; }}
    #note {{ color: {c['muted']}; }}
    #problem {{ color: {'#ffb4ab' if dark else '#a3261b'}; }}
    #compose {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 16px; }}
    #compose QPlainTextEdit {{ background: transparent; border: none; font-size: 15px; }}
    #code {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 10px; }}
    #code QTextEdit {{ background: transparent; border: none; font-family: "JetBrains Mono", monospace; font-size: 13px; }}
    #card {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 12px; }}
    #card[waiting="true"] {{ border: 2px solid {c['accent']}; }}
    #sheet {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 4px; }}
    #sheet[code="true"] {{ font-family: "JetBrains Mono", monospace; font-size: 12px; }}
    #context QTreeWidget {{ background: {c['bg']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 4px; }}
    #context QTreeWidget::item {{ padding: 3px 2px; border-radius: 5px; }}
    #context QTreeWidget::item:selected {{ background: {c['accent_soft']}; color: {c['ink']}; }}
    #context QPlainTextEdit#words {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 6px; }}
    #context QPlainTextEdit#words:focus {{ border: 2px solid {c['accent']}; }}
    QListWidget::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 2px solid {c['faint']}; background: {c['surface']}; }}
    QListWidget::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; {f'image: url("{tick}");' if tick else ''} }}
    QListWidget::indicator:indeterminate {{ background: {c['accent_soft']}; border-color: {c['accent']}; }}
    #context QTabWidget::pane {{ border: none; border-top: 1px solid {c['line']}; }}
    #context QTabBar::tab {{ background: transparent; border: none; border-bottom: 2px solid transparent; padding: 7px 10px; margin: 0 1px; color: {c['muted']}; }}
    #context QTabBar::tab:hover {{ color: {c['ink']}; }}
    #context QTabBar::tab:selected {{ color: {c['ink']}; font-weight: 600; border-bottom: 2px solid {c['accent']}; }}
    #context QTabBar::tab:focus {{ border: 1px solid {c['ink']}; border-radius: 6px; }}
    #chip {{ background: {c['accent_soft']}; border: 1px solid {c['line']}; border-radius: 9px; }}
    QDialog QPlainTextEdit {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 8px; padding: 6px; }}
    QDialog QPlainTextEdit:focus {{ border: 2px solid {c['accent']}; }}
    QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 4px 3px; color: {c['muted']}; }}
    QToolButton:hover {{ background: {c['accent_soft']}; color: {c['ink']}; }}
    QToolButton:focus {{ border: 1px solid {c['ink']}; color: {c['ink']}; }}
    QToolButton:disabled {{ color: {c['faint']}; }}
    QToolButton:checked {{ background: {c['accent_soft']}; color: {c['ink']}; font-weight: 600; }}
    QToolButton::menu-indicator {{ image: none; }}
    """


class Tool(QToolButton):
    """A screen reader says what is written on it, then its tip. One with only a sign on it is called by its tip."""

    def __init__(self, text: str, tip: str, name: str) -> None:
        super().__init__()
        self.setToolTip(tr(tip))
        self.called = name
        self.setText(text)

    def setText(self, text: str) -> None:                     # noqa: N802
        words = text.rstrip(" ▾").strip()
        super().setText(text.replace(words, tr(words), 1) if any(c.isalpha() for c in words) else text)
        self.setAccessibleName(self.called or (tr(words) if any(c.isalpha() for c in words) else self.toolTip() or tr(text)))


def tool(text: str, fn=None, tip: str = "", name: str = "") -> QToolButton:
    b = Tool(text, tip, name)
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.StrongFocus)
    if fn:
        b.clicked.connect(lambda: fn())
    return b


def push(text: str, fn=None, primary: bool = False) -> QPushButton:
    b = QPushButton(tr(text))
    if primary:
        b.setProperty("role", "primary")
    if fn:
        b.clicked.connect(lambda: fn())
    return b


def small(text: str = "", name: str = "faint") -> QLabel:
    w = QLabel(tr(text))
    w.setObjectName(name)
    w.setTextFormat(Qt.PlainText)
    w.setWordWrap(True)
    return w


def copy(text: str, button: QToolButton | None = None) -> None:
    QGuiApplication.clipboard().setText(text)
    if button:
        old = button.property("words") or button.text()
        button.setProperty("words", old)
        button.setText(tr("Copied"))
        QTimer.singleShot(1500, button, lambda: button.setText(old))


class OneLine(QLabel):
    """A line that ends in … when there is no room. The whole of it is in the tooltip."""

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self.setObjectName("faint")
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.whole = ""
        self.setText(text)

    def setText(self, text: str) -> None:                     # noqa: N802
        self.whole = text
        self.setAccessibleName(tr(text))
        self.fit()

    def text(self) -> str:
        return self.whole

    def fit(self) -> None:
        short = self.fontMetrics().elidedText(self.whole, Qt.ElideRight, max(self.width(), 40))
        super().setText(short)
        self.setToolTip(self.whole if short != self.whole else "")

    def resizeEvent(self, e) -> None:                         # noqa: N802
        super().resizeEvent(e)
        self.fit()


class Prose(QLabel):
    def __init__(self, html: str) -> None:
        super().__init__(html)
        self.setTextFormat(Qt.RichText)
        self.setWordWrap(True)
        self.setOpenExternalLinks(True)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)


class Code(QFrame):
    """A code block: its language, Copy, and the code in colour. Long lines scroll sideways."""
    preview = Signal(str, str)               # code, language ("run:python" asks to run it)
    CAN = {"html", "svg", "markdown", "md"}

    def __init__(self, code: str, lang: str, dark: bool) -> None:
        super().__init__()
        self.setObjectName("code")
        self.dark, self.code, self.lang = dark, None, lang
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 4, 6, 8)
        v.setSpacing(2)
        top = QHBoxLayout()
        top.addWidget(small(lang or "text"), 1)
        self.show_ = tool("Preview", lambda: self.preview.emit(self.code, self.lang), "Show this in the side panel")
        self.show_.setVisible(lang.lower() in self.CAN)
        top.addWidget(self.show_)
        if lang.lower() in ("python", "py"):
            top.addWidget(tool("Run", lambda: self.preview.emit(self.code, "run:python"), "Save this and run it in a closed box. You are asked first"))
        self.copy_ = tool("Copy", None, "Copy this code")
        self.copy_.clicked.connect(lambda: copy(self.code, self.copy_))
        top.addWidget(self.copy_)
        v.addLayout(top)
        self.box = QTextEdit()
        self.box.setReadOnly(True)
        self.box.setFrameShape(QFrame.NoFrame)
        self.box.setLineWrapMode(QTextEdit.NoWrap)
        self.box.setWordWrapMode(QTextOption.NoWrap)
        self.box.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.box.setTabChangesFocus(True)
        self.box.setAccessibleName(tr("{lang_or_text} code", lang_or_text=lang or 'Text'))
        self.box.viewport().installEventFilter(self)
        v.addWidget(self.box)
        self.set(code)

    def set(self, code: str) -> None:
        if code == self.code:
            return
        self.code = code
        self.box.setHtml(f'<pre style="margin:0">{highlight.html(code, self.lang, self.dark)}</pre>')
        self.fit()

    def fit(self) -> None:
        d = self.box.document()
        wide = d.idealWidth() > self.box.viewport().width()
        self.box.setFixedHeight(int(d.size().height()) + (self.box.horizontalScrollBar().sizeHint().height() if wide else 0) + 2)

    def eventFilter(self, _o, e) -> bool:
        if e.type() == QEvent.Resize:
            QTimer.singleShot(0, self, self.fit)
        if e.type() == QEvent.Wheel and not (e.modifiers() & Qt.ShiftModifier) and not e.angleDelta().x():
            e.ignore()                                        # the page scrolls, not the code
            return True
        return False


class Body(QWidget):
    """An answer drawn from Markdown. While it is being written only the last piece is redrawn."""
    preview = Signal(str, str)

    def __init__(self, c: dict, dark: bool) -> None:
        super().__init__()
        self.c = {"soft": c["bg"] if not dark else c["raised"], "line": c["line"], "link": c["accent"], "muted": c["muted"]}
        self.dark, self.now = dark, []
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(0, 0, 0, 0)
        self.v.setSpacing(8)

    def set(self, text: str) -> None:
        new = markdown.pieces(text, self.c)
        for i, p in enumerate(new):
            old = self.now[i] if i < len(self.now) else None
            if old == p:
                continue
            w = self.v.itemAt(i).widget() if old else None
            if old and old[0] == p[0] and (p[0] == "html" or old[2] == p[2]):
                w.setText(p[1]) if p[0] == "html" else w.set(p[1])
            else:
                if w:
                    self.v.removeWidget(w)
                    w.hide()
                    w.deleteLater()
                w = Prose(p[1]) if p[0] == "html" else Code(p[1], p[2], self.dark)
                if p[0] == "code":
                    w.preview.connect(self.preview)
                self.v.insertWidget(i, w)
        while self.v.count() > len(new):
            w = self.v.takeAt(len(new)).widget()
            w.hide()
            w.deleteLater()
        self.now = new


class Card(QFrame):
    """One thing Ultron wants to do, or did."""
    undo = Signal(dict)
    shown = Signal(str)                      # look at a file it changed
    again = Signal(dict)                     # run it once more
    STATE = {"waiting": "Ultron is asking", "running": "Working…", "done": "Done", "failed": "It didn't work",
             "refused": "You said no", "stopped": "Stopped", "undone": "Undone"}

    def __init__(self, a: dict) -> None:
        super().__init__()
        self.setObjectName("card")
        self.a, self.req = a, None
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 10)
        v.setSpacing(6)
        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-weight: 600")
        top.addWidget(self.title, 1)
        self.state = small()
        self.state.setWordWrap(False)
        top.addWidget(self.state)
        v.addLayout(top)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setTabChangesFocus(True)
        self.detail.setAccessibleName(tr("What it wants to do"))
        self.detail.setStyleSheet('font-family: "JetBrains Mono", monospace; font-size: 13px; border: none; background: transparent')
        v.addWidget(self.detail)
        self.warn = small(name="problem")
        v.addWidget(self.warn)
        row = QHBoxLayout()
        self.once = push("Allow once", lambda: self._reply(approve.ONCE), primary=True)
        self.always = push("Always for this chat", lambda: self._reply(approve.ALWAYS))
        self.no = push("Deny", lambda: self._reply(approve.NO))
        for b in (self.once, self.always, self.no):
            row.addWidget(b)
        self.more = tool("Show details", self._toggle)
        self.more.setCheckable(True)
        self.back = tool("Undo", lambda: self.undo.emit(self.a), "Put the files back as they were")
        self.see = tool("Show file", lambda: self.shown.emit(self.a["files"][0]), "Show the file in the side panel")
        self.rerun = tool("Run again", lambda: self.again.emit(self.a), "Run it once more, as it is now")
        row.addWidget(self.more)
        row.addWidget(self.see)
        row.addWidget(self.rerun)
        row.addWidget(self.back)
        row.addStretch()
        v.addLayout(row)
        self.set(a)

    def _toggle(self) -> None:
        self.set(self.a)

    def set(self, a: dict) -> None:
        self.a = a
        waiting = a["state"] == "waiting" and self.req is not None
        self.title.setText(a.get("title", ""))
        state = "undone" if a.get("undone") else a["state"]
        n = len(a.get("files") or [])
        self.state.setText(self.STATE.get(state, state) + (tr(" · {n} file{s_if_n_1_else} changed", n=n, s_if_n_1_else='s' if n != 1 else '') if n > 1 and state == "done" else "") +
                           (f" · {a['source']}" if a.get("source") not in (None, "", "FutureOS New Dawn") else ""))
        words = a.get("detail", "")
        if a.get("tool") == "create" and not waiting:
            words = ""                                        # the code is in the answer above
        if not waiting and a.get("result"):
            words += ("\n\n" if words else "") + "Result:\n" + a["result"]
        if self.detail.toPlainText() != words:
            self.detail.setPlainText(words)
        lines = min(max(words.count("\n") + 1, 1), 12)
        self.detail.setFixedHeight(QFontMetrics(self.detail.font()).lineSpacing() * lines + 14)
        self.detail.setVisible(bool(words) and (waiting or a.get("kind") == "run" or self.more.isChecked()))
        warn = a.get("warning", "") if waiting else ""
        if not waiting and a["state"] == "done" and a.get("kind") in ("change", "run") and not a.get("asked") and not a.get("free"):
            warn = "Goose did this without asking. Please check it."
        self.warn.setText(warn)
        self.warn.setVisible(bool(warn))
        for b in (self.once, self.no):
            b.setVisible(waiting)
        self.always.setVisible(waiting and bool(a.get("may_always")))
        self.more.setVisible(not waiting and bool(words) and a.get("kind") != "run")
        self.more.setText(tr("Hide details") if self.more.isChecked() else tr("Show details"))
        self.rerun.setVisible(a.get("tool") == "create" and a["state"] in ("done", "failed", "stopped") and not a.get("undone"))
        self.see.setVisible(a["state"] == "done" and a.get("kind") == "change" and bool(a.get("files")) and not a.get("undone"))
        self.back.setVisible(bool(a.get("undo")) and not a.get("undone"))
        self.setProperty("waiting", "true" if waiting else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self.setAccessibleName(f"{self.state.text()}: {self.title.text()}")

    def ask(self, req: approve.Request) -> None:
        self.req = req
        self.set({**self.a, "state": "waiting", "warning": req.warning, "may_always": req.may_always,
                  "title": req.title, "detail": req.detail})
        self.no.setFocus()                                    # Enter by mistake must never mean yes

    def _reply(self, answer: str) -> None:
        req, self.req = self.req, None
        self.set({**self.a, "state": "refused" if answer == approve.NO else "running"})
        if req:
            req.reply(answer)


class Chip(QFrame):
    """An attached file or picture."""
    removed = Signal(object)
    opened = Signal(object)

    def __init__(self, a: dict, can_remove: bool) -> None:
        super().__init__()
        self.setObjectName("chip")
        self.a = a
        h = QHBoxLayout(self)
        h.setContentsMargins(6, 4, 6, 4)
        h.setSpacing(4)
        if a.get("picture"):
            pic, pm = QLabel(), QPixmap(a["picture"])
            if not pm.isNull():
                pic.setPixmap(pm.scaled(QSize(44, 44), Qt.KeepAspectRatio, Qt.SmoothTransformation))
                h.addWidget(pic)
        h.addWidget(tool(a["name"], lambda: self.opened.emit(self.a), "Look at " + a["name"]))
        if can_remove:
            h.addWidget(tool("✕", lambda: self.removed.emit(self.a), "Remove " + a["name"]))
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Maximum)


class MessageView(QFrame):
    """One message, with everything you can do to it."""
    act = Signal(str, int)                   # what, message id
    edited = Signal(int, str)
    version = Signal(int)                    # look at this message's branch
    undo = Signal(int, dict)
    again = Signal(int, dict)
    opened = Signal(object)
    preview = Signal(str, str)

    def __init__(self, m: Message, versions: list[int], c: dict, dark: bool, sun: QPixmap | None = None) -> None:
        super().__init__()
        self.m, self.cards, self.editor, self.busy = m, {}, None, False
        mine = m.role == "user"
        self.setObjectName("asked" if mine else "answer")
        self.setAccessibleName(tr("Your message") if mine else tr("Ultron's answer") if m.role == "assistant" else tr("Summary"))
        self.v = v = QVBoxLayout(self)
        v.setContentsMargins(*((16, 10, 12, 8) if mine else (4, 6, 4, 6)))
        v.setSpacing(7)
        top = QHBoxLayout()
        if sun and m.role == "assistant":
            i = QLabel()
            i.setPixmap(sun)
            top.addWidget(i)
        who = small({"user": "You", "assistant": "Ultron", "summary": "Summary of the messages above"}[m.role] if not m.extra.get("auto")
                    else "Sent back to Ultron to fix", "who")
        who.setWordWrap(False)
        top.addWidget(who)
        top.addStretch()
        self.nav = QWidget()
        n = QHBoxLayout(self.nav)
        n.setContentsMargins(0, 0, 0, 0)
        n.setSpacing(0)
        at = versions.index(m.id) if m.id in versions else 0
        back = tool("◀", lambda: self.version.emit(versions[at - 1]), "Version before")
        fwd = tool("▶", lambda: self.version.emit(versions[at + 1]), "Next version")
        back.setEnabled(at > 0)
        fwd.setEnabled(at < len(versions) - 1)
        count = small(f"{at + 1}/{len(versions)}")
        count.setAccessibleName(tr("Version {at_1} of {versions}", at_1=at + 1, versions=len(versions)))
        for w in (back, count, fwd):
            n.addWidget(w)
        self.nav.setVisible(len(versions) > 1)
        top.addWidget(self.nav)
        v.addLayout(top)

        if m.extra.get("files"):
            chips = QHBoxLayout()
            for a in m.extra["files"]:
                chip = Chip(a, False)
                chip.opened.connect(self.opened)
                chips.addWidget(chip)
            chips.addStretch()
            v.addLayout(chips)

        self.think = tool("Thinking", self._show_thinking, "Show how the model reasoned")
        self.think.setCheckable(True)
        v.addWidget(self.think, 0, Qt.AlignLeft)
        self.thoughts = small(name="note")
        self.thoughts.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.thoughts.setContentsMargins(14, 0, 0, 4)
        v.addWidget(self.thoughts)
        self.acts = QVBoxLayout()
        v.addLayout(self.acts)
        self.wait = small(name="note")
        v.addWidget(self.wait)
        self.body = Body(c, dark)
        self.body.preview.connect(self.preview)
        v.addWidget(self.body)
        self.problem = small(name="problem")
        v.addWidget(self.problem)
        self.given = tool("", self._show_sources, "Show the passages that were given to Ultron")
        self.given.setCheckable(True)
        v.addWidget(self.given, 0, Qt.AlignLeft)
        self.sources = QWidget()
        self.sources_ = QVBoxLayout(self.sources)
        self.sources_.setContentsMargins(14, 0, 0, 4)
        self.sources_.setSpacing(2)
        v.addWidget(self.sources)

        self.row = QWidget()
        self.row.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)      # beside a panel there is less room: see resizeEvent
        r = QHBoxLayout(self.row)
        r.setContentsMargins(0, 0, 0, 0)
        r.setSpacing(1)
        go = lambda what: (lambda: self.act.emit(what, self.m.id))
        self.copy = tool("Copy", None, "Copy this message")
        self.copy.clicked.connect(lambda: copy(markdown.plain(self.m.text), self.copy))
        self.md = tool("Copy as Markdown", None, "Copy with its formatting marks")
        self.md.clicked.connect(lambda: copy(self.m.text, self.md))
        buttons = [self.copy, self.md]
        if mine:
            buttons.append(tool("Edit", self.edit, "Edit and ask again. The first version is kept"))
        elif m.role == "assistant":
            self.go_on = tool("Continue", go("continue"), "Carry on from where it stopped")
            self.speak = tool("Read aloud", go("speak"), "Read this answer aloud")
            self.keep = tool("Remember", go("remember"), "Add this to the project's memory")
            self.keep.hide()
            self.rewind = tool("Rewind…", go("rewind"), "Put the files, the chat or both back as they were before this answer")
            self.rewind.hide()
            buttons += [tool("Retry", go("retry"), "Get another answer. This one is kept"), self.go_on, self.rewind, self.speak, self.keep]
        buttons.append(tool("Save", go("save"), "Save this message to a file"))
        for b in buttons:
            r.addWidget(b)
        r.addStretch()
        self.facts = small(name="facts")
        self.facts.setWordWrap(False)
        r.addWidget(self.facts)
        v.addWidget(self.row)
        self.set(m)

    def resizeEvent(self, e) -> None:                         # noqa: N802
        super().resizeEvent(e)
        self.md.setVisible(self.width() > 700)
        self.facts.setVisible(self.width() > 560 and bool(self.facts.text()))

    # ---- drawing
    def set(self, m: Message, busy: bool = False) -> None:
        self.m, self.busy = m, busy
        self.body.set(m.text)
        self.body.setVisible(bool(m.text) and self.editor is None)
        self.think.setVisible(bool(m.thinking))
        self.think.setText(("▾" if self.think.isChecked() else "▸") + (
            tr(" Thinking…") if busy and not m.text else tr(" Thinking · {x}", x=seconds(m.think_ms))))
        self.thoughts.setText(m.thinking if self.think.isChecked() else "")
        self.thoughts.setVisible(self.think.isChecked() and bool(m.thinking))
        for a in m.extra.get("actions", []):
            self.action(a)
        self._sources(busy)
        said = {"stopped": "Stopped." if m.role == "assistant" else "", "failed": m.extra.get("error", "Something went wrong.")}
        self.problem.setText("" if busy else said.get(m.state, "") or (tr("The answer reached its length limit. Press Continue for the rest.")
                                                                     if m.extra.get("cut") else ""))
        self.problem.setVisible(bool(self.problem.text()))
        self.row.setVisible(not busy and self.editor is None)
        self.wait.setVisible(busy and not m.text and not m.thinking and not self.cards)
        if m.role == "assistant":
            self.go_on.setVisible(m.state == "stopped" or bool(m.extra.get("cut")))
            facts = [seconds(m.ms)] if m.ms else []
            if m.tokens_out:
                facts.append(tr("{m_tokens_out:,} tokens", m_tokens_out=m.tokens_out))
            if m.model:
                facts.append(m.model)
            self.facts.setText(" · ".join(facts))
            self.facts.setToolTip(tr("{m_tokens_in:,} tokens read, {m_tokens_out:,} written", m_tokens_in=m.tokens_in, m_tokens_out=m.tokens_out) if m.tokens_out else "")
        elif m.hidden:
            self.facts.setText(tr("Left out of what Ultron can see"))
        if m.role == "assistant" and m.hidden:
            self.facts.setText(tr("Left out of what Ultron can see"))

    def waiting(self, since: float, words: str) -> None:
        self.wait.setText(f"{words} {seconds((time.monotonic() - since) * 1000)}")

    def _show_sources(self) -> None:
        self._sources(self.busy)

    def _sources(self, busy: bool) -> None:
        """The passages Ultron was given. That it was given them doesn't prove the answer came from them, so say so."""
        src, on = self.m.extra.get("sources") or [], self.given.isChecked()
        self.given.setVisible(bool(src))
        self.sources.setVisible(bool(src) and on)
        if not src:
            return
        names = list(dict.fromkeys(s["file"] for s in src))
        self.given.setText(("▾ " if on else "▸ ") + tr("Given {src} passage{s_if_src_1_else} from ", src=len(src), s_if_src_1_else='s' if len(src) != 1 else '')
                           + (names[0] if len(names) == 1 else tr("{names} documents", names=len(names))))
        if not on or self.sources_.count():
            return
        self.sources_.addWidget(small("These were given to Ultron with your question. Check them before you rely on the answer."))
        for n, s in enumerate(src, 1):
            said = " · mentioned in the answer" if f"[{n}]" in self.m.text and not busy else ""
            self.sources_.addWidget(tool(f"[{n}] {s['file']}, {s['where']}{said}", lambda s=s: self.opened.emit({"name": s["file"], "path": s["path"]}),
                                         "Open " + s["file"]), 0, Qt.AlignLeft)
            t = small(s["text"], "note")
            t.setContentsMargins(14, 0, 0, 8)
            t.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.sources_.addWidget(t)

    def _show_thinking(self) -> None:
        self.set(self.m, self.busy)

    def action(self, a: dict) -> Card:
        card = self.cards.get(a["id"])
        if card is None:
            card = self.cards[a["id"]] = Card(a)
            card.shown.connect(lambda f: self.opened.emit({"name": f.rsplit("/", 1)[-1], "path": f}))
            card.again.connect(lambda rec: self.again.emit(self.m.id, rec))
            card.undo.connect(lambda rec: self.undo.emit(self.m.id, rec))
            self.acts.addWidget(card)
        elif card.req is None:
            card.set(a)
        return card

    # ---- editing a question
    def edit(self) -> None:
        if self.editor:
            return
        self.editor = QWidget()
        v = QVBoxLayout(self.editor)
        v.setContentsMargins(0, 0, 0, 0)
        box = Box(self.m.text)
        box.setAccessibleName(tr("Edit your message"))
        row = QHBoxLayout()
        ok = lambda: (self.edited.emit(self.m.id, box.toPlainText()) if box.toPlainText().strip() else None)
        box.sent.connect(ok)
        box.escaped.connect(self.end_edit)
        row.addWidget(push("Ask again", ok, primary=True))
        row.addWidget(push("Cancel", self.end_edit))
        row.addWidget(small("Your first version is kept. Use ◀ ▶ to go back to it."), 1)
        v.addWidget(box)
        v.addLayout(row)
        self.v.insertWidget(self.v.indexOf(self.body), self.editor)
        self.set(self.m)
        box.setFocus()
        box.moveCursor(box.textCursor().MoveOperation.End)

    def end_edit(self) -> None:
        if self.editor:
            self.editor.hide()
            self.editor.deleteLater()
            self.editor = None
            self.set(self.m)


def seconds(ms: float) -> str:
    s = ms / 1000
    return f"{s:.1f} s" if s < 10 else f"{s:.0f} s" if s < 60 else tr("{int_s_60} min {int_s_61} s", int_s_60=int(s) // 60, int_s_61=int(s) % 60)


class Box(QPlainTextEdit):
    """Grows with what you type. Enter sends, Shift+Enter starts a new line."""
    sent = Signal()
    escaped = Signal()
    files = Signal(list)                     # paths dropped or pasted
    picture = Signal(object)                 # a QImage pasted
    MOST = 9

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.document().contentsChanged.connect(self.fit)
        self.setPlainText(text)
        self.fit()

    def fit(self) -> None:
        lines = sum(max(b.layout().lineCount(), 1) for b in self._blocks())
        self.setFixedHeight(QFontMetrics(self.font()).lineSpacing() * min(max(lines, 1), self.MOST) + 18)

    def _blocks(self):
        b = self.document().begin()
        while b.isValid():
            yield b
            b = b.next()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        QTimer.singleShot(0, self, self.fit)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier):
            self.sent.emit()
        elif e.key() == Qt.Key_Escape:
            self.escaped.emit()
        else:
            super().keyPressEvent(e)

    def canInsertFromMimeData(self, d) -> bool:
        return d.hasUrls() or d.hasImage() or super().canInsertFromMimeData(d)

    def insertFromMimeData(self, d) -> None:
        paths = [u.toLocalFile() for u in d.urls() if u.isLocalFile()] if d.hasUrls() else []
        if paths:
            self.files.emit(paths)
        elif d.hasImage() and not d.hasText():
            self.picture.emit(d.imageData())
        elif d.hasText():
            self.insertPlainText(d.text())
