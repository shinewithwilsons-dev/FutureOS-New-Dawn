# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Things Ultron does at set times, and the price meter."""
import pytest
from PySide6.QtCore import Qt

from future_chat import app as A
from future_chat import approve, models, routines
from test_app import qapp, shot, until, win                   # noqa: F401 - fixtures


@pytest.fixture
def ctl(monkeypatch):
    done = []
    monkeypatch.setattr(routines, "systemctl", lambda *a: done.append(a) or (0, ""))
    return done


def test_units_and_saving(win, ctl, tmp_path):
    r = routines.Routine(3, "News $(rm)", "Tell me\nthe news", 1, "08:30")
    u = routines.units(r)
    timer = u["future-ultron-chat-routine-3.timer"]
    assert "OnCalendar=Mon..Fri *-*-* 08:30:00" in timer and "Persistent=true" in timer and "rm" not in "".join(u.values())
    with pytest.raises(ValueError):
        routines.units(routines.Routine(1, "", "", 0, "8:30\nExecStart=x"))
    d = tmp_path / "systemd/user"
    d.mkdir(parents=True)
    (d / "someone-elses.timer").write_text("x")
    assert routines.save([r], ctl_ := (lambda *a: ctl.append(a) or (0, ""))) == "" and routines.load() == [r]
    assert ("daemon-reload",) in ctl and ("reenable", "future-ultron-chat-routine-3.timer") in ctl
    r.on = False
    routines.save([r], ctl_)
    assert ("disable", "--now", "future-ultron-chat-routine-3.timer") in ctl and [f.name for f in d.iterdir()] == ["someone-elses.timer"]
    assert routines.save([routines.Routine(4, "a", "b")], lambda *a: (1, "no bus")) == "no bus" and routines.get(4)


def test_dialog(win, ctl):
    d = routines.Dialog(win, lambda i: None, lambda *a: ctl.append(a) or (0, ""))
    d.all.append(routines.Routine(1, "Morning look", "What changed?", 1, "09:00"))
    d.keep()
    assert "Morning look   Monday to Friday at 09:00" == d.list.item(0).text()
    d.show()
    shot(d, "chat-routines")
    d.list.item(0).setCheckState(Qt.Unchecked)
    assert not routines.get(1).on
    f = routines.Form(d, routines.Routine(2, "", ""))
    f.accept()
    assert f.wrong.text() and not f.result()
    f.words.setPlainText("Do it")
    f.folder.setText("/etc")
    f.accept()
    assert "Choose the folder" in f.wrong.text()
    f.folder.setText("")
    f.accept()
    assert f.result() and f.r.name == "Do it"
    d.remove()
    assert not routines.load()
    d.close()


def test_runs_beside_what_you_are_doing(win, ctl, tmp_path, monkeypatch):
    told = []
    monkeypatch.setattr(A.notify, "send", lambda t, w="", o=None: told.append(t))
    code = tmp_path / "shop"
    code.mkdir()
    routines.save([routines.Routine(1, "Look", "What changed?", folder=str(code))], lambda *a: (0, ""))
    win.fake.script = lambda ctx, emit, stop, think: emit("text", "Nothing.")
    win.box.setPlainText("my own words")
    win.run_routine(1)
    assert win.chat is None and win.box.toPlainText() == "my own words" and not win.code
    until(lambda: not win.jobs)
    c = win.db.chats()[0]
    assert c["title"].startswith("Look, ") and [m.text for m in win.db.path(c["leaf"])] == ["What changed?", "Nothing."] and str(code) in c["code"]
    assert "write_file" in win.fake.tools.all and win.fake.tools.all["write_file"].asks({}) and "Ultron has finished" in told
    win.run_routine(9)
    assert told[-1] == "A routine couldn't run"


def test_hidden_run_leaves_when_done(qapp, tmp_path, monkeypatch, ctl):
    from test_app import Fake
    for k in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(k, str(tmp_path))
    routines.save([routines.Routine(1, "Look", "What changed?")], lambda *a: (0, ""))
    fake, gone = Fake(), []
    w = A.Window(choices=lambda: [models.Choice("m", "M", room=8192)], make_engine=lambda *a: fake)
    w.gone.connect(lambda: gone.append(1))
    w.run_routine(1)
    until(lambda: gone)
    assert len(fake.asked) == 1 and not w.isVisible()
    w.deleteLater()


def test_price_meter(win, tmp_path):
    (tmp_path / "p").mkdir()
    win.open_code(str(tmp_path / "p"))
    c = win.db.add_chat("x", code=win.code.dump())
    q = win.db.add(c, "user", "hi", None)
    a = win.db.add(c, "assistant", "yes", q.id, model="Cloud X")
    win.db.update(a.id, tokens_in=1_000_000, tokens_out=100_000)
    win.open_chat(c)
    assert "about" not in win.code_view.facts.text()          # no price is made up
    win.set_["prices"] = {"Cloud X": [2.0, 10.0, "£"]}
    win.show_facts()
    assert "about £3.00" in win.code_view.facts.text()
    d = routines.Prices(win, "Cloud X", None)
    d.read.setText("two")
    d.accept()
    assert d.wrong.text() and d.value is None
    d.read.setText("2,5")
    d.accept()
    assert d.value == [2.5, 0.0, "£"]
