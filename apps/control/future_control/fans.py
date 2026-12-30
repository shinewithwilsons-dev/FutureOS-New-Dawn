# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Fans and temperature: what future-fan reads, drawn with fans that turn, and how each fan should run."""
from __future__ import annotations

import configparser
import json
import os
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAccessible, QAccessibleEvent, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
                               QProgressBar, QPushButton, QSizePolicy, QSlider, QVBoxLayout, QWidget)
from future_lang import tr

PROGRAM = "future-fan"
MANAGE = "/usr/libexec/future-fan-manage"
NO_FANS = "This PC doesn't let FutureOS New Dawn read its fans."
MIN = 25                                  # kept in step with future-fan's own floor, which is the one that counts
COOLEST, HOTTEST = 20, 90
PRESETS = {
    "Quiet": [(45, 25), (60, 35), (75, 60), (85, 100)],
    "Balanced": [(40, 30), (55, 45), (70, 70), (82, 100)],
    "Full": [(20, 100), (90, 100)],
}
AMBER, RED = "#c77700", "#c62828"
PLAIN = {"bg": "#f6f7f9", "surface": "#ffffff", "line": "#e2e5ea", "ink": "#16191d", "muted": "#5d6673", "faint": "#8a93a0",
         "accent": "#f26b3a"}                 # when the FutureOS New Dawn look isn't installed


# ------------------------------------------------------------------ talking to future-fan
def read_status() -> dict:
    """Fans and temperatures now. Empty lists if the PC shows none, or the program isn't there."""
    try:
        p = subprocess.run([PROGRAM, "status", "--json"], capture_output=True, text=True, timeout=12)
        d = json.loads(p.stdout)
        return d if isinstance(d.get("fans"), list) and isinstance(d.get("temps"), list) else {"fans": [], "temps": []}
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return {"fans": [], "temps": []}


def manage(action: str, text: str = "") -> tuple[int, str]:
    """Run one of the changes that need the password. Returns (exit code, what it said)."""
    try:
        p = subprocess.run(["pkexec", MANAGE, action], input=text, capture_output=True, text=True, timeout=180)
        return p.returncode, (p.stderr if p.returncode else p.stdout).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def rule_line(fan: str, mode: str, sensor: str | None, points, percent: int) -> str:
    """One fan's setting as future-fan reads it; "" means automatic."""
    if mode == "auto" or not sensor:
        return ""
    if mode == "fixed":
        return f"fan={fan} sensor={sensor} mode=fixed percent={percent}"
    return f"fan={fan} sensor={sensor} mode=curve points=" + ",".join(f"{t}:{d}" for t, d in points)


def speed(points, c: float) -> float:
    if c <= points[0][0]:
        return points[0][1]
    for (t0, d0), (t1, d1) in zip(points, points[1:]):
        if c <= t1:
            return d0 + (c - t0) / (t1 - t0) * (d1 - d0)
    return points[-1][1]


def heat(t: dict) -> str:
    """How worrying a temperature is: "", "warm" or "hot"."""
    return "hot" if t["celsius"] >= t["limit"] else "warm" if t["celsius"] >= t["limit"] - 12 else ""


def turns(rpm: int | None) -> float:
    """Turns a second to draw. In step with the real speed, but slow enough for the eye to see it as turning."""
    return min(2.0, (rpm or 0) / 1500)


def still() -> bool:
    """Has the user switched animations off (System Settings > Animations: Instant)?"""
    c = configparser.ConfigParser(strict=False, interpolation=None)
    p = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "kdeglobals"
    try:
        c.read_string(p.read_text(errors="replace"))
        return float(c.get("KDE", "AnimationDurationFactor", fallback="1")) == 0
    except (OSError, ValueError, configparser.Error):
        return False


