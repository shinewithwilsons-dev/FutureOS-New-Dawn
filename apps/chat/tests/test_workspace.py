# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The Code workspace in the window."""
import os
import subprocess
import threading
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from future_chat import models
from future_chat import app as A
from future_chat import approve, coding, create, repo
from test_app import qapp, shot, until, win                   # noqa: F401 - fixtures
from test_code import g

boxed = pytest.mark.skipif(not create.available(), reason="no bubblewrap here")
CART = "class Cart:\n    def __init__(self):\n        self.items = []\n\n    def add(self, price):\n        self.items.append(price)\n\n    def total(self):\n        return sum(self.items) + 1\n\n\n\n\n\n\n\n\ndef show(cart):\n    return f'{cart.total()}'\n"


@pytest.fixture
def proj(win, tmp_path):
    (tmp_path / ".gitconfig").write_text("[user]\nname=Sam\nemail=sam@example.org\n[init]\ndefaultBranch=main\n")
    d = tmp_path / "shop"
    (d / "src").mkdir(parents=True)
    (d / "src/cart.py").write_text(CART)
    (d / "test_cart.py").write_text("import sys\nsys.path.insert(0, 'src')\nimport unittest\nfrom cart import Cart\n\n\nclass T(unittest.TestCase):\n    def test_total(self):\n"
                                    "        c = Cart()\n        c.add(1)\n        c.add(2)\n        self.assertEqual(c.total(), 3)\n")
    (d / "AGENTS.md").write_text("Prices are whole pence.")
    g(d, "init", "-q")
    g(d, "add", "-A")
    g(d, "commit", "-qm", "first")
    win.resize(1280, 800)
    return d


def looked(w):
    """Wait for the panel to have read the folder once more, from now."""
    n = w.property("looked") or 0
    w._look()
    until(lambda: (w.property("looked") or 0) > n and not w._looking)


def do(w, words, *calls, allow=True):
    """Ask, with an AI that uses these tools and then says Done."""
    said = []

    def script(_ctx, emit, stop, _think):
        for name, args in calls:
            said.append(w.fake.tools.call(name, args, emit, stop))
        emit("text", "Done.")
        emit("usage", {"in": 1000, "out": 50, "exact": True, "speed": 9, "cut": False})
    w.fake.script = script
    if words is not None:
        w.box.setPlainText(words)
        w.send()
    end = time.time() + 20
    while w.job and time.time() < end:
        A.QApplication.processEvents()
        if allow and w.job and w.job.pending:
            w._view().action(w._card_of(w.live, w.job.pending)).req.reply(approve.ONCE)
        time.sleep(0.005)
    assert not w.job
    return said


FIX = ("edit_file", {"path": "src/cart.py", "old": "sum(self.items) + 1", "new": "sum(self.items)"})
SHOW = ("edit_file", {"path": "src/cart.py", "old": "f'{cart.total()}'", "new": "f'£{cart.total() / 100:.2f}'"})


def test_open_rules_and_panel(win, proj, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(proj))
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[2]))
    win.open_code()
    p = win.code_view
    assert win.code.folder == str(proj) and p.isVisible() and win.mode.text().startswith("Ask before edits")
    assert not win.creating.isVisible() and not win.actions.isVisible()
    assert p.limits.isVisible() and "Qwen3 1.7B" in p.limits.text()
    win.models.append(models.Choice("qwen3:8b", "Qwen3 8B", acts=True, room=8192))
    win._choose("model", "qwen3:8b")
    assert not p.limits.isVisible()                           # a big enough one: no warning
    win._choose("model", "qwen3:1.7b")
    assert p.limits.isVisible()
    looked(win)
    assert "src/cart.py" in p.files.names and p.terminal._names == ["python3 -m unittest"] and not p.changes.changes
    assert "CPU" in p.pc.text() or "memory" in p.pc.text()
    do(win, "What is this?")
    ctx = win.fake.asked[-1][0]
    assert "Prices are whole pence." in ctx.system and f"the code in {proj}" in ctx.system
    assert {"edit_file", "run_command", "search_code"} <= set(win.fake.tools.all) and "undo" not in win.fake.tools.all
    assert "1,000 tokens read, 50 written" in p.facts.text()
    win.new_chat()                                            # an ordinary chat has none of it
    assert not win.code and p.isHidden() and win.creating.isVisible()
    assert not win.open_code("/etc") and "Choose the folder of one project" in told[0]
    win.open_chat(win.db.chats()[0]["id"])
    assert win.code and win.code.folder == str(proj) and not p.isHidden()
    assert win.set_["folders"] == [str(proj)]


