# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Create in the window: the question, the run, the retry, the preview. The runner is a stand-in, except in the last tests."""
import os
import time
from pathlib import Path

import pytest
from test_app import qapp, until as wait, win                 # noqa: F401

from future_chat import create, models
from future_chat.widgets import Code

BAD, GOOD = "```python file=main.py\nprint(1/0)\n```", "Fixed.\n\n```python file=main.py\nprint('hello')\n```"


def says(win, *answers):
    left = list(answers)
    win.fake.script = lambda ctx, emit, stop, think: emit("text", left.pop(0) if left else "Nothing more to say.")


def ask(win, text="Make a hello program"):
    win.creating.setChecked(True)
    win.box.setPlainText(text)
    win.send()


def card(win):
    return win.views[win.round_at].cards[f"create-{win.round_at}-0"]


def waiting(win):
    return win.round and win.round.request.answer is None and win.round_at in win.views and card(win).req is not None


@pytest.fixture
def runs(monkeypatch):
    """A runner that says what the test wants, and remembers what it was asked."""
    seen, results = [], []

    def run(folder, name, stop=None, network=False, read=None, seconds=60):
        seen.append((folder, name, network, Path(folder, name).read_text()))
        return results.pop(0) if results else create.Result(0, "hello\n")
    monkeypatch.setattr(create, "run", run)
    run.seen, run.results = seen, results
    return run


def test_it_asks_then_runs_then_undoes(win, runs):
    says(win, GOOD)
    ask(win)
    wait(lambda: waiting(win))
    r = win.round
    assert not os.listdir(r.folder) and not runs.seen         # nothing is saved before the answer
    assert "print('hello')" in card(win).detail.toPlainText() and "closed box" in card(win).warn.text() and card(win).no.hasFocus() is not None
    assert win.go.text() == "Stop"
    card(win).once.click()
    wait(lambda: not win.busy())
    assert runs.seen[0][1:3] == ("main.py", False) and "hello" in card(win).detail.toPlainText()
    assert win.side_view.said.toPlainText() == "" and "hello" in win.side_view.text
    m = win.db.message(win.round_at)
    assert m.extra["actions"][0]["state"] == "done" and m.extra["actions"][0]["undo"]
    assert "making something" in win.fake.asked[0][0].system
    card(win).back.click()
    assert not os.path.exists(os.path.join(r.folder, "main.py"))
    assert not win.trusted


def test_no_means_nothing_happens(win, runs):
    says(win, GOOD)
    ask(win)
    wait(lambda: waiting(win))
    folder = win.round.folder
    card(win).no.click()
    wait(lambda: not win.busy())
    assert not runs.seen and not os.listdir(folder) and win.db.message(win.round_at).extra["actions"][0]["state"] == "refused"


def test_it_fixes_its_own_code(win, runs):
    runs.results += [create.Result(1, "ZeroDivisionError: division by zero"), create.Result(0, "hello\n")]
    says(win, BAD, GOOD)
    ask(win)
    wait(lambda: waiting(win))
    card(win).always.click()                                  # the second run doesn't ask
    wait(lambda: len(runs.seen) == 2 and not win.busy())
    told = win.path[-2]
    assert told.extra["auto"] == 1 and "ZeroDivisionError" in told.text and "print('hello')" in runs.seen[1][3]
    assert [m.role for m in win.path] == ["user", "assistant", "user", "assistant"]
    assert "ZeroDivisionError" in win.fake.asked[1][0].turns[-1].text
    win.new_chat()                                            # "always" was for that chat only
    says(win, GOOD)
    ask(win, "And another")
    wait(lambda: waiting(win))
    win.stop()
    wait(lambda: not win.busy())
    assert len(runs.seen) == 2 and win.db.message(win.round_at).extra["actions"][0]["state"] == "stopped"


