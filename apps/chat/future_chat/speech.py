# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Talking and reading aloud in the chat window. Nothing is loaded until a button is pressed."""
from __future__ import annotations

import sys

from PySide6.QtCore import QObject, QProcess, Signal

from . import aloud_codes as codes

NO_ROOM = "There isn't enough free memory to speak right now. Close an app or two and try again."
WHY = {codes.TAKEN: "Ultron is already talking with you in another window. Finish that conversation first, then try again.",
       codes.NO_FILES: "The speech files on this PC couldn't be loaded.",
       codes.NO_SOUND: "I can't play sound on this PC. Check System Settings, Sound."}


def available() -> bool:
    try:
        from future_orb import voiceconf
        return voiceconf.available()
    except Exception:                                         # noqa: BLE001 - no speech parts: no buttons
        return False


class Aloud(QObject):
    """Reads one message at a time."""
    changed = Signal(int)                    # the message being read, 0 when it ends
    note = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.now, self._p = 0, None

    @staticmethod
    def command() -> list[str]:
        return [sys.executable, "-m", "future_chat.aloud"]

    def press(self, ident: int, text: str) -> None:
        """Read it, or stop if it is being read."""
        same = ident == self.now
        self.stop()
        if same:
            return
        from future_orb import talk
        if talk.free_mb() < talk.MIN_FREE_MB:
            self.note.emit(NO_ROOM)
            return
        p = self._p = QProcess(self)
        p.setProcessChannelMode(QProcess.ForwardedErrorChannel)
        p.finished.connect(lambda code, how: self._gone(p, code, how))
        p.errorOccurred.connect(lambda e: self._gone(p, codes.NO_FILES, QProcess.NormalExit) if e == QProcess.FailedToStart else None)
        cmd = self.command()
        p.start(cmd[0], cmd[1:])
        p.write(text.encode())
        p.closeWriteChannel()
        self.now = ident
        self.changed.emit(ident)

    def stop(self) -> None:
        p, self._p = self._p, None
        if p:
            p.kill()
            p.waitForFinished(1000)
            p.deleteLater()
        if self.now:
            self.now = 0
            self.changed.emit(0)

    def _gone(self, p: QProcess, code: int, how) -> None:
        if p is not self._p:
            return
        self._p = None
        self.now = 0
        p.deleteLater()
        self.changed.emit(0)
        if code or how == QProcess.CrashExit:
            self.note.emit(WHY.get(code, "Reading aloud stopped unexpectedly. Please try again."))
