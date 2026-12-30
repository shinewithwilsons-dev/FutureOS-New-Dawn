# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "future-welcome"))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from future_control import app as A  # noqa: E402
from future_control import fans as F  # noqa: E402


def fan(n, **kw):
    return {"id": f"nct6798@nct6775.656.fan{n}", "label": f"Case fan {n}", "rpm": 900 * n, "percent": 40, "control": True, "why": "",
            "mode": "auto", "sensor": None, "points": [], "fixed": None, "state": "auto", "note": "", **kw}


CPU = {"id": "coretemp@coretemp.0.temp1", "label": "Processor", "kind": "cpu", "celsius": 61.0, "limit": 90}
DISK = {"id": "nvme@nvme0.temp1", "label": "Drive", "kind": "disk", "celsius": 70.0, "limit": 80}
BOARD = {"id": "nct6798@nct6775.656.temp1", "label": "Motherboard SYSTIN", "kind": "board", "celsius": 34.0, "limit": 90}


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """The page, with a made-up PC behind it and the password step replaced by a list of what was asked for."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    app = QApplication.instance() or QApplication([])
    if A.theme:
        A.theme.apply_app(app)
    now = {"fans": [fan(1), fan(2, label="Processor fan"), fan(3, control=False, why="Its speed can be read but not changed.")],
           "temps": [CPU, DISK, BOARD]}
    asked = []
    monkeypatch.setattr(F, "read_status", lambda: now)
    monkeypatch.setattr(F, "manage", lambda action, text="": (asked.append((action, text)), (0, "0"))[1])
    monkeypatch.setattr(QMessageBox, "information", lambda *a: asked.append(("said", a[2])))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: asked.append(("warned", a[2])))
    w = A.ControlCentre(start="fans")
    w.show()
    w.now, w.asked = now, asked
    w.fans = w.pages["fans"].findChild(F.FansPanel)
    until(lambda: w.fans.known is not None and w.fans.save_button.isVisible()
          and all(c.isVisible() for c in w.fans.cards.values()))
    yield w
    w.close()


def until(ok, seconds=5):
    end = time.monotonic() + seconds
    while not ok() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)
    assert ok()


def pick(box, data):
    box.setCurrentIndex(box.findData(data))


def test_shows_fans_and_the_hottest_first(pc):
    p = pc.fans
    assert len(p.cards) == 3 and not p.none.isVisible() and not p.save_button.isEnabled()
    c = p.cards[fan(2)["id"]]
    assert c.big.text() == "1,800 RPM" and c.linked.text() == "Running at 40 %\nProcessor: 61 °C"
    assert c.dial.accessibleName() == "Processor fan, 1,800 RPM"
    assert not hasattr(p.cards[fan(3)["id"]], "mode")                      # can't be changed, so no controls
    assert [r[0].text() for r in p.heat_rows] == ["Drive  (hottest)", "Processor", "Motherboard SYSTIN"]
    assert p.heat_rows[0][2].text() == "70 °C  Warm"


def test_fans_turn_with_their_speed(pc, monkeypatch):
    assert F.turns(0) == F.turns(None) == 0 and F.turns(750) * 2 == F.turns(1500) and F.turns(20000) == 2
    a, b = (pc.fans.cards[fan(n)["id"]].dial for n in (1, 2))
    a.angle = b.angle = 0
    a.advance(0.1), b.advance(0.1)
    assert 0 < a.angle * 1.9 < b.angle
    assert pc.fans.frames.isActive()
    pc.go("about")
    assert not pc.fans.frames.isActive() and not pc.fans.poll.isActive()   # nothing runs once the page is out of sight


def test_no_motion_when_animations_are_off(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert not F.still()
    (tmp_path / "kdeglobals").write_text("[General]\nx=1\n[KDE]\nAnimationDurationFactor=0\n")
    assert F.still()


def test_a_curve_by_keyboard_and_save(pc):
    p, c = pc.fans, pc.fans.cards[fan(1)["id"]]
    pick(c.mode, "curve")
    assert c.curve_box.isVisible() and c.sensor.currentData() == CPU["id"] and p.save_button.isEnabled()
    c.presets["Quiet"].click()
    dot = c.curve.dots[1]
    QTest.keyClick(dot, Qt.Key_Up)
    QTest.keyClick(dot, Qt.Key_Right, Qt.ShiftModifier)
    assert c.curve.points[1] == (65, 36) and dot.accessibleName() == "Point 2 of 4: 65 °C, 36 %"
    for _ in range(40):
        QTest.keyClick(dot, Qt.Key_PageUp)
        QTest.keyClick(dot, Qt.Key_Right)
    assert c.curve.points[1] == (74, 60)                                   # never past the next point
    for _ in range(40):
        QTest.keyClick(c.curve.dots[0], Qt.Key_PageDown)
    assert c.curve.points[0][1] == F.MIN
    p.save_button.click()
    assert pc.asked[-1] == ("apply", f"fan={fan(1)['id']} sensor={CPU['id']} mode=curve points=45:25,74:60,75:60,85:100\n")
    assert not p.save_button.isEnabled()


def test_dragging_a_point(pc):
    c = pc.fans.cards[fan(1)["id"]]
    pick(c.mode, "curve")
    QApplication.processEvents()
    dot, before = c.curve.dots[2], c.curve.points[2]
    QTest.mousePress(dot, Qt.LeftButton, Qt.NoModifier, QPoint(13, 13))
    QTest.mouseMove(dot, QPoint(13, -17))
    QTest.mouseRelease(dot, Qt.LeftButton)
    assert c.curve.points[2][1] > before[1] and abs(c.curve.points[2][0] - before[0]) <= 1


def test_fixed_speed_and_all_automatic(pc):
    p, c = pc.fans, pc.fans.cards[fan(2)["id"]]
    pick(c.mode, "fixed")
    pick(c.sensor, BOARD["id"])
    c.fixed.setValue(5)
    assert c.fixed.value() == F.MIN
    c.fixed.setValue(65)
    p.save_button.click()
    assert pc.asked[-1] == ("apply", f"fan={fan(2)['id']} sensor={BOARD['id']} mode=fixed percent=65\n")
    p.auto_button.click()
    assert pc.asked[-1] == ("auto", "")


def test_choices_being_made_are_not_overwritten(pc):
    p, c = pc.fans, pc.fans.cards[fan(1)["id"]]
    pick(c.mode, "fixed")
    pc.now["fans"][0]["rpm"] = 1500
    pc.now["temps"].append({**BOARD, "id": "new", "label": "Motherboard 2"})
    p.show_status(pc.now)
    assert p.cards[fan(1)["id"]] is c and c.mode.currentData() == "fixed" and "1,500" in c.big.text()


def test_says_why_a_fan_was_handed_back(pc):
    pc.now["fans"][0].update(mode="fixed", sensor=CPU["id"], fixed=50, state="back", note="It isn't turning.", rpm=0)
    pc.fans.known = None
    pc.fans.show_status(pc.now)
    c = pc.fans.cards[fan(1)["id"]]
    assert c.big.text() == "Not turning" and c.note.text() == "Back on automatic. It isn't turning."
    assert pc.fans.save_button.isEnabled()                                 # so it can be tried again
    pc.now["fans"][0].update(state="full", note="Processor is at 91 °C", rpm=1500)
    pc.fans.show_status(pc.now)
    assert c.note.text() == "Full speed for safety: Processor is at 91 °C."


def test_a_pc_without_fans(pc):
    pc.now["fans"], pc.now["temps"] = [], []
    pc.fans.known = None
    pc.fans.show_status(pc.now)
    assert pc.fans.none.isVisible() and not pc.fans.buttons.isVisible() and not pc.fans.heat_box.isVisible()
    pc.fans.find()
    assert pc.asked[-1][0] == "said" and "No more fans" in pc.asked[-1][1]


def test_cancelled_password_keeps_the_choice(pc, monkeypatch):
    c = pc.fans.cards[fan(1)["id"]]
    pick(c.mode, "fixed")
    monkeypatch.setattr(F, "manage", lambda *a: (126, "dismissed"))
    pc.fans.save_button.click()
    assert pc.fans.save_button.isEnabled() and not pc.asked
    monkeypatch.setattr(F, "manage", lambda *a: (127, "Not authorized"))
    pc.fans.find()
    assert pc.asked[-1] == ("warned", "Nothing was changed. Your password is needed for this.")
    monkeypatch.setattr(F, "manage", lambda *a: (1, "future-fan: there is no fan x"))
    pc.fans.save_button.click()
    assert pc.asked[-1] == ("warned", "Nothing was changed. there is no fan x")


def test_program_missing(monkeypatch):
    monkeypatch.setattr(F, "PROGRAM", "no-such-program")
    assert F.read_status() == {"fans": [], "temps": []}


def test_found_by_searching(pc):
    pc.find.setText("noisy")
    assert A.PAGES[pc.nav.currentRow()][0] == "fans"


def test_floor_matches_the_engine():
    # the same number in both places
    src = Path(__file__).resolve().parents[2] / "future-fan-src" / "config.rs"
    if src.exists():
        assert f"pub const MIN: u8 = {F.MIN};" in src.read_text()


def test_pictures(pc, tmp_path):
    out = os.environ.get("FAN_PICTURES")
    if not out:
        pytest.skip("only when asked")
    pc.resize(1280, 960)
    pc.now["fans"] = [fan(2, label="Processor fan", mode="curve", sensor=CPU["id"], points=F.PRESETS["Balanced"], state="running"),
                      fan(1, label="Front case fan", mode="fixed", sensor=BOARD["id"], fixed=45, state="running"),
                      fan(3, label="Graphics card fan", control=False, why="Its speed can be read but not changed.")]
    for mode in ("light", "dark"):
        if A.theme:
            A.theme.save(A.theme.Look(mode=mode))
            pc.look = A.theme.load()
            A.theme.apply(QApplication.instance())
            pc._style()
        pc.show_page(pc.nav.currentRow())
        p = pc.pages["fans"].findChild(F.FansPanel)
        until(lambda: p.known is not None)
        for _ in range(20):
            QApplication.processEvents()
            time.sleep(0.02)
        pc.grab().save(f"{out}/fans-{mode}.png")
