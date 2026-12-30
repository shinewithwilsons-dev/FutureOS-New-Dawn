"""The Future Copy window: shows progress, asks before replacing anything, and lists what went wrong.

  future-copy-window copy FILE...          asks for a folder, then copies
  future-copy-window move FILE...          asks for a folder, then moves
  future-copy-window paste FOLDER          copies or moves what is on the clipboard
  add --to FOLDER to copy or move without being asked for one
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

from PySide6.QtCore import QProcess, QSettings, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel, QListWidget, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from . import logic, look

ENGINE = os.environ.get("FUTURE_COPY", "future-copy")
CUT = "application/x-kde-cutselection"


class Window(QWidget):
    def __init__(self, move=False):
        super().__init__()
        self.move_files, self.jobs, self.state = move, [], None
        self.proc, self.choice, self.after = None, "", None
        self.closing = self.stopping = False
        self.problems, self.last_result = [], ""
        self.setWindowIcon(QIcon.fromTheme("future-copy", QIcon.fromTheme("edit-copy")))
        self.setMinimumWidth(520)

        self.title = QLabel()
        self.title.setWordWrap(True)
        f = self.title.font()
        f.setPointSizeF(f.pointSizeF() * 1.25)
        f.setBold(True)
        self.title.setFont(f)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setMinimumHeight(180)
        self.replace = QPushButton("Replace them")
        self.keep = QPushButton("Keep the ones already there")
        self.stop = QPushButton("Cancel")
        self.replace.clicked.connect(lambda: self.answer("overwrite"))
        self.keep.clicked.connect(lambda: self.answer("skip"))
        self.stop.clicked.connect(self.cancel)
        row = QHBoxLayout()
        row.addStretch()
        for b in (self.replace, self.keep, self.stop):
            row.addWidget(b)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 18)
        box.setSpacing(12)
        for w in (self.title, self.bar, self.detail, self.list):
            box.addWidget(w)
        box.addLayout(row)
        QShortcut(QKeySequence("Esc"), self, self.cancel)
        self.page("work")

    def page(self, name):
        """work: copying. ask: files exist already. end: finished with something to say."""
        self.at = name
        self.bar.setVisible(name == "work")
        self.list.setVisible(name in ("ask", "end") and self.list.count() > 0)
        self.replace.setVisible(name == "ask")
        self.keep.setVisible(name == "ask")
        self.stop.setText("Close" if name == "end" else "Cancel")
        self.stop.setEnabled(True)
        b = self.keep if name == "ask" else self.stop
        b.setDefault(True)
        b.setFocus()
        self.adjustSize()

    # ---- running ----

    def begin(self, sources, folder):
        self.jobs = logic.plan(sources, folder, self.move_files)
        name = os.path.basename(os.path.abspath(folder)) or folder
        what = f"“{os.path.basename(os.path.abspath(sources[0]))}”" if len(sources) == 1 else logic.count(len(sources))
        self.heading = f"{'Moving' if self.move_files else 'Copying'} {what} to “{name}”"
        self.setWindowTitle(self.heading)
        self.title.setText(self.heading)
        self.detail.setText("Getting ready…")
        if not self.jobs:
            return self.finish("It is already in that folder, so there was nothing to move.")
        self.run(check=True)

    def run(self, check):
        self.check = check
        self.state = logic.State(move=self.move_files)
        args, names = logic.command(self.jobs[0], self.move_files, "" if check else self.choice, check)
        p = self.proc = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        p.setStandardErrorFile(QProcess.nullDevice())
        p.readyReadStandardOutput.connect(self.read)
        p.finished.connect(self.ended)
        p.errorOccurred.connect(self.broken)
        p.start(ENGINE, args)
        p.write(names)
        p.closeWriteChannel()

    def read(self):
        self.state.feed(bytes(self.proc.readAllStandardOutput().data()), time.monotonic())
        if self.check:
            return
        part = self.state.fraction
        self.bar.setRange(0, 0 if part is None or self.state.tidying else 1000)
        if part is not None:
            self.bar.setValue(int(part * 1000))
        self.detail.setText(self.state.detail())

    def broken(self, why):
        if why == QProcess.ProcessError.FailedToStart:
            self.finish("Future Copy is not installed properly: its copy tool is missing.")

    def ended(self, code, _status):
        self.read()
        s = self.state
        if self.stopping and (self.check or s.result in ("", "ok")):
            # Stopped before it began, or it was already finished when Cancel arrived.
            done = not self.check and s.result == "ok" and len(self.jobs) == 1
            s.result = s.result if done else "cancelled"
        if self.closing:
            return self.over(s.result == "ok")
        if self.check and not self.stopping:
            if s.result == "exists" and s.existing:
                return self.ask()
            if s.result == "ok":
                return self.run(check=False)
        self.problems += s.problems
        if s.result == "ok" and not s.warnings and not s.skipped:
            self.jobs.pop(0)
            if self.jobs:
                self.choice = ""
                return self.run(check=True)
            if not self.problems:
                self.bar.setRange(0, 1)
                self.bar.setValue(1)
                self.detail.setText(s.outcome())
                self.stop.setText("Close")
                self.at = "end"
                self.over(True)
                return QTimer.singleShot(900, self.close)
        elif s.result in ("ok", "exists", "errors"):          # go on with the rest, and tell it all at the end
            self.jobs.pop(0)
            if self.jobs:
                self.choice = ""
                return self.run(check=True)
        note = ""
        if s.warnings:
            note = "Everything is there, but this disk cannot store all permissions, times or tags. That is normal for USB sticks."
        if s.errors > len(s.problems):
            note = f"Only the first {len(s.problems):,} are listed."
        self.finish(s.outcome(), note)
        self.over(s.result == "ok")

    def ask(self):
        s = self.state
        n = s.conflicts
        self.title.setText("This file is already there. Replace it?" if n == 1 else f"{n:,} files are already there. Replace them?")
        self.replace.setText("Replace it" if n == 1 else "Replace them")
        self.keep.setText("Keep the one already there" if n == 1 else "Keep the ones already there")
        self.detail.setText("Replaced files cannot be brought back. Everything else is "
                            f"{'moved' if self.move_files else 'copied'} either way.")
        self.list.clear()
        self.list.addItems(sorted(s.existing))
        self.page("ask")

    def answer(self, choice):
        self.choice = choice
        self.list.clear()
        self.title.setText(self.heading)
        self.detail.setText("")
        self.bar.setRange(0, 0)
        self.page("work")
        self.run(check=False)

    def finish(self, headline, note=""):
        self.title.setText(headline)
        self.list.clear()
        for path, why in self.problems:
            self.list.addItem(f"{path}\n{why}" if path else why)
        self.detail.setText(note)
        self.detail.setVisible(bool(note))
        self.page("end")

    def over(self, ok=False):
        self.proc = None
        if ok and self.after:
            self.after()
        if self.closing:
            self.close()

    # ---- stopping ----

    def cancel(self):
        if self.at == "work" and self.proc is not None:
            self.stopping = True
            self.stop.setEnabled(False)
            self.detail.setText("Stopping…")
            self.proc.terminate()
        else:
            self.close()

    def closeEvent(self, e):
        # The copy tool tidies up its unfinished file, so wait for it instead of leaving it behind.
        if self.at == "work" and self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.closing = True
            self.cancel()
            e.ignore()
        else:
            e.accept()


def paste(win, folder, tries=30):
    """On Wayland the clipboard can only be read once the window has the focus, so look a few times."""
    clip = QApplication.clipboard()
    m = clip.mimeData()
    if m is not None and m.hasFormat("text/uri-list"):
        cut = bytes(m.data(CUT).data()) if m.hasFormat(CUT) else b""
        files, win.move_files, elsewhere = logic.clipboard_files(bytes(m.data("text/uri-list").data()), cut)
        if elsewhere:
            return win.finish("Future Copy only works with files on this computer.", "Please use the normal Paste for these.")
        if files:
            if win.move_files:
                win.after = clip.clear               # as Dolphin does: something cut is pasted once
            return win.begin(files, folder)
    if tries > 0:
        return QTimer.singleShot(100, lambda: paste(win, folder, tries - 1))
    win.finish("There are no files to paste.", "Copy or cut some files first, then try again.")


def choose_folder(move, sources):
    s = QSettings("Future OS", "Future Copy")
    start = s.value("last-folder", "") or os.path.expanduser("~")
    what = "Move" if move else "Copy"
    title = f"{what} {logic.count(len(sources))} to…"
    if shutil.which("kdialog"):                      # the desktop's own chooser also shows USB sticks and favourites
        r = subprocess.run(["kdialog", "--icon", "future-copy", "--title", title, "--getexistingdirectory", start],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        folder = os.fsdecode(r.stdout.removesuffix(b"\n")) if r.returncode == 0 else ""
    else:
        folder = QFileDialog.getExistingDirectory(None, title, start)
    if folder:
        s.setValue("last-folder", folder)
    return folder


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Future Copy")
    app.setDesktopFileName("future-copy")
    look.apply(app)
    what = args.pop(0) if args else ""
    folder = ""
    if "--to" in args[:1]:
        folder, args = args[1] if len(args) > 1 else "", args[2:]
    if what not in ("copy", "move", "paste") or not args or (what == "paste" and len(args) != 1):
        print(__doc__, file=sys.stderr)
        return 2
    win = Window(what == "move")
    if what == "paste":
        win.setWindowTitle("Future Copy")
        win.title.setText("Looking at the clipboard…")
        win.show()
        win.activateWindow()
        paste(win, args[0])
    else:
        folder = folder or choose_folder(what == "move", args)
        if not folder:
            return 0
        win.show()
        win.begin(args, folder)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
