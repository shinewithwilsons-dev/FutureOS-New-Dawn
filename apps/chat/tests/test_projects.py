# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QInputDialog, QMessageBox

from future_chat import context, projects
from test_app import ANSWER, ask, qapp, shot, until, win                     # noqa: F401 - fixtures


@pytest.fixture
def home(win, tmp_path):                                                      # noqa: F811
    d = tmp_path / "House"
    d.mkdir()
    (d / "boiler.md").write_text("# Boiler\nServiced in March by Hughes Heating. The pressure should be 1.5 bar.\n")
    (d / "bills.csv").write_text("Month,Gas\nJan,120\nFeb,98\n")
    win.go_to(win.db.add_project("House"))
    win.db.set_project(win.project, instructions="Answer like a plumber.", memory="- The house was built in 1931.")
    win.know.add(win.project, str(d))
    win.reader.read(win.project)
    until(lambda: not win.reader.busy)
    return d


def last(w):
    return w.fake.asked[-1][0]


def test_chat_in_a_project(win, home):                                        # noqa: F811
    win.fake.script = lambda ctx, emit, stop, think: emit("text", "Set it to **1.5 bar** [1].")
    ask(win, "What pressure should the boiler be?")
    c = last(win)
    assert "Answer like a plumber" in c.system and "1931" in c.system and "1.5 bar" in c.sources
    assert win.db.chat(win.chat)["project"] == win.project
    m = win.db.message(win.path[-1].id)
    assert [s["file"] for s in m.extra["sources"]] == ["boiler.md"]
    v = win.views[m.id]
    assert "boiler.md" in v.given.text() and not v.sources.isVisible() and not v.keep.isHidden()
    v.given.click()
    assert v.sources.isVisible() and any("mentioned" in b.text() for b in v.sources.findChildren(type(v.given)))
    win.toggle_context()
    shot(win, "chat-project")
    boxes = {b.toolTip(): b for b in win.panel.findChildren(QCheckBox)}
    boxes["Project memory"].setChecked(False)
    until(lambda: win.off())
    win.box.setPlainText("Who serviced the boiler?")
    win.show_context()
    QApplication.processEvents()
    box = next(b for b in win.panel.findChildren(QCheckBox) if "boiler.md" in b.toolTip() and not b.isHidden())
    box.setChecked(False)
    until(lambda: win.left_out)
    win.send()
    until(lambda: not win.job)
    assert "1931" not in last(win).system and not last(win).sources and not win.left_out


def test_projects_keep_chats_apart(win, home):                                # noqa: F811
    p = win.project
    ask(win, "In the house")
    chat = win.chat
    win.go_to(None)
    ask(win, "Outside the boiler")
    assert not last(win).sources and "plumber" not in last(win).system
    names = lambda: [win.list.item(i).text() for i in range(win.list.count()) if win.list.item(i).data(Qt.UserRole)]
    assert len(names()) == 2
    win.go_to(p)
    assert names() == ["In the house"]
    win.move(chat, None)
    assert not names()


def test_the_project_window(win, home, tmp_path, monkeypatch):                # noqa: F811
    d = projects.ProjectDialog(win, win.db, win.know, win.reader, win.project)
    d.show()
    until(lambda: not win.reader.busy)
    assert "2 documents read" in d.docs.item(0).text()
    shot(d, "chat-project-window")
    f = tmp_path / "scan.pdf"
    f.write_bytes(b"nope")
    d.add([str(f)])
    until(lambda: not win.reader.busy)
    assert any("no text" in d.docs.item(i).text() for i in range(2))
    (tmp_path / ".ssh").mkdir()
    d.add([str(tmp_path / ".ssh")])
    assert d.docs.count() == 2 and "keys" in d.state.text()
    d.folder.setText("/nowhere/at/all")
    d.accept()
    assert d.isVisible() and "no folder" in d.state.text()
    d.folder.setText(str(home))
    d.name.setText("Home")
    d.accept()
    assert win.db.project(win.project)["name"] == "Home" and win.folder() == str(home)
    ask(win, "keep me")
    chat, p = win.chat, win.project
    d = projects.ProjectDialog(win, win.db, win.know, win.reader, p)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    d._delete()
    assert d.deleted and win.db.chat(chat)["project"] is None and not win.know.sources(p) and (home / "boiler.md").exists()


def test_remember(win, home, monkeypatch):                                    # noqa: F811
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *a: ("The tap drips", True))
    ask(win, "hello")
    win.act("remember", win.path[-1].id)
    assert win.db.project(win.project)["memory"].endswith("- The tap drips")


def test_a_long_file_is_given_in_parts(win, tmp_path):                        # noqa: F811
    f = tmp_path / "long.txt"
    f.write_text("\n".join(f"Line {i} of nothing much." for i in range(4000)) + "\nThe hint is marmalade.\n")
    win.attach([str(f)])
    ask(win, "What is the hint?")
    c = last(win)
    assert "marmalade" in c.sources and "Line 5 " not in context.body(c.turns[-1]) and c.used < c.room * 0.75
