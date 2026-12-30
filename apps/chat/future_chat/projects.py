# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The project window: its folder, instructions, memory and documents. Also the user's own standing instructions."""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QVBoxLayout)

from . import approve, context, knowledge
from .widgets import push, small
from future_lang import tr


class Reader(QObject):
    """Reads a project's documents in the background, one run at a time."""
    now = Signal(str)                        # the document being read
    done = Signal(int, str)                  # project, what went wrong

    def __init__(self, path=None) -> None:
        super().__init__()
        self.path, self.stop_, self.thread_, self.again = path, threading.Event(), None, None
        self.done.connect(self._next)

    @property
    def busy(self) -> bool:
        return self.thread_ is not None

    def read(self, project: int) -> None:
        if self.busy:
            self.again = project
            return
        self.stop_.clear()
        self.thread_ = threading.Thread(target=self._run, args=(project,), daemon=True)
        self.thread_.start()

    def _run(self, project: int) -> None:
        wrong = ""
        try:
            k = knowledge.Knowledge(self.path)
            try:
                k.sync(project, self.now.emit, self.stop_.is_set)
            finally:
                k.close()
        except Exception as e:                                # noqa: BLE001 - told to the user
            wrong = tr("The documents couldn't all be read: {x}", x=e)
        try:
            self.done.emit(project, wrong)
        except RuntimeError:
            pass

    def _next(self, *_a) -> None:
        self.thread_ = None
        again, self.again = self.again, None
        if again and not self.stop_.is_set():
            self.read(again)

    def close(self) -> None:
        self.stop_.set()
        if self.thread_:
            self.thread_.join(3)


def heading(text: str, about: str = "") -> QVBoxLayout:
    v = QVBoxLayout()
    v.setSpacing(2)
    t = QLabel(tr(text))
    t.setStyleSheet("font-weight: 600")
    v.addWidget(t)
    if about:
        v.addWidget(small(about, "note"))
    return v


def field(text: str, name: str, high: int) -> QPlainTextEdit:
    e = QPlainTextEdit(text)
    e.setAccessibleName(tr(name))
    e.setTabChangesFocus(True)
    e.setFixedHeight(high)
    return e


