# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Ultron Chat: the window."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent, QColor, QIcon, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar, QScrollArea,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)
from future_bar import badge
from future_lang import tr

try:
    from future_welcome import theme
except ImportError:                          # only without the shared look installed
    theme = None

from . import (coding, context, create, engine, export, knowledge, maker, models, notify, readers, routines, speech, store, tooling, undo,
               workspace)
from .job import Job
from .projects import InstructionsDialog, ProjectDialog, Reader
from .markdown import plain
from .preview import Preview, lang_of
from .store import Message
from .widgets import Box, Chip, MessageView, OneLine, push, seconds, small, style, tool

NAME = "future-ultron-chat"
SHORTCUTS = (("Send", "Enter"), ("New line", "Shift+Enter"), ("New chat", "Ctrl+N"), ("Search chats", "Ctrl+K"), ("Stop", "Esc"),
             ("Another answer", "Ctrl+R"), ("Edit your last message", "Ctrl+E"), ("Continue the answer", "Ctrl+Return"),
             ("Copy the last answer", "Ctrl+Shift+C"), ("Attach files", "Ctrl+U"), ("Chat list", "Ctrl+B"),
             ("What Ultron can see", "Ctrl+I"), ("Talk, or stop talking", "Ctrl+T"), ("Rename a chat in the list", "F2"),
             ("Delete a chat in the list", "Delete"), ("Open a code folder", "Ctrl+Shift+O"), ("Code panel", "Ctrl+J"),
             ("Plan, Files, Changes, Terminal, Git", "Ctrl+1 to 5"), ("Type a message", "Ctrl+L"), ("This list", "Ctrl+/"))
SPOKEN = ("The user is talking to you and hears your answer. Use a few short sentences, with no lists, tables or code unless "
          "they ask for them.")
EARLIER = 60                                 # messages drawn at first; older ones on request


def config_file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "future-os" / "chat.json"


def settings() -> dict:
    try:
        d = json.loads(config_file().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(d: dict) -> None:
    p = config_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1))
    tmp.replace(p)


def aiconfig_memory() -> float:
    from future_orb import aiconfig
    return aiconfig.memory_gb()


def work_folder() -> str:
    """Where Ultron works when a chat has no project folder."""
    from PySide6.QtCore import QStandardPaths
    docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation) or str(Path.home())
    return str(Path(docs) / "Ultron Chat")


def sun(size: int, ratio: float = 1.0) -> QPixmap:
    """The FutureOS New Dawn sunrise, small."""
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    k = size / 20
    p.setBrush(QColor("#ffb547"))
    p.drawPie(int(4 * k), int(2 * k), int(12 * k), int(14 * k), 0, 180 * 16)
    for y, x, w, col in ((10.6, 1.5, 17, "#ffb547"), (13.4, 3.5, 13, "#f98a3c"), (16.2, 6, 8, "#ef5b3f")):
        p.setBrush(QColor(col))
        p.drawRoundedRect(int(x * k), int(y * k), int(w * k), max(int(1.8 * k), 1), k, k)
    p.end()
    return pm


class Column(QWidget):
    """The conversation, kept to a comfortable width in the middle."""
    WIDE = 860

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("thread")
        out = QHBoxLayout(self)
        out.setContentsMargins(24, 18, 24, 18)
        out.addStretch(1)
        mid = QWidget()
        mid.setMaximumWidth(self.WIDE)
        mid.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.v = QVBoxLayout(mid)
        self.v.setContentsMargins(0, 0, 0, 0)
        self.v.setSpacing(16)
        self.v.addStretch(1)
        out.addWidget(mid, 100)
        out.addStretch(1)


