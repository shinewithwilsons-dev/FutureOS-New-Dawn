# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The window's side of a code session: opening a folder, the panel, plan, review, rewind, terminal, git and sessions side by side."""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QInputDialog, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QToolButton

from . import approve, checkpoint, coding, index, models, repo
from .codeview import CodePanel
from .preview import lang_of
from .shell import Ran
from .tooling import Work
from .widgets import push, seconds, tool
from future_lang import tr

AT = re.compile(r"(?:^|(?<=[\s(]))@([\w./\-]+(?:\(\))?)")


class News(QObject):
    """What a session's tools say, brought to the window's thread."""
    changed = Signal(int)
    heard = Signal(int, str, object)


class Mentions(QListWidget):
    """The list that opens when you type @ in a code chat: files, folders and names in the code."""

    def __init__(self, win) -> None:
        super().__init__(win)
        self.win = win
        self.setFocusPolicy(Qt.NoFocus)
        self.setAccessibleName(tr("Files and names"))
        self.setObjectName("sheet")
        self.hide()
        self.itemClicked.connect(lambda _i: self.take())
        win.box.textChanged.connect(self.look)
        win.box.installEventFilter(self)

    def part(self) -> str | None:
        c = self.win.box.textCursor()
        m = re.search(r"(?:^|[\s(])@([\w./\-]*)$", c.block().text()[:c.positionInBlock()])
        return m[1] if m else None

    def look(self) -> None:
        part = self.part() if self.win.code else None
        found = self.win.code_names(part) if part is not None else []
        if not found:
            self.hide()
            return
        self.clear()
        for name, about in found:
            i = QListWidgetItem(f"{name}   {about}" if about else name)
            i.setData(Qt.UserRole, name)
            self.addItem(i)
        self.setCurrentRow(0)
        self.resize(min(self.win.compose.width(), 560), min(self.count(), 8) * (self.sizeHintForRow(0) + 1) + 14)
        self.move(self.win.compose.mapTo(self.win, QPoint(0, -self.height() - 4)))
        self.show()
        self.raise_()

    def take(self) -> None:
        name, part, c = self.currentItem().data(Qt.UserRole), self.part() or "", self.win.box.textCursor()
        for _ in part:
            c.deletePreviousChar()
        c.insertText(name + ("" if name.endswith("/") else " "))
        self.win.box.setTextCursor(c)
        if not name.endswith("/"):
            self.hide()

    def eventFilter(self, _o, e) -> bool:                     # noqa: N802
        if e.type() != QEvent.KeyPress or self.isHidden():
            return False
        if e.key() in (Qt.Key_Up, Qt.Key_Down):
            self.setCurrentRow((self.currentRow() + (1 if e.key() == Qt.Key_Down else -1)) % self.count())
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Tab):
            self.take()
        elif e.key() == Qt.Key_Escape:
            self.hide()
        else:
            return False
        return True


