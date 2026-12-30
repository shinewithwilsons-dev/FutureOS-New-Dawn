# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import gc
import os
import sys
import threading
import time
from pathlib import Path

import pytest
import shiboken6

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from future_orb import aiconfig, commands, hudconf, sysinfo, voiceconf
from future_orb.client import UltronClient, UltronError
from future_orb.tasks import DONE, FAILED, KEEP, RUNNING, STOPPED, WAITING, Tasks


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    for var, d in (("XDG_CONFIG_HOME", "cfg"), ("XDG_DATA_HOME", "data"), ("XDG_DATA_DIRS", "sys")):
        monkeypatch.setenv(var, str(tmp_path / d))
    monkeypatch.setenv("FUTURE_SHIELD_STATE", str(tmp_path / "shield"))
    monkeypatch.setattr(aiconfig, "memory_gb", lambda meminfo=None: 8.0)
    monkeypatch.setattr(voiceconf, "installed", lambda: False)
    return tmp_path


# ----- figures -----
def fake_proc(root: Path, busy: int, idle: int, rx: int, used: int) -> None:
    (root / "net").mkdir(parents=True, exist_ok=True)
    (root / "stat").write_text(f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0\ncpu0 {busy} 0 0 {idle} 0 0 0 0 0 0\nintr 1\n")
    (root / "meminfo").write_text("MemTotal: 1000 kB\nMemFree: 1 kB\nMemAvailable: 250 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
    (root / "net/dev").write_text(f"h\nh\n    lo: 9 0 0 0 0 0 0 0 9 0\n  eth0: {rx} 0 0 0 0 0 0 0 50 0 0 0 0 0 0 0\n")
    d = root / "42"
    d.mkdir(exist_ok=True)
    (d / "stat").write_text(f"42 (my (odd) app) S 1 1 1 0 -1 0 0 0 0 0 {used} 0 0 0 20 0 1 0 777 1000 5 0\n")


def test_sampler(tmp_path):
    fake_proc(tmp_path, 100, 100, 1000, 10)
    s = sysinfo.Sampler(str(tmp_path))
    assert s.sample(1.0).cpu == 0 and s.processes()[0].cpu == 0
    fake_proc(tmp_path, 175, 125, 5000, 60)
    now = s.sample(3.0)
    assert now.cpu == 75 and now.cores == [75] and now.ram == 75 and now.swap == 0
    assert now.down == 2000 and now.up == 0 and now.received == 5000          # lo isn't counted
    p = s.processes()[0]
    assert (p.name, p.pid, p.cpu, p.start) == ("my (odd) app", 42, 50, 777)
    p.start = 1
    assert not sysinfo.end_process(p, str(tmp_path))                           # another program has that number now


def test_drives(tmp_path):
    m = tmp_path / "mounts"
    m.write_text(f"proc /proc proc rw 0 0\n/dev/sda1 {tmp_path} ext4 rw 0 0\n/dev/sda1 /home btrfs rw 0 0\n"
                 "nas:/x /mnt/nas nfs rw 0 0\n/dev/nvme0n1p2 / btrfs rw 0 0\n/dev/loop0 / squashfs ro 0 0\n")
    d = sysinfo.drives(str(m))
    assert [x.mount for x in d] == ["/", "/home"] and d[0].name == "System" and 0 <= d[0].percent <= 100


def test_size():
    assert [sysinfo.size(n) for n in (0, 1500, 2_500_000, 250e9, 2e12)] == ["0 B", "2 KB", "2.5 MB", "250 GB", "2.0 TB"]


# ----- asking for a screen -----
def test_screen_words():
    s = commands.screen
    assert s("Show me the antivirus.") == "security" and s("Ultron, show my system information") == "system"
    assert s("open the AI tasks") == "tasks" == s("What are you working on?") and s("open the command screen") == "home"
    assert s("Scan my PC for viruses") == "scan" == s("run a quick virus scan") == s("scan")
    for ai in ("system", "Tell me about my system", "What is an antivirus?", "scan this document", "security tips", "show tasks for monday"):
        assert s(ai) is None, ai


# ----- tasks -----
def test_task_list():
    t = Tasks()
    a, b = t.add("Question", "one"), t.add("Question", " two  words ", running=False)
    assert a.state == RUNNING and b.title == "two words" and t.waiting() == [b]
    t.finish(a, FAILED, "why")
    t.finish(a, DONE)                                       # already finished: stays as it was
    assert a.state == FAILED and a.detail == "why" and a.seconds >= 0
    for i in range(KEEP + 9):
        t.finish(t.add("Question", str(i)))
    assert len(t.items) <= KEEP + 2 and b in t.items
    t.clear_finished()
    assert t.items == [b]


# ----- the screen itself -----
class Slow(UltronClient):
    """Answers after a moment, and can be stopped."""
    def ask(self, text, on_text=None, spoken=False):
        self._stop.clear()
        if self._stop.wait(0.3 if text != "long" else 20):
            from future_orb.client import Cancelled
            raise Cancelled("Stopped.")
        if text == "bad":
            raise UltronError("Something broke")
        on_text(f"Answer to {text}")
        return f"Answer to {text}"


@pytest.fixture
def orb(home, monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    from future_orb import app as A
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(A, "UltronClient", Slow)
    monkeypatch.setattr(A.Orb, "warm", lambda self: None)     # no offline AI here to load
    o = A.Orb()
    o.show()

    def until(cond, secs=15):
        end = time.monotonic() + secs
        while not cond() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)
        assert cond()
    o.until = until
    yield o
    if o.hud:
        o.hud.close()
    o.panel.shut_down()
    o.close()
    for t in threading.enumerate():
        if t.daemon and t.name.endswith("(work)"):          # hudpages.Background: may not outlive the tests
            t.join(5)
    shiboken6.delete(o.panel)                               # now, not at Python's exit: that can crash inside PySide
    shiboken6.delete(o)
    # closed screens too: they wait for an event loop that never runs again
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    del o, until
    gc.collect()
    assert not [w for w in app.allWidgets() if type(w).__name__ == "Hud"]


def test_every_page_and_back(orb):
    orb.command_screen()
    h = orb.hud
    h.resize(1366, 768)
    for page in ("system", "tasks", "chat", "security", "home"):
        h.go(page)
        orb.until(lambda: h.inner.isVisible() == (page != "home"))
        assert not h.grab().isNull()
    assert h.core.isVisible() and all(w.accessibleName() for w in h.home)
    h.go("system")
    h.back_or_close()
    assert h.current == "home"
    h.back_or_close()                                       # Esc on the home screen closes it
    assert orb.hud is None and orb.isVisible()
    assert not orb.panel.docked and orb.panel.isWindow()
    orb.toggle_panel()                                      # the small panel works as before
    assert orb.panel.isVisible()
    orb.command_screen("tasks")                             # and it opens again
    assert orb.hud.current == "tasks"


def test_tasks_queue_stop_and_fail(orb):
    orb.command_screen("tasks")
    page, p = orb.hud.pages["tasks"], orb.panel
    for words in ("first", "bad", "long", "never"):
        page.entry.setText(words)
        page.new()
    state = lambda: {t.title: t.state for t in p.tasks.items}
    assert state() == {"first": RUNNING, "bad": WAITING, "long": WAITING, "never": WAITING}
    [t for t in p.tasks.items if t.title == "never"][0].stop()
    orb.until(lambda: state()["long"] == RUNNING)
    assert state()["first"] == DONE and state()["bad"] == FAILED and state()["never"] == STOPPED
    page.stop()                                             # nothing chosen: stops what is running
    orb.until(lambda: state()["long"] == STOPPED, 3)
    assert next(t for t in p.tasks.items if t.title == "first").detail == "Answer to first"
    assert page.list.rowCount() == 4


def test_asked_by_name(orb):
    orb.panel.entry.setText("show me the system screen")
    orb.panel.submit()
    assert orb.hud.current == "system" and not orb.panel.tasks.items


def test_open_at_login():
    assert not hudconf.at_login()
    hudconf.set_at_login(True)
    assert hudconf.at_login()


# ----- the antivirus page, with a pretend scanner -----
SCANNER = """
import sys, time
for f in open(sys.argv[-1].split("=", 1)[1]).read().split("\\n"):
    if f: print(f + (": Eicar-Test FOUND" if "bad" in f else ": OK"), flush=True); time.sleep(float(sys.argv[1]))
"""


@pytest.fixture
def shield(home, monkeypatch):
    pytest.importorskip("future_shield")
    from future_shield import checks, scanner, tools
    files = home / "files"
    files.mkdir()
    for n in ("a.txt", "bad.exe", "c.txt"):
        (files / n).write_text(n)
    (home / "scan.py").write_text(SCANNER)
    monkeypatch.setattr(scanner, "QUICK_TARGETS", [files])
    monkeypatch.setattr(checks, "run_all", lambda: [checks.Status("Firewall", checks.GOOD, "On."),
                                                    checks.Status("Updates", checks.WARN, "2 updates", "Install", ["true"])])
    monkeypatch.setenv("FUTURE_SHIELD_SCANNER", f"{sys.executable}|{home / 'scan.py'}|0.01")
    return tools, files


def test_scan_finds_and_locks_away(orb, shield):
    tools, files = shield
    orb.panel.entry.setText("scan my pc")
    orb.panel.submit()
    page = orb.hud.pages["security"]
    assert page.job is not None and orb.panel.tasks.running()[0].kind == "Virus scan"
    orb.until(lambda: page.job is None)
    assert orb.panel.tasks.items[0].detail == "3 files, 1 threats"
    assert tools.last_scan()["unresolved"] == 1 and page.threats.rowCount() == 1
    orb.until(lambda: "1 threat to deal with" in orb.hud.shield[0])
    page.to_vault()
    orb.until(lambda: not (files / "bad.exe").exists() and page.vault_button.isHidden())
    orb.until(lambda: orb.hud.shield[0] == "Protected, with something to look at")
    assert tools.last_scan()["unresolved"] == 0 and "1 item locked" in page.vault.text()


def test_scan_says_when_files_were_too_big(orb, shield, home, monkeypatch):
    import zipfile
    from future_shield import filecheck
    tools, files = shield
    (files / "bad.exe").unlink()
    (home / "clamd.conf").write_text("MaxFileSize 1K\nMaxScanSize 100M\n")
    monkeypatch.setattr(filecheck, "CLAMD_CONF", home / "clamd.conf")
    (files / "film.mkv").write_bytes(b"x" * 1024)
    with zipfile.ZipFile(files / "pack.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a", b"\0" * 5000)
    said = []
    orb.command_screen("home")
    monkeypatch.setattr(orb.hud, "tell", said.append)
    orb.command_screen("scan")
    page = orb.hud.pages["security"]
    orb.until(lambda: page.job is None)
    both = "1 file was too big to check for viruses and 1 archive was too big to fully check"
    last = tools.last_scan()
    assert (last["threats"], last["too_big"], last["partly"]) == (0, 1, 1) and both in last["summary"]
    assert both in orb.panel.tasks.items[0].detail and both in page.last.text()
    assert said == [f"The scan found no threats, but {both}."]


def test_vaulting_keeps_the_too_big_note(orb, shield, home, monkeypatch):
    from future_shield import filecheck
    tools, files = shield
    (home / "clamd.conf").write_text("MaxFileSize 1K\n")
    monkeypatch.setattr(filecheck, "CLAMD_CONF", home / "clamd.conf")
    (files / "film.mkv").write_bytes(b"x" * 1024)
    orb.command_screen("scan")
    page = orb.hud.pages["security"]
    orb.until(lambda: page.job is None)
    page.result.threats[0].action = "Moved to Vault"
    page._vaulted([])
    last = tools.last_scan()
    assert last["unresolved"] == 0 and last["too_big"] == 1


@pytest.mark.parametrize("first", ["security", "scan"])
def test_antivirus_shows_when_opened_first(orb, shield, first):
    orb.command_screen(first)
    page = orb.hud.pages["security"]
    assert orb.hud.stack.currentWidget() is page and page.isVisible() and page.last.isVisible()
    orb.until(lambda: page.job is None)
    if first == "scan":
        assert page.threats.isVisible() and page.vault_button.isVisible()
    orb.hud.close()                                         # a new screen is built each time it opens
    orb.command_screen("home")
    page = orb.hud.pages["security"]
    assert not page.isVisible()
    orb.command_screen("security")
    assert page.isVisible()


def test_chat_app_in_the_menu(orb, monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QMenu
    from future_orb import app as A
    seen, ran = {}, []

    class Menu(QMenu):
        def exec(self, *a):
            for x in self.actions():
                seen[x.text()] = x
                if x.text() == "Open Ultron Chat":
                    x.trigger()
    monkeypatch.setattr(A, "QMenu", Menu)
    monkeypatch.setattr(A, "_launch", ran.append)
    for found in (None, "/usr/bin/x"):
        monkeypatch.setattr(A.shutil, "which", lambda name: found)
        seen.clear()
        orb.contextMenuEvent(SimpleNamespace(globalPos=lambda: QPoint(0, 0)))
        assert ("Open Ultron Chat" in seen) == bool(found) and "New conversation" in seen
    assert ran == [["future-ultron-chat"]]


def test_scan_can_be_stopped(orb, shield, home, monkeypatch):
    monkeypatch.setenv("FUTURE_SHIELD_SCANNER", f"{sys.executable}|{home / 'scan.py'}|5")
    orb.command_screen("scan")
    page = orb.hud.pages["security"]
    orb.until(lambda: page.bar.maximum() == 3)
    orb.panel.tasks.running()[0].stop()
    orb.until(lambda: page.job is None, 4)
    assert orb.panel.tasks.items[0].state == STOPPED


# ----- found by the first test on the real desktop (0.6.6) -----
def test_click_and_drag_on_wayland(orb, monkeypatch):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from future_orb import app as A
    clicks, moves = [], []

    class Handle:
        def startSystemMove(self):
            moves.append(1)
            return True

    class Wayland:
        platformName = staticmethod(lambda: "wayland")
    monkeypatch.setattr(A, "QGuiApplication", Wayland)
    # on the class: patching the object leaves a loop that Python only clears at exit, after Qt has gone
    monkeypatch.setattr(A.Orb, "windowHandle", lambda self: Handle())
    monkeypatch.setattr(A.Orb, "clicked", lambda self: clicks.append(1))

    def mouse(handler, kind, x, down):
        at, left = QPointF(x, 30), Qt.LeftButton
        handler(QMouseEvent(kind, at, at, left, left if down else Qt.NoButton, Qt.NoModifier))

    def press_move_release(x):
        mouse(orb.mousePressEvent, QEvent.MouseButtonPress, 30, True)
        mouse(orb.mouseMoveEvent, QEvent.MouseMove, x, True)
        mouse(orb.mouseReleaseEvent, QEvent.MouseButtonRelease, x, False)
    press_move_release(32)
    assert (clicks, moves) == ([1], [])                     # a click talks, even with a shaky hand
    press_move_release(60)
    assert (clicks, moves) == ([1], [1])                    # a drag moves it and doesn't talk


def test_rows_stay_put_under_the_pointer(orb, monkeypatch):
    orb.command_screen("system")
    page = orb.hud.pages["system"]
    P = lambda pid, cpu: sysinfo.Process(name=f"p{pid}", pid=pid, start=1, cpu=cpu, memory=1, mine=True)
    names = lambda: [page.procs.item(r, 0).text() for r in range(page.procs.rowCount())]
    lists = [[P(1, 9), P(2, 5), P(3, 1)], [P(4, 9), P(3, 8), P(1, 2)]]
    over = [False]
    monkeypatch.setattr(orb.hud.sampler, "processes", lambda n: lists[0])
    page.tick()
    assert names() == ["p1", "p2", "p3"]
    monkeypatch.setattr(orb.hud.sampler, "processes", lambda n: lists[1])
    monkeypatch.setattr(page, "pointing", lambda: over[0])
    over[0] = True
    page.tick()
    assert names() == ["p1", "p3", "p4"]                    # same order, closed ones gone, new ones last
    over[0] = False
    page.tick()
    assert names() == ["p4", "p3", "p1"]


def test_orb_stays_away_from_our_own_questions(orb):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    orb.command_screen("system")
    orb.until(lambda: not orb.isVisible())
    seen = []

    def look():
        box = QApplication.activeModalWidget()
        seen.append((box is not None, orb.isVisible()))
        box.reject()
    QTimer.singleShot(300, look)
    assert orb.hud.ask("Sure?") is False
    assert seen == [(True, False)]


def test_opening_an_app_tells_kwin(orb, monkeypatch):
    from future_orb import hud as H
    ran = []
    monkeypatch.setattr(H.subprocess, "Popen", lambda cmd, **k: ran.append(cmd))
    orb.command_screen()
    assert orb.hud.windowTitle() == "Ultron"
    orb.hud.launch(["future-music"])
    script = Path(__file__).parents[3] / "kit/desktop/config/includes.chroot/usr/share/kwin/scripts/future-orb/contents/code/main.js"
    assert ["future-music"] in ran and orb.hud.windowTitle() == H.OPENING
    assert not script.exists() or '"Ultron is opening"' in script.read_text() and H.OPENING.startswith("Ultron is opening")
    orb.hud._opened.timeout.emit()
    assert orb.hud.windowTitle() == "Ultron"
    orb.panel.caption.emit("Ultron", "Opening Future Music.")
    assert orb.hud.windowTitle() == H.OPENING


# ----- fans and temperatures -----
COOLING = """{"min":25,"fans":[{"label":"CPU fan","rpm":1200,"percent":40},{"label":"Fan 2","rpm":0,"percent":null},
{"label":"RTX fan","rpm":null,"percent":35}],"temps":[{"label":"Drive","celsius":41.2,"limit":80},
{"label":"Processor","celsius":80.4,"limit":90},{"label":"Tesla M10","celsius":93,"limit":90}]}"""


def test_cooling(monkeypatch):
    monkeypatch.setattr(sysinfo, "run", lambda *a, **k: COOLING)
    c = sysinfo.cooling()
    assert c.fans == [("CPU fan", "1,200 RPM"), ("Fan 2", "Not turning"), ("RTX fan", "35 %")]
    assert c.heat == [("Tesla M10", 93, "hot"), ("Processor", 80, "warm"), ("Drive", 41, "")]
    monkeypatch.setattr(sysinfo, "run", lambda *a, **k: '{"temps":[{"label":"Board","celsius":50,"limit":null}]}')
    assert sysinfo.cooling().heat == [("Board", 50, "")]
    for bad in ("", "nonsense", "[]", '{"fans":[{}]}'):
        monkeypatch.setattr(sysinfo, "run", lambda *a, _b=bad, **k: _b)
        assert sysinfo.cooling() == sysinfo.Cooling()


def test_fans_are_not_read_too_often(orb, monkeypatch):
    from future_orb import hudpages
    looks = []
    monkeypatch.setattr(sysinfo, "cooling", lambda: looks.append(1) or sysinfo.Cooling())
    orb.command_screen("system")
    page = orb.hud.pages["system"]
    orb.until(lambda: not page._cooling)
    page.tick()
    assert len(looks) == 1 and page._cool_bg is None
    page._cool_next = 0
    before = len(page.findChildren(hudpages.Background))
    page.tick()
    orb.until(lambda: not page._cooling and len(page.findChildren(hudpages.Background)) <= before)
    assert len(looks) == 2


def test_system_page_shows_fans_and_the_hottest(orb, monkeypatch):
    monkeypatch.setattr(sysinfo, "run", lambda *a, **k: COOLING if a[0] == "future-fan" else "")
    orb.command_screen("system")
    page = orb.hud.pages["system"]
    page._cooled(sysinfo.cooling())
    assert page.hottest.text() == "Hottest: Tesla M10, 93 °C  Too hot"
    assert [page.cool.item(i, 0).text() for i in range(page.cool.rowCount())] == \
        ["CPU fan", "Fan 2", "RTX fan", "Tesla M10", "Processor", "Drive"]
    out = os.environ.get("FAN_PICTURES")
    if out:
        from PySide6.QtWidgets import QApplication
        orb.hud.resize(1280, 800)
        page.tick()
        for _ in range(30):
            QApplication.processEvents()
            time.sleep(0.02)
        orb.hud.grab().save(f"{out}/ultron.png")
    page._cooled(sysinfo.Cooling())
    assert "doesn't share" in page.hottest.text() and "doesn't let" in page.cool.item(0, 1).text()