def test_plan_approve_and_work(win, proj):
    win.open_code(str(proj))
    win.set_mode("plan")
    said = do(win, "Fix the total", ("make_plan", {"steps": ["1. Read the test", "Correct the sum", "Run the tests"]}), FIX)
    assert said[0][1] and not said[1][1] and (proj / "src/cart.py").read_text() == CART     # there is no way to edit while planning
    t = win.code_view.plan
    assert win.code_view.tabs.currentWidget() is t and t.list.count() == 3 and "Read the test" in t.list.item(0).text() and "1." not in t.list.item(0).text()
    shot(win, "code-plan")
    t.list.item(2).setText("○  Run the tests twice")
    t.list.setCurrentRow(0)
    t.remove()
    until(lambda: t.list.count() == 2)
    assert [s["text"] for s in win.code.plan] == ["Correct the sum", "Run the tests twice"]
    seen = []

    def script(ctx, emit, stop, _think):
        seen.append(ctx)
        call = lambda n, a: win.fake.tools.call(n, a, emit, stop)
        call("plan_step", {"number": 1, "state": "doing"})
        call(*FIX)
        call("plan_step", {"number": 1, "state": "done"})
        emit("text", "Step 1 is done.")
    win.fake.script = script
    win.box.setPlainText("half a thought")
    t.b_go.click()
    assert win.mode.text().startswith("Ask before") and win.code.agreed
    until(lambda: win.job.pending)
    v = win._view()
    card = v.cards[win.job.pending.id]
    assert "-        return sum(self.items) + 1" in win.job.pending.detail
    card.req.reply(approve.ONCE)
    until(lambda: not win.job)
    assert "1. [todo] Correct the sum" in seen[0].system and win.path[-2].text.startswith("I approve the plan") and win.box.toPlainText() == "half a thought"
    until(lambda: t.list.item(0).text().startswith("✓"))
    assert win.code_view.tabs.tabText(0) == "Plan 1/2" and t.b_go.text() == "Go on"
    again = coding.Session.load(win.db.chat(win.chat)["code"])
    assert again.agreed and again.plan[0]["state"] == "done"


def test_review_each_change_and_comment(win, proj):
    win.open_code(str(proj))
    win.set_mode("edits")
    do(win, "Fix both", FIX, SHOW, ("write_file", {"path": "notes.txt", "text": "one\ntwo\n"}))
    looked(win)
    t = win.code_view.changes
    assert [c.name for c in t.changes] == ["notes.txt", "src/cart.py"] and win.code_view.tabs.tabText(2) == "Changes 2"
    win.code_view.go(t)
    t.list.setCurrentRow(1)
    assert len(t.hunks) == 2 and len(t.hunks[0].sheets) == 2
    shot(win, "code-changes")
    a, b = t.hunks[0].sheets
    assert a.toPlainText().count("\n") == b.toPlainText().count("\n") and "+ 1" in a.toPlainText() and "+ 1" not in b.toPlainText()
    t.hunks[1].reject.emit()                                  # one is put back, the other stays
    looked(win)
    text = (proj / "src/cart.py").read_text()
    assert "sum(self.items)\n" in text and "£" not in text and len(t.hunks) == 1
    t.hunks[0].write.setText("Say why in a comment")
    t.hunks[0]._said()
    looked(win)
    assert t.said.isVisible() and "src/cart.py, line 9: Say why" in t.said_words.text()
    do_send = threading.Event()
    win.fake.script = lambda ctx, emit, stop, think: (do_send.set(), emit("text", "Yes."))
    t.send.emit()
    until(lambda: not win.job)
    assert do_send.is_set() and "Say why in a comment" in win.path[-2].text and "sum(self.items)" in win.path[-2].text and not win.code.comments
    looked(win)
    t.hunks[0].accept.emit()
    looked(win)
    assert [c.name for c in t.changes] == ["notes.txt"]       # kept, and still waiting
    t.accept.emit(None, None)
    looked(win)
    assert not t.changes and win.code.clean and (proj / "notes.txt").exists()
    (proj / "mine.txt").write_text("the user's own")          # isn't Ultron's to review
    looked(win)
    assert not t.changes


