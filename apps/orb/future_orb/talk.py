# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""One spoken conversation with Ultron: listen, think, answer aloud, listen again, until the user is done.

The panel does the asking (so a spoken question and its answer show up like typed ones); this runs the speech
engine and decides what happens next. States: off, starting, listening, hearing, thinking, speaking.
"""
from __future__ import annotations

import json
import sys

from PySide6.QtCore import QObject, QProcess, QTimer, Signal
from shiboken6 import isValid

from . import commands
from .speech import Sentences

CUE_AFTER_MS = 1200          # say "let me think" if there is no answer by then
CUE_EVERY_MS = 45_000        # and reassure now and then on a slow PC
CUES = ("Let me think.", "Still thinking.", "Still working on it.")
MIN_FREE_MB = 600            # the speech engine needs about 450 MB
NO_ROOM = "There isn't enough free memory to talk right now. Close an app or two and try again, or type instead."
CRASHED = "The voice part of Ultron stopped unexpectedly. You can press Talk to start again, or type instead."


def free_mb(meminfo: str = "/proc/meminfo") -> int:
    try:
        with open(meminfo) as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return MIN_FREE_MB


def engine_command() -> list[str]:
    return [sys.executable, "-m", "future_orb.voice", "serve"]


class Conversation(QObject):
    state = Signal(str)
    level = Signal(float)            # how loud the user is, 0-1
    question = Signal(str)           # something was said: ask Ultron
    note = Signal(str)               # tell the user something in the panel
    interrupted = Signal()           # the user cut the answer short: stop working on it

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.now = "off"
        self._p: QProcess | None = None
        self._turn = 0
        self._split = Sentences()
        self._spoke = False          # part of this answer has gone to the engine
        self._cues = 0
        self._cue = QTimer(self)
        self._cue.setSingleShot(True)
        self._cue.timeout.connect(self._say_cue)

    @property
    def on(self) -> bool:
        return self._p is not None

    # ----- what the user does -----
    def start(self) -> None:
        if self.on:
            return
        if free_mb() < MIN_FREE_MB:
            self.note.emit(NO_ROOM)
            return
        p = QProcess(self)
        self._p = p
        p.setProcessChannelMode(QProcess.ForwardedErrorChannel)
        p.readyReadStandardOutput.connect(lambda: self._read(p))
        p.finished.connect(lambda *_: self._gone(p))
        p.errorOccurred.connect(lambda e: self._gone(p) if e == QProcess.FailedToStart else None)
        self._set("starting")
        cmd = engine_command()
        p.start(cmd[0], cmd[1:])

    def stop(self) -> None:
        """End the conversation now: microphone off, silence, memory given back."""
        p, self._p = self._p, None
        self._cue.stop()
        busy = self.now in ("thinking", "speaking")
        if p is not None:
            p.write(b'{"cmd": "quit"}\n')
            p.closeWriteChannel()
            QTimer.singleShot(1500, p, p.kill)
        self._set("off")
        if busy:
            self.interrupted.emit()

    def shut_down(self) -> None:
        """The Orb is quitting: don't leave without the engine."""
        p = self._p
        self.stop()
        if p is not None and not p.waitForFinished(1500):
            p.kill()
            p.waitForFinished(500)

    def press(self) -> None:
        """The Orb, the Talk button or the shortcut: start, cut in on a spoken answer, or finish."""
        if not self.on:
            self.start()
        elif self.now == "speaking":
            self.interrupted.emit()
            self._send({"cmd": "stop"})
            self._listen()
        else:
            self.stop()

    # ----- what the panel reports -----
    def answer_part(self, text: str) -> None:
        if self.now in ("thinking", "speaking"):
            for s in self._split.feed(text):
                self._say(s)

    def answered(self, text: str, streamed: bool) -> None:
        """The whole answer is in. If none of it came in pieces, say it now. Then listen again."""
        if self.now not in ("thinking", "speaking"):
            return
        self._cue.stop()
        if not streamed:
            for s in self._split.feed(text):
                self._say(s)
        for s in self._split.finish():
            self._say(s)
        self._send({"cmd": "listen", "turn": self._turn})

    # ----- inside -----
    def _set(self, state: str) -> None:
        if state != self.now:
            self.now = state
            self.state.emit(state)

    def _send(self, msg: dict) -> None:
        if self._p is not None:
            self._p.write((json.dumps(msg) + "\n").encode())

    def _listen(self) -> None:
        self._turn += 1
        self._cue.stop()
        self._split = Sentences()
        self._set("starting")
        self._send({"cmd": "listen", "turn": self._turn})

    def _say(self, text: str) -> None:
        self._cue.stop()
        self._spoke = True
        self._send({"cmd": "say", "text": text, "turn": self._turn})

    def _say_cue(self) -> None:
        if self.now == "thinking" and not self._spoke:
            self._send({"cmd": "say", "text": CUES[0] if self._cues == 0 else CUES[1 + self._cues % 2],
                        "turn": self._turn})
            self._cues += 1
            self._cue.start(CUE_EVERY_MS)

    def _read(self, p: QProcess) -> None:
        while p is self._p and p.canReadLine():
            try:
                msg = json.loads(bytes(p.readLine()).decode())
            except ValueError:
                continue
            self._event(msg)

    def _event(self, msg: dict) -> None:
        kind = msg.get("event")
        if kind == "ready":
            self._listen()
            return
        if msg.get("turn") not in (None, self._turn):
            return                                           # about something already stopped
        if kind == "listening":
            self._set("listening")
        elif kind == "level":
            self.level.emit(float(msg.get("value", 0)))
        elif kind == "hearing":
            self._set("hearing")
        elif kind == "speaking":
            if self._spoke:                                  # "let me think" is still thinking
                self._set("speaking")
        elif kind == "heard":
            self._heard(str(msg.get("text", "")))
        elif kind == "silence":
            self.stop()
            self.note.emit("I can't hear anything. The microphone may be muted: check System Settings, Sound."
                           if msg.get("muted") else "I've stopped listening. Press Talk when you want me.")
        elif kind == "error":
            self.stop()
            self.note.emit(str(msg.get("text", CRASHED)))

    def _heard(self, text: str) -> None:
        self._split = Sentences()
        self._spoke, self._cues = False, 0
        if commands.goodbye(text):
            self.stop()
            self.note.emit("Bye for now.")
            return
        self._set("thinking")
        self._cue.start(CUE_AFTER_MS)
        self.question.emit(text)

    def _gone(self, p: QProcess) -> None:
        if isValid(p):                                       # already gone if the whole app is closing
            p.deleteLater()
        if p is self._p:                                     # it wasn't us who ended it
            self._p = None
            self._cue.stop()
            busy = self.now in ("thinking", "speaking")
            self._set("off")
            if busy:
                self.interrupted.emit()
            self.note.emit(CRASHED)