class Window(maker.Making, tooling.Tooling, workspace.Coding, QMainWindow):
    gone = Signal()                          # really closed, with nothing left to do

    def __init__(self, db: store.Store | None = None, choices=None, make_engine=None) -> None:
        super().__init__()
        self.db = db or store.Store()
        self.undo_ = undo.Undo()
        self.know, self.loose, self.reader = knowledge.Knowledge(), knowledge.Loose(), Reader()
        self.left_out: set[int] = set()                       # passages unticked for the next question
        self.set_ = settings()
        self._choices, self._make = choices or models.choices, make_engine or models.open_engine
        self.look = theme.load() if theme else None
        self.dark = bool(self.look and self.look.mode == "dark")
        self.c = self.look.colours if self.look else {
            "bg": "#f6f7f9", "surface": "#ffffff", "raised": "#ffffff", "line": "#e2e5ea", "ink": "#16191d", "muted": "#5d6673",
            "faint": "#8a93a0", "accent": "#f26b3a", "on_accent": "#ffffff", "accent_soft": "#fdeee8"}
        self.setWindowTitle(tr("Ultron Chat"))
        self.setWindowIcon(QIcon.fromTheme("future-chat", QIcon(sun(64))))
        self.resize(1180, 800)
        self.setMinimumSize(560, 480)
        self.setStyleSheet((theme.stylesheet(self.look) if theme else "") + style(self.c, self.dark, theme.tick_image(self.c["on_accent"]) if theme else ""))
        self.chat: int | None = None
        self.style_now = "Normal"
        self.project: int | None = None
        self.views: dict[int, MessageView] = {}
        self.path: list[Message] = []
        self.attached: list[dict] = []
        self.jobs: dict[int, Job] = {}                        # the answers being written, by chat
        self.engs: dict[int, tuple] = {}                      # by chat: what its engine was made for, and the engine
        self.unseen: set[int] = set()                         # chats that finished while the user looked elsewhere
        self.leaving = False
        self._side, self._code = None, None
        self.models: list[models.Choice] = []
        self.talk = None                                      # made when Talk is first pressed
        self.aloud = speech.Aloud(self)
        self.aloud.note.connect(lambda t: self.note(t))
        self.aloud.changed.connect(self._reading)
        self.shown = EARLIER
        self.start_making()
        self.start_tooling()
        self.start_coding()
        self.icon = sun(20, self.devicePixelRatioF())
        self._build()
        self.tick = QTimer(self, interval=60)
        self.tick.timeout.connect(self._draw_live)
        self._keys()
        self.fill_chats()
        self.new_chat()
        QTimer.singleShot(0, self.load_models)

    @property
    def job(self) -> Job | None:
        """The answer being written in the chat that is looked at."""
        return self.jobs.get(self.chat)

    @property
    def side_view(self) -> Preview:
        """Pages, files and pictures beside the chat. Made when it is first needed: the window opens sooner."""
        if not self._side:
            self._side = Preview(self.c, self.dark, self.note)
            self._side.setMinimumWidth(320)
            self._side.hide()
            self.across.addWidget(self._side, 1)
        return self._side

    @property
    def code_view(self):
        if not self._code:
            self._code = self.code_panel()
            self.across.addWidget(self._code, 1)
        return self._code

    def only(self, which: str) -> None:
        """One panel at a time beside the chat: "side", "code", "panel" or none of them."""
        for name, w in (("side", self._side), ("code", self._code), ("panel", self.panel)):
            if w and name != which:
                w.hide()

    @property
    def live(self) -> Message | None:
        return self.job.m if self.job else None

    @property
    def eng(self):
        return self.engs.get(self.chat, (None, None))[1]

    # ------------------------------------------------------------ building
    def _build(self) -> None:
        root = QWidget()
        root.setObjectName("page")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        self.side = QFrame()
        self.side.setObjectName("side")
        self.side.setFixedWidth(270)
        s = self.side_ = QVBoxLayout(self.side)
        s.setContentsMargins(12, 14, 12, 12)
        s.setSpacing(10)
        s.addWidget(push("New chat", self.new_chat, primary=True))
        s.addWidget(self.code_button())
        self.where = tool("All chats ▾", None, "Projects keep chats, documents and instructions together")
        self.where.setPopupMode(QToolButton.InstantPopup)
        self.where.setMenu(QMenu(self.where))
        self.where.menu().aboutToShow.connect(self._fill_projects)
        self.about = tool("Settings", self.edit_project, "This project's folder, instructions, memory and documents")
        row = QHBoxLayout()
        row.addWidget(self.where)
        row.addStretch()
        row.addWidget(self.about)
        s.addLayout(row)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search chats"))
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName(tr("Search chats"))
        self.search.textChanged.connect(lambda _t: self.fill_chats())
        s.addWidget(self.search)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Chats"))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.chat_menu)
        self.list.itemClicked.connect(lambda i: self.open_chat(i.data(Qt.UserRole)))
        self.list.itemActivated.connect(lambda i: self.open_chat(i.data(Qt.UserRole)))
        s.addWidget(self.list, 1)
        s.addWidget(tool("Routines", self.edit_routines, "Things Ultron does at set times"), 0, Qt.AlignLeft)
        s.addWidget(tool("Your instructions", self.edit_instructions, "What Ultron should know in every chat"), 0, Qt.AlignLeft)
        h.addWidget(self.side)
        self.side.setVisible(self.set_.get("side", True))

        main = QVBoxLayout()
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(12, 8, 12, 8)
        top.addWidget(tool("☰", self.toggle_side, "Show or hide the chat list (Ctrl+B)"))
        self.title = QToolButton()
        self.title.setStyleSheet(f"font-size: 15px; font-weight: 600; color: {self.c['ink']}")
        self.title.setPopupMode(QToolButton.InstantPopup)
        self.title.setAccessibleName(tr("This chat"))
        m = QMenu(self.title)
        m.aboutToShow.connect(lambda: self._fill_menu(m, self.chat))
        self.title.setMenu(m)
        top.addWidget(self.title)
        top.addStretch()
        self.model = tool("", None, "Which AI answers")
        self.model.setPopupMode(QToolButton.InstantPopup)
        self.model.setMenu(QMenu(self.model))
        self.style_ = tool("Normal ▾", None, "How Ultron writes")
        self.style_.setPopupMode(QToolButton.InstantPopup)
        self.style_.setMenu(QMenu(self.style_))
        self.style_.menu().aboutToShow.connect(self._fill_styles)
        self.thinking = tool("Thinking", None, "Let the model reason before it answers. It is slower")
        self.thinking.setCheckable(True)
        self.thinking.toggled.connect(lambda on: self._keep("thinking", int(on)))
        self.actions = tool("Actions", None, "Let Ultron change files and run commands. It asks you first, every time")
        self.actions.setCheckable(True)
        self.actions.setChecked(True)
        self.actions.toggled.connect(lambda on: self._keep("actions", int(on)))
        self.creating = tool("Create", None, "Make pages, programs, charts and documents. Ultron writes the code, and FutureOS New Dawn runs it "
                             "in a closed box after asking you")
        self.creating.setCheckable(True)
        self.creating.toggled.connect(self._create_switched)
        for w in (self.mode_button(), self.model, self.style_, self.thinking, self.creating, self.actions):
            top.addWidget(w)
        main.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.col = Column()
        self.scroll.setWidget(self.col)
        self.stick = True
        bar = self.scroll.verticalScrollBar()
        bar.actionTriggered.connect(lambda _a: QTimer.singleShot(0, self._see))
        bar.rangeChanged.connect(lambda _a, top_: bar.setValue(top_) if self.stick else None)
        self.scroll.viewport().installEventFilter(self)
        main.addWidget(self.scroll, 1)

        low = QHBoxLayout()
        low.setContentsMargins(24, 0, 24, 6)
        low.addStretch(1)
        self.compose = QFrame()
        self.compose.setObjectName("compose")
        self.compose.setMaximumWidth(Column.WIDE)
        v = QVBoxLayout(self.compose)
        v.setContentsMargins(12, 8, 8, 8)
        v.setSpacing(4)
        self.notice = small(name="note")
        self.notice.hide()
        v.addWidget(self.notice)
        self.chips = QHBoxLayout()
        self.chips.addStretch()
        v.addLayout(self.chips)
        self.box = Box()
        self.box.setPlaceholderText(tr("Ask Ultron"))
        self.box.setAccessibleName(tr("Message to Ultron"))
        self.box.sent.connect(self.send)
        self.box.escaped.connect(self.stop)
        self.box.files.connect(self.attach)
        self.box.picture.connect(self.attach_picture)
        self.box.textChanged.connect(self._meter_soon)
        v.addWidget(self.box)
        row = QHBoxLayout()
        self.row = row
        row.addWidget(tool("Attach", self.pick_files, "Attach files or pictures (Ctrl+U)"))
        self.talk_button = tool("Talk", self.press_talk, "Talk to Ultron out loud (Ctrl+T). Your voice stays on this PC")
        self.talk_button.setVisible(self.can_speak())
        self.tools_button = tool("Tools ▾", None, "What Ultron can use: connectors, skills and built-in tools")
        self.tools_button.setPopupMode(QToolButton.InstantPopup)
        self.tools_button.setMenu(QMenu(self.tools_button))
        self.tools_button.menu().aboutToShow.connect(self.fill_tools)
        row.addWidget(self.tools_button)
        row.addWidget(self.talk_button)
        row.addStretch()
        self.go = push("Send", self._go, primary=True)
        row.addWidget(self.go)
        v.addLayout(row)
        low.addWidget(self.compose, 100)
        low.addStretch(1)
        main.addLayout(low)

        foot = QHBoxLayout()
        foot.setContentsMargins(28, 0, 28, 10)
        self.status = OneLine("Looking for the AI on this PC…")
        foot.addWidget(self.status, 1)
        self.meter_words = tool("", self.toggle_context, "What Ultron can see (Ctrl+I)")
        self.meter = QProgressBar()
        self.meter.setFixedSize(90, 8)
        self.meter.setTextVisible(False)
        self.meter.setAccessibleName(tr("Room used"))
        foot.addWidget(self.meter_words)
        foot.addWidget(self.meter)
        main.addLayout(foot)
        h.addLayout(main, 1)
        h.addWidget(self._context_panel())
        self.across = h                                       # the side panel and the code panel join when they are first needed
        self._soon = QTimer(self, interval=250, singleShot=True)
        self._soon.timeout.connect(self.show_context)

    def _context_panel(self) -> QFrame:
        self.panel = QFrame()
        self.panel.setObjectName("context")
        self.panel.setFixedWidth(320)
        v = self.panel_ = QVBoxLayout(self.panel)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(8)
        top = QHBoxLayout()
        t = QLabel(tr("What Ultron can see"))
        t.setStyleSheet("font-weight: 700; font-size: 15px")
        top.addWidget(t, 1)
        top.addWidget(tool("✕", self.toggle_context, "Close"))
        v.addLayout(top)
        self.room = small()
        v.addWidget(self.room)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("seen")
        self.items = QVBoxLayout(inner)
        self.items.setContentsMargins(0, 0, 4, 0)
        self.items.setSpacing(4)
        self.items.addStretch()
        area.setWidget(inner)
        v.addWidget(area, 1)
        self.shorten = push("Summarise older messages", self.summarise)
        self.shorten.setToolTip(tr("Swap what has been said for a short summary. Nothing is deleted from the chat."))
        v.addWidget(self.shorten)
        self.panel.hide()
        return self.panel

    def _keys(self) -> None:
        for keys, fn in (("Ctrl+N", self.new_chat), ("Ctrl+K", self.find), ("Ctrl+R", lambda: self._last("retry")),
                         ("Ctrl+E", self.edit_last), ("Ctrl+Return", lambda: self._last("continue")), ("Ctrl+Shift+C", self.copy_last),
                         ("Ctrl+U", self.pick_files), ("Ctrl+B", self.toggle_side), ("Ctrl+I", self.toggle_context),
                         ("Ctrl+L", self.box.setFocus), ("Ctrl+T", self.press_talk), ("Ctrl+/", self.show_keys), ("Escape", self.stop),
                         ("Ctrl+Shift+O", self.open_code), ("Ctrl+J", self.toggle_code),
                         *((f"Ctrl+{n}", lambda n=n: self.code_tab(n - 1)) for n in range(1, 6))):
            QShortcut(QKeySequence(keys), self, activated=fn)
        for keys, fn in (("F2", self.rename), ("Delete", self.delete)):
            QShortcut(QKeySequence(keys), self.list, context=Qt.WidgetShortcut, activated=lambda f=fn: self._on_listed(f))

    def _on_listed(self, fn) -> None:
        i = self.list.currentItem()
        if i and i.data(Qt.UserRole):
            fn(i.data(Qt.UserRole))

    def eventFilter(self, _o, e) -> bool:
        if e.type() == e.Type.Wheel:
            QTimer.singleShot(0, self._see)
        return False

    def ask_on(self, card, req) -> None:
        """Ask, and make sure the question is on the screen: after a long answer it can be far above its end."""
        card.ask(req)
        self.stick = False

        def look() -> None:
            if card.req is req:
                self.scroll.ensureWidgetVisible(card)
                self.scroll.ensureWidgetVisible(card.no)
                self._see()
        for ms in (0, 60, 250):                               # once the new card has its size
            QTimer.singleShot(ms, card, look)

    def _see(self) -> None:
        bar = self.scroll.verticalScrollBar()
        self.stick = bar.value() >= bar.maximum() - 40

    # ------------------------------------------------------------ the AI
    def load_models(self) -> None:
        """In a thread: the offline AI's server can take a while to say what it has."""
        self._loading = tooling.Work(self._choices, self._models_known)

    def _models_known(self, found, _wrong) -> None:
        if self.leaving:
            return
        self.models = found or []
        self._fill_models()
        if not self.models:
            from future_orb import aiconfig
            QTimer.singleShot(20000, self.load_models)
            self.note(aiconfig.off_hint() if aiconfig.current() is None else
                      "The offline AI isn't ready yet. It starts with the PC, and this window will notice when it is.")
        elif self.notice.property("models"):
            self.note("")
        self.notice.setProperty("models", not self.models)
        self.show_context()

    def choice(self) -> models.Choice | None:
        want = (self.db.chat(self.chat) or {}).get("model") if self.chat else self.set_.get("model")
        return next((m for m in self.models if m.key == want), self.models[0] if self.models else None)

    def _fill_models(self) -> None:
        menu = self.model.menu()
        menu.clear()
        now = self.choice()
        for m in self.models:
            weak = self.creating.isChecked() and not m.online and models.weak_at_code(m.key)
            a = menu.addAction(m.label + ("" if m.online else tr(" · on this PC")) + (tr(" · weak at code") if weak else ""))
            a.setCheckable(True)
            a.setChecked(m is now)
            a.triggered.connect(lambda _c, k=m.key: self._choose("model", k))
        if self.models:
            menu.addSeparator()
        if self.creating.isChecked() and self.models and all(models.weak_at_code(m.key) for m in self.models if not m.online):
            for words in models.better_for_code(self.gb()).split(". ")[:1]:
                menu.addAction(words.rstrip(".")).setEnabled(False)
        now = self.choice()
        if now and now.online:
            menu.addAction(tr("Price of {now_label}…", now_label=now.label), self.edit_price)
        menu.addAction(tr("Get other models…"), lambda: self.launch("future-control"))
        self.model.setText((now.label if now else tr("No AI yet")) + " ▾")
        self.actions.setVisible(bool(now and now.acts) and not self.code)
        self.creating.setVisible(not self.code)
        self.show_mode()
        self.show_limits()
        self.actions.setEnabled(not self.creating.isChecked())
        self.actions.setToolTip(tr("Create is on: code runs in its closed box, and nothing else on this PC is touched") if self.creating.isChecked()
                                else tr("Let Ultron change files and run commands. It asks you first, every time"))
        self._status()

    def styles(self) -> dict[str, str]:
        return {**context.STYLES, **self.set_.get("styles", {})}

    def _fill_styles(self) -> None:
        menu = self.style_.menu()
        menu.clear()
        for name, words in self.styles().items():
            a = menu.addAction(tr(name))
            a.setToolTip(tr(words))
            a.setCheckable(True)
            a.setChecked(name == self.style_now)
            a.triggered.connect(lambda _c, n=name: self._choose("style", n))
        menu.addSeparator()
        menu.addAction(tr("Make a style…"), self.make_style)
        mine = self.set_.get("styles", {})
        if mine:
            sub = menu.addMenu(tr("Remove a style"))
            for name in mine:
                sub.addAction(tr(name), lambda n=name: self.remove_style(n))

    def _show_style(self, name: str) -> None:
        self.style_now = name if name in self.styles() else "Normal"
        self.style_.setText(self.style_now + " ▾")

    def make_style(self) -> None:
        name, ok = QInputDialog.getText(self, tr("Make a style"), tr("What is it called?"))
        name = name.strip()[:40]
        if not ok or not name:
            return
        if name in context.STYLES:
            QMessageBox.information(self, tr("Make a style"), tr("“{name}” is one of the built-in styles. Choose another name.", name=name))
            return
        words, ok = QInputDialog.getMultiLineText(self, "Make a style", tr("How should Ultron write in “{name}”?", name=name))
        if ok and words.strip():
            self.set_.setdefault("styles", {})[name] = words.strip()
            self._choose("style", name)

    def remove_style(self, name: str) -> None:
        self.set_.get("styles", {}).pop(name, None)
        self._choose("style", "Normal")

    def _choose(self, what: str, value: str) -> None:
        self.set_[what] = value                               # new chats start the same way
        save_settings(self.set_)
        self._keep(what, value)
        if what == "style":
            self._show_style(value)
        self._fill_models()
        self.show_context()

    def _keep(self, what: str, value) -> None:
        if self.chat:
            self.db.set_chat(self.chat, **{what: value})
        self.show_context()

    def _status(self, extra: str = "") -> None:
        now = self.choice()
        if not now:
            self.status.setText(tr("No AI to talk to yet"))
            return
        where = tr("Online: what you write is sent to your AI service") if now.online else tr("Offline: nothing leaves this PC")
        self.status.setText(" · ".join(x for x in (where, now.label, extra) if x))

    def _create_switched(self, on: bool) -> None:
        self._keep("making", int(on))
        self._fill_models()
        now = self.choice()
        if on and not create.available():
            self.note("Pages can be made here, but programs can't be run: the part of FutureOS New Dawn that runs code safely is missing.")
        elif on and now and not now.online and models.weak_at_code(now.key):
            self.note(tr("{now_label} writes simple pages and scripts, and often gets them wrong. {x}", now_label=now.label, x=models.better_for_code(self.gb())))
        else:
            self.note("")

    def gb(self) -> float:
        return getattr(self, "_gb", None) or aiconfig_memory()

    def work_folder(self) -> str:
        return work_folder()

    def keep_settings(self) -> None:
        save_settings(self.set_)

    def folder(self) -> str:
        return self.code.folder if self.code else (self.here() or {}).get("folder") or work_folder()

    def close_engine(self, chat: int) -> None:
        _key, eng = self.engs.pop(chat, (None, None))
        if eng:
            eng.close()
            if getattr(eng, "bridge", None):
                eng.bridge.close()

    def engine(self):
        now = self.choice()
        acts = now.acts and self.actions.isChecked() and not self.creating.isChecked() and not self.code       # Create and code have their own box
        key = (now.key, acts, self.folder())
        for chat in [c for c in self.engs if c != self.chat and c not in self.jobs]:
            self.close_engine(chat)                           # each may hold a program and its memory
        if self.engs.get(self.chat, (None,))[0] != key:
            self.close_engine(self.chat)
            self.engs[self.chat] = (key, self._make(now, self.folder(), acts, self.undo_))
        return self.eng

    # ------------------------------------------------------------ chats
    def fill_chats(self) -> None:
        self.list.clear()
        groups: dict[str, list[dict]] = {}
        today = time.localtime()[:3]
        p = self.db.project(self.project)
        self.where.setText(self.fontMetrics().elidedText(p["name"] if p else "All chats", Qt.ElideRight, 150) + " ▾")
        self.about.setVisible(bool(p))
        for c in self.db.chats(self.search.text()):
            if p and c["project"] != p["id"]:
                continue
            age = time.time() - c["updated"]
            g = ("Pinned" if c["pinned"] else "Today" if time.localtime(c["updated"])[:3] == today else
                 "This week" if age < 7 * 86400 else "Earlier")
            groups.setdefault(g, []).append(c)
        for g, chats in groups.items():
            head = QListWidgetItem(g)
            head.setFlags(Qt.NoItemFlags)
            f = head.font()
            f.setPointSizeF(f.pointSizeF() * 0.85)
            f.setBold(True)
            head.setFont(f)
            head.setForeground(QColor(self.c["muted"]))
            self.list.addItem(head)
            for c in chats:
                i = QListWidgetItem(c["title"])
                i.setToolTip(c["title"])
                i.setData(Qt.UserRole, c["id"])
                i.setData(Qt.UserRole + 1, c["title"])
                i.setData(Qt.UserRole + 2, self.code_name(c))
                self.list.addItem(i)
                if c["id"] == self.chat:
                    self.list.setCurrentItem(i)
        if not groups:
            none = QListWidgetItem(tr("Nothing found") if self.search.text().strip() else tr("Your chats will be listed here"))
            none.setFlags(Qt.NoItemFlags)
            self.list.addItem(none)
        self.mark_chats()

    def _fill_menu(self, menu: QMenu, ident: int | None) -> None:
        menu.clear()
        c = self.db.chat(ident) if ident else None
        if not c:
            menu.addAction(tr("Nothing here yet")).setEnabled(False)
            return
        menu.addAction(tr("Rename…"), lambda: self.rename(ident))
        menu.addAction(tr("Unpin") if c["pinned"] else tr("Pin"), lambda: (self.db.set_chat(ident, pinned=0 if c["pinned"] else 1), self.fill_chats()))
        if ident not in self.jobs:
            sub = menu.addMenu(tr("Move to project"))
            for p in [{"id": None, "name": "No project"}, *self.db.projects()]:
                a = sub.addAction(p["name"], lambda i=p["id"]: self.move(ident, i))
                a.setCheckable(True)
                a.setChecked(c["project"] == p["id"])
        if c["code"]:
            menu.addAction(tr("New session beside this one…"), lambda: self.split_session(ident))
        menu.addAction(tr("Export…"), lambda: self.export_chat(ident))
        menu.addSeparator()
        menu.addAction(tr("Delete…"), lambda: self.delete(ident))

    def chat_menu(self, at: QPoint) -> None:
        i = self.list.itemAt(at)
        if i and i.data(Qt.UserRole):
            m = QMenu(self)
            self._fill_menu(m, i.data(Qt.UserRole))
            m.exec(self.list.viewport().mapToGlobal(at))

    # ------------------------------------------------------------ projects
    def _fill_projects(self) -> None:
        menu = self.where.menu()
        menu.clear()
        for p in [{"id": None, "name": "All chats"}, *self.db.projects()]:
            a = menu.addAction(p["name"], lambda i=p["id"]: self.go_to(i))
            a.setCheckable(True)
            a.setChecked(p["id"] == self.project)
        menu.addSeparator()
        menu.addAction(tr("New project…"), self.new_project)

    def go_to(self, project: int | None) -> None:
        self.project = project
        if project:
            self.reader.read(project)                         # notice documents that have changed
        self.new_chat()
        self.fill_chats()

    def new_project(self) -> None:
        name, ok = QInputDialog.getText(self, tr("New project"), tr("What is it called?"))
        if ok and name.strip():
            self.go_to(self.db.add_project(name.strip()[:80]))
            self.edit_project()

    def edit_project(self) -> None:
        if not self.project:
            return
        now = self.choice()
        d = ProjectDialog(self, self.db, self.know, self.reader, self.project, now.label if now and now.online else "")
        d.exec()
        if d.deleted:
            self.project = None
        self.fill_chats()
        self.show_context()

    def edit_instructions(self) -> None:
        d = InstructionsDialog(self, self.set_.get("instructions", ""))
        if d.exec():
            self.set_["instructions"] = d.text.toPlainText().strip()
            save_settings(self.set_)
            self.show_context()

    def move(self, ident: int, project: int | None) -> None:
        self.db.set_chat(ident, project=project)
        self.fill_chats()
        if ident == self.chat:
            self.show_chat()

    def here(self) -> dict | None:
        """The project of the chat being looked at, or the one a new chat would be in."""
        return self.db.project((self.db.chat(self.chat) or {}).get("project") if self.chat else self.project)

    def remember(self, m: Message) -> None:
        p = self.here()
        if not p:
            return
        words, ok = QInputDialog.getMultiLineText(self, "Remember", tr("Add to the memory of “{name}”. Shorten it if you can: it goes with every question.", name=p['name']), plain(m.text)[:1500])
        if ok and words.strip():
            self.db.set_project(p["id"], memory=(p["memory"] + "\n- " + words.strip()).strip())
            self.note(tr("Added to the memory of {name}.", name=p['name']))
            self.show_context()

    def rename(self, ident: int) -> None:
        name, ok = QInputDialog.getText(self, tr("Rename chat"), tr("New name"), text=self.db.chat(ident)["title"])
        if ok:
            self.db.rename(ident, name)
            self.fill_chats()
            self._title()

    def delete(self, ident: int) -> None:
        if ident in self.jobs or self.round and self.round.chat == ident:
            self.note("Ultron is still answering in that chat. Stop it first.")
            return
        c = self.db.chat(ident)
        if QMessageBox.question(self, tr("Delete chat"), tr("Delete “{c_title}”? This can't be undone. Files that Ultron changed stay as they are.", c_title=c['title']),
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        for r in self.db.db.execute("select extra from messages where chat=?", (ident,)).fetchall():
            extra = json.loads(r[0] or "{}")
            for a in extra.get("actions", []):
                self.undo_.forget(a.get("undo") or "")
            for f in extra.get("files", []):
                if f.get("picture"):
                    Path(f["picture"]).unlink(missing_ok=True)
        self.db.delete_chat(ident)
        if ident == self.chat:
            self.new_chat()
        self.fill_chats()

    def new_chat(self, code=None) -> None:
        self.chat, self.code_new = None, code
        self._load_switches({"style": self.set_.get("style", "Normal"), "thinking": 0, "actions": 1, "making": 0})
        self.show_chat()
        self.list.clearSelection()
        self.box.setFocus()

    def open_chat(self, ident: int | None) -> None:
        if ident and ident != self.chat:
            self.chat, self.shown = ident, EARLIER
            self.unseen.discard(ident)
            self.mark_chats()
            self._load_switches(self.db.chat(ident))
            self.show_chat()
            self.box.setFocus()

    def _load_switches(self, c: dict) -> None:
        for w, on in ((self.thinking, c["thinking"]), (self.actions, c["actions"]), (self.creating, c["making"])):
            w.blockSignals(True)
            w.setChecked(bool(on))
            w.blockSignals(False)
        self._show_style(c["style"])
        self._fill_models()

    def _title(self) -> None:
        c = self.db.chat(self.chat) if self.chat else None
        t = tr("New chat") if not c or c["title"] == "New chat" else c["title"]
        self.title.setText(self.title.fontMetrics().elidedText(t, Qt.ElideRight, 380) + (" ▾" if c else ""))
        self.setWindowTitle(tr("{t} - Ultron Chat", t=t))

    # ------------------------------------------------------------ the conversation
    def show_chat(self) -> None:
        """Draw the branch being looked at. Messages that haven't changed keep their widgets."""
        self._title()
        c = self.db.chat(self.chat) if self.chat else None
        self.path = self.db.path(c["leaf"]) if c else []
        if self.live:
            self.path = [self.live if m.id == self.live.id else m for m in self.path]
        while self.col.v.count() > 1:
            w = self.col.v.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        self.views = {}
        if not self.path:
            self.col.v.insertWidget(0, self._hello())
        at = 0
        if len(self.path) > self.shown:
            more = push(tr("Show {shown} earlier messages", shown=len(self.path) - self.shown), self._earlier)
            self.col.v.insertWidget(0, more, 0, Qt.AlignHCenter)
            at = 1
        in_project = bool(self.here())
        for n, m in enumerate(self.path[-self.shown:]):
            v = MessageView(m, self.db.versions(m.id), self.c, self.dark, self.icon)
            v.act.connect(self.act)
            v.edited.connect(self.edited)
            v.version.connect(self.look_at)
            v.undo.connect(self.undo_action)
            v.opened.connect(self.open_attached)
            v.preview.connect(self.preview)
            v.again.connect(self.make_again)
            if hasattr(v, "speak"):
                v.rewind.setVisible(self.can_rewind(m.id))
                v.speak.setVisible(self.can_speak())
                v.keep.setVisible(in_project)
            busy = m is self.live
            v.set(m, busy)
            self.views[m.id] = v
            self.col.v.insertWidget(at + n, v)
        self.stick = True
        if self.job and self.job.pending and self.job.pending.answer is None:
            self.ask_on(self._view().action(self._card_of(self.live, self.job.pending)), self.job.pending)
        self.show_question()
        self._buttons()
        self.show_context()
        self.show_code()

    def _earlier(self) -> None:
        self.shown += 200
        self.show_chat()
        self.stick = False
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(0))

    def _hello(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 90, 0, 0)
        i = QLabel()
        i.setPixmap(sun(72, self.devicePixelRatioF()))
        i.setAlignment(Qt.AlignHCenter)
        v.addWidget(i)
        t = QLabel(tr("What shall we do in {x}?", x=Path(self.code.folder).name) if self.code else tr("What shall we work on?"))
        t.setAlignment(Qt.AlignHCenter)
        t.setStyleSheet("font-size: 26px; font-weight: 700")
        v.addWidget(t)
        s = small(self.code_hello() if self.code else "Your chats are kept on this PC. Drop a file here to ask about it.", "note")
        s.setAlignment(Qt.AlignHCenter)
        v.addWidget(s)
        return w

    def preview(self, code: str, lang: str) -> None:
        if lang == "run:python":
            self.run_code(code)
            return
        self.only("side")
        self.side_view.show_text(code, lang)

    def export_chat(self, ident: int) -> None:
        c = self.db.chat(ident)
        name = "".join(ch for ch in c["title"] if ch.isalnum() or ch in " -_").strip()[:60] or "Chat"
        file, kind = QFileDialog.getSaveFileName(self, tr("Export chat"), str(Path(work_folder()).parent / f"{name}.pdf"),
                                                 "PDF (*.pdf);;Markdown (*.md)")
        if not file:
            return
        if Path(file).suffix.lower() not in (".pdf", ".md"):
            file += ".md" if "Markdown" in kind else ".pdf"
        try:
            export.save(c["title"], self.db.path(c["leaf"]), file)
            self.note(tr("Saved as {file}", file=file))
        except OSError as e:
            self.note(tr("It couldn't be saved: {strerror}.", strerror=e.strerror))

    # ------------------------------------------------------------ voice
    def can_speak(self) -> bool:
        if not hasattr(self, "_speech"):
            self._speech = speech.available()
        return self._speech

    def press_talk(self) -> None:
        if not self.can_speak():
            return
        self.aloud.stop()
        if self.talk is None:
            from future_orb.talk import Conversation
            self.talk = Conversation(self)
            self.talk.state.connect(self._talk_state)
            self.talk.question.connect(self._heard)
            self.talk.note.connect(lambda t: self.note(t))
            self.talk.interrupted.connect(lambda: [j.stop() for j in self.jobs.values() if j.spoken])
        if not self.talk.on and self.job:
            self.note("Ultron is still answering. Press Stop first.")
            return
        self.talk.press()

    def talking(self) -> bool:
        return bool(self.talk and self.talk.on)

    def _talk_state(self, state: str) -> None:
        self.talk_button.setText({"off": "Talk", "speaking": "Cut in"}.get(state, "Stop talking"))
        self.box.setPlaceholderText({"starting": "Getting ready to listen…", "listening": "Listening. Speak now", "hearing": "Listening…",
                                     "thinking": "Thinking…", "speaking": "Ultron is speaking"}.get(state, "Ask Ultron"))

    def _heard(self, text: str) -> None:
        self.box.setPlainText(text)
        self.send(spoken=True)
        if not self.job:                                      # it couldn't be asked: the note says why
            self.talk.stop()

    def _reading(self, ident: int) -> None:
        for v in self.views.values():
            if hasattr(v, "speak"):
                v.speak.setText(tr("Stop reading") if v.m.id == ident else tr("Read aloud"))

    def announce(self, words: str) -> None:
        """Say something to the screen reader."""
        if QAccessible.isActive():
            QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self, words))

    # ------------------------------------------------------------ attachments
    def pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Attach files"), str(Path.home()))
        self.attach(paths)

    def attach(self, paths: list[str]) -> None:
        bad = []
        for p in paths[:20]:
            p = Path(p)
            if p.suffix.lower() in readers.PICTURES:
                img = QImage(str(p))
                if img.isNull():
                    bad.append(tr("{name} couldn't be opened.", name=p.name))
                else:
                    self._add_picture(img, p.name)
                continue
            try:
                self.attached.append({"name": p.name, "path": str(p), "text": readers.text_of(p)})
            except (readers.CantRead, OSError) as e:
                bad.append(str(e))
        self._chips()
        if bad:
            self.note(" ".join(bad))

    def attach_picture(self, img) -> None:
        self._add_picture(QImage(img), tr("Pasted picture {x}.png", x=time.strftime('%H.%M.%S')))
        self._chips()

    def _add_picture(self, img: QImage, name: str) -> None:
        if max(img.width(), img.height()) > 1600:
            img = img.scaled(1600, 1600, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        d = store.data_dir() / "pictures"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        f = d / f"{uuid.uuid4().hex}.png"
        img.save(str(f), "PNG")
        self.attached.append({"name": name, "picture": str(f)})

    def _chips(self) -> None:
        while self.chips.count() > 1:
            w = self.chips.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        for n, a in enumerate(self.attached):
            chip = Chip(a, True)
            chip.removed.connect(self._detach)
            chip.opened.connect(self.open_attached)
            self.chips.insertWidget(n, chip)
        self._meter_soon()

    def _detach(self, a: dict) -> None:
        if a.get("picture"):
            Path(a["picture"]).unlink(missing_ok=True)
        self.attached = [x for x in self.attached if x is not a]
        self._chips()

    def open_attached(self, a: dict) -> None:
        p = a.get("picture") or a.get("path")
        if p and Path(p).exists():
            self.only("side")
            if Path(p).suffix.lower() in readers.PICTURES:
                self.side_view.show_picture(p, a["name"])
                return
            try:
                self.side_view.show_text(readers.text_of(p), lang_of(p), a["name"], p)
            except readers.CantRead as e:
                self.note(str(e))
        elif a.get("text"):
            self.only("side")
            self.side_view.show_text(a["text"], lang_of(a["name"]), a["name"])
        else:
            self.note(tr("{a_name} has been moved or deleted.", a_name=a['name']))

    # ------------------------------------------------------------ what is sent
    def off(self) -> set[str]:
        c = self.db.chat(self.chat) if self.chat else None
        return set(json.loads(c["off"] or "[]")) if c else set()

    def passages(self, path: list[Message], room: int) -> list[dict]:
        """What the project's documents and long attachments say about the newest question. A quarter of the room at most."""
        asked = [m.text for m in path if m.role == "user"][-2:]
        if not asked:
            return []
        question = asked[-1] if len(knowledge.words(asked[-1])) > 3 else " ".join(asked)     # "and the second one?"
        files = [a for m in path for a in m.extra.get("files", []) if a.get("text")]
        for a in files:
            a["big"] = context.guess(a["text"]) > room * 0.4
        big, p, left, out = [a for a in files if a["big"] and not a.get("off")], self.here(), int(room * 0.25), []
        if big:
            out = [x for x in self.loose.pick(big[-4:], question, left // 2 if p else left) if x["id"] not in self.left_out]
            left -= sum(context.guess(x["text"]) + 12 for x in out)
        if p:
            out += self.know.search(p["id"], question, left, leave=self.left_out)
        return out

    def extras(self, path: list[Message], room: int) -> dict:
        """Instructions, memory and passages for this chat."""
        p = self.here() or {}
        return {"instructions": [("Your instructions", self.set_.get("instructions", "")), ("Project instructions", p.get("instructions", ""))],
                "memory": p.get("memory", ""), "off": self.off(), "passages": self.passages(path, room)}

    def make_context(self, path: list[Message]) -> context.Context:
        now = self.choice()
        acts = bool(now and now.acts and self.actions.isChecked() and not self.creating.isChecked())
        room = now.room if now else 2048
        extras = self.extras(path, room)
        if self.code:
            extras["instructions"] = [*extras["instructions"], *self.code_rules()]
            acts = False
        self.given = extras["passages"]
        style = self.styles().get(self.style_now, "")
        if self.talking():
            style += ("\n" if style else "") + SPOKEN
        box = self.toolbox()
        return context.build(path, room, style, tools=(box.words() + ("\n\n" + self.code.words() if self.code else "")) if box and box.all else "",
                             tools_in=self.folder() if acts else None, tool_cost=(engine.TOOL_COST if acts else 0) + (box.cost() if box else 0),
                             making=self.making_words() if self.creating.isChecked() else "", **extras)

    def send(self, spoken: bool = False) -> None:
        if self.talking() and not spoken:
            self.talk.stop()                                  # typing takes over from talking
        text = self.box.toPlainText().strip()
        if not text and not self.attached:
            return
        if self.busy():
            self.note("Ultron is still working. Press Stop first, or wait for it to finish.")
            return
        now = self.choice()
        if not now:
            self.load_models()
            return
        if self.attached and any(a.get("picture") for a in self.attached) and not self.sees():
            self.note(tr("{now_label} can't see pictures, so Ultron will only be told their names.", now_label=now.label))
        else:
            self.note("")
        if not self.chat:
            title = " ".join(text.split())[:60] or self.attached[0]["name"]
            self.chat = self.db.add_chat(title, self.project, model=now.key, style=self.style_now,
                                         thinking=int(self.thinking.isChecked()), actions=int(self.actions.isChecked()), making=int(self.creating.isChecked()),
                                         tools=getattr(self, "_new_tools", ""), code=self.code_new.dump() if self.code_new else "")
            self._new_tools = ""
            self.keep_code()
        parent = self.db.chat(self.chat)["leaf"]
        files = self.attached + self.mentioned(text)
        q = self.db.add(self.chat, "user", text, parent, extra={"files": files} if files else {})
        self.attached = []
        self._chips()
        self.box.clear()
        self.fill_chats()
        self.answer(q.id)

    def sees(self) -> bool:
        now = self.choice()
        return bool(now and (now.online or engine.Direct(now.key).can("vision")))

    def answer(self, question: int) -> None:
        """Ask for an answer to this message, as a new version if there is one already."""
        now = self.choice()
        if self.busy() or not now:
            self.note("Ultron is still working. Press Stop first." if self.busy() else "There is no AI to answer yet.")
            return
        path = self.db.path(question)
        ctx = self.make_context(path)
        given = [{k: v for k, v in p.items() if k != "id"} for p in self.given]
        self.left_out = set()
        pictures = [a for a in path[-1].extra.get("files", []) if a.get("picture")]
        images = [Path(a["picture"]).read_bytes() for a in pictures if Path(a["picture"]).exists()] if pictures and self.sees() else []
        if pictures and not images:
            ctx.sources += "(The user attached pictures you can't see: " + ", ".join(a["name"] for a in pictures) + ". Say so.)\n\n"
        live = self.db.add(self.chat, "assistant", "", question, state="writing", model=now.label,
                                extra={"sources": given} if given else {})
        self.start_job(Job(self.engine(), ctx, self.chat, live, self.thinking.isChecked(), images, self.toolbox(), self.point_for(live.id)))

    def start_job(self, job: Job) -> None:
        self.jobs[job.chat] = job
        job.spoken = self.talking()
        job.event.connect(self._event)
        job.over.connect(self._over)
        self.show_chat()
        self.mark_chats()
        job.start()
        self.tick.start()

    # ------------------------------------------------------------ while it answers
    def _event(self, kind: str, v) -> None:
        job = self.sender()
        if not isinstance(job, Job) or self.jobs.get(job.chat) is not job:
            return
        m, view, now = job.m, self._view(job), time.monotonic()
        aloud = job.spoken and self.talking()
        if kind == "text":
            if job.think_began:
                m.think_ms, job.think_began = m.think_ms + int((now - job.think_began) * 1000), None
            m.text += v
            if aloud:
                self.talk.answer_part(v)
        elif kind == "think":
            job.think_began = job.think_began or now
            m.thinking += v
        elif kind == "action":
            acts = m.extra.setdefault("actions", [])
            at = next((i for i, a in enumerate(acts) if a["id"] == v["id"]), None)
            if at is None:
                acts.append(v)
            else:
                acts[at] = v
            if view:
                view.action(v)
            if job.pending and v["id"] == job.pending.id and v["state"] != "waiting":
                job.pending = None
                self.mark_chats()
        elif kind == "note":
            if job.chat == self.chat:
                self.note(v)
        elif kind == "ask":
            job.pending = v                                   # kept until it is answered: the chat may be opened later
            if view:
                self.ask_on(view.action(self._card_of(m, v)), v)
                self._status(tr("Ultron is asking for your permission"))
            QApplication.alert(self)
            self.mark_chats()
            self.announce(tr("Ultron is asking: {v_title}", v_title=v.title))
            self.tell(job.chat, tr("Ultron needs you"), v.title)
            if aloud:
                self.talk.answer_part("\nI need your permission first. Please look at the screen.\n")
        elif kind == "usage":
            m.tokens_in, m.tokens_out = v["in"], v["out"]
            m.extra["cut"] = bool(v.get("cut"))
            job.speed = v.get("speed") or 0

    @staticmethod
    def _card_of(m: Message, req) -> dict:
        return next((a for a in m.extra["actions"] if a["id"] == req.id), m.extra["actions"][-1])

    def _view(self, job: Job | None = None) -> MessageView | None:
        job = job or self.job
        return self.views.get(job.m.id) if job and job.chat == self.chat else None

    def _draw_live(self) -> None:
        if not self.jobs:
            self.tick.stop()
            return
        now = time.monotonic()
        for j in self.jobs.values():
            if now - j.saved > 1:
                j.saved = now
                self.db.update(j.m.id, text=j.m.text, thinking=j.m.thinking, extra=j.m.extra)
                if j.chat == self.chat and not j.pending:
                    self._status(f"answering, {seconds((now - j.began) * 1000)}")
        m, v = self.live, self._view()
        if v:
            shown = (len(m.text), len(m.thinking))
            if v.property("shown") != shown:
                v.setProperty("shown", shown)
                v.set(m, True)
            v.waiting(self.job.began, "Reading and thinking…")

    def _over(self, state: str, words: str) -> None:
        job = self.sender()
        if not isinstance(job, Job) or self.jobs.get(job.chat) is not job:
            return
        m, here = job.m, job.chat == self.chat
        if job.think_began:
            m.think_ms += int((time.monotonic() - job.think_began) * 1000)
        m.text = m.text.strip()
        if state == "done" and not m.text and not m.extra.get("actions"):
            state, words = "failed", "The model gave an empty answer. Press Retry."
        if words:
            m.extra["error"] = words
        m.state, m.ms = state, int((time.monotonic() - job.began) * 1000)
        self.db.update(m.id, text=m.text, thinking=m.thinking, think_ms=m.think_ms, ms=m.ms, tokens_in=m.tokens_in,
                       tokens_out=m.tokens_out, state=m.state, extra=m.extra)
        if state == "done":
            job.eng.heard(m.id)
        view = self._view(job)
        del self.jobs[job.chat]
        if view:
            view.set(m)
            self.path = [m if x.id == m.id else x for x in self.path]
        if here:
            self._status(tr("{job_speed:.1f} tokens a second", job_speed=job.speed) if job.speed else "")
            self._buttons()
        if not here or not self.isActiveWindow():
            self.unseen.add(job.chat)
        self.mark_chats()
        self.code_over(job.chat, m)
        self.announce({"done": "Ultron has answered.", "stopped": "Stopped."}.get(state, words))
        if state != "stopped":
            self.tell(job.chat, tr("Ultron has finished") if state == "done" else tr("Ultron couldn't finish"), (self.db.chat(job.chat) or {}).get("title", ""))
        if self.isHidden() and not self.jobs and not self.round:
            self.leave()
            return
        if not job.spoken:
            pass
        elif self.talking() and state == "stopped":
            if self.talk.now in ("thinking", "speaking"):
                self.talk.stop()
        elif self.talking():
            self.talk.answered(m.text or words, streamed=bool(m.text))
        self.show_context()
        if state == "done" and self.creating.isChecked() and view and m.role == "assistant":
            self.made(m)

    def stop(self) -> None:
        self.aloud.stop()
        if self.round:
            self.round.stop()
        if self.job:
            self.job.stop()
        elif self.talking():
            self.talk.stop()

    def _go(self) -> None:
        self.stop() if self.busy() else self.send()

    def _buttons(self) -> None:
        self.go.setText(tr("Stop") if self.busy() else tr("Send"))
        self.go.setToolTip(tr("Stop (Esc)") if self.busy() else tr("Send (Enter)"))

    # ------------------------------------------------------------ message buttons
    def act(self, what: str, ident: int) -> None:
        m = self.db.message(ident)
        if what == "retry":
            self.answer(m.parent)
        elif what == "continue":
            if self.busy():
                return
            q = self.db.add(self.chat, "user", "Continue from exactly where you stopped.", ident)
            self.answer(q.id)
        elif what == "save":
            self.save_message(m)
        elif what == "rewind":
            self.rewind(m)
        elif what == "remember":
            self.remember(m)
        elif what == "speak":
            self.speak(m)

    def speak(self, m: Message) -> None:
        if self.talking():
            self.note("Stop talking first, then press Read aloud.")
            return
        self.aloud.press(m.id, m.text)

    def save_message(self, m: Message) -> None:
        name = "".join(ch for ch in " ".join(m.text.split())[:40] if ch.isalnum() or ch in " -_").strip() or "Ultron"
        path, _ = QFileDialog.getSaveFileName(self, tr("Save message"), str(Path(work_folder()).parent / f"{name}.md"),
                                              "Markdown (*.md);;Text (*.txt)")
        if path:
            try:
                Path(path).write_text(plain(m.text) if path.endswith(".txt") else m.text, encoding="utf-8")
                self.note(tr("Saved as {x}", x=path))
            except OSError as e:
                self.note(tr("It couldn't be saved: {strerror}.", strerror=e.strerror))

    def edited(self, ident: int, text: str) -> None:
        if self.busy():
            self.note("Ultron is still working. Press Stop first.")
            return
        old = self.db.message(ident)
        q = self.db.add(self.chat, "user", text.strip(), old.parent, extra={"files": old.extra["files"]} if old.extra.get("files") else {})
        self.answer(q.id)

    def look_at(self, ident: int) -> None:
        if self.job or self.round and self.round.chat == self.chat:
            self.note("Ultron is still working. Press Stop first.")
            return
        self.db.look_at(ident)
        self.show_chat()

    def undo_action(self, ident: int, a: dict) -> None:
        rec = self.undo_.load(a.get("undo") or "")
        if not rec:
            self.note("The saved copies for this are gone.")
            return
        later = self.undo_.changed_since(rec)
        if later and QMessageBox.question(
                self, tr("Undo"), tr("These files have changed since:\n\n") + "\n".join(later[:10]) + tr("\n\nPut the old ones back? The newer "
                "ones are kept beside them."), QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        try:
            done = self.undo_.undo(rec, force=bool(later))
        except (undo.CantUndo, OSError) as e:
            self.note(tr("It couldn't be undone. {x}", x=e))
            return
        m = next((j.m for j in self.jobs.values() if j.m.id == ident), None) or self.db.message(ident)
        for x in m.extra.get("actions", []):
            if x.get("undo") == rec["id"]:
                x["undone"] = True
                self.views[ident].action(x)
        self.db.update(ident, extra=m.extra)
        self.note(tr("Put back: {x}", x=', '.join((Path(p).name for p in done))))

    def _last(self, what: str) -> None:
        if self.path and self.path[-1].role == "assistant" and not self.busy():
            self.act(what, self.path[-1].id)

    def edit_last(self) -> None:
        m = next((m for m in reversed(self.path) if m.role == "user"), None)
        if m and m.id in self.views and not self.busy():
            self.views[m.id].edit()

    def copy_last(self) -> None:
        m = next((m for m in reversed(self.path) if m.role == "assistant" and m.text), None)
        if m and m.id in self.views:
            self.views[m.id].copy.click()

    # ------------------------------------------------------------ the context panel
    def _meter_soon(self) -> None:
        self._soon.start()

    def show_context(self) -> None:
        if not hasattr(self, "_soon"):
            return
        path = [m for m in self.path if m is not self.live]
        draft = self.box.toPlainText()
        if draft.strip() or self.attached:
            path = path + [Message(0, 0, None, "user", draft, extra={"files": self.attached})]
        ctx = self.make_context(path)
        self.show_facts()
        share = min(ctx.share, 1)
        self.meter.setValue(round(share * 100))
        self.meter_words.setText(tr("About {ctx_used:,} of {ctx_room:,} tokens", ctx_used=ctx.used, ctx_room=ctx.room))
        self.meter_words.setAccessibleName(tr("Room used: about {round_share_100} per cent. Show what Ultron can see", round_share_100=round(share * 100)))
        near = share >= context.WARN * (1 - context.ANSWER) / 0.75 or ctx.dropped
        self.meter_words.setStyleSheet(f"color: {'#ffb4ab' if self.dark else '#a3261b'}; font-weight: 600" if near else "")
        self.shorten.setEnabled(sum(1 for m in ctx.turns if m.id) >= 2 and not self.busy())
        if self.panel.isHidden():
            return
        self.room.setText(tr("About {ctx_used:,} of {ctx_room:,} tokens (pieces of words). A quarter is kept free for the answer.", ctx_used=ctx.used, ctx_room=ctx.room) +
                          (tr(" {ctx_dropped} older messages no longer fit.", ctx_dropped=ctx.dropped) if ctx.dropped else ""))
        while self.items.count() > 1:
            w = self.items.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        for n, i in enumerate(ctx.items):
            box = QCheckBox(self.fontMetrics().elidedText(i.name, Qt.ElideRight, 205) + f"  {i.tokens:,}")
            box.setToolTip(i.name)
            box.setAccessibleName(tr("{i_name}, about {i_tokens} tokens", i_name=i.name, i_tokens=i.tokens))
            box.setChecked(i.used)
            can = bool(i.key) and (bool(i.message) or bool(self.chat) or i.kind == "passage") or bool(i.message) and i.kind in ("message", "summary", "file") and not i.name.endswith("(doesn't fit)")
            box.setEnabled(can)
            if can:
                box.toggled.connect(lambda on, it=i: self._see_item(it, on))
            self.items.insertWidget(n, box)

    def _see_item(self, item: context.Item, on: bool) -> None:
        if item.kind == "passage":
            self.left_out.add(int(item.key))
            QTimer.singleShot(0, self.show_context)
            return
        if not item.message:
            self.db.set_chat(self.chat, off=json.dumps(sorted(self.off() - {item.key} if on else self.off() | {item.key})))
            QTimer.singleShot(0, self.show_context)
            return
        m = self.db.message(item.message)
        if item.kind == "file":
            for a in m.extra.get("files", []):
                if a["name"] == item.key:
                    a["off"] = not on
            self.db.update(m.id, extra=m.extra)
        else:
            self.db.update(m.id, hidden=int(not on))
        fresh = self.db.message(m.id)
        self.path = [fresh if x.id == m.id else x for x in self.path]
        if m.id in self.views:
            self.views[m.id].set(fresh)
        QTimer.singleShot(0, self.show_context)

    def summarise(self) -> None:
        """Ask the model for a summary, kept as a message. What came before stays in the chat."""
        if self.busy() or not self.path or not self.choice():
            return
        ctx = self.make_context(self.path)
        ask = Message(0, 0, None, "user", context.SUMMARISE + context.transcript(ctx.turns))
        short = context.Context(system="You write short, accurate summaries.", turns=[ask], room=ctx.room)
        now = self.choice()
        eng = engine.Direct(now.key) if not now.online and now.key != "online" else self._make(now, self.folder(), False, self.undo_)
        live = self.db.add(self.chat, "summary", "", self.path[-1].id, state="writing", model=now.label)
        self.start_job(Job(eng, short, self.chat, live, False, []))

    # ------------------------------------------------------------ window
    def note(self, words: str) -> None:
        self.notice.setText(words)
        self.notice.setVisible(bool(words))

    def toggle_side(self) -> None:
        self.side.setVisible(self.side.isHidden())
        self.set_["side"] = not self.side.isHidden()
        save_settings(self.set_)

    def toggle_context(self) -> None:
        self.only("panel")
        self.panel.setVisible(self.panel.isHidden())
        self.show_context()

    def find(self) -> None:
        self.side.show()
        self.search.setFocus()
        self.search.selectAll()

    def show_keys(self) -> None:
        d = QDialog(self)
        d.setWindowTitle(tr("Keyboard shortcuts"))
        g = QGridLayout(d)
        g.setContentsMargins(24, 20, 24, 20)
        g.setHorizontalSpacing(40)
        for n, (what, keys) in enumerate(SHORTCUTS):
            g.addWidget(QLabel(tr(what)), n, 0)
            g.addWidget(small(keys.replace("Return", "Enter"), "note"), n, 1)
        d.exec()

    def launch(self, *cmd: str) -> None:
        from PySide6.QtCore import QProcess
        if not QProcess.startDetached(cmd[0], list(cmd[1:]))[0]:
            self.note("That couldn't be opened.")

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.ActivationChange and self.isActiveWindow() and self.chat in self.unseen:
            self.unseen.discard(self.chat)
            self.mark_chats()

    def show_front(self) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def mark_chats(self) -> None:
        """Beside each chat in the list: working, needs you, or finished while you were away. The bar shows how many wait for you."""
        badge("future-ultron-chat", count=len(self.unseen | {n for n, j in self.jobs.items() if j.pending}))
        for n in range(self.list.count()):
            i = self.list.item(n)
            chat = i.data(Qt.UserRole)
            if not chat:
                continue
            j = self.jobs.get(chat)
            word = "needs you" if j and j.pending else "working" if j else "done" if chat in self.unseen else ""
            title = i.data(Qt.UserRole + 1)
            i.setText({"needs you": "● ", "working": "◌ ", "done": "✓ "}.get(word, "") + title)
            i.setToolTip(title + (f" ({word})" if word else "") + (f"\n{i.data(Qt.UserRole + 2)}" if i.data(Qt.UserRole + 2) else ""))
            i.setData(Qt.AccessibleTextRole, title + (f", {word}" if word else ""))
            i.setForeground(QColor(self.c["accent"] if word in ("needs you", "done") else self.c["ink"]))

    def tell(self, chat: int, what: str, words: str) -> None:
        """A desktop notification, when the user isn't looking at this chat."""
        if self.isVisible() and self.isActiveWindow() and chat == self.chat:
            return
        notify.send(what, words, lambda: self.on_screen.do.emit(lambda: self.come_to(chat)))

    def come_to(self, chat: int) -> None:
        self.show_front()
        if self.db.chat(chat):
            self.open_chat(chat)

    # ---- routines
    def edit_routines(self) -> None:
        routines.Dialog(self, self.run_routine).exec()

    def run_routine(self, ident: int, tries: int = 0) -> None:
        """In a chat of its own, leaving the one that is looked at as it is."""
        r, now = routines.get(ident), self.choice()
        wrong = coding.outside(r.folder) if r and r.folder else None
        if r and not now and not wrong and tries < 60:        # the list of AIs is still being read, or the offline AI is starting
            if tries % 10 == 9:
                self.load_models()
            QTimer.singleShot(1000 if tries > 5 else 200, self, lambda: self.run_routine(ident, tries + 1))
            return
        if not r or not now or wrong:
            notify.send("A routine couldn't run", (f"{r.name}: " if r else "") + (wrong or ("There is no AI to answer." if r else "It isn't there any more.")))
            if self.isHidden() and not self.jobs:
                self.leave()
            return
        was, new, draft, project, files = self.chat, self.code_new, self.box.toPlainText(), self.project, self.attached
        s = coding.Session(r.folder, after=self.set_.get("after", {}).get(r.folder, "")) if r.folder else None
        self.attached = []
        self.chat = self.db.add_chat(f"{r.name}, {time.strftime('%d %B').lstrip('0')}", None, model=now.key, style=self.style_now, actions=int(self.actions.isChecked()),
                                     code=s.dump() if s else "")
        mine = self.chat
        self.answer(self.db.add(mine, "user", r.words, None).id)
        self.fill_chats()
        if not self.isHidden():                               # the user is doing something else here
            if was:
                self.open_chat(was)
            else:
                self.new_chat(new)
        self.project, self.attached = project, files
        self._chips()
        self.box.setPlainText(draft)
        if mine not in self.jobs and self.isHidden() and not self.jobs:
            self.leave()

    def edit_price(self) -> None:
        now = self.choice()
        d = routines.Prices(self, now.label, self.set_.get("prices", {}).get(now.label))
        if d.exec():
            p = self.set_.setdefault("prices", {})
            p.pop(now.label, None) if d.value is None else p.update({now.label: d.value})
            self.keep_settings()
            self.show_facts()

    def leave(self) -> None:
        self.leaving = True
        self.close()

    def closeEvent(self, e) -> None:
        if (self.jobs or self.round) and not self.leaving:    # carry on, and say so when it is done
            e.ignore()
            self.hide()
            notify.send("Ultron is still working", "You'll be told when it is finished or needs you.", lambda: self.on_screen.do.emit(self.show_front))
            return
        if self.round:
            self.round.stop()
            self.round.thread_.join(3)
            self.round = None
        for job in self.jobs.values():
            job.stop()
        for job in self.jobs.values():
            job.thread_.join(3)
            self.db.update(job.m.id, text=job.m.text, thinking=job.m.thinking, state="stopped", extra=job.m.extra)
        self.jobs = {}
        for a in self.attached:
            if a.get("picture"):
                Path(a["picture"]).unlink(missing_ok=True)
        for chat in list(self.engs):
            self.close_engine(chat)
        self.servers.close()
        self.close_code()
        self.reader.close()
        self.aloud.stop()
        if self.talk:
            self.talk.shut_down()
        if self._side:
            self._side.close_web()
        self.tick.stop()
        super().closeEvent(e)
        self.gone.emit()


def main() -> int:
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)      # the page preview is loaded later and needs this now
    app = QApplication(sys.argv)
    app.setApplicationName("Ultron Chat")
    app.setDesktopFileName(NAME)
    if theme:
        theme.apply_app(app)
    routine = int(sys.argv[2]) if len(sys.argv) == 3 and sys.argv[1] == "--routine" and sys.argv[2].isdigit() else 0
    # one window: a second start brings the first one forward
    where = f"{NAME}-{os.getuid()}"
    s = QLocalSocket()
    s.connectToServer(where)
    if s.waitForConnected(300):
        s.write(f"routine {routine}".encode() if routine else b"show")
        s.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(where)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.listen(where)
    w = Window()
    app.setQuitOnLastWindowClosed(False)                      # it may be hidden and still working
    w.gone.connect(app.quit)

    def told() -> None:
        c = server.nextPendingConnection()
        c.waitForReadyRead(300)
        said = bytes(c.readAll()).decode("ascii", "replace")
        c.close()
        w.run_routine(int(said[8:])) if re.fullmatch(r"routine \d{1,9}", said) else w.show_front()
    server.newConnection.connect(told)
    if routine:
        w.run_routine(routine)                                # nobody asked for a window: it shows itself when it is needed
    else:
        w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
