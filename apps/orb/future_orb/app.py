# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The orb: a round, always-on-top button. Click it to talk to Ultron.

Left-click: talk to Ultron (or just open the chat panel, if voice is off).  Drag: move it.
Right-click: menu (Ultron in a terminal, stop/resume Future Pilot, quit). Ultron's engine is Goose.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import sys

import os

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import (QColor, QGuiApplication, QPainter, QPen, QRadialGradient,
                           QTextCursor)
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPushButton, QTextBrowser, QVBoxLayout, QWidget)

from . import aiconfig, commands, voiceconf
from .client import LOADING, Cancelled, UltronClient, UltronError
from .talk import Conversation
from .tasks import DONE, FAILED, STOPPED, Task, Tasks
from future_lang import tr

ORB = 76
SUN = QColor("#ffb547")
SKY = QColor("#1b2a4a")
LISTEN = QColor("#3ddbb4")   # the microphone is on
STATUS = {"off": "", "starting": "Getting ready to listen…", "listening": "Listening. Go ahead.",
          "hearing": "Listening…", "thinking": "Thinking…", "speaking": "Speaking. Press the button to cut in."}


WARM_AFTER_MS = 180_000   # let the desktop settle after login before loading the offline AI


class Warmer(QObject):
    """Loads the offline model in the background (Ollama runs at low priority, so the desktop comes first)."""
    done = Signal(bool)

    def __init__(self, client: UltronClient) -> None:
        super().__init__()
        self.client = client

    def run(self) -> None:
        self.done.emit(self.client.warm())


def keep_awake(on: bool, cookie: int | None = None) -> int | None:
    """Stop the screen locking while Ultron works (the 0.6.3 test locked mid-answer). Returns the cookie."""
    try:
        from PySide6.QtDBus import QDBusConnection, QDBusInterface
        bus = QDBusConnection.sessionBus()
        if not bus.isConnected():
            return None
        ss = QDBusInterface("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver", bus)
        if not ss.isValid():
            return None
        if on:
            reply = ss.call("Inhibit", "future-orb", "Ultron is answering a question")
            args = reply.arguments()
            return int(args[0]) if args else None
        if cookie is not None:
            ss.call("UnInhibit", cookie)
    except Exception:
        pass
    return None


class Worker(QObject):
    part = Signal(str)          # a piece of the answer, as it arrives
    done = Signal(str, bool)

    def __init__(self, client: UltronClient, text: str, spoken: bool = False) -> None:
        super().__init__()
        self.client, self.text, self.spoken = client, text, spoken
        self.cancelled = False

    def run(self) -> None:
        try:
            if self.cancelled:
                raise Cancelled("Stopped.")
            self.done.emit(self.client.ask(self.text, self.part.emit, self.spoken), True)
        except Cancelled:
            self.done.emit("", False)
        except UltronError as exc:
            self.done.emit(str(exc), False)


