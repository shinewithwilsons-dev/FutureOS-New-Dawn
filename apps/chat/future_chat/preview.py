# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The side panel that shows code, pages, Markdown and pictures.

A page written by the model is shown in a closed box: it can run its own scripts, but it can't reach the internet,
the user's files or anything it wasn't written with, and nothing it stores is kept.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea, QStackedWidget, QTextEdit, QVBoxLayout, QWidget

from . import create, highlight, readers
from .widgets import Body, OneLine, small, tool
from future_lang import tr

ENDS = {"python": ".py", "py": ".py", "bash": ".sh", "sh": ".sh", "shell": ".sh", "javascript": ".js", "js": ".js", "typescript": ".ts",
        "html": ".html", "svg": ".svg", "css": ".css", "json": ".json", "markdown": ".md", "md": ".md", "rust": ".rs", "sql": ".sql",
        "yaml": ".yaml", "c": ".c", "cpp": ".cpp", "java": ".java", "go": ".go", "xml": ".xml", "toml": ".toml", "csv": ".csv"}
PAGE, NOTES = {"html", "svg"}, {"markdown", "md"}
BIGGEST = 1_500_000                          # Qt can't show a longer page from memory
_profile = None


def lang_of(name: str) -> str:
    end = Path(name).suffix.lower()
    return "html" if end == ".htm" else next((k for k, v in ENDS.items() if v == end), "")


def _web(parent):
    """A web view that can't reach anything. Loaded only when a page is first shown: it needs about 150 MB."""
    global _profile
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInterceptor
    from PySide6.QtWebEngineWidgets import QWebEngineView

    class Wall(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info) -> None:             # noqa: N802
            if info.requestUrl().scheme() not in ("data", "blob"):
                info.block(True)

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, url, _kind, _main) -> bool:                # noqa: N802
            return url.scheme() in ("data", "about", "blob")

        def createWindow(self, _kind):                        # noqa: N802
            return None

        def javaScriptConsoleMessage(self, level, words, line, _source) -> None:         # noqa: N802
            parent.heard(level, words, line, level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel)

        def _may_ask(self) -> bool:
            parent.asked += 1                                 # a page that asks for ever mustn't hold the window
            return parent.asked <= 10

        def javaScriptAlert(self, url, words) -> None:        # noqa: N802
            if self._may_ask():
                super().javaScriptAlert(url, words)

        def javaScriptConfirm(self, url, words) -> bool:      # noqa: N802
            return self._may_ask() and super().javaScriptConfirm(url, words)

        def javaScriptPrompt(self, url, words, start):        # noqa: N802
            return super().javaScriptPrompt(url, words, start) if self._may_ask() else (False, "")

    if _profile is None:
        _profile = QWebEngineProfile()                        # no name: nothing is written to disk
        _profile.wall = Wall()
        _profile.setUrlRequestInterceptor(_profile.wall)
        _profile.downloadRequested.connect(lambda d: d.cancel())
    view = QWebEngineView(parent)
    page = Page(_profile, view)
    a = QWebEngineSettings.WebAttribute
    for on in (a.LocalContentCanAccessFileUrls, a.LocalContentCanAccessRemoteUrls, a.JavascriptCanOpenWindows, a.JavascriptCanAccessClipboard,
               a.FullScreenSupportEnabled, a.ScreenCaptureEnabled, a.DnsPrefetchEnabled, a.HyperlinkAuditingEnabled):
        page.settings().setAttribute(on, False)
    page.settings().setAttribute(a.PlaybackRequiresUserGesture, True)
    view.setPage(page)
    view.setContextMenuPolicy(Qt.NoContextMenu)
    return view


