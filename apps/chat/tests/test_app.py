# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import os
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from future_chat import app as A
from future_chat import approve, context, engine, models, store, undo

ANSWER = """## Three ways to do it

Use a **list** when order matters, and a *set* when it doesn't. Read more at https://docs.python.org.

| Kind | Keeps order | Finds `x` quickly |
|---|:--:|--:|
| list | yes | no |
| set | no | yes |

```python
def unique(items):
    # keep the first of each
    seen = set()
    return [x for x in items if not (x in seen or seen.add(x))]
```

1. Try the short one first
2. Measure it with $n = 10^6$ items"""


class Fake:
    """An engine that answers what the test tells it to."""

    def __init__(self):
        self.asked, self.heard_, self.script, self.closed = [], [], None, 0

    def ask(self, ctx, emit, stop, think=False, images=(), tools=None):
        self.asked.append((ctx, think, images))
        self.tools = tools
        (self.script or self.usual)(ctx, emit, stop, think)

    def usual(self, ctx, emit, stop, think):
        if think:
            emit("think", "First I compare them.\nThen I choose.")
        for i in range(0, len(ANSWER), 40):
            emit("text", ANSWER[i:i + 40])
        emit("usage", {"in": 210, "out": 150, "exact": True, "speed": 11.5, "cut": False})

    def heard(self, i):
        self.heard_.append(i)

    def close(self):
        self.closed += 1


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    if A.theme:
        A.theme.apply_app(app)
    return app


@pytest.fixture
def win(qapp, tmp_path, monkeypatch):
    for k in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(k, str(tmp_path))
    fake = Fake()
    w = A.Window(choices=lambda: [models.Choice("qwen3:1.7b", "Qwen3 1.7B", acts=True, room=8192), models.Choice("qwen3:0.6b", "Qwen3 0.6B")],
                 make_engine=lambda *a: fake)
    w.fake = fake
    monkeypatch.setattr(w, "sees", lambda: False)
    w.show()
    until(lambda: w.models)
    yield w
    w.leave()
    w.deleteLater()


def until(fn, limit=6):
    end = time.time() + limit
    while time.time() < end:
        QApplication.processEvents()
        if fn():
            return
        time.sleep(0.01)
    raise AssertionError("it never happened")


def ask(w, text):
    w.box.setPlainText(text)
    QTest.keyClick(w.box, Qt.Key_Return)
    until(lambda: not w.job)


def buttons(view):
    return {b.text(): b for b in view.row.findChildren(A.QToolButton) if not b.isHidden()}


def test_ask_retry_edit_and_versions(win):
    ask(win, "How do I remove duplicates?")
    assert [m.role for m in win.path] == ["user", "assistant"] and win.db.chats()[0]["title"] == "How do I remove duplicates?"
    a = win.db.message(win.path[1].id)
    assert a.text == ANSWER and a.state == "done" and a.tokens_out == 150 and win.fake.heard_ == [a.id]
    assert "11.5 tokens a second" in win.status.text() and "nothing leaves this PC" in win.status.text()
    buttons(win.views[a.id])["Retry"].click()
    until(lambda: not win.job)
    second = win.path[1].id
    assert second != a.id and win.db.versions(second) == [a.id, second]
    win.look_at(a.id)
    assert win.path[1].id == a.id
    q = win.path[0].id
    win.edited(q, "And in Rust?")
    until(lambda: not win.job)
    assert win.path[0].text == "And in Rust?" and len(win.db.versions(win.path[0].id)) == 2
    win.look_at(q)
    assert win.path[0].id == q and win.path[1].id == second


def test_shift_enter_and_empty(win):
    win.box.setFocus()
    QTest.keyClick(win.box, Qt.Key_Return)
    assert not win.path
    QTest.keyClicks(win.box, "a")
    QTest.keyClick(win.box, Qt.Key_Return, Qt.ShiftModifier)
    QTest.keyClicks(win.box, "b")
    assert win.box.toPlainText() == "a\nb"


def test_thinking_only_when_the_model_gives_it(win):
    ask(win, "one")
    assert win.views[win.path[1].id].think.isHidden()
    win.thinking.setChecked(True)
    ask(win, "two")
    v = win.views[win.path[-1].id]
    assert win.fake.asked[-1][1] and not v.think.isHidden() and v.thoughts.isHidden()
    v.think.click()
    assert "First I compare" in v.thoughts.text() and not v.thoughts.isHidden()


