# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""One round of making: save the files from an answer, run or show them, and say how it went.

The window's thread asks the user; the program runs in a thread of its own.
"""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from . import approve, create
from future_lang import tr

NETWORK = "It tried to use the internet, which is closed off."


class Round(QObject):
    """Emits action records for the card, `ask` when the user has to say, and `over` once at the end."""
    action = Signal(dict)
    ask = Signal(object)
    over = Signal(object)                    # create.Result, or None when nothing was done

    def __init__(self, undo, folder: str, files: list[create.File], ident: str, always: bool = False, read: str | None = None,
                 network: bool = False, entry: str | None = None) -> None:
        super().__init__()
        self.undo, self.folder, self.files, self.read, self.network, self.always = undo, folder, files, read, network, always
        self.entry = entry or create.main_file([f.name for f in files])
        self.stop_ = threading.Event()
        self.runs = bool(self.entry) and self.entry.endswith(".py")
        verb = "run" if self.runs else "show"
        names = ", ".join(f.name for f in files)
        title = (tr("Save {names} and {verb} {x}", names=names, verb=verb, x=self.entry if self.entry != names else 'it') if files else tr("{verb_capitalize} {entry} again", verb_capitalize=verb.capitalize(), entry=self.entry))
        detail = "\n\n".join(f"{f.name}\n{'─' * len(f.name)}\n{f.text.rstrip()}" for f in files)
        self.request = approve.Request(ident, "create", {}, "run", title + (" with internet access" if network else ""),
                                       f"In {approve.short(folder)}\n\n{detail}" if files else f"In {approve.short(folder)}",
                                       may_always=not network)
        if network:
            self.request.warning = "The program will be able to reach the internet and other devices on your network. It still can't see your other files."
        elif self.runs:
            self.request.warning = "It runs in a closed box: no internet, and only this folder."
        self.a = {"id": ident, "tool": "create", "kind": "change" if not self.runs else "run", "title": self.request.title,
                  "detail": self.request.detail, "asked": True, "folder": folder, "entry": self.entry}
        self.thread_ = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self.action.emit({**self.a, "state": "running" if self.always else "waiting"})
        if self.always:
            self.request.reply(approve.ALWAYS)
        else:
            self.ask.emit(self.request)
        self.thread_.start()

    def stop(self) -> None:
        self.stop_.set()

    def _say(self, state: str, **more) -> None:
        self.a.update(more)
        self.action.emit({**self.a, "state": state})

    def _run(self) -> None:
        r = None
        try:
            r = self._work()
        except Exception as e:                                # noqa: BLE001 - the window must never wait for ever
            self._say("failed", result=tr("It couldn't be done: {x}", x=e))
        try:
            self.over.emit(r)
        except RuntimeError:                                  # the window has gone
            pass

    def _work(self) -> create.Result | None:
        if self.request.wait(self.stop_) == approve.NO:
            self._say("stopped" if self.stop_.is_set() else "refused")
            return None
        self._say("running")
        os.makedirs(self.folder, exist_ok=True)
        rec = self.undo.before("run", self.folder)
        r = create.Result()
        try:
            create.write(self.folder, self.files)
            if self.runs:
                r = create.run(self.folder, self.entry, self.stop_, self.network, self.read)
        finally:
            done = self.undo.after(rec)
            if done:
                self.a["undo"], self.a["files"] = done["id"], [f["path"] for f in done["files"]]
        words = r.words() if self.runs else ""
        if r.wanted_network and not self.network:
            words += tr("\n{network} Choose “Run again” and allow it if you want that.", network=NETWORK)
        self.a["network"] = r.wanted_network and not self.network
        self._say("done" if r.ok else "stopped" if r.why == "stopped" else "failed", result=words)
        return r


class Making:
    """The window's side of Create: when to save and run, what to show, and when to ask the model to fix its code."""

    def start_making(self) -> None:
        self.round: Round | None = None
        self.round_at = 0                                     # the message the card is under
        self.trusted: set[int] = set()                        # chats where the user said "always", until the app closes
        self.checking: tuple | None = None

    def busy(self) -> bool:
        return bool(self.job or self.round)

    def workspace(self, chat: int | None = None) -> str:
        """This chat's own folder, made the first time something is saved."""
        chat = chat or self.chat
        c = self.db.chat(chat)
        if not c["workspace"]:
            c["workspace"] = create.new_folder((self.db.project(c["project"]) or {}).get("folder") or self.work_folder(), c["title"])
            self.db.set_chat(chat, workspace=c["workspace"])
        return c["workspace"]

    def project_folder(self) -> str | None:
        f = (self.here() or {}).get("folder")
        return f if f and os.path.isdir(f) and not approve.touchy(f) and os.path.realpath(f) not in ("/", os.path.realpath(os.path.expanduser("~"))) else None

    def making_words(self) -> str:
        words = create.ASK
        if self.project_folder():
            words += " A program can read the project's files in /project."
        c = self.db.chat(self.chat) if self.chat else None
        if c and c["workspace"] and os.path.isdir(c["workspace"]):
            names = sorted(create.listing(c["workspace"]))[:30]
            if names:
                words += " In the folder now: " + ", ".join(names) + "."
        return words

    def made(self, m) -> None:
        """An answer is finished: is there something in it to save and run?"""
        files, cut = create.files(m.text)
        if not files:
            return
        if cut or m.extra.get("cut"):
            self.note("The code isn't finished, so it wasn't run. Press Retry, or ask for something smaller.")
            return
        before = [x for x in self.path if x.role == "assistant" and x.id != m.id][-1:]
        if m.parent and self.db.message(m.parent).extra.get("auto") and before and create.files(before[0].text)[0] == files:
            self.note("Ultron gave the same code again, so it wasn't run again. Say what's wrong in your own words, or try a stronger model.")
            return
        self.make(m.id, files)

    def make(self, ident: int, files: list[create.File], entry: str | None = None, network: bool = False) -> None:
        if self.busy():
            self.note("Ultron is still working. Press Stop first.")
            return
        try:
            folder = self.workspace()
        except OSError as e:
            self.note(tr("A folder for this couldn't be made: {x}", x=e))
            return
        m = self.db.message(ident)
        n = sum(1 for a in m.extra.get("actions", []) if a.get("tool") == "create")
        self.round_at = ident
        self.round = r = Round(self.undo_, folder, files, f"create-{ident}-{n}", self.chat in self.trusted and not network,
                               self.project_folder(), network, entry)
        r.chat = self.chat
        r.action.connect(self._round_action)
        r.ask.connect(self._round_ask)
        r.over.connect(self._round_over)
        self.stick = True
        self._buttons()
        r.start()

    def run_code(self, code: str) -> None:
        view = self.sender()
        self.make(view.m.id, [create.File("main.py", code)])

    def make_again(self, ident: int, a: dict) -> None:
        self.make(ident, [], a.get("entry"), bool(a.get("network")))

    def _round_action(self, a: dict) -> None:
        r = self.round
        if r is None or self.sender() is not r:
            return
        m = self.db.message(self.round_at)
        acts = m.extra.setdefault("actions", [])
        at = next((i for i, x in enumerate(acts) if x["id"] == a["id"]), None)
        if at is None:
            acts.append(a)
        else:
            acts[at] = a
        self.db.update(m.id, extra=m.extra)
        v = self.views.get(m.id)
        if v:
            v.m.extra = m.extra
            v.action(a)
        if a["state"] == "running":
            self._status("running the code" if r.runs else "saving")
            if r.request.answer == approve.ALWAYS and r.request.may_always:
                self.trusted.add(r.chat)

    def _round_ask(self, req) -> None:
        self.show_question()
        QApplication.alert(self)
        self._status(tr("Ultron is asking for your permission"))
        self.announce(tr("Ultron is asking: {req_title}", req_title=req.title))

    def show_question(self) -> None:
        """Put the question on its card, also after the chat was closed and opened again."""
        r, v = self.round, self.views.get(self.round_at)
        if r and v and r.request.answer is None and not r.always:
            self.ask_on(v.action({**r.a, "state": "waiting"}), r.request)

    def _round_over(self, result) -> None:
        r = self.round
        if r is None or self.sender() is not r:
            return
        self.round = None
        self._status()
        self._buttons()
        if result is None or r.chat != self.chat:
            return
        self.announce(tr("It worked.") if result.ok else tr("The code didn't work."))
        if not r.runs:
            self.show_made(r, r.entry, "")
            self.checking = (r, self.round_at)
            QTimer.singleShot(1500, self._page_checked)
            return
        look = [n for end in (".png", ".svg", ".jpg", ".html", ".pdf", ".md", ".csv", ".txt") for n in result.made if n.lower().endswith(end)]
        if result.ok or look:
            self.show_made(r, look[0] if look else None, result.words())
        if not result.ok and result.why in ("", "time") and not result.wanted_network:
            self._fix(r, self.round_at, result.words())

    def show_made(self, r: Round, name: str | None, output: str) -> None:
        ident = self.round_at
        a = {"entry": r.entry}
        self.only("side")
        try:
            self.side_view.show_made(r.folder, name, output, lambda: self.make_again(ident, a))
        except OSError as e:
            self.note(str(e))

    def _page_checked(self) -> None:
        """A page that reports errors right after it opens goes back to be fixed, like a program that fails."""
        now, self.checking = self.checking, None
        if now and self.side_view.errors and now[0].chat == self.chat and self.side_view.folder == now[0].folder:
            self._fix(now[0], now[1], "\n".join(self.side_view.errors[:8]))

    def _fix(self, r: Round, ident: int, words: str) -> None:
        if self.busy() or not r.files or not self.path or self.path[-1].id != ident or not self.creating.isChecked():
            return                                            # the user has moved on, or only pressed Run
        tries = 0
        for m in reversed(self.path[:-1]):
            if m.role == "user":
                if not m.extra.get("auto"):
                    break
                tries += 1
        if tries >= create.FIXES:
            self.note(tr("Ultron tried {create_fixes} times to fix this and it still doesn't work. Say what you see, ask for something simpler, or try a stronger model.", create_fixes=create.FIXES))
            return
        q = self.db.add(self.chat, "user", create.fix(r.entry, words), ident, extra={"auto": tries + 1})
        self.answer(q.id)
