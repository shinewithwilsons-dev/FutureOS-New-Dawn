# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Routines: something Ultron is asked at set times. The user's own systemd starts them, so nothing of ours runs in between."""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QTime
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
                               QTimeEdit, QVBoxLayout)

from . import approve, coding
from .widgets import push, small
from future_lang import tr

DAYS = (("Every day", "*-*-*"), ("Monday to Friday", "Mon..Fri *-*-*"), *((d, d[:3] + " *-*-*") for d in
        ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")))
NAME = "future-ultron-chat"


@dataclass
class Routine:
    id: int
    name: str
    words: str
    day: int = 0                                 # which of DAYS
    time: str = "09:00"
    folder: str = ""                             # a code folder, or none
    on: bool = True

    def when(self) -> str:
        return tr("{days_day_0} at {time}", days_day_0=DAYS[self.day][0], time=self.time)


def config() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def path() -> Path:
    return config() / "future-os" / "chat-routines.json"


def load() -> list[Routine]:
    try:
        return [Routine(**{k: v for k, v in d.items() if k in Routine.__dataclass_fields__}) for d in json.loads(path().read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        return []


def get(ident: int) -> Routine | None:
    return next((r for r in load() if r.id == ident), None)


def units(r: Routine) -> dict[str, str]:
    if not re.fullmatch(r"[0-2]\d:[0-5]\d", r.time) or not 0 <= r.day < len(DAYS):
        raise ValueError("That time can't be used.")
    base = f"{NAME}-routine-{int(r.id)}"                      # the name and the words stay out of here: they could hold anything
    return {f"{base}.service": f"[Unit]\nDescription=Ultron Chat routine {int(r.id)}\nAfter=graphical-session.target\n\n[Service]\nType=exec\n"
                               f"ExecStart=/usr/bin/env {NAME} --routine {int(r.id)}\n",
            f"{base}.timer": f"[Unit]\nDescription=When Ultron Chat routine {int(r.id)} runs\nPartOf=graphical-session.target\n\n[Timer]\n"
                             f"OnCalendar={DAYS[r.day][1]} {r.time}:00\nPersistent=true\n\n[Install]\nWantedBy=graphical-session.target\n"}


def systemctl(*args: str) -> tuple[int, str]:
    try:
        p = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=20)
        return p.returncode, (p.stderr or p.stdout).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def save(all_: list[Routine], ctl=systemctl) -> str:
    """Keep them and set their times. Returns what went wrong, if anything did."""
    p, d = path(), config() / "systemd" / "user"
    p.parent.mkdir(parents=True, exist_ok=True)
    d.mkdir(parents=True, exist_ok=True)
    want = {k: v for r in all_ if r.on for k, v in units(r).items()}
    have = {f.name for f in d.glob(f"{NAME}-routine-*") if re.fullmatch(NAME + r"-routine-\d+\.(service|timer)", f.name)}
    for f in sorted(n for n in have - set(want) if n.endswith(".timer")):
        ctl("disable", "--now", f)
    for f in have - set(want):
        (d / f).unlink(missing_ok=True)
    for f, text in want.items():
        (d / f).write_text(text, encoding="utf-8")
    tmp = p.with_suffix(".new")
    tmp.write_text(json.dumps([asdict(r) for r in all_], ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    if not want and not have:
        return ""
    wrong = [w for code, w in [ctl("daemon-reload"), *(ctl("reenable", f) for f in want if f.endswith(".timer")), *(ctl("restart", f) for f in want if f.endswith(".timer"))] if code]
    return wrong[0] if wrong else ""


class Form(QDialog):
    def __init__(self, parent, r: Routine) -> None:
        super().__init__(parent)
        self.r = r
        self.setWindowTitle(tr("Routine"))
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        f = QFormLayout()
        self.name = QLineEdit(r.name)
        self.words = QPlainTextEdit(r.words)
        self.words.setPlaceholderText(tr("For example: Look at what changed in this folder since yesterday and tell me what still needs a test."))
        self.words.setTabChangesFocus(True)
        self.words.setFixedHeight(110)
        self.day = QComboBox()
        self.day.addItems([d[0] for d in DAYS])
        self.day.setCurrentIndex(r.day)
        self.time = QTimeEdit(QTime.fromString(r.time, "HH:mm"))
        self.time.setDisplayFormat("HH:mm")
        self.folder = QLineEdit(r.folder)
        self.folder.setPlaceholderText(tr("None"))
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(push("Choose…", self._choose))
        for words, w in (("Name", self.name), ("Ask Ultron", self.words), ("When", self.day), ("At", self.time)):
            f.addRow(tr(words), w)
            w.setAccessibleName(tr(words))
        self.folder.setAccessibleName(tr("Code folder"))
        f.addRow(tr("Code folder"), row)
        v.addLayout(f)
        v.addWidget(small("Ultron still asks before it changes anything or runs a command: it waits, and you get a notification. If the PC is off at that time, it runs when "
                          "you next sign in.", "note"))
        self.wrong = small("", "problem")
        v.addWidget(self.wrong)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(push("Cancel", self.reject))
        row.addWidget(push("Save", self.accept, primary=True))
        v.addLayout(row)

    def _choose(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Code folder"), self.folder.text() or str(Path.home()))
        if d:
            self.folder.setText(d)

    def accept(self) -> None:
        folder = os.path.realpath(os.path.expanduser(self.folder.text().strip())) if self.folder.text().strip() else ""
        wrong = "Say what Ultron should do." if not self.words.toPlainText().strip() else coding.outside(folder) if folder else None
        if wrong:
            self.wrong.setText(wrong)
            return
        words = self.words.toPlainText().strip()
        self.r = Routine(self.r.id, self.name.text().strip() or " ".join(words.split())[:40], words, self.day.currentIndex(), self.time.time().toString("HH:mm"), folder, self.r.on)
        super().accept()


class Dialog(QDialog):
    """The list of them."""

    def __init__(self, parent, run, ctl=systemctl) -> None:
        super().__init__(parent)
        self.run, self.ctl = run, ctl
        self.setWindowTitle(tr("Routines"))
        self.setMinimumSize(560, 380)
        v = QVBoxLayout(self)
        v.addWidget(small("Things Ultron does at set times, each in a new chat. Untick one to pause it.", "note"))
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Routines"))
        self.list.itemChanged.connect(self._ticked)
        self.list.itemActivated.connect(lambda _i: self.edit())
        v.addWidget(self.list, 1)
        self.wrong = small("", "problem")
        v.addWidget(self.wrong)
        row = QHBoxLayout()
        row.addWidget(push("Add…", self.add, primary=True))
        for words, fn in (("Change…", self.edit), ("Run now", self.now), ("Remove", self.remove)):
            row.addWidget(push(words, fn))
        row.addStretch()
        row.addWidget(push("Close", self.accept))
        v.addLayout(row)
        self.fill()

    def fill(self, at: int = 0) -> None:
        self.all = load()
        self.list.blockSignals(True)
        self.list.clear()
        for r in self.all:
            i = QListWidgetItem(f"{r.name}   {r.when()}" + (tr(", in {x}", x=approve.short(r.folder)) if r.folder else ""))
            i.setFlags(i.flags() | Qt.ItemIsUserCheckable)
            i.setCheckState(Qt.Checked if r.on else Qt.Unchecked)
            self.list.addItem(i)
        self.list.setCurrentRow(min(at, len(self.all) - 1))
        self.list.blockSignals(False)

    def keep(self, at: int = 0) -> None:
        wrong = save(self.all, self.ctl)
        self.wrong.setText(tr("It is kept, but its time couldn't be set: {wrong}", wrong=wrong) if wrong else "")
        self.fill(at)

    def _ticked(self, i) -> None:
        self.all[self.list.row(i)].on = i.checkState() == Qt.Checked
        self.keep(self.list.row(i))

    def add(self) -> None:
        d = Form(self, Routine(max((r.id for r in self.all), default=0) + 1, "", ""))
        if d.exec():
            self.all.append(d.r)
            self.keep(len(self.all) - 1)

    def edit(self) -> None:
        n = self.list.currentRow()
        if n >= 0:
            d = Form(self, self.all[n])
            if d.exec():
                self.all[n] = d.r
                self.keep(n)

    def now(self) -> None:
        if self.list.currentRow() >= 0:
            self.run(self.all[self.list.currentRow()].id)
            self.accept()

    def remove(self) -> None:
        if self.list.currentRow() >= 0:
            del self.all[self.list.currentRow()]
            self.keep()


class Prices(QDialog):
    """What the user pays an online AI, for the meter. Nobody's prices are built in: they change."""

    def __init__(self, parent, model: str, now: list | None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Price of ") + model)
        v = QVBoxLayout(self)
        v.addWidget(small("Copy these from your provider's price page. The meter then shows about what a chat has cost. Your provider's bill is what counts.", "note"))
        f = QFormLayout()
        now = now or ["", "", "£"]
        self.read, self.write, self.coin = (QLineEdit(str(x)) for x in now)
        for words, w in (("For a million tokens read", self.read), ("For a million tokens written", self.write), ("Currency", self.coin)):
            f.addRow(tr(words), w)
            w.setAccessibleName(tr(words))
        v.addLayout(f)
        self.wrong = small("", "problem")
        v.addWidget(self.wrong)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(push("Cancel", self.reject))
        row.addWidget(push("Save", self.accept, primary=True))
        v.addLayout(row)
        self.value: list | None = None

    def accept(self) -> None:
        a, b = (w.text().strip().replace(",", ".") for w in (self.read, self.write))
        if a or b:
            try:
                x, y = float(a or 0), float(b or 0)
                if not (0 <= x < 1e6 and 0 <= y < 1e6):
                    raise ValueError
            except ValueError:
                self.wrong.setText(tr("Write the prices as numbers, such as 2.50."))
                return
            self.value = [x, y, self.coin.text().strip()[:4] or "£"]
        super().accept()
