# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""What Ultron is doing, what is waiting and what is finished: the list behind the AI tasks screen."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

WAITING, RUNNING, DONE, STOPPED, FAILED = "Waiting", "Running", "Done", "Stopped", "Problem"
KEEP = 40


@dataclass(eq=False)
class Task:
    kind: str                                   # "Question", "Voice", "Virus scan", "Offline AI"
    title: str
    state: str = WAITING
    detail: str = ""
    made: float = field(default_factory=time.time)
    started: float = 0.0
    ended: float = 0.0
    stop: object = None                         # call it to stop the task

    @property
    def active(self) -> bool:
        return self.state in (WAITING, RUNNING)

    @property
    def seconds(self) -> float:
        return (self.ended or time.time()) - self.started if self.started else 0.0


class Tasks(QObject):
    """Kept in memory only: what was asked is not written to disk."""
    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.items: list[Task] = []             # newest first

    def add(self, kind: str, title: str, stop=None, running: bool = True) -> Task:
        t = Task(kind, " ".join(title.split()), stop=stop)
        if running:
            t.state, t.started = RUNNING, time.time()
        self.items.insert(0, t)
        old = [x for x in self.items if not x.active]
        for x in old[KEEP:]:
            self.items.remove(x)
        self.changed.emit()
        return t

    def begin(self, t: Task) -> None:
        t.state, t.started = RUNNING, time.time()
        self.changed.emit()

    def note(self, t: Task, detail: str) -> None:
        if detail != t.detail:
            t.detail = detail
            self.changed.emit()

    def finish(self, t: Task | None, state: str = DONE, detail: str | None = None) -> None:
        if t is None or not t.active:
            return
        t.state, t.ended, t.stop = state, time.time(), None
        if detail is not None:
            t.detail = detail
        self.changed.emit()

    def running(self) -> list[Task]:
        return [t for t in self.items if t.state == RUNNING]

    def waiting(self) -> list[Task]:
        return [t for t in reversed(self.items) if t.state == WAITING]      # oldest first

    def clear_finished(self) -> None:
        self.items = [t for t in self.items if t.active]
        self.changed.emit()