# ------------------------------------------------------------------ a fan that turns
class Dial(QWidget):
    """A case fan, drawn. Turns in step with the real one.

    The seven blades are alike, so a seventh of a turn looks like none at all: a few pictures, drawn once and shown
    in order, make a whole turn for next to no work."""
    STEPS = 12
    pictures: dict = {}

    def __init__(self, colours: dict) -> None:
        super().__init__()
        self.c, self.rpm, self.angle, self.shown = colours, None, 0.0, -1
        self.setFixedSize(132, 132)
        self.setAttribute(Qt.WA_OpaquePaintEvent)               # so the card behind isn't painted again each time

    def step(self) -> int:
        return int(self.angle * 7 / 360 * self.STEPS) % self.STEPS

    def advance(self, seconds: float) -> None:
        if self.rpm:
            self.angle = (self.angle + 360 * turns(self.rpm) * seconds) % 360
            if self.step() != self.shown:
                self.update()

    def picture(self, step: int) -> QPixmap:
        ratio = self.devicePixelRatioF()
        colour = self.c["accent"] if self.rpm else self.c["faint"]
        key = (step, ratio, colour, self.c["bg"], self.c["surface"], self.c["line"])
        if key not in self.pictures:
            if len(self.pictures) > 200:
                self.pictures.clear()
            pm = QPixmap(round(132 * ratio), round(132 * ratio))
            pm.setDevicePixelRatio(ratio)
            pm.fill(QColor(self.c["surface"]))
            self._draw(pm, QColor(colour), 360 / 7 * step / self.STEPS)
            self.pictures[key] = pm
        return self.pictures[key]

    def _draw(self, pm: QPixmap, colour: QColor, angle: float) -> None:
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        line = QColor(self.c["line"])
        p.setPen(QPen(line, 1.5))
        p.setBrush(QColor(self.c["bg"]))
        p.drawRoundedRect(QRectF(2, 2, 128, 128), 16, 16)
        p.setBrush(line)
        p.setPen(Qt.NoPen)
        for x in (15, 117):
            for y in (15, 117):
                p.drawEllipse(QPointF(x, y), 4, 4)
        p.setBrush(QColor(self.c["surface"]))
        p.setPen(QPen(line, 2))
        p.drawEllipse(QPointF(66, 66), 57, 57)
        p.translate(66, 66)
        p.rotate(angle)
        blade = QPainterPath(QPointF(8, -13))
        blade.cubicTo(6, -34, 14, -48, 26, -47)
        blade.cubicTo(38, -40, 43, -30, 44, -21)
        blade.cubicTo(34, -24, 22, -18, 15, -4)
        blade.closeSubpath()
        light = QColor(colour)
        light.setAlpha(150)
        shade = QLinearGradient(12, -30, 40, -30)               # lit from one edge, so the turning can be seen
        shade.setColorAt(0, colour)
        shade.setColorAt(1, light)
        p.setPen(Qt.NoPen)
        p.setBrush(shade)
        for _ in range(7):
            p.drawPath(blade)
            p.rotate(360 / 7)
        p.rotate(-angle)
        p.setBrush(colour.darker(125))
        p.drawEllipse(QPointF(0, 0), 17, 17)
        p.setBrush(QColor(255, 255, 255, 90))
        p.drawEllipse(QPointF(-4, -5), 6, 5)
        p.end()

    def paintEvent(self, _e) -> None:
        self.shown = self.step()
        p = QPainter(self)
        p.drawPixmap(0, 0, self.picture(self.shown))
        p.end()