class ProjectDialog(QDialog):
    """Text is kept with Save. Documents are added and removed at once."""

    def __init__(self, parent, store, know: knowledge.Knowledge, reader: Reader, ident: int, online: str = "") -> None:
        super().__init__(parent)
        self.db, self.know, self.reader, self.ident, self.deleted = store, know, reader, ident, False
        p = store.project(ident)
        self.setWindowTitle(tr("Project: {name}", name=p['name']))
        self.resize(680, 740)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(10)
        v.addLayout(heading("Name"))
        self.name = QLineEdit(p["name"])
        self.name.setAccessibleName(tr("Project name"))
        v.addWidget(self.name)
        v.addLayout(heading("Folder", "Where Ultron works when you allow it to change files or run commands."))
        row = QHBoxLayout()
        self.folder = QLineEdit(p["folder"])
        self.folder.setPlaceholderText(tr("Documents/Ultron Chat"))
        self.folder.setAccessibleName(tr("Project folder"))
        row.addWidget(self.folder, 1)
        row.addWidget(push("Choose…", self._choose))
        v.addLayout(row)
        v.addLayout(heading("Instructions", "How Ultron should answer in this project."))
        self.instructions = field(p["instructions"], "Project instructions", 84)
        v.addWidget(self.instructions)
        v.addLayout(heading("Memory", "Things to remember. You write this list; “Remember” on a message adds to it."))
        self.memory = field(p["memory"], "Project memory", 84)
        v.addWidget(self.memory)
        where = (tr("The passages that match your question are sent to {online} with it.", online=online) if online else
                 "They are searched on this PC and stay where they are.")
        v.addLayout(heading("Documents", "Ultron is given the passages whose words match your question. " + where))
        self.docs = QListWidget()
        self.docs.setAccessibleName(tr("Documents"))
        self.docs.setMinimumHeight(110)
        v.addWidget(self.docs, 1)
        self.state = small("", "note")
        v.addWidget(self.state)
        row = QHBoxLayout()
        row.addWidget(push("Add files…", self._files))
        row.addWidget(push("Add a folder…", self._add_folder))
        self.gone = push("Remove", self._remove)
        self.gone.setToolTip(tr("Take it out of the project. The file itself isn't touched."))
        row.addWidget(self.gone)
        row.addStretch()
        v.addLayout(row)
        self.size = small("", "note")
        v.addWidget(self.size)
        for e in (self.instructions, self.memory):
            e.textChanged.connect(self._count)
        row = QHBoxLayout()
        row.addWidget(push("Delete project…", self._delete))
        row.addStretch()
        row.addWidget(push("Cancel", self.reject))
        save = push("Save", self.accept, primary=True)
        save.setDefault(True)
        row.addWidget(save)
        v.addLayout(row)
        self.docs.currentItemChanged.connect(lambda *_a: self.gone.setEnabled(self.docs.currentItem() is not None))
        reader.now.connect(self._reading)
        reader.done.connect(self._read)
        self._count()
        self.fill()
        if self.docs.count():
            reader.read(ident)

    def _count(self) -> None:
        n = context.guess(self.instructions.toPlainText()) + context.guess(self.memory.toPlainText())
        self.size.setText(tr("Instructions and memory go with every question: about {n:,} tokens.", n=n) if n else "")

    def fill(self) -> None:
        self.docs.clear()
        for s in self.know.sources(self.ident):
            says = tr("{s_read:,} document{s_if} read", s_read=s['read'], s_if='s' if s['read'] != 1 else '') if s["folder"] else "read" if s["read"] else "not read yet"
            if not s["here"]:
                says = "can't be found now" + ("; what was read before is still used" if s["read"] else "")
            elif s["problems"]:
                says = s["problems"][0] if not s["folder"] else says + f", {len(s['problems'])} couldn't be read"
            i = QListWidgetItem(f"{os.path.basename(s['path']) or s['path']}  ·  {says}")
            i.setToolTip("\n".join([s["path"], *s["problems"][:10]]))
            i.setData(Qt.UserRole, s["id"])
            self.docs.addItem(i)
        self.gone.setEnabled(False)

    def _reading(self, name: str) -> None:
        self.state.setText(tr("Reading {name}…", name=name))

    def _read(self, project: int, wrong: str) -> None:
        self.state.setText(wrong)
        if project == self.ident:
            self.fill()

    def add(self, paths: list[str]) -> None:
        for p in paths:
            if approve.touchy(os.path.realpath(p)):
                self.state.setText(tr("{os_basename} holds keys or settings, so it can't be added.", os_basename=os.path.basename(p)))
                continue
            self.know.add(self.ident, p)
        self.fill()
        self.reader.read(self.ident)

    def _files(self) -> None:
        self.add(QFileDialog.getOpenFileNames(self, tr("Add files"), self.folder.text() or os.path.expanduser("~"))[0])

    def _add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Add a folder"), self.folder.text() or os.path.expanduser("~"))
        if d:
            self.add([d])

    def _choose(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Project folder"), self.folder.text() or os.path.expanduser("~"))
        if d:
            self.folder.setText(d)

    def _remove(self) -> None:
        i = self.docs.currentItem()
        if i:
            self.know.remove(i.data(Qt.UserRole))
            self.fill()

    def _delete(self) -> None:
        if QMessageBox.question(self, tr("Delete project"), tr("Delete the project “{x}”, with its instructions and memory? This can't be undone. Its chats and your files are kept.", x=self.db.project(self.ident)['name']),
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) == QMessageBox.Yes:
            self.know.forget(self.ident)
            self.db.delete_project(self.ident)
            self.deleted = True
            super().accept()

    def accept(self) -> None:
        folder = self.folder.text().strip()
        if folder:
            folder = os.path.abspath(os.path.expanduser(folder))
            if not os.path.isdir(folder):
                self.state.setText(tr("There is no folder called {folder}.", folder=folder))
                self.folder.setFocus()
                return
            if approve.touchy(os.path.realpath(folder)):
                self.state.setText(tr("That folder holds keys or settings. Choose another."))
                return
        if not self.name.text().strip():
            self.state.setText(tr("The project needs a name."))
            self.name.setFocus()
            return
        self.db.set_project(self.ident, name=self.name.text().strip()[:80], folder=folder,
                            instructions=self.instructions.toPlainText().strip(), memory=self.memory.toPlainText().strip())
        super().accept()

    def done(self, r: int) -> None:
        for s, f in ((self.reader.now, self._reading), (self.reader.done, self._read)):
            s.disconnect(f)
        super().done(r)


class InstructionsDialog(QDialog):
    def __init__(self, parent, text: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Your instructions"))
        self.resize(560, 360)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.addLayout(heading("Your instructions", "Ultron gets these with every question, in every chat. For example: "
                            "“I'm new to Linux. Explain each command.”"))
        self.text = field(text, "Your instructions", 180)
        v.addWidget(self.text)
        self.size = small("", "note")
        v.addWidget(self.size)
        self.text.textChanged.connect(self._count)
        self._count()
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(push("Cancel", self.reject))
        row.addWidget(push("Save", self.accept, primary=True))
        v.addLayout(row)

    def _count(self) -> None:
        n = context.guess(self.text.toPlainText())
        self.size.setText(tr("About {n:,} tokens with every question.", n=n) if n else "")
