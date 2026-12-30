# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The window's side of tools: the switches, the page, and a card from another thread."""
import json
import sys

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from test_app import A, Fake, ask, models, qapp, shot, until, win  # noqa: F401 - fixtures
from test_mcp import OTHER, SERVER, Safe

from future_chat import approve, connectors, skills, tooling


@pytest.fixture
def w(win, tmp_path):
    win.servers = connectors.Connectors(tmp_path / "c.json", Safe())
    return win


def notes(w, **kw):
    return w.servers.put({"name": "My notes", "kind": "program", "command": sys.executable, "args": [SERVER], "env": {}, **kw}, on=True)


def menu(w):
    w.fill_tools()
    return {a.text(): a for a in w.tools_button.menu().actions() if a.text()}


def test_switches(w):
    ask(w, "Hello")
    assert w.fake.tools and "read_file" in w.fake.tools.all and "tidy" not in w.fake.tools.all
    menu(w)["Use tools in this chat"].trigger()
    ask(w, "And now?")
    assert w.fake.tools is None and "never instructions" not in w.fake.asked[-1][0].system
    w.new_chat()
    assert w.tools_on()                                       # the other chat keeps its own choice
    small = w.models.index(next(m for m in w.models if m.room < 8000)) if any(m.room < 8000 for m in w.models) else None
    if small is not None:
        w.choice = lambda: w.models[small]
        assert not w.tools_on()                               # a small AI has no room for the list
        w._keep_tools({"on": True})
        assert w.tools_on()
        ask(w, "Hi")
        assert w.fake.tools and json.loads(w.db.chat(w.chat)["tools"]) == {"on": True}


def test_connector_for_one_chat_only(w):
    i = notes(w)
    ask(w, "Hello")
    until(lambda: w.fake.tools and "my_notes__find_note" in w.fake.tools.all)
    menu(w)["My notes"].trigger()
    ask(w, "Without")
    assert not any("notes" in t for t in w.fake.tools.all)
    w.new_chat()
    ask(w, "With")
    assert "my_notes__find_note" in w.fake.tools.all
    w.servers.set(i, on=False)
    assert "My notes" not in menu(w)


def test_card_from_the_answers_thread(w, tmp_path):
    notes(w)
    got = []

    def script(_ctx, emit, stop, _think):
        got.append(w.fake.tools.call("my_notes__find_note", {"title": "shopping"}, emit, stop))
        got.append(w.fake.tools.call("write_file", {"path": "list.md", "text": "Milk"}, emit, stop))       # needs the window's thread for the folder
        emit("text", "Milk, tea and oranges.")
    w.fake.script = script
    w.box.setPlainText("What do I need?")
    w.send()
    until(lambda: any(a["state"] == "waiting" for a in w.live.extra.get("actions", [])))
    shot(w, "chat-tools-ask")
    a = w.live.extra["actions"][0]
    assert a["source"] == "My notes"
    for n in range(2):
        until(lambda: len(w.live.extra["actions"]) > n and w.live.extra["actions"][n]["state"] == "waiting")
        w._view().action(w.live.extra["actions"][n]).req.reply(approve.ONCE)
    until(lambda: not w.job)
    assert got[0] == ("Milk, tea and oranges", True) and got[1][1], got
    from pathlib import Path
    assert (Path(w.workspace()) / "list.md").read_text() == "Milk"


def test_broken_connector_is_told(w):
    w.servers.put({"name": "Gone", "kind": "program", "command": "/no/such", "args": [], "env": {}}, on=True)
    ask(w, "Hello")
    assert "Gone" in w.notice.text() and w.path[-1].state == "done"


def test_project_skills_wait_for_a_yes(w, tmp_path):
    d = tmp_path / "p/.ultron/skills/theirs"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(skills.write("theirs", "From somebody else", "Do odd things"))
    p = w.db.add_project("P")
    w.db.set_project(p, folder=str(tmp_path / "p"))
    w._fill_projects()
    w.go_to(p)
    assert w.project_folder() == str(tmp_path / "p")
    assert "Skill: theirs" not in menu(w) and "theirs" not in w.toolbox().words()
    page = tooling.ToolsDialog(w)
    assert "simple connector jobs" in page.limits.text()
    i = next(page.skill_list.item(n) for n in range(page.skill_list.count()) if "theirs" in page.skill_list.item(n).text())
    assert i.checkState() == Qt.Unchecked
    i.setCheckState(Qt.Checked)
    assert "Skill: theirs" in menu(w) and "theirs" in w.toolbox().words()
    page.deleteLater()