# ------------------------------------------------------------------ the curve
class Point(QAbstractButton):
    """One point of the curve. Drag it, or focus it and use the arrow keys."""

    def __init__(self, curve: "Curve", i: int) -> None:
        super().__init__(curve)
        self.curve, self.i = curve, i
        self.setFixedSize(26, 26)
        self.setCursor(Qt.SizeAllCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleDescription(tr("Left and right change the temperature, up and down change the speed."))

    def words(self) -> None:
        t, d = self.curve.points[self.i]
        name = tr("Point {i_1} of {curve_points}: {t} °C, {d} %", i_1=self.i + 1, curve_points=len(self.curve.points), t=t, d=d)
        if name != self.accessibleName():
            self.setAccessibleName(tr(name))
            self.setToolTip(tr(name))
            if self.hasFocus():
                QAccessible.updateAccessibility(QAccessibleEvent(self, QAccessible.NameChanged))

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = self.curve.c
        if self.hasFocus():
            p.setPen(QPen(QColor(c["ink"]), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(13, 13), 11.5, 11.5)
        p.setPen(QPen(QColor(c["accent"]), 3))
        p.setBrush(QColor(c["surface"]))
        p.drawEllipse(QPointF(13, 13), 7, 7)
        p.end()

    def mouseMoveEvent(self, e) -> None:
        if e.buttons() & Qt.LeftButton:
            self.curve.move_point(self.i, *self.curve.value(QPointF(self.mapToParent(e.position().toPoint()))))

    def keyPressEvent(self, e) -> None:
        step = 5 if e.modifiers() & Qt.ShiftModifier else 1
        dt, dd = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, step), Qt.Key_Down: (0, -step),
                  Qt.Key_PageUp: (0, 10), Qt.Key_PageDown: (0, -10)}.get(e.key(), (0, 0))
        if not (dt or dd):
            return super().keyPressEvent(e)
        t, d = self.curve.points[self.i]
        self.curve.move_point(self.i, t + dt, d + dd)


class Curve(QWidget):
    """Temperature along the bottom, fan speed up the side."""
    changed = Signal()

    def __init__(self, colours: dict, points) -> None:
        super().__init__()
        self.c, self.now, self.points, self.dots = colours, None, [], []
        self.setMinimumSize(320, 190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(tr("Fan speed for each temperature"))
        self.set_points(points)

    def set_points(self, points) -> None:
        self.points = [tuple(p) for p in points]
        while len(self.dots) > len(self.points):
            dot = self.dots.pop()
            dot.hide()
            dot.deleteLater()
        while len(self.dots) < len(self.points):
            dot = Point(self, len(self.dots))
            dot.show()
            self.dots.append(dot)
        self.place()

    def area(self) -> QRectF:
        return QRectF(44, 12, self.width() - 60, self.height() - 42)

    def spot(self, t: float, d: float) -> QPointF:
        a = self.area()
        return QPointF(a.left() + (t - COOLEST) / (HOTTEST - COOLEST) * a.width(), a.bottom() - d / 100 * a.height())

    def value(self, at: QPointF) -> tuple[int, int]:
        a = self.area()
        return (round(COOLEST + (at.x() - a.left()) / a.width() * (HOTTEST - COOLEST)),
                round((a.bottom() - at.y()) / a.height() * 100))

    def move_point(self, i: int, t: int, d: int) -> None:
        """Move one point, never past its neighbours: a hotter PC can't get a slower fan."""
        before = self.points[i - 1] if i else (COOLEST - 1, MIN)
        after = self.points[i + 1] if i + 1 < len(self.points) else (HOTTEST + 1, 100)
        new = (max(before[0] + 1, min(after[0] - 1, t)), max(before[1], min(after[1], d)))
        if new != self.points[i]:
            self.points[i] = new
            self.place()
            self.changed.emit()

    def set_now(self, celsius: float | None) -> None:
        if celsius != self.now:
            self.now = celsius
            self.update()

    def place(self) -> None:
        for dot, (t, d) in zip(self.dots, self.points):
            at = self.spot(t, d)
            dot.move(round(at.x()) - 13, round(at.y()) - 13)
            dot.words()
        self.update()

    def resizeEvent(self, _e) -> None:
        self.place()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        a, muted = self.area(), QColor(self.c["muted"])
        f = QFont(self.font())
        f.setPixelSize(12)
        p.setFont(f)
        for d in (0, 25, 50, 75, 100):
            y = self.spot(COOLEST, d).y()
            p.setPen(QPen(QColor(self.c["line"]), 1))
            p.drawLine(QPointF(a.left(), y), QPointF(a.right(), y))
            p.setPen(muted)
            p.drawText(QRectF(0, y - 9, 38, 18), Qt.AlignRight | Qt.AlignVCenter, f"{d} %")
        for t in range(COOLEST, HOTTEST + 1, 10):
            x = self.spot(t, 0).x()
            p.setPen(muted)
            p.drawText(QRectF(x - 22, a.bottom() + 8, 44, 18), Qt.AlignCenter, f"{t} °C")
        path = QPainterPath(self.spot(COOLEST, self.points[0][1]))
        for t, d in self.points:
            path.lineTo(self.spot(t, d))
        path.lineTo(self.spot(HOTTEST, self.points[-1][1]))
        under = QPainterPath(path)
        under.lineTo(a.bottomRight())
        under.lineTo(a.bottomLeft())
        under.closeSubpath()
        soft = QColor(self.c["accent"])
        soft.setAlpha(36)
        p.fillPath(under, soft)
        p.setPen(QPen(QColor(self.c["accent"]), 3))
        p.drawPath(path)
        if self.now is not None:
            at = self.spot(max(COOLEST, min(HOTTEST, self.now)), speed(self.points, self.now))
            p.setPen(QPen(QColor(self.c["ink"]), 1.5, Qt.DashLine))
            p.drawLine(QPointF(at.x(), a.top()), QPointF(at.x(), a.bottom()))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.c["ink"]))
            p.drawEllipse(at, 4.5, 4.5)
        p.end()