def test_it_gives_up(win, runs):
    runs.results += [create.Result(1, f"error {n}") for n in range(9)]
    says(win, *[BAD.replace("1/0", f"{n}/0") for n in range(9)])
    ask(win)
    wait(lambda: waiting(win))
    card(win).always.click()
    wait(lambda: len(runs.seen) == 1 + create.FIXES and not win.busy())
    assert "tried 3 times" in win.notice.text() and len(win.path) == 2 * (1 + create.FIXES)


def test_same_code_again_is_not_run(win, runs):
    runs.results += [create.Result(1, "error")]
    says(win, BAD, BAD)
    ask(win)
    wait(lambda: waiting(win))
    card(win).always.click()
    wait(lambda: len(win.path) == 4 and not win.busy())
    assert len(runs.seen) == 1 and "same code again" in win.notice.text()


def test_unfinished_code_is_not_run(win, runs):
    says(win, "```python file=main.py\nprint('hel")
    ask(win)
    wait(lambda: not win.busy() and len(win.path) == 2)
    assert "isn't finished" in win.notice.text() and not runs.seen


def test_off_means_nothing_runs_but_the_button_does(win, runs):
    says(win, GOOD)
    win.box.setPlainText("Show me hello")
    win.send()
    wait(lambda: not win.busy() and len(win.path) == 2)
    assert win.round is None and "making something" not in win.fake.asked[0][0].system
    code = next(iter(win.views[win.path[-1].id].findChildren(Code)))
    code.preview.emit(code.code, "run:python")
    wait(lambda: waiting(win))
    card(win).once.click()
    wait(lambda: not win.busy())
    assert len(runs.seen) == 1


def test_the_question_survives_another_chat(win, runs):
    says(win, GOOD)
    ask(win)
    wait(lambda: waiting(win))
    first = win.chat
    win.new_chat()
    assert win.round                                          # still waiting for an answer
    win.box.setPlainText("Something else")
    win.send()
    assert "still working" in win.notice.text() and win.chat is None
    win.open_chat(first)
    assert card(win).req is not None
    card(win).once.click()
    wait(lambda: not win.busy())
    assert runs.seen


def test_internet_is_a_question_of_its_own(win, runs):
    runs.results += [create.Result(1, "socket.gaierror: Temporary failure in name resolution")]
    says(win, GOOD)
    ask(win)
    wait(lambda: waiting(win))
    card(win).always.click()
    wait(lambda: not win.busy())
    assert len(win.path) == 2 and "internet" in card(win).detail.toPlainText()          # not sent back to be "fixed"
    card(win).rerun.click()
    wait(lambda: win.round and win.views[win.round_at].cards.get(f"create-{win.round_at}-1") and
         win.views[win.round_at].cards[f"create-{win.round_at}-1"].req)
    c = win.views[win.round_at].cards[f"create-{win.round_at}-1"]
    assert "with internet access" in c.title.text() and "reach the internet" in c.warn.text() and not c.always.isVisible()
    c.once.click()
    wait(lambda: not win.busy())
    assert [s[2] for s in runs.seen] == [False, True]


def test_a_page_opens_and_its_errors_go_back(win):
    page = "```html file=index.html\n<h1 id=t>Hi</h1><script>{}</script>\n```"
    says(win, page.format("nothing_here()"), page.format("document.getElementById('t').textContent='Works'; console.log('ready')"))
    ask(win, "Make a page")
    wait(lambda: waiting(win))
    assert "closed box" not in card(win).warn.text()
    card(win).always.click()
    wait(lambda: len(win.path) == 4 and not win.busy(), 20)
    assert "nothing_here is not defined" in win.path[2].text
    wait(lambda: "ready" in win.side_view.said.toPlainText() and win.checking is None, 20)
    assert len(win.path) == 4 and win.side_view.where.isVisibleTo(win.side_view)
    if os.environ.get("FAN_PICTURES"):
        win.resize(1400, 860)
        t = time.time() + 1
        wait(lambda: time.time() > t)
        win.grab().save(os.environ["FAN_PICTURES"] + "/chat-create-page.png")