class Preview(QFrame):
    def __init__(self, colours: dict, dark: bool, say) -> None:
        super().__init__()
        self.setObjectName("context")
        self.c, self.dark, self.say = colours, dark, say
        self.text, self.lang, self.path, self.web = "", "", "", None
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 14)
        top = QHBoxLayout()
        self.title = OneLine()
        self.title.setObjectName("who")
        self.title.setMinimumWidth(70)
        top.addWidget(self.title, 1)
        self.look = tool("View", lambda: self._show(True), "Show it as it will look")
        self.code = tool("Code", lambda: self._show(False), "Show the text it is made of")
        for b in (self.look, self.code):
            b.setCheckable(True)
            top.addWidget(b)
        self.open_ = tool("Open", self._open, "Open the file in its own app")
        top.addWidget(self.open_)
        top.addWidget(tool("Save", self._save, "Save it to a file"))
        top.addWidget(tool("✕", self.hide, "Close the preview"))
        v.addLayout(top)
        self.stack = QStackedWidget()
        self.words = QTextEdit()
        self.words.setReadOnly(True)
        self.words.setAccessibleName(tr("Text"))
        self.words.setFrameShape(QFrame.NoFrame)
        self.notes = QScrollArea()
        self.notes.setWidgetResizable(True)
        self.pic = QLabel()
        self.pic.setAlignment(Qt.AlignCenter)
        self.pic.setMinimumSize(1, 1)
        for w in (self.words, self.notes, self.pic):
            self.stack.addWidget(w)
        v.addWidget(self.stack, 1)
        self.said = QPlainTextEdit()
        self.said.setReadOnly(True)
        self.said.setAccessibleName(tr("Output"))
        self.said.setStyleSheet('font-family: "JetBrains Mono", monospace; font-size: 12px; '
                                f'border: 1px solid {self.c["line"]}; border-radius: 8px; padding: 4px')
        v.addWidget(self.said)
        self.about = small("", "note")
        v.addWidget(self.about)
        row = QHBoxLayout()
        self.again = tool("Run again", lambda: self.rerun and self.rerun(), "Run or load it once more")
        self.where = tool("Open folder", lambda: self.folder and QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder)), "Open the folder these files are in")
        for b in (self.again, self.where):
            row.addWidget(b)
        row.addStretch()
        v.addLayout(row)
        self.folder, self.rerun, self.errors, self.asked = "", None, [], 0
        self._made(False)
        self.hide()

    def _made(self, on: bool, output: str = "") -> None:
        """The parts that belong to things Ultron made and ran."""
        self.again.setVisible(on)
        self.where.setVisible(on)
        self.said.setPlainText(output)
        self._fit_said()

    def _fit_said(self) -> None:
        lines = self.said.document().blockCount()
        self.said.setFixedHeight(min(max(lines, 1), 9) * self.said.fontMetrics().lineSpacing() + 24)
        self.said.setVisible(bool(self.said.toPlainText()))

    def show_made(self, folder: str, name: str, output: str, rerun) -> None:
        """Something from a workspace: the file, what the program printed, and the way back to both."""
        self.folder, self.rerun = folder, rerun
        p = create.ordinary(folder, name) if name else None
        if p and Path(p).suffix.lower() in readers.PICTURES:
            self.show_picture(p, name)
        elif p and lang_of(name) == "html":
            self.show_text(create.whole_page(folder, name), "html", name, p)
        elif p:
            try:
                self.show_text(readers.text_of(p), lang_of(name), name, p)
            except readers.CantRead as e:
                self.show_text(str(e), "", name, p)
        else:
            self.show_text(output, "", "Output")
            output = ""
        self._made(True, output)

    def heard(self, level, words: str, line: int, wrong: bool) -> None:
        """What a page's own code reports."""
        if len(self.errors) < 20 and wrong:
            self.errors.append(f"line {line}: {words}")
        if self.said.document().blockCount() < 200:
            self.said.appendPlainText(("Error, " if wrong else "") + f"line {line}: {words}")
            self._fit_said()

    def show_text(self, text: str, lang: str, name: str = "", path: str = "") -> None:
        self.text, self.lang, self.path, self.errors, self.asked = text, lang.lower(), path, [], 0
        self._made(False)
        self.title.setText(name or {"html": "Page", "svg": "Drawing"}.get(self.lang, "Preview"))
        can = self.lang in PAGE | NOTES and len(text.encode()) < BIGGEST
        self.look.setVisible(can)
        self.code.setVisible(can)
        self.open_.setVisible(bool(path))
        self.show()
        self._show(can)

    def show_picture(self, path: str, name: str) -> None:
        self.text, self.lang, self.path = "", "", path
        self._made(False)
        self.title.setText(name)
        for b in (self.look, self.code):
            b.hide()
        self.open_.show()
        self.about.setText("")
        self.show()
        self.stack.setCurrentWidget(self.pic)
        self._fit()

    def _fit(self) -> None:
        pm = QPixmap(self.path) if self.stack.currentWidget() is self.pic else QPixmap()
        if not pm.isNull():
            size = self.stack.size()
            self.pic.setPixmap(pm if pm.width() <= size.width() and pm.height() <= size.height() else
                               pm.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, e) -> None:                         # noqa: N802
        super().resizeEvent(e)
        QTimer.singleShot(0, self, self._fit)

    def _show(self, look: bool) -> None:
        self.look.setChecked(look)
        self.code.setChecked(not look)
        self.about.setText("")
        if look and self.lang in NOTES:
            b = Body(self.c, self.dark)
            b.set(self.text)
            box = QWidget()
            v = QVBoxLayout(box)
            v.addWidget(b)
            v.addStretch()
            self.notes.setWidget(box)
            self.stack.setCurrentWidget(self.notes)
            return
        if look:
            try:
                if self.web is None:
                    self.web = _web(self)
                    self.stack.addWidget(self.web)
                if self.lang == "svg":
                    self.web.setContent(QByteArray(self.text.encode()), "image/svg+xml", QUrl("about:blank"))
                else:
                    self.web.setHtml(self.text, QUrl("about:blank"))
                self.stack.setCurrentWidget(self.web)
                self.about.setText(tr("This page is closed off: it can't reach the internet or your files."))
                return
            except ImportError:
                self.about.setText(tr("The part that shows pages isn't installed, so here is its code."))
                self.look.setChecked(False)
                self.code.setChecked(True)
        self.words.setHtml(f'<pre style="font-family:JetBrains Mono,monospace">{highlight.html(self.text, self.lang, self.dark)}</pre>')
        self.stack.setCurrentWidget(self.words)

    def _open(self) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(self.path)):
            self.say("That couldn't be opened.")

    def _save(self) -> None:
        name = Path(self.path).name if self.path else "Ultron" + ENDS.get(self.lang, ".txt")
        to, _ = QFileDialog.getSaveFileName(self, tr("Save"), str(Path.home() / name))
        if not to:
            return
        try:
            data = self.text.encode() if self.text or not self.path else Path(self.path).read_bytes()
            Path(to).write_bytes(data)
            self.say(tr("Saved as {to}", to=to))
        except OSError as e:
            self.say(tr("It couldn't be saved: {strerror}.", strerror=e.strerror))

    def close_web(self) -> None:
        """The page goes before its profile, or Qt complains."""
        if self.web is not None:
            self.web.page().deleteLater()
            self.web.deleteLater()
            self.web = None