class Panel(QFrame):
    caption = Signal(str, str)           # who, and all of what they have said so far
    screen_wanted = Signal(str)          # part of the command screen: home, system, security, tasks, scan

    FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    LOOK = """
        #panel { background: #111a2e; border: 1px solid #ffb547; border-radius: 14px; }
        QTextBrowser { background: transparent; color: #e8ecf5; border: none; font-size: 14px; }
        QLineEdit { background: #1e2a44; color: white; border-radius: 8px; padding: 8px; font-size: 14px; }
        #status { color: #3ddbb4; font-size: 13px; }
        #talk { background: #3ddbb4; }
        QPushButton { background: #ffb547; color: #111a2e; border-radius: 8px; padding: 8px 14px; font-weight: bold; }
        """

    def __init__(self, client: UltronClient) -> None:
        super().__init__(None, self.FLAGS)
        self.client = client
        self.setObjectName("panel")
        self.setWindowTitle(tr("Ask Ultron"))            # the KWin script "future-orb" finds both windows by name
        self.setStyleSheet(self.LOOK)
        self.resize(380, 440)
        lay = QVBoxLayout(self)
        self.log = QTextBrowser()
        self.log.setOpenExternalLinks(False)
        self.entry = QLineEdit(placeholderText=tr("Ask Ultron…"))
        send = QPushButton(tr("Ask"))
        self.dock_button = QPushButton("\u26f6")
        self.dock_button.setToolTip(tr("Open the command screen"))
        self.dock_button.setAccessibleName(tr("Open the command screen"))
        self.dock_button.clicked.connect(lambda: self.screen_wanted.emit("home"))
        self.talk = Conversation(self)
        self.talk_button = QPushButton(tr("Talk"))
        self.talk_button.setObjectName("talk")
        self.talk_button.setMinimumWidth(78)          # wide enough for "Cut in"
        self.talk_button.setToolTip(tr("Talk to Ultron out loud. Everything stays on this PC."))
        self.talk_button.clicked.connect(self.press_talk)
        self.status = QLabel("")
        self.status.setObjectName("status")
        row = QHBoxLayout()
        row.addWidget(self.entry)
        row.addWidget(send)
        row.addWidget(self.talk_button)
        row.addWidget(self.dock_button)
        lay.addWidget(self.log)
        lay.addWidget(self.status)
        self.status.hide()
        lay.addLayout(row)
        self.entry.returnPressed.connect(self.submit)
        send.clicked.connect(lambda: self.submit())
        self._thread: QThread | None = None
        self._streamed = False
        self._so_far = ""
        self.docked = False                   # shown inside the command screen
        self.tasks = Tasks(self)
        self._task: Task | None = None        # the question being answered now
        self._waiting: str | None = None      # said while the last answer was still being stopped
        self.on_talk = None                   # set by the orb: a conversation is starting
        self.talk.state.connect(self._talk_state)
        self.talk.question.connect(self._heard)
        self.talk.note.connect(lambda t: self.say("Ultron", t, "#ffb547"))
        self.talk.interrupted.connect(self.cancel)
        self.on_loading = None          # set by the orb: start loading the offline AI now
        self.before_ask = None          # set by the orb: make sure the offline AI is loading
        self.say("Ultron", "Hi. Ask me anything. If you let me use Future Pilot, "
                 "I will ask before every click.", "#ffb547")
        self.say("Tip", "Music: try \u201cplay something relaxing\u201d, \u201cplay my liked songs\u201d, "
                 "\u201cnext song\u201d or \u201cwhat's playing?\u201d", "#7fd1ff")
        if voiceconf.available():
            self.say("Tip", "Press Talk or the Orb and just speak. The microphone is only on while the Orb is "
                     "green, and your voice is never saved or sent anywhere.", "#7fd1ff")
        self.refresh_voice()
        if aiconfig.current() is None and aiconfig.mode() == "auto":
            self.say("Ultron", aiconfig.OFF_HINT, "#9fb3d9")

    def say(self, who: str, text: str, colour: str = "#9fb3d9") -> None:
        safe = (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace("\n", "<br>"))
        self.log.append(f'<p><b style="color:{colour}">{who}</b><br>{safe}</p>')
        self._to_end()
        if text and who != "Tip":
            self.caption.emit(who, text)

    def _to_end(self) -> None:
        bar = self.log.verticalScrollBar()
        bar.setValue(bar.maximum())

    # ----- talking -----
    def refresh_voice(self) -> None:
        """The Talk button is there only when voice is installed and turned on (Control Centre)."""
        self.talk_button.setVisible(voiceconf.available())

    def press_talk(self) -> None:
        if not self.talk.on:
            self.refresh_voice()
            if not voiceconf.available():
                self.say("Ultron", "Voice is turned off. To turn it on, open Control Centre, Overview, Assistant."
                         if voiceconf.installed() else "Voice isn't installed on this PC.", "#ffb547")
                return
            if self._thread is not None:
                self.cancel()                    # a typed question is still being answered: talk instead
            if self.on_talk:
                self.on_talk()
        self.talk.press()

    def _talk_state(self, state: str) -> None:
        self.status.setText(STATUS[state])
        self.status.setVisible(state != "off")
        self.talk_button.setText({"off": "Talk", "speaking": "Cut in"}.get(state, "Stop"))
        if state == "off":
            self._waiting = None
            QTimer.singleShot(0, self._next)

    def _heard(self, text: str) -> None:
        if self._thread is not None:
            self._waiting = text
        else:
            self._ask(text, spoken=True)

    def shut_down(self) -> None:
        """The Orb is quitting: end the speech engine and any answer being worked on."""
        self.talk.shut_down()
        self.cancel()
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(3000)

    def cancel(self) -> None:
        if self._thread is not None:
            self._worker.cancelled = True
            self.client.cancel()

    # ----- asking -----
    def submit(self) -> None:
        text = self.entry.text().strip()
        if not text:
            return
        if self.talk.on:
            self.talk.stop()                     # typing takes over from talking
        self.entry.clear()
        self.run_task(text)

    def run_task(self, text: str) -> None:
        """Ask now, or as soon as Ultron is free: it does one thing at a time."""
        if self._thread is None and not self.talk.on:
            self._ask(text)
            return
        t = self.tasks.add("Question", text, running=False)
        t.stop = lambda: self.tasks.finish(t, STOPPED)
        self.say("Ultron", f"I'll do that next: {text}", "#9fb3d9")

    def _next(self) -> None:
        if self._thread is None and not self.talk.on:
            for t in self.tasks.waiting():
                self._ask(t.title, task=t)
                return

    def _stop_task(self) -> None:
        if self.talk.on:
            self.talk.stop()
        self.cancel()

    def _ask(self, text: str, spoken: bool = False, task: Task | None = None) -> None:
        self.say("You", text, "#7fd1ff")
        want = commands.screen(text)
        if want:                                 # the command screen: this window's own job, not the AI's
            self.tasks.finish(task)
            self.say("Ultron", commands.SCREEN_SAYS[want], "#ffb547")
            self.screen_wanted.emit(want)
            if spoken:
                self.talk.answered(commands.SCREEN_SAYS[want], streamed=False)
            else:
                QTimer.singleShot(0, self._next)
            return
        if task is None:
            task = self.tasks.add("Voice" if spoken else "Question", text)
        else:
            self.tasks.begin(task)
        task.stop = self._stop_task
        self._task = task
        if self.before_ask:
            self.before_ask()
        self.entry.setPlaceholderText(tr("Ultron is thinking…"))
        self._awake = keep_awake(True)
        self._streamed, self._so_far = False, ""
        self._thread = QThread(self)
        self._worker = Worker(self.client, text, spoken)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.part.connect(self._part)
        self._worker.done.connect(self._answer)
        self._thread.start()

    def _part(self, text: str) -> None:
        if self._worker.cancelled:
            return
        if self._worker.spoken:
            self.talk.answer_part(text)
        if not self._streamed:
            text = text.lstrip()
            if not text:
                return
            self._streamed = True
            self.say("Ultron", "", "#ffb547")
        cur = QTextCursor(self.log.document())
        cur.movePosition(QTextCursor.End)
        cur.insertText(text)
        self._so_far += text
        self.caption.emit("Ultron", self._so_far)
        self.tasks.note(self._task, "Answering")
        self._to_end()

    def _answer(self, text: str, ok: bool) -> None:
        worker = self._worker
        loading = not ok and text == LOADING
        if not ok and text in (aiconfig.OFF_HINT, aiconfig.OFF_BY_USER):
            ok = True       # not a fault: say it in Ultron's voice
        shown = ok and self._streamed
        if text and not shown and not worker.cancelled:
            self.say("Ultron" if ok or loading else "Problem", text, "#ffb547" if ok or loading else "#ff6b6b")
        self.entry.setPlaceholderText(tr("Ask Ultron…"))
        keep_awake(False, getattr(self, "_awake", None))
        self._awake = None
        if loading and self.on_loading:
            self.on_loading()
        if self._thread:
            self._thread.quit()
            self._thread.wait()
            self._thread = None
        self.tasks.finish(self._task, STOPPED if worker.cancelled else DONE if ok else FAILED,
                          "" if worker.cancelled else " ".join(text.split())[:300])
        self._task = None
        QTimer.singleShot(0, self._next)
        if worker.spoken and not worker.cancelled:
            self.talk.answered(text, streamed=shown)
        if self._waiting is not None:
            text, self._waiting = self._waiting, None
            self._ask(text, spoken=True)

    def hideEvent(self, e) -> None:              # never listen with the panel out of sight
        if not self.docked:                      # the command screen shows it on its core instead
            self.talk.stop()
        super().hideEvent(e)

    def keyPressEvent(self, e) -> None:  # Esc hides the panel
        if e.key() == Qt.Key_Escape and not self.docked:
            self.hide()
        else:
            super().keyPressEvent(e)