# ------------------------------------------------------------------ one fan
def text(words: str = "", role: str = "") -> QLabel:
    w = QLabel(tr(words))
    w.setWordWrap(True)
    w.setTextFormat(Qt.PlainText)
    if role:
        w.setProperty("role", role)
    return w


class FanCard(QFrame):
    changed = Signal()

    def __init__(self, colours: dict, fan: dict, temps: list[dict]) -> None:
        super().__init__()
        self.setProperty("role", "card")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.id, self.control = fan["id"], fan["control"]
        self.saved_mode = fan["mode"]
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(18)
        self.dial = Dial(colours)
        top.addWidget(self.dial, 0, Qt.AlignTop)
        facts = QVBoxLayout()
        facts.setSpacing(4)
        facts.addWidget(text(fan["label"]))
        self.big, self.linked, self.note = text("", "big"), text("", "muted"), text("", "warn")
        facts.addWidget(self.big)
        facts.addWidget(self.linked)
        facts.addWidget(self.note)
        facts.addStretch()
        top.addLayout(facts, 1)
        v.addLayout(top)
        if self.control:
            self._controls(v, colours, fan, temps)
        else:
            v.addWidget(text(fan["why"], "muted"))
        self.saved, self.asleep = self.rule(), False
        self.show_now(fan, temps)

    def _controls(self, v, colours, fan, temps) -> None:
        row = QGridLayout()
        row.setHorizontalSpacing(12)
        self.mode = QComboBox()
        for key, words in (("auto", "Automatic (the PC decides)"), ("curve", "Follow the temperature"), ("fixed", "Fixed speed")):
            self.mode.addItem(words, key)
        self.sensor = QComboBox()
        for t in temps:
            self.sensor.addItem(t["label"], t["id"])
        if fan["sensor"] and self.sensor.findData(fan["sensor"]) < 0:
            self.sensor.addItem("A sensor that isn't answering", fan["sensor"])
        first = next((t["id"] for t in temps if t["kind"] == "cpu"), None)
        self.sensor.setCurrentIndex(max(0, self.sensor.findData(fan["sensor"] or first)))
        for i, (words, w) in enumerate((("How it runs", self.mode), ("Temperature to watch", self.sensor))):
            lab = text(words, "muted")
            lab.setBuddy(w)
            w.setAccessibleName(f"{fan['label']}: {words.lower()}")
            row.addWidget(lab, 0, i)
            row.addWidget(w, 1, i)
            row.setColumnStretch(i, 1)
        self.sensor_label = row.itemAtPosition(0, 1).widget()
        v.addLayout(row)
        self.curve_box = QWidget()
        cv = QVBoxLayout(self.curve_box)
        cv.setContentsMargins(0, 0, 0, 0)
        presets = QHBoxLayout()
        self.presets = {}
        for name in PRESETS:
            b = QPushButton(tr(name))
            b.setAccessibleName(tr("{fan_label}: {name} curve", fan_label=fan['label'], name=name))
            b.clicked.connect(lambda _=False, n=name: self.preset(n))
            presets.addWidget(b)
            self.presets[name] = b
        presets.addStretch()
        cv.addLayout(presets)
        self.curve = Curve(colours, fan["points"] or PRESETS["Balanced"])
        self.curve.changed.connect(self.changed)
        cv.addWidget(self.curve)
        cv.addWidget(text("Drag a point, or press Tab to reach it and use the arrow keys.", "muted"))
        v.addWidget(self.curve_box)
        self.fixed_box = QWidget()
        fh = QHBoxLayout(self.fixed_box)
        fh.setContentsMargins(0, 0, 0, 0)
        self.fixed = QSlider(Qt.Horizontal)
        self.fixed.setRange(MIN, 100)
        self.fixed.setMinimumHeight(26)
        self.fixed.setPageStep(5)
        self.fixed.setValue(fan["fixed"] or 50)
        self.fixed.setAccessibleName(tr("{fan_label}: speed in percent", fan_label=fan['label']))
        self.fixed_words = text(f"{self.fixed.value()} %")
        self.fixed_words.setMinimumWidth(56)
        self.fixed.valueChanged.connect(lambda n: (self.fixed_words.setText(f"{n} %"), self.changed.emit()))
        fh.addWidget(self.fixed, 1)
        fh.addWidget(self.fixed_words)
        v.addWidget(self.fixed_box)
        self.mode.setCurrentIndex(max(0, self.mode.findData(fan["mode"])))
        self.mode.currentIndexChanged.connect(lambda _i: self._mode())
        self.sensor.currentIndexChanged.connect(lambda _i: self.changed.emit())
        self._show_mode()

    def _mode(self) -> None:
        self._show_mode()
        self.changed.emit()

    def _show_mode(self) -> None:
        m = self.mode.currentData()
        self.curve_box.setVisible(m == "curve")
        self.fixed_box.setVisible(m == "fixed")
        self.sensor.setVisible(m != "auto")
        self.sensor_label.setVisible(m != "auto")

    def preset(self, name: str) -> None:
        self.curve.set_points(PRESETS[name])
        self.changed.emit()

    def rule(self) -> str:
        if not self.control:
            return ""
        return rule_line(self.id, self.mode.currentData(), self.sensor.currentData(), self.curve.points, self.fixed.value())

    def show_now(self, fan: dict, temps: list[dict]) -> None:
        rpm, pc = fan["rpm"], fan["percent"]
        self.dial.rpm = rpm if rpm is not None else (pc or 0) * 20      # no RPM from this driver: turn by its percent
        self.dial.update()
        words = "Not turning" if rpm == 0 else f"{rpm:,} RPM" if rpm is not None else f"{pc} %" if pc is not None else "Unknown"
        self.big.setText(words)
        self.dial.setAccessibleName(f"{fan['label']}, {words}")
        followed = self.sensor.currentData() if self.control and self.mode.currentData() != "auto" else None
        t = next((t for t in temps if t["id"] == followed), None) if followed else \
            next((t for t in temps if t["kind"] == ("gpu" if "raphics" in fan["label"] else "cpu")), None)
        self.linked.setText("\n".join(x for x in (tr("Running at {pc} %", pc=pc) if rpm and pc is not None else "",
                                                  f"{t['label']}: {t['celsius']:.0f} °C" if t else "") if x))
        if self.control:
            self.curve.set_now(t["celsius"] if t and followed else None)
        note = {"full": tr("Full speed for safety: {why}.", why=fan["note"]), "back": tr("Back on automatic. {why}", why=fan["note"]),
                "stopped": tr("Your setting isn't running, so the PC decides. Press Save to start it again."),
                "waiting": tr("Getting ready…")}.get(fan["state"], "")
        self.asleep = fan["state"] in ("stopped", "back")
        self.note.setText(note)
        self.note.setVisible(bool(note))