class Coding:
    """Mixed into the window."""

    def start_coding(self) -> None:
        self.code_new: coding.Session | None = None           # for the chat that hasn't begun yet
        self.codes: dict[int, coding.Session] = {}
        self.coders: dict[int, coding.Coder] = {}
        self.points_: dict[str, checkpoint.Checkpoints] = {}
        self.said_: dict[int, list[str]] = {}                 # what each chat's terminal shows
        self.commands_: dict[int, threading.Event] = {}       # commands the user started, by chat
        self.news = News()
        self.news.changed.connect(self._code_changed)
        self.news.heard.connect(self._terminal_said)
        self._looking, self._again, self._git = None, False, None
        self.edits_: dict[int, int] = {}                      # how often each chat's folder was changed by Ultron or a command
        self._later = QTimer(self, interval=300, singleShot=True)
        self._later.timeout.connect(self._look)
        self._pc = QTimer(self, interval=2000)
        self._pc.timeout.connect(self._show_pc)
        self._cpu = None

    # ---- which session
    @property
    def code(self) -> coding.Session | None:
        if not self.chat:
            return self.code_new
        if self.chat not in self.codes:
            c = self.db.chat(self.chat)
            s = coding.Session.load(c["code"]) if c and c["code"] else None
            if s is None:
                return None
            self.codes[self.chat] = s
        return self.codes[self.chat]

    def keep_code(self) -> None:
        """The chat that was just made is a code chat now."""
        if self.code_new:
            self.codes[self.chat], self.code_new = self.code_new, None

    def _save_code(self, chat: int | None = None) -> None:
        chat = chat or self.chat
        if chat in self.codes:
            self.db.set_chat(chat, code=self.codes[chat].dump())

    @staticmethod
    def code_name(c: dict) -> str:
        s = coding.Session.load(c["code"]) if c.get("code") else None
        return approve.short(s.folder) if s else ""

    def coder(self) -> coding.Coder:
        chat = self.chat
        if chat not in self.coders:
            self.coders[chat] = coding.Coder(self.code, lambda: self.news.changed.emit(chat), lambda kind, v: self.news.heard.emit(chat, kind, v))
        return self.coders[chat]

    def store_of(self, folder: str) -> checkpoint.Checkpoints:
        if folder not in self.points_:
            self.points_[folder] = checkpoint.Checkpoints(folder)
        return self.points_[folder]

    # ---- what the chat needs
    def code_key(self) -> tuple | None:
        s = self.code
        return (s.folder, s.mode, s.net, s.after) if s else None

    def code_tools(self, place, off: set[str]) -> list:
        if not self.chat:                                     # only to count their room
            coder = coding.Coder(self.code)
        else:
            coder = self.coder()
        now = self.choice()
        return coder.tools(coding.extras(place, off), bool(now and now.room < 6000))

    def code_rules(self) -> list[tuple[str, str]]:
        try:
            return [(f"Rules of this folder ({n})", t) for n, t in repo.rules(self.code.folder)]
        except OSError:
            return []

    def code_hello(self) -> str:
        have = [n for n, _t in repo.rules(self.code.folder)]
        return (f"{approve.short(self.code.folder)}\n" + (f"Its rules in {' and '.join(have)} are followed. " if have else "") +
                "Type @ to name a file, a folder or something in the code. You can review every change and go back.")

    def point_for(self, message: int):
        """Run in the answer's thread, just before Ultron begins: remember how the folder is."""
        s, chat = self.code, self.chat
        if not s:
            return None
        points = self.store_of(s.folder)

        def first() -> None:
            now = points.take()
            s.points[str(message)] = now
            if s.clean or not s.base:
                s.base = now
            s.redo = ""
            self.news.changed.emit(-chat)                     # saved, but nothing of Ultron's yet
        return first

    def code_over(self, chat: int, m) -> None:
        if chat in self.codes:
            if chat == self.chat:
                v = self.views.get(m.id)
                if v:
                    v.rewind.setVisible(self.can_rewind(m.id))
                self.show_code()
            self._later.start()

    # ---- opening
    def code_button(self) -> QPushButton:
        b = push("Open a code folder…")
        b.setToolTip(tr("Work on a program with Ultron: plan, change, test, review (Ctrl+Shift+O)"))
        b.clicked.connect(self._open_menu)
        self.code_open = b
        return b

    def _open_menu(self) -> None:
        past = [f for f in self.set_.get("folders", []) if os.path.isdir(f)][:8]
        if not past:
            self.open_code()
            return
        m = QMenu(self.code_open)
        for f in past:
            m.addAction(approve.short(f), lambda f=f: self.open_code(f))
        m.addSeparator()
        m.addAction(tr("Another folder…"), self.open_code)
        m.exec(self.code_open.mapToGlobal(QPoint(0, self.code_open.height())))

    def open_code(self, folder: str = "", main: str = "") -> bool:
        folder = folder or QFileDialog.getExistingDirectory(self, tr("Open a code folder"), str(Path.home()))
        if not folder:
            return False
        folder = os.path.realpath(folder)
        wrong = coding.outside(folder)
        if wrong:
            QMessageBox.information(self, tr("Open a code folder"), wrong)
            return False
        if not main:
            self.set_["folders"] = [folder, *[f for f in self.set_.get("folders", []) if f != folder]][:12]
        mode = self.set_.get("code_mode", "ask")
        self.new_chat(coding.Session(folder, main, mode, then=mode if mode != "plan" else "ask", after=self.set_.get("after", {}).get(main or folder, "")))
        self.keep_settings()
        self.code_view.show()
        return True

    def show_limits(self) -> None:
        if self._code:
            words = models.limits(self.choice(), self.gb())
            self._code.limits.setText(words)
            self._code.limits.setVisible(bool(words))

    # ---- mode
    def mode_button(self) -> QToolButton:
        self.mode = tool("", None, "How freely Ultron may work in this folder")
        self.mode.setPopupMode(QToolButton.InstantPopup)
        self.mode.setMenu(QMenu(self.mode))
        self.mode.menu().aboutToShow.connect(self._fill_mode)
        self.mode.hide()
        return self.mode

    def show_mode(self) -> None:
        s = self.code
        self.mode.setVisible(bool(s))
        if s:
            self.mode.setText(coding.MODES[s.mode][0] + " ▾")

    def _fill_mode(self) -> None:
        m, s = self.mode.menu(), self.code
        m.clear()
        m.setToolTipsVisible(True)
        for key, (name, about) in coding.MODES.items():
            a = m.addAction(tr(name), lambda k=key: self.set_mode(k))
            a.setToolTip(about)
            a.setCheckable(True)
            a.setChecked(s.mode == key)
        m.addSeparator()
        a = m.addAction(tr("Commands may use the internet"), lambda: self.set_net(not self.code.net))
        a.setCheckable(True)
        a.setChecked(s.net)
        m.addAction(tr("After each edit, run…"), self.set_after)

    def set_mode(self, mode: str) -> None:
        s = self.code
        s.mode = mode
        if mode != "plan":
            s.then = mode
        self.set_["code_mode"] = mode
        self.keep_settings()
        self._save_code()
        self.show_mode()
        self.show_context()
        self.show_code()
        if self.job:
            self.note("This counts from your next message.")

    def set_net(self, on: bool) -> None:
        s = self.code
        if not s or s.net == on:
            return
        if on and QMessageBox.question(self, tr("Internet for commands"), tr("Commands in this chat will be able to reach the internet and the devices on your network. They could "
                                       "send this folder's files away. Future Shield checks what a command downloaded when the command ends, but not while it runs.\n\nAllow it for "
                                       "this chat?"), QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            on = False
        s.net = on
        self._save_code()
        t = self.code_view.terminal.internet
        t.blockSignals(True)
        t.setChecked(on)
        t.blockSignals(False)

    def set_after(self) -> None:
        s = self.code
        words, ok = QInputDialog.getText(self, tr("After each edit"), tr("Run this in the closed box after Ultron changes a file, for example a formatter. {file} stands for the file's "
                                         "name. Leave it empty for nothing."), text=s.after)
        if ok:
            s.after = words.strip()
            self.set_.setdefault("after", {})[s.main or s.folder] = s.after
            self.keep_settings()
            self._save_code()

    # ---- the panel
    def code_panel(self) -> CodePanel:
        p = CodePanel(self.dark)
        p.hide()
        p.closed.connect(self.toggle_code)
        p.plan.changed.connect(self._plan_edited)
        p.plan.start.connect(self.start_plan)
        p.plan.aloud.connect(self._plan_aloud)
        p.files.wanted.connect(self.show_source)
        p.files.mention.connect(lambda n: self._type(f"@{n} "))
        p.files.edit.connect(lambda n: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.join(self.code.folder, n))))
        p.changes.accept.connect(self.accept_change)
        p.changes.reject.connect(self.reject_change)
        p.changes.comment.connect(self._commented)
        p.changes.send.connect(self.send_comments)
        p.changes.forget.connect(self._drop_comments)
        p.changes.back.connect(self.undo_rewind)
        p.terminal.run.connect(self.run_command)
        p.terminal.stop.connect(self.stop_command)
        p.terminal.net.connect(self.set_net)
        p.git.stage.connect(lambda n, on: self._do_git(lambda f: repo.stage(f, [n], on)))
        p.git.commit.connect(self.commit)
        p.git.push_.connect(self.push_branch)
        p.git.page.connect(self._open_page)
        p.git.branch.connect(self._branch)
        p.git.init.connect(lambda: self._do_git(lambda f: repo.git(f, "init", "-q")))
        p.git.bring.connect(self.bring_back)
        p.git.drop.connect(self.drop_copy)
        p.tabs.currentChanged.connect(lambda _n: self._later.start())
        return p

    def _type(self, words: str) -> None:
        self.box.insertPlainText(words)
        self.box.setFocus()

    def toggle_code(self) -> None:
        if not self.code:
            return
        self.set_["panel"] = self.code_view.isHidden()
        self.keep_settings()
        self.code_view.setVisible(self.set_["panel"])
        if self.set_["panel"]:
            self.only("code")
        self.show_code()

    def code_tab(self, n: int) -> None:
        if self.code:
            self.code_view.show()
            self.only("code")
            self.code_view.tabs.setCurrentIndex(n)
            self.show_code()

    def show_code(self) -> None:
        """Bring the panel up to date with the chat that is looked at."""
        s = self.code
        self.show_mode()
        if not s:
            if self._code:
                self._code.hide()
                self._code.setProperty("chat", None)
            self._pc.stop()
            return
        p = self.code_view
        if not hasattr(self, "mentions"):
            self.mentions = Mentions(self)
        if p.property("chat") != (self.chat, s.folder):       # another chat: nothing of the last one may stay
            p.setProperty("chat", (self.chat, s.folder))
            p.setVisible(self.set_.get("panel", True))
            p.folder(s.folder)
            p.files.names = None
            p.files.low.hide()
            p.files.set([])
            p.changes.set([], lambda _i: b"", [], False, False)
            p.terminal.out.setPlainText("".join(self.said_.get(self.chat, [])))
            p.terminal.busy = self.chat in self.commands_
            p.terminal.b.setText(tr("Stop") if p.terminal.busy else tr("Run"))
            p.terminal.internet.blockSignals(True)
            p.terminal.internet.setChecked(s.net)
            p.terminal.internet.blockSignals(False)
            self._git = None
        self.show_limits()
        p.plan.set(s.plan, s.agreed, s.mode, bool(self.job))
        p.tabs.setTabText(0, tr("Plan") + (f" {sum(x['state'] == 'done' for x in s.plan)}/{len(s.plan)}" if s.plan else ""))
        self.show_facts()
        if not self._pc.isActive() and p.isVisible():
            self._show_pc()
            self._pc.start()
        self._later.start()

    def _look(self) -> None:
        """Read the folder in a thread: files, changes since the last review, git, and the index."""
        s = self.code
        if not s:
            return
        if self._looking:
            self._again = True
            return
        edits, chat, folder, points = self.edits_.get(self.chat, 0), self.chat, s.folder, self.store_of(s.folder) if os.path.isdir(s.folder) else None

        def go() -> dict:
            if points is None:
                raise repo.GitError(tr("This folder isn't there any more."))
            now = points.take()
            idle = chat not in self.jobs and chat not in self.commands_      # asked after taking: an edit since then belongs to a job that is in there
            if not s.base or s.clean and idle:                # the user's own edits aren't Ultron's to review
                s.base = now
            changes = points.changes(s.base, now) if now != s.base else []
            is_git = repo.is_repo(folder)
            git = {"repo": is_git, "main": s.main}
            if is_git:
                git.update(branch=repo.branch(folder), branches=repo.branches(folder), status=repo.status(folder), remote=repo.remote(folder)[1], page=repo.request_page(folder))
            names = repo.files(folder)
            i = index.Index(folder)
            i.sync(lambda: self.leaving)
            i.close()
            return {"changes": changes, "git": git, "files": names, "tests": repo.tests(folder)}

        def done(out, wrong) -> None:
            self._looking = None
            if self._again:
                self._again = False
                self._later.start()
            if chat != self.chat or self.code is not s:
                return
            if wrong:
                self.note(tr("The code folder couldn't be read. {wrong}", wrong=wrong))
                return
            if not out["changes"] and not self.job and chat not in self.commands_ and edits == self.edits_.get(chat, 0):
                s.clean = True                                # nothing came while it was read
            p = self.code_view
            p.changes.set(out["changes"], points.blob, s.comments, bool(s.redo), bool(self.job))
            p.tabs.setTabText(2, tr("Changes") + (f" {len(out['changes'])}" if out["changes"] else ""))
            p.files.set(out["files"])
            p.terminal.commands(out["tests"])
            if out["git"] != self._git:
                self._git = out["git"]
                p.git.set(out["git"])
            self._save_code()
            self.setProperty("looked", (self.property("looked") or 0) + 1)
        self._looking = Work(go, done)

    def _code_changed(self, chat: int) -> None:
        s = self.codes.get(abs(chat))
        if not s:
            return
        if chat > 0:
            s.clean = False
            self.edits_[chat] = self.edits_.get(chat, 0) + 1
        self._save_code(abs(chat))
        if abs(chat) == self.chat:
            had = self.code_view.plan.list.count()
            self.show_code()
            if s.plan and not had:
                self.code_view.go(self.code_view.plan)

    def show_source(self, name: str, line: int = 0) -> None:
        try:
            p = self.coder().find(name) if self.chat else coding.Coder(self.code).find(name)
            with open(p, "rb") as f:
                b = f.read(2_000_000)
        except (coding.ToolError, OSError) as e:
            self.note(str(e))
            return
        self.code_view.files.show_file(name, "This isn't text." if b"\0" in b[:8000] else b.decode("utf-8", "replace"), lang_of(name), line)

    # ---- the plan
    def _plan_edited(self, plan: list[dict]) -> None:
        if self.code:
            self.code.plan = plan
            self._save_code()
            QTimer.singleShot(0, lambda: self.code and self.code_view.plan.set(self.code.plan, self.code.agreed, self.code.mode, bool(self.job)))

    def start_plan(self) -> None:
        s = self.code
        if not s or not s.plan or self.busy():
            return
        first = next((n for n, x in enumerate(s.plan, 1) if x["state"] in ("todo", "doing")), 1)
        words = f"Go on with the plan from step {first}." if s.agreed else "I approve the plan. Work through it, starting with step 1."
        s.agreed = True
        if s.mode == "plan":
            s.mode = s.then
        self._save_code()
        self.show_mode()
        self.say(words)

    def say(self, words: str) -> None:
        """Send this for the user, leaving what they are typing alone."""
        if self.busy() or not self.chat:
            self.note("Ultron is still working. Press Stop first, or wait for it to finish.")
            return
        self.answer(self.db.add(self.chat, "user", words, self.db.chat(self.chat)["leaf"]).id)

    def _plan_aloud(self) -> None:
        if not self.can_speak():
            self.note("Reading aloud isn't available on this PC.")
            return
        self.aloud.press(-1, "The plan. " + " ".join(f"Step {n}: {x['text'].rstrip('.')}." for n, x in enumerate(self.code.plan, 1)))

    # ---- the review
    def _busy_files(self) -> bool:
        if self.job or self.chat in self.commands_:
            self.note("Ultron or a command is still working in this folder. Wait for it, or stop it first.")
            return True
        return False

    def accept_change(self, c, h) -> None:
        s, points = self.code, self.store_of(self.code.folder)
        try:
            if c is None:
                for x in self.code_view.changes.changes:      # what was shown, not what came since
                    s.base = points.accept(s.base, x)
            else:
                s.base = points.accept(s.base, c, h)
        except repo.GitError as e:
            self.note(str(e))
        self._save_code()
        self._look()

    def reject_change(self, c, h) -> None:
        if self._busy_files():
            return
        points, shown = self.store_of(self.code.folder), self.code_view.changes.changes
        if c is None and QMessageBox.question(self, tr("Put all back"), tr("Put {shown} file{s_if} back as they were? You can undo this with Undo the rewind.", shown=len(shown), s_if='s' if len(shown) != 1 else ''),
                                              QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        try:
            if c is None:
                self.code.redo = points.take()
            for x in shown if c is None else [c]:
                points.reject(x, h)
        except (repo.GitError, OSError) as e:
            self.note(str(e))
        self._save_code()
        self._look()

    def _commented(self, c, h, words: str) -> None:
        self.code.comments.append({"file": c.name, "line": h.b + 1, "code": b"".join(h.new[:12] or h.old[:12]).decode("utf-8", "replace").rstrip(), "text": words})
        self._save_code()
        self._look()

    def send_comments(self) -> None:
        if self.busy() or not self.code.comments:
            return
        words, self.code.comments = coding.review_words(self.code.comments), []
        self._save_code()
        self.say(words)

    def _drop_comments(self) -> None:
        self.code.comments = []
        self._save_code()
        self._look()

    # ---- rewind
    def can_rewind(self, message: int) -> bool:
        return bool(self.code and str(message) in self.code.points)

    def rewind(self, m, what: str = "") -> None:
        """Files, chat, or both, as they were before this answer. Nothing is lost: the messages stay as another version, and the files can be brought back."""
        if self._busy_files():
            return
        if not what:
            q = QMessageBox(QMessageBox.Question, "Rewind", "Go back to just before this answer?\n\nFiles that .gitignore leaves out, and files over 10 MB, aren't part of this.",
                            QMessageBox.Cancel, self)
            both = q.addButton(tr("Files and chat"), QMessageBox.AcceptRole)
            files = q.addButton(tr("Only files"), QMessageBox.AcceptRole)
            chat = q.addButton(tr("Only chat"), QMessageBox.AcceptRole)
            q.exec()
            what = {both: "both", files: "files", chat: "chat"}.get(q.clickedButton(), "")
            if not what:
                return
        s, said = self.code, []
        if what in ("both", "files"):
            try:
                s.redo, names = self.store_of(s.folder).go_back(s.points[str(m.id)])
            except (repo.GitError, OSError) as e:
                self.note(tr("The files couldn't be put back. {x}", x=e))
                self._look()
                return
            said.append(tr("Put back {names} file{s_if}.", names=len(names), s_if='s' if len(names) != 1 else '') if names else "The files were already like that.")
        if what in ("both", "chat"):
            q = self.db.message(m.parent)
            self.db.set_chat(self.chat, leaf=q.parent)
            if not self.box.toPlainText().strip():
                self.box.setPlainText(q.text)
            said.append("The chat is back at your question. The later messages are kept as another version.")
        self._save_code()
        self.show_chat()
        self.note(" ".join(said))

    def undo_rewind(self) -> None:
        if self._busy_files() or not self.code.redo:
            return
        try:
            _was, names = self.store_of(self.code.folder).go_back(self.code.redo)
        except (repo.GitError, OSError) as e:
            self.note(str(e))
            return
        self.code.redo = ""
        self._save_code()
        self.note(tr("Brought back {names} file{s_if} from before the rewind.", names=len(names), s_if='s' if len(names) != 1 else ''))
        self._look()

    # ---- the terminal
    def _terminal_said(self, chat: int, kind: str, v) -> None:
        said = self.said_.setdefault(chat, [])
        t = self.code_view.terminal
        here = chat == self.chat
        if kind == "began":
            said.append(("\n" if said else "") + f"{v[1]} ▸ {v[0]}\n")
            if here:
                t.began(*v)
        elif kind == "text":
            said.append(v)
            if here:
                t.write(v)
        else:
            r: Ran = v
            end = f"[{'done' if r.ok else r.words().rsplit(chr(10), 1)[-1].rstrip('.')}, {seconds(r.seconds * 1000)}]"
            said.append(end + "\n")
            if here:
                t.ended(end)
            if r.threats:
                self.note(r.words().rsplit("\n", 1)[-1])
        if len(said) > 4000:
            said[:] = ["".join(said)[-200_000:]]

    def run_command(self, command: str) -> None:
        if not self.code:
            return
        if not self.chat:                                     # the terminal may be used before the first message
            self.chat = self.db.add_chat(f"{Path(self.code.folder).name}: {command}"[:60], self.project, model=self.choice().key if self.choice() else "",
                                         style=self.style_now, code=self.code.dump())
            self.keep_code()
            self.code_view.setProperty("chat", (self.chat, self.code.folder))
            self.fill_chats()
        chat, coder = self.chat, self.coder()
        if chat in self.commands_:
            self.note("A command is still running. Stop it first.")
            return
        stop = self.commands_[chat] = threading.Event()
        self.code_view.go(self.code_view.terminal)

        def done(_out, wrong) -> None:
            self.commands_.pop(chat, None)
            if wrong and chat == self.chat:
                self.note(str(wrong))
            self._later.start()
        s = self.code

        def go():
            if not s.base:
                s.base = self.store_of(s.folder).take()
            return coder.run(command, stop, "You")
        self._ran = Work(go, done)

    def stop_command(self) -> None:
        if self.chat in self.commands_:
            self.commands_[self.chat].set()
        elif self.job:
            self.job.stop()

    # ---- git
    def _do_git(self, fn, then=None) -> None:
        """Something git does, away from the window."""
        s = self.code

        def done(out, wrong) -> None:
            if wrong:
                self.note(str(wrong))
            elif then:
                then(out)
            self._git = None
            self._look()
        self._gits = Work(lambda: fn(s.folder), done)

    def commit(self, words: str) -> None:
        def then(ident: str) -> None:
            self.code_view.git.words.clear()
            self.note(tr("Committed as {ident}.", ident=ident))
        self._do_git(lambda f: repo.commit(f, words), then)

    def _branch(self, name: str) -> None:
        if self._busy_files():
            return
        if name:
            self._do_git(lambda f: repo.switch(f, name))
            return
        name, ok = QInputDialog.getText(self, tr("New branch"), tr("What is it called?"))
        if ok and name.strip():
            self._do_git(lambda f: repo.new_branch(f, name.strip()))

    def push_branch(self) -> None:
        folder = self.code.folder
        now, (name, url) = repo.branch(folder), repo.remote(folder)
        if QMessageBox.question(self, tr("Push"), tr("Send the branch “{now}” to {name} ({url})? Others who can see that place will see it.", now=now, name=name, url=url),
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) == QMessageBox.Yes:
            self.note(tr("Sending {now}…", now=now))
            self._do_git(repo.push, lambda _w: self.note(tr("“{now}” is at {url} now.", now=now, url=url)))

    def _open_page(self) -> None:
        url = repo.request_page(self.code.folder)
        if url:
            QDesktopServices.openUrl(QUrl(url))

    # ---- sessions side by side
    def split_session(self, ident: int) -> None:
        s = coding.Session.load(self.db.chat(ident)["code"])
        name, ok = QInputDialog.getText(self, tr("New session"), tr("What will this session work on? It gets its own copy of the folder's last commit, on a branch of its own."))
        if not ok or not name.strip():
            return
        top = s.main or s.folder

        def done(out, wrong) -> None:
            if wrong:
                QMessageBox.information(self, tr("New session"), str(wrong))
                return
            self.open_code(out[0], top)
            self.box.setPlainText(name.strip())
            self.note(tr("This session works on the branch {out_1}. Changes that weren't committed aren't in it.", out_1=out[1]))
        self._splits = Work(lambda: repo.split_off(top, name.strip()), done)

    def bring_back(self) -> None:
        if self._busy_files():
            return
        title = (self.db.chat(self.chat) or {}).get("title", "") if self.chat else "Changes"
        words, ok = QInputDialog.getMultiLineText(self, "Bring back", tr("Commit what is new here and merge it into {x}. What does it change?", x=approve.short(self.code.main)), title)
        if ok and words.strip():
            self._do_git(lambda f: repo.bring_back(f, words.strip()), self.note)

    def drop_copy(self) -> None:
        if self._busy_files():
            return
        if QMessageBox.question(self, tr("Remove this copy"), tr("Remove this session's own folder? Its branch is kept unless everything in it was brought back. The chat stays."),
                                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) != QMessageBox.Yes:
            return
        copy = self.code.folder

        def done(_out, wrong) -> None:
            self.note(str(wrong) if wrong else "The copy is removed.")
        self._drops = Work(lambda: repo.drop_copy(copy), done)

    # ---- naming things with @
    def code_names(self, part: str) -> list[tuple[str, str]]:
        i = index.Index(self.code.folder)
        try:
            names = i.names(part, 400)
            low = part.lower()
            folders = sorted({"/".join(n.split("/")[:k]) + "/" for n in names for k in range(1, n.count("/") + 1)})
            folders = [f for f in folders if low in f.lower() and f != part][:3] if part else []
            syms = [(f.symbol + "()" if f.kind in ("function", "method") else f.symbol, tr("{f_kind} in {f_name}", f_kind=f.kind, f_name=f.name)) for f in i.symbol(part, 5)
                    if f.kind != "heading" and re.fullmatch(r"[\w.]+", f.symbol)] if len(part) > 1 else []
            return [(n, "") for n in names[:6]] + [(f, "folder") for f in folders] + list(dict.fromkeys(syms))
        finally:
            i.close()

    def mentioned(self, text: str) -> list[dict]:
        """What the @names in a message stand for, so that Ultron has it without looking."""
        s, out = self.code, []
        if not s:
            return out
        for name in dict.fromkeys(m.rstrip(".") for m in AT.findall(text)):
            p = os.path.realpath(os.path.join(s.folder, name))
            if approve.inside(p, s.folder) and os.path.isdir(p):
                names = [n for n in repo.files(s.folder) if n.startswith(name.rstrip("/") + "/")]
                out.append({"name": name, "text": "\n".join(names[:300])})
            elif approve.inside(p, s.folder) and os.path.isfile(p):
                try:
                    b = Path(p).read_bytes()[:400_000]
                except OSError:
                    continue
                if b"\0" not in b[:8000]:
                    out.append({"name": name, "path": p, "text": b.decode("utf-8", "replace")})
            else:
                i = index.Index(s.folder)
                hit = i.symbol(name.removesuffix("()"), 1, whole=True)
                i.close()
                if hit:
                    out.append({"name": tr("{name} in {hit_0_name}", name=name, hit_0_name=hit[0].name), "path": os.path.join(s.folder, hit[0].name), "text": self._piece(s.folder, hit[0])})
        return out[:12]

    @staticmethod
    def _piece(folder: str, f: index.Found) -> str:
        """A function or class with its body, judged by indentation."""
        rows = Path(folder, f.name).read_text(encoding="utf-8", errors="replace").split("\n")
        at = f.line - 1
        deep = len(rows[at]) - len(rows[at].lstrip())
        end = at + 1
        while end < min(len(rows), at + 200) and (not rows[end].strip() or len(rows[end]) - len(rows[end].lstrip()) > deep):
            end += 1
        if end < len(rows) and rows[end].strip()[:1] in "})]" and rows[end].strip():
            end += 1
        return "\n".join(rows[at:end]).rstrip()

    # ---- the figures below the panel
    def show_facts(self) -> None:
        if not self._code or not self.code:
            return
        r = self.db.db.execute("select sum(tokens_in), sum(tokens_out), sum(ms) from messages where chat=? and role!='user'", (self.chat or 0,)).fetchone()
        words = tr("This chat: {r_0_or_0:,} tokens read, {r_1_or_0:,} written, {seconds_r_2_or_0}", r_0_or_0=r[0] or 0, r_1_or_0=r[1] or 0, seconds_r_2_or_0=seconds(r[2] or 0))
        words += self.cost()
        self.code_view.facts.setText(words)

    def cost(self) -> str:
        """About what this chat has cost, for the online AIs whose price the user gave."""
        sums: dict[str, float] = {}
        for model, a, b in self.db.db.execute("select model, sum(tokens_in), sum(tokens_out) from messages where chat=? and role!='user' group by model", (self.chat or 0,)):
            p = self.set_.get("prices", {}).get(model)
            if p:
                sums[p[2]] = sums.get(p[2], 0) + (a or 0) / 1e6 * p[0] + (b or 0) / 1e6 * p[1]
        return "".join(f", about {c}{v:.2f}" if v >= 0.01 else f", less than {c}0.01" for c, v in sums.items() if v)

    def _show_pc(self) -> None:
        if not self.code_view.isVisible():
            self._pc.stop()
            return
        self.code_view.pc.setText(self._pc_words())

    def _pc_words(self) -> str:
        out = []
        try:
            v = [int(x) for x in open("/proc/stat").readline().split()[1:9]]
            idle, whole = v[3] + v[4], sum(v)
            if self._cpu and whole > self._cpu[1]:
                out.append(tr("CPU {x}%", x=100 - round(100 * (idle - self._cpu[0]) / (whole - self._cpu[1]))))
            self._cpu = (idle, whole)
            m = dict(re.findall(r"(?m)^(MemTotal|MemAvailable):\s+(\d+)", open("/proc/meminfo").read()))
            out.append(tr("memory {x:.1f} of {x2:.1f} GB", x=(int(m['MemTotal']) - int(m['MemAvailable'])) / 1048576, x2=int(m['MemTotal']) / 1048576))
        except (OSError, ValueError, KeyError, IndexError):
            pass
        for p in sorted(Path("/sys/class/drm").glob("card[0-9]/device/gpu_busy_percent"))[:1]:
            try:
                out.append(tr("GPU {read_text_strip}%", read_text_strip=p.read_text().strip()))
            except OSError:
                pass
        hot, fast = [], []
        for h in Path("/sys/class/hwmon").glob("hwmon*"):
            for p, to in ((h.glob("temp*_input"), hot), (h.glob("fan*_input"), fast)):
                for f in p:
                    try:
                        to.append(int(f.read_text()))
                    except (OSError, ValueError):
                        pass
        hot = [t for t in hot if 0 < t < 130_000]
        if hot:
            out.append(f"{max(hot) // 1000} °C")
        if any(fast):
            out.append(tr("fan {max_fast:,} rpm", max_fast=max(fast)))
        return "This PC: " + ", ".join(out) if out else ""

    def close_code(self) -> None:
        for stop in self.commands_.values():
            stop.set()
        end = time.monotonic() + 3
        while self.commands_ and time.monotonic() < end and any(True for w in [getattr(self, "_ran", None)] if w and w.thread_.is_alive()):
            time.sleep(0.02)
        for w in (self._looking, getattr(self, "_ran", None)):
            if w:
                w.thread_.join(3)
        self._later.stop()
        self._pc.stop()