def test_the_model_menu_says_what_is_weak(win, monkeypatch):
    win._gb = 16
    win.creating.setChecked(True)
    words = [a.text() for a in win.model.menu().actions()]
    assert sum("weak at code" in w for w in words) == 2 and any("stronger offline AI" in w for w in words)
    assert "gets them wrong" in win.notice.text()
    win.creating.setChecked(False)
    assert not any("weak at code" in a.text() for a in win.model.menu().actions())
    assert not models.weak_at_code("qwen3:4b") and not models.weak_at_code("gpt-5") and "online AI" in models.better_for_code(4)


@pytest.mark.skipif(not create.available(), reason="no bubblewrap here")
def test_for_real(win):
    """Real box: a broken program, the fix, a chart in the side panel."""
    plot = ("```python file=chart.py\nimport matplotlib.pyplot as plt\nplt.figure(figsize=(6, 4))\nplt.bar(['Mon', 'Tue', 'Wed'], [3, 5, 2], color='#f26b3a')\n"
            "plt.title('Cups of tea')\nplt.savefig('tea.png')\nprint('Saved tea.png', {})\n```")
    says(win, "Here is your chart.\n\n" + plot.format("total"), "I'd forgotten to add them up.\n\n" + plot.format("3 + 5 + 2"))
    ask(win, "Draw a bar chart of my cups of tea: 3, 5 and 2")
    wait(lambda: waiting(win))
    card(win).once.click()
    wait(lambda: len(win.path) == 4 and waiting(win), 40)
    assert "NameError" in win.path[2].text and "File \"/work/chart.py\"" in win.path[2].text
    if os.environ.get("FAN_PICTURES"):
        win.resize(1400, 900)
        t = time.time() + 1
        wait(lambda: time.time() > t)
        win.grab().save(os.environ["FAN_PICTURES"] + "/chat-create-ask.png")
    card(win).once.click()
    wait(lambda: not win.busy(), 40)
    assert "Saved tea.png 10" in card(win).detail.toPlainText() and win.side_view.path.endswith("tea.png")
    if os.environ.get("FAN_PICTURES"):
        t = time.time() + 1
        wait(lambda: time.time() > t)
        win.grab().save(os.environ["FAN_PICTURES"] + "/chat-create-chart.png")


def test_the_question_is_on_the_screen_after_a_long_answer(win, runs):
    says(win, GOOD.replace("print('hello')", "print('hello')\n" + "\n".join(f"x{n} = {n}" for n in range(120))))
    ask(win)
    wait(lambda: waiting(win))

    def seen():
        port, no = win.scroll.viewport(), card(win).no
        return port.rect().contains(no.mapTo(port, no.rect().center()))
    wait(seen)
    assert win.scroll.verticalScrollBar().maximum() > 300 and not win.stick
    card(win).no.click()
    wait(lambda: not win.busy())


def test_a_page_has_no_empty_output_box(win, tmp_path):
    (tmp_path / "index.html").write_text("<h1>Hello</h1>")
    win.side_view.show_made(str(tmp_path), "index.html", "", lambda: None)
    assert win.side_view.said.isHidden() and win.side_view.title.text() == "index.html"
    win.side_view.show_made(str(tmp_path), "index.html", "printed", lambda: None)
    assert not win.side_view.said.isHidden() and win.side_view.said.height() < 60


def test_no_function_is_written_over_by_another():
    import ast
    for f in Path(create.__file__).parent.glob("*.py"):
        for c in ast.walk(ast.parse(f.read_text())):
            names = [n.name for n in c.body if isinstance(n, ast.FunctionDef) and not n.decorator_list] if isinstance(c, ast.ClassDef) else []
            assert len(names) == len(set(names)), f"{f.name} {c.name}"