# ------------------------------------------------------------------ the page
class Reader(QObject):
    got = Signal(object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.busy = False

    def ask(self) -> None:
        if self.busy:
            return
        self.busy = True

        def work() -> None:
            d = read_status()
            try:
                self.busy = False
                self.got.emit(d)
            except RuntimeError:
                pass                       # the page was closed meanwhile
        threading.Thread(target=work, daemon=True).start()


class FansPanel(QWidget):
    """Everything on the page below its title. `host` is the Control Centre window."""

    def __init__(self, host, colours: dict) -> None:
        super().__init__()
        self.host, self.c, self.cards, self.temps_seen = host, colours, {}, []
        self.still, self.last, self.known = still(), time.monotonic(), None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(14)
        self.wait_words = text("Looking at the fans…", "muted")
        v.addWidget(self.wait_words)
        self.none = QFrame()
        self.none.setProperty("role", "card")
        nv = QVBoxLayout(self.none)
        nv.setContentsMargins(18, 14, 18, 14)
        nv.addWidget(text(NO_FANS, "big"))
        nv.addWidget(text("Laptops and virtual PCs often keep their fans to themselves. On a desktop PC, FutureOS New Dawn can look "
                          "for the motherboard's fan sensors. They are remembered if it finds any.", "muted"))
        find = QPushButton(tr("Look for fans"))
        find.clicked.connect(lambda: self.find())
        nv.addWidget(find, 0, Qt.AlignLeft)
        self.none.hide()
        v.addWidget(self.none)
        self.columns, row = [], QHBoxLayout()
        row.setSpacing(14)
        for _ in range(2):
            col = QVBoxLayout()
            col.setSpacing(14)
            col.setAlignment(Qt.AlignTop)
            row.addLayout(col, 1)
            self.columns.append(col)
        v.addLayout(row)
        self.buttons = QWidget()
        h = QHBoxLayout(self.buttons)
        h.setContentsMargins(0, 0, 0, 0)
        self.save_button = QPushButton(tr("Save"))
        self.save_button.setProperty("role", "primary")
        self.save_button.clicked.connect(lambda: self.save())
        self.auto_button = QPushButton(tr("Put every fan on automatic"))
        self.auto_button.clicked.connect(lambda: self.all_auto())
        self.more = QPushButton(tr("Look for more fans"))
        self.more.clicked.connect(lambda: self.find())
        for b in (self.save_button, self.auto_button, self.more):
            h.addWidget(b)
        h.addStretch()
        self.buttons.hide()
        v.addWidget(self.buttons)
        self.safety = text(tr("For safety, a fan you control never goes below {low} %, and runs at full speed if the processor, the graphics "
                              "card or the temperature it follows gets too hot. If anything goes wrong, the PC's own control takes over again.", low=MIN), "muted")
        self.safety.hide()
        v.addWidget(self.safety)
        self.heat_box = QFrame()
        self.heat_box.setProperty("role", "card")
        hv = QVBoxLayout(self.heat_box)
        hv.setContentsMargins(18, 14, 18, 14)
        hv.addWidget(text("Temperatures"))
        self.heat_grid = QGridLayout()
        self.heat_grid.setHorizontalSpacing(14)
        self.heat_grid.setColumnStretch(1, 1)
        hv.addLayout(self.heat_grid)
        self.heat_rows: list = []
        self.heat_box.hide()
        v.addWidget(self.heat_box)
        self.reader = Reader(self)
        self.reader.got.connect(self.show_status)
        self.poll = QTimer(self)
        self.poll.setInterval(2000)
        self.poll.timeout.connect(self.look)
        self.frames = QTimer(self)
        self.frames.setInterval(40)
        self.frames.timeout.connect(self.frame)

    # ----- only while someone can see it
    def seen(self) -> bool:
        win = self.window()
        handle = win.windowHandle()
        return self.isVisible() and not win.isMinimized() and (handle is None or handle.isExposed())

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.still = still()
        self.reader.ask()
        self.poll.start()
        self.last = time.monotonic()
        if not self.still:
            self.frames.start()

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        self.poll.stop()
        self.frames.stop()

    def look(self) -> None:
        if self.seen():
            self.reader.ask()

    def frame(self) -> None:
        now = time.monotonic()
        gone, self.last = min(0.1, now - self.last), now
        if self.seen():
            for card in self.cards.values():
                card.dial.advance(gone)

    # ----- showing
    def show_status(self, d: dict) -> None:
        self.wait_words.hide()
        fans, temps = d["fans"], sorted(d["temps"], key=lambda t: -t["celsius"])
        by_kind = sorted(d["temps"], key=lambda t: ("cpu", "gpu", "board", "disk").index(t["kind"]))
        shape = ([(f["id"], f["control"]) for f in fans], sorted(t["id"] for t in temps))
        if self.known is None or (shape != self.known and not self.dirty()):
            self.known = shape
            for card in self.cards.values():
                card.hide()
                card.deleteLater()
            self.cards = {}
            for i, f in enumerate(fans):
                card = FanCard(self.c, f, by_kind)
                card.changed.connect(self.edited)
                self.cards[f["id"]] = card
                self.columns[i % 2].addWidget(card)
        else:
            for f in fans:
                if f["id"] in self.cards:
                    self.cards[f["id"]].show_now(f, temps)
        can = any(f["control"] for f in fans)
        self.none.setVisible(not fans)
        self.buttons.setVisible(bool(fans))
        self.save_button.setVisible(can)
        self.auto_button.setVisible(can)
        self.safety.setVisible(can)
        self.edited()
        self.show_heat(temps)

    def show_heat(self, temps: list[dict]) -> None:
        temps = temps[:14]
        while len(self.heat_rows) < len(temps):
            i, bar = len(self.heat_rows), QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setFixedHeight(8)
            row = (text(), bar, text())
            row[0].setWordWrap(False)
            row[2].setWordWrap(False)
            for j, w in enumerate(row):
                self.heat_grid.addWidget(w, i, j)
            self.heat_rows.append(row)
        for i, (name, bar, value) in enumerate(self.heat_rows):
            on = i < len(temps)
            for w in (name, bar, value):
                w.setVisible(on)
            if not on:
                continue
            t = temps[i]
            state = heat(t)
            colour = {"hot": RED, "warm": AMBER}.get(state, "")
            words = f"{t['celsius']:.0f} °C" + {"hot": "  Too hot", "warm": "  Warm"}.get(state, "")
            name.setText(t["label"] + (tr("  (hottest)") if i == 0 and len(temps) > 1 else ""))
            value.setText(words)
            bold = "font-weight: 700;" if i == 0 else ""
            name.setStyleSheet(bold)
            value.setStyleSheet(bold + (f"color: {colour};" if colour else ""))
            bar.setValue(round(t["celsius"]))
            bar.setStyleSheet(f"QProgressBar::chunk {{ background: {colour}; border-radius: 4px; }}" if colour else "")
            bar.setAccessibleName(f"{t['label']}, {words}")
        self.heat_box.setVisible(bool(temps))

    # ----- changing
    def dirty(self) -> bool:
        return any(c.rule() != c.saved for c in self.cards.values())

    def edited(self) -> None:
        asleep = any(c.asleep and c.saved for c in self.cards.values())
        self.save_button.setEnabled(self.dirty() or asleep)

    def _do(self, action: str, lines: str = "") -> bool:
        code, said = self.host.wait(manage, action, lines)
        if code == 0:
            return True
        self._sorry(code, said)
        return False

    def _sorry(self, code: int, said: str) -> None:
        if code != 126:                           # 126: the user closed the password box, so there's nothing to say
            QMessageBox.warning(self, tr("Fans"), tr("Nothing was changed. ") + (tr("Your password is needed for this.")
                                if code == 127 else said.removeprefix("future-fan: ")))

    def save(self) -> None:
        lines = [r for r in (c.rule() for c in self.cards.values()) if r]
        if self._do("apply", "\n".join(lines) + "\n"):
            for c in self.cards.values():
                c.saved = c.rule()
            self.reader.ask()
            self.edited()

    def all_auto(self) -> None:
        if self._do("auto"):
            self.known = None
            self.reader.ask()

    def find(self) -> None:
        code, said = self.host.wait(manage, "find")
        if code:
            self._sorry(code, said)
        elif said.isdigit() and int(said):
            self.known = None
            self.reader.ask()
        else:
            QMessageBox.information(self, tr("Fans"), tr("No more fans were found. This PC may only run them by itself, "
                                    "and that's fine: they still speed up when it gets hot."))
