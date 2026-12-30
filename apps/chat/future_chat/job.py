# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""One answer being written: runs the engine in a thread and reports back to the window."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QObject, Signal

from . import engine
from future_lang import tr


class Job(QObject):
    event = Signal(str, object)              # from the engine, handled in the window's thread
    over = Signal(str, str)                  # done | stopped | failed, what to tell the user

    def __init__(self, eng, ctx, chat: int, message, think: bool, images: list[bytes], tools=None, first=None) -> None:
        """message: the store.Message being written. first: something to do in the thread before the AI is asked."""
        super().__init__()
        self.eng, self.ctx, self.chat, self.m, self.think, self.images = eng, ctx, chat, message, think, images
        self.first, self.pending, self.think_began, self.speed, self.saved, self.spoken = first, None, None, 0.0, 0.0, False
        self.tools = tools
        self.stop_ = threading.Event()
        self.began = time.monotonic()
        self.thread_ = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.thread_.start()

    def stop(self) -> None:
        self.stop_.set()

    def _run(self) -> None:
        try:
            if self.first:
                self.first()
            if self.tools:
                self.tools.open()
                for words in self.tools.wrong:
                    self.event.emit("note", words)
                self.eng.ask(self.ctx, self.event.emit, self.stop_, self.think, self.images, tools=self.tools)
            else:
                self.eng.ask(self.ctx, self.event.emit, self.stop_, self.think, self.images)
            end = ("done", "")
        except engine.Stopped:
            end = ("stopped", "")
        except engine.EngineError as e:
            end = ("stopped", "") if self.stop_.is_set() else ("failed", str(e))
        except Exception as e:                                # noqa: BLE001 - the window must never wait for ever
            end = ("failed", tr("Something went wrong in Ultron Chat: {x}", x=e))
        try:
            self.over.emit(*end)
        except RuntimeError:                                  # the window has gone
            pass