def test_rewind_files_and_chat(win, proj, monkeypatch):
    win.open_code(str(proj))
    win.set_mode("edits")
    do(win, "Fix the total", FIX)
    one = win.path[-1]
    do(win, "Now the price", SHOW, ("delete_file", {"path": "test_cart.py"}))
    two = win.path[-1]
    assert not (proj / "test_cart.py").exists() and not win.views[two.id].rewind.isHidden()
    win.rewind(two, "both")
    assert (proj / "test_cart.py").exists() and "£" not in (proj / "src/cart.py").read_text() and "+ 1" not in (proj / "src/cart.py").read_text()
    assert win.path[-1].id == one.id and win.box.toPlainText() == "Now the price"
    looked(win)
    assert not win.code_view.changes.b_back.isHidden()
    win.undo_rewind()
    assert not (proj / "test_cart.py").exists() and "£" in (proj / "src/cart.py").read_text()
    win.rewind(one, "files")
    assert (proj / "src/cart.py").read_text() == CART and (proj / "test_cart.py").exists() and win.path[-1].id == one.id
    assert g(proj, "status", "--porcelain") == "" and g(proj, "log", "--oneline").count("\n") == 0        # their own git never noticed


@boxed
def test_terminal(win, proj):
    win.open_code(str(proj))
    looked(win)
    t = win.code_view.terminal
    t.quick.itemAt(0).widget().click()
    until(lambda: not win.commands_ and "[" in t.out.toPlainText().split("▸")[-1], 20)
    said = t.out.toPlainText()
    assert "You ▸ python3 -m unittest" in said and "4 != 3" in said and "code 1" in said, said
    shot(win, "code-terminal")
    t.line.setText("sleep 30")
    t._go()
    until(lambda: t.busy)
    t._go()                                                   # the button says Stop
    until(lambda: not t.busy, 10)
    t.run.emit("printf 'a\\033[31mred\\033[0m'; echo new > made.txt")
    until(lambda: "ared" in t.out.toPlainText() and not win.commands_, 10)
    QTest.keyClick(t.line, Qt.Key_Up)
    assert t.line.text()
    looked(win)
    assert [c.name for c in win.code_view.changes.changes] == ["made.txt"]
    chat = win.chat
    win.new_chat()
    win.open_chat(chat)
    assert "You ▸ python3 -m unittest" in t.out.toPlainText()


def test_mentions(win, proj):
    win.open_code(str(proj))
    looked(win)
    win.activateWindow()
    win.box.setFocus()
    QTest.keyClicks(win.box, "Look at @car")
    m = win.mentions
    assert not m.isHidden() and [m.item(n).data(Qt.UserRole) for n in range(m.count())][:2] == ["src/cart.py", "test_cart.py"]
    assert any(m.item(n).data(Qt.UserRole) == "Cart" for n in range(m.count()))
    shot(win, "code-mention")
    QTest.keyClick(win.box, Qt.Key_Return)                    # takes the name, doesn't send
    assert win.box.toPlainText() == "Look at @src/cart.py " and m.isHidden() and not win.job
    QTest.keyClicks(win.box, "and @show() in @src/ or me@example.org")
    m.hide()
    do(win, win.box.toPlainText())
    files = win.path[-2].extra["files"]
    assert [f["name"] for f in files] == ["src/cart.py", "show() in src/cart.py", "src/"]
    assert files[0]["text"] == CART and files[1]["text"] == "def show(cart):\n    return f'{cart.total()}'" and files[2]["text"] == "src/cart.py"