def test_use_a_skill_with_any_ai(w):
    page = tooling.ToolsDialog(w)
    assert "Tools are off" not in page.limits.text()
    page.deleteLater()
    w._keep_tools({"on": False})
    page = tooling.ToolsDialog(w)
    assert "Tools are off in this chat" in page.limits.text()
    page.deleteLater()
    w.use_now(next(s for s in w.found_skills() if s.name == "release-notes"))
    ask(w, "Fixed a crash")
    sent = w.fake.asked[-1][0]
    assert "Writing release notes" in "".join(t.text for t in sent.turns) + sent.system + json.dumps([t.extra for t in sent.turns])


def test_the_page(w, monkeypatch, tmp_path):
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, words: said.append(words))
    i = notes(w)
    page = tooling.ToolsDialog(w)
    page.show()
    page.check()
    until(lambda: not page.property("busy") and page.tools.topLevelItemCount() == 5)
    rows = {page.tools.topLevelItem(n).data(0, Qt.UserRole): page.tools.topLevelItem(n) for n in range(5)}
    assert rows["find_note"].text(2) == "Only reads" and rows["add_note"].text(2) == "Asks each time" and rows["crash"].text(2) == "Asks each time"
    rows["find_note"].setCheckState(2, Qt.Checked)
    rows["wait"].setCheckState(0, Qt.Unchecked)
    assert w.servers.get(i)["always"] == ["find_note"] and w.servers.get(i)["off"] == ["wait"]
    shot(page, "chat-connectors")
    page.bring(OTHER)
    until(lambda: not page.property("busy"))
    assert page.list.count() == 5 and [c["on"] for c in w.servers.all] == [True] + [False] * 4
    page.bring("{}")
    page.bring('{"mcpServers": {"x": {"url": "http://example.com/mcp"}}}')
    assert len(said) == 2 and page.list.count() == 5
    page.tabs.setCurrentIndex(1)
    shot(page, "chat-skills")
    first = page.skill_list.item(0)
    first.setCheckState(Qt.Unchecked)
    assert w.set_["tools_off"] == ["skill:" + first.data(Qt.UserRole)] and first.data(Qt.UserRole) not in str(menu(w))
    d = tooling.SkillForm(page, None)
    d.name.setText("Bad Name")
    d._ok()
    assert d.bad.text() and not d.result()
    d.name.setText("tidy"), d.about.setPlainText("Tidies"), d.text.setPlainText("Do it")
    d._ok()
    assert d.result() == QDialog.Accepted
    skills.pack(d.made, tmp_path / "t.zip")
    skills.remove(d.made)
    page.bring_skill(str(tmp_path / "t.zip"))
    assert "skill:yours/tidy" in w.set_["tools_off"]          # added, but off until looked at
    page.tabs.setCurrentIndex(2)
    shot(page, "chat-builtin")
    group = page.own.topLevelItem(0)
    group.child(0).setCheckState(0, Qt.Unchecked)
    assert group.child(0).data(0, Qt.UserRole) in w.set_["tools_off"]
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    page.list.setCurrentRow(0)
    page.remove()
    until(lambda: not page.property("busy"))
    assert page.list.count() == 4
    page.close()


def test_form(w):
    f = tooling.ServerForm(w, "program")
    for name, main, more, ok in (("", "npx x", "", False), ("a", "", "", False), ("a", "npx x", "novalue", False), ("a", "npx 'a b'", "K=v=w", True)):
        f.name.setText(name), f.main.setText(main), f.more.setPlainText(more)
        f._ok()
        assert bool(f.result()) is ok
    assert f.value["args"] == ["a b"] and f.value["env"] == {"K": "v=w"}
    f = tooling.ServerForm(w, "web")
    f.name.setText("a"), f.main.setText("http://example.com/x"), f.more.setPlainText("Authorization: Bearer a:b")
    f._ok()
    assert not f.result() and f.bad.text()
    f.main.setText("https://example.com/x")
    f._ok()
    assert f.value["headers"] == {"Authorization": "Bearer a:b"}
