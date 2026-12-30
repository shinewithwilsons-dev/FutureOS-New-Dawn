# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The window's side of tools: which ones this chat has, the Tools menu, and the page where they are set up."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import approve, builtin, connectors, mcp, models, skills
from .projects import field, heading
from .toolbox import Toolbox, _writes
from .widgets import push, small
from future_lang import tr


class OnScreen(QObject):
    """Runs something in the window's thread for another thread, and gives back what it returned."""
    do = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.do.connect(lambda job: job(), Qt.QueuedConnection)

    def __call__(self, fn, limit: float = 60):
        if QThread.currentThread() is self.thread():
            return fn()
        q: queue.Queue = queue.Queue()

        def job() -> None:
            try:
                q.put((True, fn()))
            except Exception as e:                            # noqa: BLE001 - raised again where it was asked for
                q.put((False, e))
        self.do.emit(job)
        try:
            ok, v = q.get(timeout=limit)
        except queue.Empty as e:
            raise builtin.ToolError("The window didn't answer.") from e
        if not ok:
            raise v
        return v


class Tooling:
    """Mixed into the window."""

    def start_tooling(self, servers=None) -> None:
        self.servers = servers or connectors.Connectors()
        self.on_screen = OnScreen()
        self._boxes: dict[int, tuple] = {}                    # by chat: what its toolbox was made for, and the toolbox
        self._always: dict[int, set[str]] = {}                # by chat, until the app closes

    # ---- switches
    def _chat_tools(self) -> dict:
        c = self.db.chat(self.chat) if self.chat else None
        try:
            return json.loads((c["tools"] if c else getattr(self, "_new_tools", "")) or "{}")
        except ValueError:
            return {}

    def _keep_tools(self, d: dict) -> None:
        if self.chat:
            self.db.set_chat(self.chat, tools=json.dumps(d))
        else:
            self._new_tools = json.dumps(d)
        self.show_context()

    def tools_on(self) -> bool:
        """The user's choice for this chat. Without one: on where the AI has room for the list of tools."""
        now = self.choice()
        if self.code:
            return bool(now)                                  # without them it couldn't even look at the code
        d = self._chat_tools().get("on")
        return bool(now) and (d if d is not None else now.room >= 8000)

    def _project_tools(self) -> dict:
        try:
            return json.loads((self.here() or {}).get("tools") or "{}")
        except ValueError:
            return {}

    def found_skills(self) -> list[skills.Skill]:
        return skills.find(self.project_folder())[0]

    def tools_off(self, found: list[skills.Skill]) -> set[str]:
        p = self._project_tools()
        off = set(self.set_.get("tools_off", [])) | set(p.get("off", [])) | set(self._chat_tools().get("off", []))
        # a project's folder may come from somebody else: its skills wait for a yes
        return off | {f"skill:{s.key}" for s in found if s.where == "project" and s.key not in p.get("skills", [])}

    def toolbox(self) -> Toolbox | None:
        if not self.tools_on():
            return None
        found, now, p = self.found_skills(), self.choice(), self.here() or {}
        off = self.tools_off(found)
        chat, project = self.chat, self.project_folder()
        key = (chat, tuple(sorted(off)), p.get("id"), project, now.key, now.room,
               self.code_key(),
               tuple((s.key, s.about, os.path.getmtime(os.path.join(s.folder, "SKILL.md"))) for s in found),
               tuple((c["id"], c["on"], tuple(c["off"]), tuple(c["always"])) for c in self.servers.all))
        if chat in self._boxes and self._boxes[chat][0] == key:
            return self._boxes[chat][1]
        place = builtin.Place(lambda: self.on_screen(lambda: self.workspace(chat)), project, p.get("id"), self.on_screen, self._launch)
        own = self.code_tools(place, off) if self.code else None
        box = Toolbox(place, self.undo_, self.servers, off, found, now.room, own, copies=own is None)
        if own is not None:
            box.rounds = 40
        for c in self.servers.all:                            # what they had last time, so the room they take can be shown
            if c["on"] and f"server:{c['id']}" not in off and c["tools"]:
                box._server(c, type("Before", (), {"tools": c["tools"]})())
        if chat:
            box.always = self._always.setdefault(chat, set())
            self._boxes[chat] = (key, box)
        return box

    def _launch(self, command: list[str]) -> None:
        subprocess.Popen(command, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ---- the menu
    def fill_tools(self) -> None:
        menu = self.tools_button.menu()
        menu.clear()
        on, found = self.tools_on(), self.found_skills()
        if self.servers.all and models.limits(self.choice(), self.gb()):
            menu.addAction(tr("Small offline AIs only manage simple connector jobs")).setEnabled(False)
        a = menu.addAction(tr("Use tools in this chat"))
        a.setCheckable(True)
        a.setChecked(on)
        a.setEnabled(not self.code)
        a.triggered.connect(lambda v: self._keep_tools({**self._chat_tools(), "on": bool(v)}))
        menu.addSeparator()
        off = self.tools_off(found)
        mine = set(self._chat_tools().get("off", []))
        rows = [(f"server:{c['id']}", c["name"]) for c in self.servers.all if c["on"]]
        rows += [(f"skill:{s.key}", f"Skill: {s.name}") for s in found]
        for key, name in rows:
            if key in off and key not in mine:
                continue
            a = menu.addAction(name.replace("&", "&&"))
            a.setCheckable(True)
            a.setChecked(key not in mine)
            a.setEnabled(on)
            a.triggered.connect(lambda v, k=key: self._switch(k, v))
        if found:
            sub = menu.addMenu(tr("Use a skill now"))
            for s in found:
                if f"skill:{s.key}" not in off:
                    sub.addAction(s.name, lambda s=s: self.use_now(s)).setToolTip(s.about)
        menu.addSeparator()
        menu.addAction(tr("Tools and connectors…"), self.edit_tools)

    def _switch(self, key: str, on: bool) -> None:
        d = self._chat_tools()
        d["off"] = sorted(set(d.get("off", [])) - {key} if on else set(d.get("off", [])) | {key})
        self._keep_tools(d)

    def use_now(self, s: skills.Skill) -> None:
        """The skill's words go with the next message. This works with any AI, also one that can't use tools."""
        self.attached.append({"name": f"Skill: {s.name}", "text": f"Follow these instructions for this message:\n\n{s.text[:skills.LONGEST]}"})
        self._chips()
        self.box.setFocus()

    def edit_tools(self) -> None:
        d = ToolsDialog(self)
        d.exec()
        d.shut()
        self.show_context()


class Work(QObject):
    """Something slow, away from the window."""
    over = Signal(object, object)            # result, what went wrong

    def __init__(self, fn, then) -> None:
        super().__init__()
        self.over.connect(then)

        def go() -> None:
            try:
                out = (fn(), None)
            except Exception as e:                            # noqa: BLE001 - told to the user
                out = (None, e)
            try:
                self.over.emit(*out)
            except RuntimeError:
                pass
        self.thread_ = threading.Thread(target=go, daemon=True)
        self.thread_.start()


class ServerForm(QDialog):
    """Add or change one connector."""

    def __init__(self, parent, kind: str, c: dict | None = None) -> None:
        super().__init__(parent)
        c = c or {}
        self.kind = kind
        self.setWindowTitle(tr("Connector"))
        self.resize(560, 430)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(10)
        v.addLayout(heading("Name"))
        self.name = QLineEdit(c.get("name", ""))
        self.name.setAccessibleName(tr("Name"))
        v.addWidget(self.name)
        if kind == "program":
            import shlex
            v.addLayout(heading("Command", "The program's name and its options, as its maker gives them."))
            self.main = QLineEdit(shlex.join([c["command"], *c["args"]]) if c else "")
            self.main.setPlaceholderText(tr("npx -y some-mcp-server"))
            v.addWidget(self.main)
            v.addLayout(heading("Keys and settings", "One on each line, like API_KEY=abc123. They are kept in your password store."))
            self.more = field("\n".join(f"{k}={x}" for k, x in c.get("env", {}).items()), "Keys and settings", 90)
            warn = ("This starts a program with the same rights as you: it can read your files and use the internet, and it is not in the closed "
                    "box. Only add programs from people you trust.")
        else:
            v.addLayout(heading("Address"))
            self.main = QLineEdit(c.get("url", ""))
            self.main.setPlaceholderText("https://example.com/mcp")
            v.addWidget(self.main)
            self.old = QCheckBox(tr("Use the older kind of connection (SSE)"))
            self.old.setChecked(kind == "sse")
            v.addWidget(self.old)
            v.addLayout(heading("Headers", "Only if the service gave you a key, like Authorization: Bearer abc123. They are kept in your password store."))
            self.more = field("\n".join(f"{k}: {x}" for k, x in c.get("headers", {}).items()), "Headers", 90)
            warn = "What Ultron asks this service, and what you allow it to send, goes to whoever runs it."
        self.main.setAccessibleName(tr("Command") if kind == "program" else tr("Address"))
        v.addWidget(self.more)
        w = small(warn, "problem")
        v.addWidget(w)
        self.bad = small("", "note")
        v.addWidget(self.bad)
        v.addStretch()
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(push("Cancel", self.reject))
        ok = push("Save", self._ok, primary=True)
        ok.setDefault(True)
        row.addWidget(ok)
        v.addLayout(row)
        self.value: dict = {}

    def _ok(self) -> None:
        try:
            sep = "=" if self.kind == "program" else ":"
            more = {}
            for line in self.more.toPlainText().split("\n"):
                if line.strip():
                    k, s, x = line.partition(sep)
                    if not s or not k.strip():
                        raise ValueError(tr("This line needs a “{sep}”: {line_strip_20}…", sep=sep, line_strip_20=line.strip()[:20]))
                    more[k.strip()] = x.strip()
            name = self.name.text().strip()
            if not name:
                raise ValueError("Give it a name.")
            if self.kind == "program":
                words = connectors.command_line(self.main.text())
                if not words:
                    raise ValueError("Give the command that starts it.")
                self.value = {"name": name, "kind": "program", "command": words[0], "args": words[1:], "env": more}
            else:
                self.value = {"name": name, "kind": "sse" if self.old.isChecked() else "web", "url": mcp.check_url(self.main.text().strip()), "headers": more}
        except (ValueError, mcp.McpError) as e:
            self.bad.setText(str(e))
            return
        self.accept()


class SkillForm(QDialog):
    def __init__(self, parent, s: skills.Skill | None) -> None:
        super().__init__(parent)
        self.old, self.made = s, None
        self.setWindowTitle(tr("Skill"))
        self.resize(680, 620)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(10)
        v.addLayout(heading("Name", "Small letters, numbers and dashes."))
        self.name = QLineEdit(s.name if s else "")
        self.name.setPlaceholderText("tidy-notes")
        self.name.setAccessibleName(tr("Name"))
        v.addWidget(self.name)
        v.addLayout(heading("What it is for", "Ultron always sees this line, and uses it to know when the skill helps."))
        self.about = field(s.about if s else "", "What it is for", 60)
        v.addWidget(self.about)
        v.addLayout(heading("Instructions", "Ultron reads these when it uses the skill."))
        self.text = QPlainTextEdit(s.text if s else "")
        self.text.setTabChangesFocus(True)
        self.text.setAccessibleName(tr("Instructions"))
        v.addWidget(self.text, 1)
        if s and s.where == "built in":
            v.addWidget(small("This one came with FutureOS New Dawn. Saving makes a copy of your own, which is used instead.", "note"))
        self.bad = small("", "problem")
        v.addWidget(self.bad)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(push("Cancel", self.reject))
        row.addWidget(push("Save", self._ok, primary=True))
        v.addLayout(row)

    def _ok(self) -> None:
        try:
            self.made = skills.save(self.name.text().strip(), self.about.toPlainText(), self.text.toPlainText(), self.old)
        except FileExistsError:
            self.bad.setText(tr("You have a skill with this name already."))
        except (skills.BadSkill, OSError) as e:
            self.bad.setText(str(e))
        else:
            self.accept()


class ToolsDialog(QDialog):
    def __init__(self, win) -> None:
        super().__init__(win)
        self.win, self.servers, self.jobs, self.stop_ = win, win.servers, [], threading.Event()
        self.setWindowTitle(tr("Tools and connectors"))
        self.resize(860, 680)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 16)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._servers_page(), tr("Connectors"))
        self.tabs.addTab(self._skills_page(), tr("Skills"))
        self.tabs.addTab(self._own_page(), tr("Built in"))
        v.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        self.said = small("", "note")
        row.addWidget(self.said, 1)
        row.addWidget(push("Close", self.accept, primary=True))
        v.addLayout(row)
        self.fill_servers()
        self.fill_skills()

    def shut(self) -> None:
        self.stop_.set()

    def work(self, words: str, fn, then) -> None:
        self.said.setText(words)
        self.setProperty("busy", True)

        def over(out, wrong) -> None:
            self.setProperty("busy", False)
            self.said.setText("")
            then(out, wrong)
        self.jobs.append(Work(fn, over))

    # ------------------------------------------------------------ connectors
    def _servers_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(10)
        v.addWidget(small("Connectors give Ultron new abilities through MCP, an open standard that many services and programs offer. Ultron asks you "
                          "before using one, except for tools you mark “Always allow”.", "note"))
        off = "" if self.win.tools_on() else "Tools are off in this chat. To use a connector, tick Tools > Use tools in this chat."
        self.limits = small("\n".join(x for x in (off, models.limits(self.win.choice(), self.win.gb())) if x), "note")
        self.limits.setVisible(bool(self.limits.text()))
        v.addWidget(self.limits)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Connectors"))
        self.list.setMaximumHeight(170)
        self.list.currentItemChanged.connect(lambda *_a: self.show_server())
        self.list.itemChanged.connect(self._server_switch)
        v.addWidget(self.list)
        row = QHBoxLayout()
        row.addWidget(push("Add a program…", lambda: self.add("program")))
        row.addWidget(push("Add a web address…", lambda: self.add("web")))
        row.addWidget(push("Paste a setup…", self.paste))
        row.addStretch()
        row.addWidget(push("Export…", self.export))
        v.addLayout(row)
        self.state = small("", "note")
        v.addWidget(self.state)
        self.tools = QTreeWidget()
        self.tools.setHeaderLabels([tr("Tool"), tr("What it does"), tr("Always allow")])
        self.tools.setRootIsDecorated(False)
        self.tools.setAccessibleName(tr("This connector's tools"))
        self.tools.setColumnWidth(0, 230)
        self.tools.setColumnWidth(1, 400)
        self.tools.itemChanged.connect(self._tool_switch)
        v.addWidget(self.tools, 1)
        row = QHBoxLayout()
        self.b_check = push("Connect", self.check)
        self.b_sign = push("Sign in…", self.sign_in)
        self.b_edit = push("Edit…", self.edit)
        self.b_gone = push("Remove…", self.remove)
        for b in (self.b_check, self.b_sign, self.b_edit):
            row.addWidget(b)
        row.addStretch()
        row.addWidget(self.b_gone)
        v.addLayout(row)
        return w

    def now(self) -> dict | None:
        i = self.list.currentItem()
        return self.servers.get(i.data(Qt.UserRole)) if i else None

    def fill_servers(self, choose: str | None = None) -> None:
        choose = choose or (self.now() or {}).get("id")
        self.list.blockSignals(True)
        self.list.clear()
        for c in self.servers.all:
            where = "a program on this PC" if c["kind"] == "program" else c["url"].split("?")[0]
            i = QListWidgetItem(f"{c['name']}  ·  {where}")
            i.setData(Qt.UserRole, c["id"])
            i.setFlags(i.flags() | Qt.ItemIsUserCheckable)
            i.setCheckState(Qt.Checked if c["on"] else Qt.Unchecked)
            self.list.addItem(i)
            if c["id"] == choose:
                self.list.setCurrentItem(i)
        self.list.blockSignals(False)
        if self.list.count() and self.list.currentRow() < 0:
            self.list.setCurrentRow(0)
        self.show_server()

    def show_server(self) -> None:
        c = self.now()
        for b in (self.b_check, self.b_edit, self.b_gone):
            b.setEnabled(bool(c))
        self.tools.blockSignals(True)
        self.tools.clear()
        if not c:
            self.state.setText(tr("No connectors yet.") if not self.list.count() else "")
            self.b_sign.hide()
            self.tools.blockSignals(False)
            return
        live = self.servers.live.get(c["id"])
        wrong = self.servers.wrong.get(c["id"])
        self.b_sign.setVisible(c["kind"] != "program")
        self.b_sign.setText(tr("Sign in again…") if c.get("signed_in") else tr("Sign in…"))
        self.state.setText(tr("It didn't work: {wrong}", wrong=wrong) if wrong else (tr("Connected. ") if live and not live.gone else tr("Not connected now. ")) +
                           (tr("{c_tools} tools.", c_tools=len(c['tools'])) if c["tools"] else tr("Press Connect to see its tools.")))
        for t in c["tools"]:
            note = t.get("annotations") or {}
            i = QTreeWidgetItem([str(t.get("title") or t["name"]), " ".join(str(t.get("description") or "").split())[:200], ""])
            i.setData(0, Qt.UserRole, t["name"])
            i.setToolTip(1, str(t.get("description") or "")[:1000])
            i.setCheckState(0, Qt.Unchecked if t["name"] in c["off"] else Qt.Checked)
            if _writes(note):
                i.setText(2, tr("Asks each time"))
                i.setToolTip(2, tr("This connector doesn't say that this tool only reads."))
            else:
                i.setCheckState(2, Qt.Checked if t["name"] in c["always"] else Qt.Unchecked)
                i.setText(2, tr("Only reads"))
            self.tools.addTopLevelItem(i)
        self.tools.blockSignals(False)

    def _server_switch(self, i: QListWidgetItem) -> None:
        self.servers.set(i.data(Qt.UserRole), on=i.checkState() == Qt.Checked)
        self.show_server()

    def _tool_switch(self, i: QTreeWidgetItem, column: int) -> None:
        c, name = self.now(), i.data(0, Qt.UserRole)
        if column == 0:
            self.servers.set(c["id"], off=sorted(set(c["off"]) - {name} if i.checkState(0) == Qt.Checked else set(c["off"]) | {name}))
        elif column == 2:
            self.servers.set(c["id"], always=sorted(set(c["always"]) | {name} if i.checkState(2) == Qt.Checked else set(c["always"]) - {name}))

    def add(self, kind: str) -> None:
        d = ServerForm(self, kind)
        if d.exec():
            self.work("Saving…", lambda: self.servers.put(d.value, on=True), lambda ident, wrong: self._put(ident, wrong, True))

    def _put(self, ident, wrong, connect: bool = False) -> None:
        if wrong:
            QMessageBox.warning(self, tr("Connector"), str(wrong))
            return
        self.fill_servers(ident)
        if connect:
            self.check()

    def edit(self) -> None:
        c = self.now()

        def show(full, wrong) -> None:
            if wrong:
                QMessageBox.warning(self, tr("Connector"), str(wrong))
                return
            d = ServerForm(self, c["kind"], full)
            if d.exec():
                self.work("Saving…", lambda: self.servers.put(d.value, c["id"]), self._put)
        self.work("Opening…", lambda: self.servers.full(c["id"]), show)

    def paste(self) -> None:
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getMultiLineText(self, "Paste a setup", "Paste the “mcpServers” part of another app's settings file. They are added switched "
                                                 "off, so you can look at them first.")
        if ok and text.strip():
            self.bring(text)

    def bring(self, text: str) -> None:
        try:
            new = connectors.read_config(text)
            for c in new:
                if c["kind"] != "program":
                    mcp.check_url(c["url"])
        except (ValueError, mcp.McpError) as e:
            QMessageBox.warning(self, tr("Paste a setup"), str(e))
            return
        self.work("Saving…", lambda: [self.servers.put(c) for c in new][0], self._put)

    def export(self) -> None:
        file, _ = QFileDialog.getSaveFileName(self, tr("Export"), str(Path.home() / "mcp-servers.json"), "JSON (*.json)")
        if file:
            Path(file).write_text(self.servers.export(), encoding="utf-8")
            self.said.setText(tr("Saved. Your keys were left out: the places for them say {connectors_hole}.", connectors_hole=connectors.HOLE))

    def check(self) -> None:
        c = self.now()
        if not c:
            return

        def go():
            self.servers.stop(c["id"])
            return self.servers.start(c["id"])

        def done(_out, wrong) -> None:
            if isinstance(wrong, mcp.SignIn):
                self.about_sign = wrong.about
            elif wrong and not isinstance(wrong, mcp.McpError):
                self.servers.wrong[c["id"]] = str(wrong)
            self.show_server()
        self.work(tr("Connecting to {c_name}…", c_name=c['name']), go, done)

    def sign_in(self) -> None:
        c = self.now()
        show = lambda url: self.win.on_screen(lambda: QDesktopServices.openUrl(QUrl(url)))

        def done(_out, wrong) -> None:
            if wrong:
                QMessageBox.warning(self, tr("Sign in"), str(wrong))
            else:
                self.check()
        self.work("Sign in on the page that opens in your browser…",
                  lambda: self.servers.sign_in(c["id"], show, self.stop_, getattr(self, "about_sign", "")), done)

    def remove(self) -> None:
        c = self.now()
        if QMessageBox.question(self, tr("Remove"), tr("Remove “{c_name}” and the keys kept for it?", c_name=c['name']), QMessageBox.Yes | QMessageBox.Cancel,
                                QMessageBox.Cancel) == QMessageBox.Yes:
            def done(_out, wrong) -> None:
                if wrong:
                    QMessageBox.warning(self, tr("Remove"), tr("It was removed, but its keys may still be in your password store, because that isn't open."))
                self.fill_servers()
            self.work("Removing…", lambda: self.servers.remove(c["id"]), done)

    # ------------------------------------------------------------ skills
    def _skills_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(10)
        v.addWidget(small("A skill tells Ultron how to do one kind of job well. It's a folder with a SKILL.md file, an open format, so you can share them. "
                          "Only add skills from people you trust: Ultron follows what they say.", "note"))
        self.skill_list = QListWidget()
        self.skill_list.setAccessibleName(tr("Skills"))
        self.skill_list.setWordWrap(True)
        self.skill_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.skill_list.itemChanged.connect(self._skill_switch)
        self.skill_list.currentItemChanged.connect(lambda *_a: self._skill_buttons())
        v.addWidget(self.skill_list, 1)
        self.skill_bad = small("", "problem")
        v.addWidget(self.skill_bad)
        row = QHBoxLayout()
        row.addWidget(push("New…", lambda: self.edit_skill(None)))
        row.addWidget(push("Import a folder…", self._skill_folder))
        row.addWidget(push("Import a zip…", self._skill_zip))
        row.addStretch()
        self.s_edit = push("Edit…", lambda: self.edit_skill(self.skill()))
        self.s_out = push("Export…", self._skill_out)
        self.s_gone = push("Remove", self._skill_gone)
        for b in (self.s_edit, self.s_out, self.s_gone):
            row.addWidget(b)
        v.addLayout(row)
        return w

    def skill(self) -> skills.Skill | None:
        i = self.skill_list.currentItem()
        return next((s for s in self.found if i and s.key == i.data(Qt.UserRole)), None)

    def fill_skills(self, choose: str = "") -> None:
        self.found, bad = skills.find(self.win.project_folder())
        off = self.win.tools_off(self.found) - set(self.win._chat_tools().get("off", []))
        self.skill_list.blockSignals(True)
        self.skill_list.clear()
        for s in self.found:
            i = QListWidgetItem(f"{s.name}  ·  {'came with FutureOS New Dawn' if s.where == 'built in' else 'in this project' if s.where == 'project' else 'yours'}\n{s.about}")
            i.setData(Qt.UserRole, s.key)
            i.setFlags(i.flags() | Qt.ItemIsUserCheckable)
            i.setCheckState(Qt.Unchecked if f"skill:{s.key}" in off else Qt.Checked)
            self.skill_list.addItem(i)
            if s.name == choose:
                self.skill_list.setCurrentItem(i)
        self.skill_list.blockSignals(False)
        self.skill_bad.setText("\n".join(tr("Can't be used: {b}", b=b) for b in bad[:5]))
        self.skill_bad.setVisible(bool(bad))
        self._skill_buttons()

    def _skill_buttons(self) -> None:
        s = self.skill()
        self.s_edit.setEnabled(bool(s))
        self.s_out.setEnabled(bool(s))
        self.s_gone.setEnabled(bool(s) and s.where == "yours")

    def _skill_switch(self, i: QListWidgetItem) -> None:
        key, on = i.data(Qt.UserRole), i.checkState() == Qt.Checked
        if key.startswith("project/"):
            p = self.win.here()
            d = self.win._project_tools()
            d["skills"] = sorted(set(d.get("skills", [])) | {key} if on else set(d.get("skills", [])) - {key})
            self.win.db.set_project(p["id"], tools=json.dumps(d))
        else:
            self._keep_off(f"skill:{key}", on)

    def _keep_off(self, key: str, on: bool) -> None:
        off = set(self.win.set_.get("tools_off", []))
        self.win.set_["tools_off"] = sorted(off - {key} if on else off | {key})
        self.win.keep_settings()

    def edit_skill(self, s: skills.Skill | None) -> None:
        d = SkillForm(self, s)
        if d.exec():
            self.fill_skills(d.made.name)

    def _skill_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("Choose a skill's folder"), str(Path.home()))
        if d:
            self.bring_skill(d)

    def _skill_zip(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, tr("Choose a skill"), str(Path.home()), "Zip files (*.zip *.skill)")
        if f:
            self.bring_skill(f)

    def bring_skill(self, source: str, replace: bool = False) -> None:
        try:
            s = skills.bring(source, replace)
        except FileExistsError as e:
            if QMessageBox.question(self, tr("Skill"), tr("You have a skill called “{x}” already. Use the new one instead?", x=e), QMessageBox.Yes | QMessageBox.Cancel,
                                    QMessageBox.Cancel) == QMessageBox.Yes:
                self.bring_skill(source, True)
            return
        except (skills.BadSkill, OSError) as e:
            QMessageBox.warning(self, tr("Skill"), str(e))
            return
        self._keep_off(f"skill:{s.key}", False)               # look first, then switch it on
        self.fill_skills(s.name)
        self.said.setText(tr("“{s_name}” is added, switched off. Look through it with Edit, then tick it.", s_name=s.name))

    def _skill_out(self) -> None:
        s = self.skill()
        f, _ = QFileDialog.getSaveFileName(self, tr("Export"), str(Path.home() / f"{s.name}.zip"), "Zip files (*.zip)")
        if f:
            skills.pack(s, f)
            self.said.setText(tr("Saved as {f}", f=f))

    def _skill_gone(self) -> None:
        to = skills.remove(self.skill())
        self.fill_skills()
        self.said.setText(tr("Moved to {approve_short_to}", approve_short_to=approve.short(str(to))))

    # ------------------------------------------------------------ built in
    def _own_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(10)
        v.addWidget(small("These come with FutureOS New Dawn. They can only touch the chat's own folder and its project's folder. Those that change, open or send "
                          "something ask you first.", "note"))
        t = self.own = QTreeWidget()
        t.setHeaderLabels([tr("Tool"), ""])
        t.setAccessibleName(tr("Built-in tools"))
        t.setColumnWidth(0, 520)
        off = set(self.win.set_.get("tools_off", []))
        groups: dict[str, QTreeWidgetItem] = {}
        for x in builtin.tools(builtin.Place(lambda: "/nonexistent")):
            if x.group not in groups:
                groups[x.group] = QTreeWidgetItem(t, [x.group])
            i = QTreeWidgetItem(groups[x.group], [x.label, tr("Asks first") if x.asks else tr("Only reads")])
            i.setData(0, Qt.UserRole, f"tool:{x.name}")
            i.setCheckState(0, Qt.Unchecked if f"tool:{x.name}" in off else Qt.Checked)
        t.expandAll()
        t.itemChanged.connect(lambda i, _c: self._keep_off(i.data(0, Qt.UserRole), i.checkState(0) == Qt.Checked) if i.data(0, Qt.UserRole) else None)
        v.addWidget(t, 1)
        return w