def test_files_tab(win, proj):
    win.open_code(str(proj))
    looked(win)
    f = win.code_view.files
    tops = [f.tree.topLevelItem(n).text(0) for n in range(f.tree.topLevelItemCount())]
    assert tops == ["src/", "AGENTS.md", "test_cart.py"]
    f.filter.setText("cart.py")
    assert f.tree.topLevelItem(0).isExpanded()
    f._open(f.tree.topLevelItem(0).child(0))
    assert "class Cart" in f.text.toPlainText()
    win.code_view.go(f)
    shot(win, "code-files")
    f.mention.emit(f.now)
    assert win.box.toPlainText() == "@src/cart.py "


def test_git_tab(win, proj, tmp_path, monkeypatch):
    win.open_code(str(proj))
    win.set_mode("edits")
    do(win, "Fix", FIX, SHOW)
    looked(win)
    t = win.code_view.git
    assert t.b_branch.text() == "main ▾" and t.b_push.isHidden()
    win.code_view.go(t)
    t.list.item(0).setCheckState(Qt.Checked)
    until(lambda: win._git and win._git["status"] and win._git["status"][0]["staged"])
    shot(win, "code-git")
    t.words.setPlainText("Correct the total")
    t.b_commit.click()
    until(lambda: g(proj, "log", "-1", "--format=%s") == "Correct the total")
    until(lambda: not t.words.toPlainText())
    there = tmp_path / "there.git"
    subprocess.run(["git", "init", "-q", "--bare", str(there)], check=True)
    g(proj, "remote", "add", "origin", str(there))
    looked(win)
    assert not t.b_push.isHidden()
    asked = []
    answers = [QMessageBox.Cancel, QMessageBox.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append(a[2]) or answers.pop(0))
    t.b_push.click()
    assert str(there) in asked[0] and "main" in asked[0] and not g(there, "for-each-ref")
    t.b_push.click()
    until(lambda: "refs/heads/main" in g(there, "for-each-ref"))


def test_two_sessions_in_their_own_copies(win, proj, monkeypatch):
    win.open_code(str(proj))
    win.set_mode("edits")
    do(win, "One", FIX)
    g(proj, "commit", "-qam", "fixed")
    first = win.chat
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Show pounds", True))
    win.split_session(first)
    until(lambda: win.code and win.code.main)
    copy = win.code.folder
    assert copy != str(proj) and repo.branch(copy) == "ultron/show-pounds" and win.box.toPlainText() == "Show pounds"
    do(win, None if not win.box.toPlainText() else "Show pounds", SHOW)
    assert "£" in open(f"{copy}/src/cart.py").read() and "£" not in (proj / "src/cart.py").read_text()
    looked(win)
    win.code_view.go(win.code_view.git)
    assert not win.code_view.git.copy.isHidden()
    shot(win, "code-session")
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *a, **k: ("Show pounds", True))
    win.bring_back()
    until(lambda: "£" in (proj / "src/cart.py").read_text())
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    until(lambda: not win._looking)
    win.drop_copy()
    until(lambda: not os.path.exists(copy))


def test_internet_asks_and_is_kept(win, proj, monkeypatch):
    answers = [QMessageBox.Cancel, QMessageBox.Yes]
    monkeypatch.setattr(QMessageBox, "question", lambda *a: answers.pop(0))
    win.open_code(str(proj))
    c = win.code_view.terminal.internet
    c.setChecked(True)
    assert not win.code.net and not c.isChecked()
    c.setChecked(True)
    assert win.code.net and c.isChecked()
    do(win, "Hi")
    assert "with internet" in win.fake.tools.all["run_command"].title({"command": "ls"})
    c.setChecked(False)
    assert not coding.Session.load(win.db.chat(win.chat)["code"]).net


def test_a_folder_that_went_away(win, proj, tmp_path):
    win.open_code(str(proj))
    do(win, "Hi")
    chat = win.chat
    win.new_chat()
    until(lambda: not win._looking)
    proj.rename(tmp_path / "elsewhere")
    win.open_chat(chat)
    win._look()
    until(lambda: not win._looking)
    assert [m.text for m in win.path] == ["Hi", "Done."]