class Orb(QWidget):
    def __init__(self) -> None:
        # the orb never takes keyboard focus (at login or when clicked); only the chat panel does
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAccessibleName(tr("Future Orb"))
        self.setWindowTitle(tr("Future Orb"))
        self.setAccessibleDescription(tr("Click to talk to Ultron. Meta+Space opens it for typing."))
        self.setFixedSize(ORB + 12, ORB + 12)
        self.setToolTip(tr("Future Orb: click to talk to Ultron"))
        # the lighter model on a small PC can take minutes per answer while memory is tight: wait longer
        self.client = UltronClient(timeout=300.0 if aiconfig.big_enough() else 900.0)
        self.panel = Panel(self.client)
        self.panel.on_loading = lambda: self.warm()
        self.panel.before_ask = self._before_ask
        self.panel.on_talk = lambda: self.warm()     # load the AI while the user is still speaking
        self.voice, self.loud = "off", 0.0
        self.panel.talk.state.connect(self._voice_state)
        self.panel.talk.level.connect(self._voice_level)
        self.online = False
        self.phase = 0.0
        self._press: QPoint | None = None
        self._moved = False
        anim = QTimer(self)
        anim.timeout.connect(self._tick)
        anim.start(50)
        health = QTimer(self)
        health.timeout.connect(self._check)
        health.start(5000)
        self._later(200, self._check)
        self.hud = None
        self.panel.screen_wanted.connect(self.command_screen)
        self.warming = False
        self._warm_thread: QThread | None = None
        self._later(WARM_AFTER_MS, self.warm)
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.right() - self.width() - 24, geo.bottom() - self.height() - 24)

    def _before_ask(self) -> None:
        """First question before the offline AI is in memory: start loading it now (not in 3 minutes)
        and say that this answer will be slow."""
        if aiconfig.current() is None or self.client.model_loaded():
            return
        first = self._warm_thread is None
        self.warm()
        if first:
            self.panel.say("Ultron", "Loading the offline AI first. On this PC that can take a few minutes, "
                           "so this answer may be slow. Later answers are quicker.", "#9fb3d9")

    def warm(self) -> None:
        # Below 6 GB the offline AI stays off unless the user chose the lighter model (aiconfig).
        if self._warm_thread is not None or aiconfig.current() is None:
            return
        self.warming = True
        self._warm_task = self.panel.tasks.add("Offline AI", tr("Loading {aiconfig_current} into memory", aiconfig_current=aiconfig.current()))
        self._warm_thread = QThread(self)
        self._warmer = Warmer(self.client)
        self._warmer.moveToThread(self._warm_thread)
        self._warm_thread.started.connect(self._warmer.run)
        self._warmer.done.connect(self._warmed)
        self._warm_thread.start()
        self._check()

    def _warmed(self, ok: bool) -> None:
        self.warming = False
        self.panel.tasks.finish(self._warm_task, DONE if ok else FAILED, "Ready" if ok else "It didn't load")
        if self._warm_thread:
            self._warm_thread.quit()
            self._warm_thread.wait()
            self._warm_thread = None
        self._check()

    def _check(self) -> None:
        self.online = self.client.healthy()
        state = ("loading its offline AI" if self.warming else "ready") if self.online else "not running"
        if self.online and not self.warming and aiconfig.current() is None:
            state = "ready (offline AI off on this PC)"
        self.setToolTip(tr("Future Orb: Ultron is ") + state)

    def _voice_state(self, state: str) -> None:
        self.voice, self.loud = state, 0.0
        self.setAccessibleDescription(STATUS[state] or tr("Click to talk to Ultron. Meta+Space opens it for typing."))
        self.update()

    def _voice_level(self, value: float) -> None:
        self.loud = max(value, self.loud * 0.6)

    def _tick(self) -> None:
        self.phase = (self.phase + (0.2 if self.voice in ("thinking", "speaking") else 0.08)) % (2 * math.pi)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        glow = 4 + 2 * math.sin(self.phase)
        ring = SUN if self.online else QColor("#7b8496")
        mic = self.voice in ("listening", "hearing")
        if mic:                                  # green means the microphone is on; it swells as you speak
            ring, glow = LISTEN, 5 + 6 * self.loud
        elif self.voice == "speaking":
            glow = 6 + 4 * math.sin(self.phase * 2)
        p.setPen(QPen(QColor(ring.red(), ring.green(), ring.blue(), 220 if mic else 110), glow))
        if self.voice in ("thinking", "starting"):      # an arc going round
            p.drawArc(QRectF(c.x() - ORB / 2, c.y() - ORB / 2, ORB, ORB),
                      int(-math.degrees(self.phase) * 16), 250 * 16)
        else:
            p.drawEllipse(c, ORB / 2, ORB / 2)
        g = QRadialGradient(c + QPointF(0, ORB * 0.18), ORB / 2)
        g.setColorAt(0, ring)
        g.setColorAt(0.55, QColor("#1f7f6a") if mic else QColor("#c0603a") if self.online else QColor("#3b4252"))
        g.setColorAt(1, SKY)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, ORB / 2 - 3, ORB / 2 - 3)
        # Three horizon lines, as in the FutureOS New Dawn logo
        p.setPen(QPen(QColor(255, 255, 255, 170), 2))
        for i, w in enumerate((0.55, 0.42, 0.28)):
            y = c.y() + ORB * (0.10 + 0.09 * i)
            p.drawLine(QPointF(c.x() - ORB * w / 2, y), QPointF(c.x() + ORB * w / 2, y))

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self._press = e.position().toPoint()
            self._moved = False

    def mouseMoveEvent(self, e) -> None:
        if self._press is None or not e.buttons() & Qt.LeftButton:
            return
        # a shaky click is still a click. Until 0.6.1 every press on Wayland started a move, so clicks were lost
        by = e.position().toPoint() - self._press
        if not self._moved and by.manhattanLength() < QApplication.startDragDistance():
            return
        self._moved = True
        handle = self.windowHandle()
        if handle and QGuiApplication.platformName().startswith("wayland"):
            self._press = None                       # the compositor moves the window from here on
            handle.startSystemMove()
        else:
            self.move(e.globalPosition().toPoint() - self._press)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and not self._moved:
            self.clicked()
        self._press = None

    def clicked(self) -> None:
        """Hidden: open and listen. In a conversation: cut in or stop. Otherwise: close."""
        if self.panel.talk.on:
            self.panel.press_talk()
        elif self.hud is not None:
            self.hud.front()
        elif self.panel.isVisible() or not voiceconf.available():
            self.toggle_panel()
        else:
            self.talk()

    def _later(self, ms: int, what) -> None:
        """Like QTimer.singleShot, but gone when the Orb is: PySide's own can crash at exit if it is still waiting."""
        t = QTimer(self, singleShot=True, interval=ms)
        t.timeout.connect(what)
        t.start()

    def command_screen(self, page: str = "home") -> None:
        """The full-screen command screen, opened on one of its pages. Built when first needed."""
        if self.hud is None:
            from .hud import Hud
            self.hud = Hud(self)
            self.hud.closed.connect(self._hud_closed)
            self.hud.open()
        self.hud.front()
        self.hud.go(page)

    def _hud_closed(self) -> None:
        hud, self.hud = self.hud, None
        if hud is not None:
            hud.deleteLater()                        # gives its memory back
        self.show()

    def talk(self) -> None:
        """Meta+Shift+Space (future-orb --talk)."""
        if self.hud is not None:
            self.hud.front()
            self.panel.press_talk()
            return
        if not self.panel.isVisible():
            self.toggle_panel()
        self.panel.press_talk()

    def toggle_panel(self) -> None:
        if self.hud is not None:
            self.hud.front()
            self.hud.go("chat")
            return
        if self.panel.isVisible():
            self.panel.hide()
            return
        self.panel.refresh_voice()
        geo = QGuiApplication.primaryScreen().availableGeometry()
        x = max(geo.left(), min(self.x() + self.width() - self.panel.width(), geo.right() - self.panel.width()))
        y = self.y() - self.panel.height() - 8
        if y < geo.top():
            y = self.y() + self.height() + 8
        self.panel.move(x, y)
        self.panel.show()
        self.panel.raise_()
        self.panel.activateWindow()
        self.panel.entry.setFocus()

    def contextMenuEvent(self, e) -> None:
        m = QMenu(self)
        if voiceconf.available():
            m.addAction(tr("Stop talking") if self.panel.talk.on else tr("Talk to Ultron"),
                        self.panel.talk.stop if self.panel.talk.on else self.talk)
        m.addAction(tr("Close the chat") if self.panel.isVisible() else tr("Type to Ultron"), self.toggle_panel)
        m.addAction(tr("Open the command screen"), self.command_screen)
        if shutil.which(CHAT_APP):
            m.addAction(tr("Open Ultron Chat"), lambda: _launch([CHAT_APP]))
        m.addAction(tr("New conversation"), self._new)
        m.addAction(tr("Open Ultron in a terminal"), lambda: _launch(["konsole", "-e", "goose", "session"]))
        if shutil.which("future-pilot"):
            m.addSeparator()
            m.addAction(tr("Stop Future Pilot now"), lambda: _launch(["future-pilot", "stop"]))
            m.addAction(tr("Allow Future Pilot again"), lambda: _launch(["future-pilot", "resume"]))
        m.addSeparator()
        m.addAction(tr("Hide orb"), QApplication.quit)
        m.exec(e.globalPos())

    def _new(self) -> None:
        self.client.reset()
        self.panel.log.clear()
        self.panel.say("Ultron", "New conversation started.", "#ffb547")