def test_stop_continue_and_failure(win):
    def slow(ctx, emit, stop, think):
        emit("text", "Half an ans")
        stop.wait(5)
        raise engine.Stopped("Stopped.")
    win.fake.script = slow
    win.box.setPlainText("go")
    win.send()
    until(lambda: win.live and win.live.text)
    assert win.go.text() == "Stop"
    win.box.setPlainText("too soon")
    win.send()
    assert "still working" in win.notice.text()
    win.go.click()
    until(lambda: not win.job)
    m = win.db.message(win.path[-1].id)
    assert m.state == "stopped" and m.text == "Half an ans" and "Continue" in buttons(win.views[m.id]) and not win.fake.heard_

    def broken(ctx, emit, stop, think):
        raise engine.EngineError("The offline AI isn't running.")
    win.fake.script = broken
    win.act("continue", m.id)
    until(lambda: not win.job)
    assert win.views[win.path[-1].id].problem.text() == "The offline AI isn't running."
    win.fake.script = lambda *a: 1 / 0
    win.act("retry", win.path[-1].id)
    until(lambda: not win.job)
    assert "went wrong" in win.views[win.path[-1].id].problem.text()


@pytest.mark.parametrize("name,answer", [("Allow once", "once"), ("Always for this chat", "always"), ("Deny", "no")])
def test_the_card(win, tmp_path, name, answer):
    got, f = [], tmp_path / "Documents" / "Ultron Chat" / "list.txt"
    f.parent.mkdir(parents=True)
    f.write_text("mine")

    def script(ctx, emit, stop, think):
        r = approve.Rules(str(f.parent)).describe("1", "write", {"path": str(f), "content": "eggs\nmilk"})
        a = {"id": "1", "kind": r.kind, "title": r.title, "detail": r.detail, "asked": True}
        emit("action", {**a, "state": "waiting"})
        emit("ask", r)
        got.append(r.wait(stop))
        if got[0] == approve.NO:
            emit("action", {**a, "state": "refused"})
            emit("text", "All right, I left it alone.")
            return
        rec = win.undo_.before("change", str(f))
        f.write_text("eggs\nmilk")
        rec = win.undo_.after(rec)
        emit("action", {**a, "state": "done", "undo": rec["id"], "files": [str(f)]})
        emit("text", "Saved.")
    win.fake.script = script
    win.box.setPlainText("save my list")
    win.send()
    until(lambda: win._view() and any(c.req for c in win._view().cards.values()))
    card = next(iter(win._view().cards.values()))
    shot(win, "chat-asking")
    shown = {b.text(): b for b in card.findChildren(A.QWidget) if hasattr(b, "text") and hasattr(b, "click") and not b.isHidden()}
    assert {"Allow once", "Always for this chat", "Deny"} <= set(shown) and "Undo" not in shown
    assert win.focusWidget() is None or win.focusWidget().text() == "Deny" if hasattr(win.focusWidget(), "text") else True
    shown[name].click()
    until(lambda: not win.job)
    assert got == [answer]
    if answer == "no":
        assert f.read_text() == "mine" and card.back.isHidden()
        return
    assert f.read_text() == "eggs\nmilk" and not card.back.isHidden()
    card.back.click()
    assert f.read_text() == "mine" and card.state.text() == "Undone"
    assert win.db.message(win.path[-1].id).extra["actions"][0]["undone"]


def test_context_panel_and_summary(win):
    ask(win, "my cat is called Tom")
    ask(win, "and my dog?")
    win.toggle_context()
    boxes = [win.items.itemAt(i).widget() for i in range(win.items.count() - 1)]
    cat = next(b for b in boxes if "cat" in b.toolTip())
    cat.setChecked(False)
    until(lambda: win.db.path(win.path[-1].id)[0].hidden)
    ask(win, "what is my cat called?")
    assert "Tom" not in context.transcript(win.fake.asked[-1][0].turns)
    assert "tokens" in win.meter_words.text()
    win.show_context()
    shot(win, "chat-context")


def test_files_and_pictures(win, tmp_path):
    f = tmp_path / "notes.txt"
    f.write_text("Buy paint")
    d = QMimeData()
    d.setUrls([QUrl.fromLocalFile(str(f))])
    win.box.insertFromMimeData(d)
    img = QImage(300, 200, QImage.Format_RGB32)
    img.fill(QColor("#3a86ff"))
    d = QMimeData()
    d.setImageData(img)
    win.box.insertFromMimeData(d)
    assert [a["name"][:6] for a in win.attached] == ["notes.", "Pasted"]
    win.attach([str(tmp_path / "missing.pdf")])
    assert "missing.pdf" in win.notice.text()
    shot(win, "chat-attached")
    ask(win, "what is this?")
    ctx = win.fake.asked[-1][0]
    assert "Buy paint" in context.body(ctx.turns[-1]) and "can't see" in ctx.sources and "can't see pictures" in win.notice.text()
    pic = win.path[0].extra["files"][1]["picture"]
    assert Path(pic).exists()


def test_chat_list(win, monkeypatch):
    ask(win, "About bread")
    first = win.chat
    win.new_chat()
    ask(win, "About tea")
    names = lambda: [win.list.item(i).text() for i in range(win.list.count()) if win.list.item(i).data(Qt.UserRole)]
    assert names() == ["About tea", "About bread"]
    win.search.setText("bread")
    assert names() == ["About bread"]
    win.search.clear()
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Cancel)
    win.delete(first)
    assert len(names()) == 2
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
    win.delete(first)
    assert names() == ["About tea"]


