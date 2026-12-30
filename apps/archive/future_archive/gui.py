# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Archive desktop window (Qt 6)."""
import sys
import threading
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QEventLoop, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar, QProgressDialog, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import __version__
from .core import (ArchiveError, Bomb, Cancelled, NotScanned, ThreatFound, WrongPassword, create, extract, formats,
                   list_entries)
from future_lang import tr


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def short(notes: list) -> list:
    return notes[:5] + ([f"and {len(notes) - 5} more"] if len(notes) > 5 else [])


class Job(QObject):
    """Runs one job beside the window, so it stays alive and can show how far it is."""
    ended = Signal()

    def __init__(self, work):
        super().__init__()
        self.work, self.stop = work, threading.Event()
        self.at = self.result = self.error = None

    def run(self):
        try:
            self.result = self.work(self.tell, self.stop)
        except BaseException as exc:  # handed to the window, which shows it
            self.error = exc
        self.ended.emit()

    def tell(self, done, total, name):
        self.at = (done, total, name)


class Window(QMainWindow):
    def __init__(self, path=None):
        super().__init__()
        self.archive = None
        self.setWindowTitle(tr("Future Archive"))
        self.resize(820, 520)
        self.setAcceptDrops(True)

        self.info = QLabel(tr("Drop an archive or files here, or use the buttons."))
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("Name"), tr("Size")])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)

        open_btn = QPushButton(tr("Open archive…"))
        extract_btn = QPushButton(tr("Extract…"))
        create_btn = QPushButton(tr("New archive…"))
        self.fmt = QComboBox()
        self.fmt.addItems(formats())
        open_btn.clicked.connect(self.choose_archive)
        extract_btn.clicked.connect(self.extract_current)
        create_btn.clicked.connect(self.choose_files)

        bar = QHBoxLayout()
        for w in (open_btn, extract_btn, create_btn, QLabel(tr("Format:")), self.fmt):
            bar.addWidget(w)
        bar.addStretch()
        box = QVBoxLayout()
        box.addLayout(bar)
        box.addWidget(self.info)
        box.addWidget(self.table)
        root = QWidget()
        root.setLayout(box)
        self.setCentralWidget(root)
        if path:
            self.load(path)

    # Drag and drop: an archive opens; other files start a new archive.
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls()]
        if len(paths) == 1 and Path(paths[0]).is_file() and self.load(paths[0], quiet=True):
            return
        self.make_archive(paths)

    def choose_archive(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Open archive"), str(Path.home()),
                                              "Archives (*.zip *.7z *.tar *.tar.gz *.tgz *.tar.bz2 *.tar.xz *.tar.zst)")
        if path:
            self.load(path)

    def load(self, path, quiet=False):
        password = None
        while True:
            try:
                entries = list_entries(path, password)
                break
            except ArchiveError as exc:
                if isinstance(exc, WrongPassword) or "password" in str(exc).lower():
                    password = self.ask_password("This archive is protected")
                    if password:
                        continue
                    return False
                if not quiet:
                    QMessageBox.warning(self, tr("Future Archive"), str(exc))
                return False
        self.archive = path
        self.password = password
        self.table.setRowCount(len(entries))
        for row, e in enumerate(entries):
            self.table.setItem(row, 0, QTableWidgetItem(("🔒 " if e.encrypted else "") + e.name))
            size = QTableWidgetItem("" if e.is_dir else human(e.size))
            size.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table.setItem(row, 1, size)
        total = sum(e.size for e in entries)
        self.info.setText(tr("{path_name}: {entries} items, {human_total} unpacked", path_name=Path(path).name, entries=len(entries), human_total=human(total)))
        return True

    def busy(self, title, work):
        """Runs work(progress, stop) with a progress bar and a Cancel button. Returns its result or raises its error."""
        job, loop = Job(work), QEventLoop(self)
        box = QProgressDialog(tr(title), tr("Cancel"), 0, 0, self)
        box.setWindowTitle(tr("Future Archive"))
        box.setWindowModality(Qt.WindowModal)
        box.setMinimumDuration(600)                 # small archives are done before anyone sees it
        box.setMinimumWidth(420)
        bar = QProgressBar(box)
        bar.setTextVisible(False)                   # dark on the dark filled part; the number is above it instead
        box.setBar(bar)
        box.setAutoClose(False)
        box.setAutoReset(False)

        def show():
            if job.at is None:
                return
            done, total, name = job.at
            text = name or title
            if job.at == (0, 0, ""):                # core.extract says so when the unpacking is done
                text = "Checking for viruses…"
                box.setCancelButton(None)           # half checked would be worse than waiting
            elif job.stop.is_set():
                text = "Stopping…"
            elif total and name:
                text = f"{min(done * 100 // total, 100)}%  {name}"
            box.setMaximum(1000 if total else 0)
            box.setValue(min(done * 1000 // total, 1000) if total else 0)
            box.setLabelText(self.fontMetrics().elidedText(text, Qt.ElideMiddle, 390))
        box.canceled.connect(job.stop.set)
        tick = QTimer(self)
        tick.timeout.connect(show)
        tick.start(100)
        job.ended.connect(loop.quit, Qt.QueuedConnection)
        thread = threading.Thread(target=job.run)
        thread.start()
        loop.exec()
        thread.join()
        tick.stop()
        box.canceled.disconnect()
        box.close()
        box.deleteLater()
        if job.error:
            raise job.error
        return job.result

    def ask_password(self, title):
        pw, ok = QInputDialog.getText(self, tr(title), tr("Password (leave blank for none):"),
                                      QLineEdit.Password)
        return (pw or None) if ok else False

    def extract_current(self):
        if not self.archive:
            self.choose_archive()
            if not self.archive:
                return
        dest = QFileDialog.getExistingDirectory(self, tr("Extract to"), str(Path(self.archive).parent))
        if not dest:
            return
        password = getattr(self, "password", None)
        tries, allow_bomb = 3, False
        while tries:
            tries -= 1
            notes = []
            try:
                self.busy("Unpacking…", lambda progress, stop: extract(self.archive, dest, password, progress=progress,
                                                                      cancel=stop, allow_bomb=allow_bomb, notes=notes))
                QMessageBox.information(self, tr("Future Archive"), "\n\n".join([tr("Extracted to {dest}", dest=dest), *short(notes)]))
                return
            except Cancelled:
                return
            except Bomb as exc:
                if QMessageBox.warning(self, tr("Future Archive"), tr("{exc}.\n\nOnly go on if you trust where it came from. Unpack it anyway?", exc=exc),
                                       QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
                allow_bomb, tries = True, tries + 1
            except (NotScanned, ThreatFound) as exc:      # before the password check: file names may say "password"
                QMessageBox.warning(self, tr("Future Archive"), str(exc))
                return
            except ArchiveError as exc:
                if not isinstance(exc, WrongPassword) and "password" not in str(exc).lower():
                    QMessageBox.warning(self, tr("Future Archive"), str(exc))
                    return
                password = self.ask_password("This archive is protected")
                if password is False:
                    return

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Files to add"), str(Path.home()))
        if paths:
            self.make_archive(paths)

    def make_archive(self, paths):
        fmt = self.fmt.currentText()
        default = str(Path(paths[0]).with_suffix("")) + "." + fmt
        out, _ = QFileDialog.getSaveFileName(self, tr("Save archive as"), default)
        if not out:
            return
        password = None
        if fmt in ("zip", "7z"):
            password = self.ask_password("Protect with a password?")
            if password is False:
                return
        notes = []
        try:
            self.busy("Packing…", lambda progress, stop: create(paths, out, fmt=fmt, password=password, progress=progress,
                                                               cancel=stop, notes=notes))
            if notes:
                QMessageBox.information(self, tr("Future Archive"), "\n\n".join(["The archive is ready.", *short(notes)]))
            self.load(out)
        except Cancelled:
            return
        except ArchiveError as exc:
            QMessageBox.warning(self, tr("Future Archive"), str(exc))


def main():
    app = QApplication(sys.argv)
    _look.apply(app, "#5d4037")
    app.setApplicationName("Future Archive")
    app.setDesktopFileName("future-archive")
    app.setApplicationVersion(__version__)
    w = Window(sys.argv[1] if len(sys.argv) > 1 else None)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