CHAT_APP = "future-ultron-chat"


def _launch(cmd: list[str]) -> None:
    if shutil.which(cmd[0]):
        subprocess.Popen(cmd, start_new_session=True)


def instance_name() -> str:
    return f"future-orb-{os.getuid()}"


def already_running(name: str, message: bytes) -> bool:
    """True if another orb answers on our socket; it is sent `message` ("open", "talk", "hud" or "ping")."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(500):
        return False
    sock.write(message + b"\n")
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def listen(name: str, orb: "Orb") -> QLocalServer:
    """Become the one orb for this user. A second start (for example after unlocking) just
    asks this one to open its panel when started with --open, and then quits."""
    server = QLocalServer(orb)
    server.setSocketOptions(QLocalServer.UserAccessOption)
    if not server.listen(name):
        QLocalServer.removeServer(name)     # stale socket left by a crash
        server.listen(name)

    def accept() -> None:
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()

            def read(c=conn) -> None:
                got = bytes(c.readAll())
                if b"hud" in got:
                    orb.command_screen()
                elif b"talk" in got:
                    orb.talk()
                elif b"open" in got and not orb.panel.isVisible():
                    orb.toggle_panel()
            conn.readyRead.connect(read)
            conn.disconnected.connect(conn.deleteLater)
    server.newConnection.connect(accept)
    return server


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Future Orb")
    app.setDesktopFileName("future-orb")
    app.setQuitOnLastWindowClosed(False)
    name = instance_name()
    from .hudconf import at_login
    want = b"hud" if "--hud" in sys.argv or (at_login() and len(sys.argv) == 1) else b"talk" if "--talk" in sys.argv else b"open" if "--open" in sys.argv else b"ping"
    if already_running(name, want):
        return 0
    orb = Orb()
    orb._server = listen(name, orb)
    orb.show()
    app.aboutToQuit.connect(orb.panel.shut_down)
    if want == b"hud":
        orb.command_screen()
    elif want == b"talk":
        orb.talk()
    elif want == b"open":
        orb.toggle_panel()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