def test_switching_chats_while_it_answers(win):
    import threading
    gate = threading.Event()

    def slow(ctx, emit, stop, think):
        emit("text", "part one ")
        gate.wait(5)
        emit("text", "part two")
    win.fake.script = slow
    win.box.setPlainText("long one")
    win.send()
    until(lambda: win.live and win.live.text)
    chat = win.chat
    win.new_chat()
    assert not win.path
    gate.set()
    until(lambda: not win.jobs)
    win.open_chat(chat)
    assert win.path[-1].text == "part one part two"


def test_two_chats_at_once(win, monkeypatch):
    import threading
    gates, told = {}, []
    monkeypatch.setattr(A.notify, "send", lambda title, words="", opened=None: told.append((title, words, opened)))

    def script(ctx, emit, stop, _think):
        name = ctx.turns[-1].text
        gates[name] = threading.Event()
        emit("text", f"about {name}: ")
        if name == "two":
            r = approve.Request("a1", "shell", {}, "run", "Run something", "ls")
            emit("action", {"id": "a1", "tool": "shell", "kind": "run", "title": r.title, "detail": "ls", "state": "waiting"})
            emit("ask", r)
            emit("text", r.wait(stop))
            emit("action", {"id": "a1", "tool": "shell", "kind": "run", "title": r.title, "detail": "ls", "state": "done"})
        gates[name].wait(5)
        emit("text", "end")
    win.fake.script = script
    names = lambda: [win.list.item(n).text() for n in range(win.list.count()) if win.list.item(n).data(Qt.UserRole)]
    chats = {}
    for n in ("one", "two"):
        win.new_chat()
        win.box.setPlainText(n)
        win.send()
        chats[n] = win.chat
        if n == "one":
            until(lambda: n in gates)
    assert len(win.jobs) == 2
    win.new_chat()
    assert not win.busy() and win.go.text() == "Send"
    until(lambda: "● two" in names())
    assert "◌ one" in names() and any(t[0] == "Ultron needs you" for t in told)
    told[0][2]()                                              # its Open button
    until(lambda: win.chat == chats["two"])
    shot(win, "chat-two-at-once")
    win._view().action(win.live.extra["actions"][0]).req.reply(approve.ONCE)      # the card is there again
    until(lambda: "two" in gates and "◌ two" in names())
    gates["one"].set()
    until(lambda: len(win.jobs) == 1)
    assert "✓ one" in names() and win.go.text() == "Stop"
    win.close()                                               # goes on while hidden
    assert win.isHidden() and win.jobs and win.db.message(win.live.id)
    gone = []
    win.gone.connect(lambda: gone.append(1))
    two = win.live.id
    path = win.db.db.execute("pragma database_list").fetchone()[2]
    gates["two"].set()
    until(lambda: gone)
    again = A.store.Store(path)
    assert again.message(two).text == "about two: onceend" and again.message(two).state == "done"
    assert any(t[0] == "Ultron has finished" for t in told)
    again.close()


def test_no_ai(qapp, tmp_path, monkeypatch):
    for k in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(k, str(tmp_path))
    w = A.Window(choices=list)
    until(lambda: w.notice.text())
    w.box.setPlainText("hi")
    w.send()
    assert not w.path and w.box.toPlainText() == "hi"
    w.leave()


def test_buttons_have_names(win):
    ask(win, "hello")
    for b in win.findChildren(A.QToolButton):
        if type(b) is A.QToolButton and not b.isHidden():
            assert b.accessibleName() and b.focusPolicy() != Qt.NoFocus, b.text()
    assert win.where.accessibleName() == "All chats" and win.model.accessibleName().startswith("Qwen3")
    buttons(win.views[win.path[1].id])["Copy as Markdown"].click()
    assert QGuiApplication.clipboard().text() == ANSWER


def shot(win, name):
    out = os.environ.get("FAN_PICTURES")
    if out:
        for _ in range(12):
            QApplication.processEvents()
            time.sleep(0.01)
        win.grab().save(f"{out}/{name}.png")


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_pictures(qapp, tmp_path, monkeypatch, mode):
    for k in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(k, str(tmp_path))
    if A.theme:
        A.theme.save(A.theme.Look(mode=mode))
        A.theme.apply_app(qapp)
    fake = Fake()
    w = A.Window(choices=lambda: [models.Choice("qwen3:1.7b", "Qwen3 1.7B", acts=True, room=8192)], make_engine=lambda *a: fake)
    w.show()
    until(lambda: w.models)
    shot(w, f"chat-hello-{mode}")
    for t in ("Plan a week of dinners", "What is btrfs?"):
        ask(w, t)
        w.new_chat()
    w.thinking.setChecked(True)
    ask(w, "What's the quickest way to remove duplicates from a Python list?")
    w.stick = False
    w.scroll.verticalScrollBar().setValue(0)
    shot(w, f"chat-{mode}")
    w.leave()
