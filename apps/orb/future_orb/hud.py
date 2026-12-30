# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The command screen: Ultron, this PC and its protection on one full screen, built around a glowing core.

Everything is drawn here (no pictures), at 1600 x 900 and scaled to fit. The still parts are drawn once into a
picture; only the core moves, and only while this window is in front, so it costs little on a small PC.
"""
from __future__ import annotations

import math
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QBrush, QColor, QDesktopServices, QFont, QFontDatabase, QKeySequence, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient, QShortcut)
from PySide6.QtWidgets import QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, \
    QStackedWidget, QVBoxLayout, QWidget

from . import commands, hudconf, music, sysinfo, voiceconf
from .hudpages import BLUE, GREEN, PALE, RED, Background, SecurityPage, SystemPage, TasksPage, clock
from future_lang import tr

W, H = 1600, 900
FRAME_MS = 50               # the core: 20 pictures a second
CX, CY = 800, 420           # its middle
STATE = {"off": "CLICK TO TALK", "starting": "GETTING READY", "listening": "LISTENING", "hearing": "LISTENING",
         "thinking": "THINKING", "speaking": "SPEAKING"}
CORE = {"listening": GREEN, "hearing": GREEN, "thinking": BLUE, "starting": BLUE, "speaking": "#ffb547"}
DOCK_LEFT = [("Wr", "Future Write"), ("Sh", "Future Sheets"), ("Sl", "Future Slides"), ("No", "Future Notes"),
             ("Ma", "Future Mail"), ("Ca", "Future Calendar"), ("=", "Future Calculator")]
DOCK_RIGHT = [("Ph", "Future Photo"), ("Cu", "Future Cut"), ("Mu", "Future Music"), ("Pd", "Future PDF"),
              ("St", "Steam"), (">_", "Konsole"), ("Bk", "Backup")]
OPENING = "Ultron is opening something"      # the KWin script looks for these words
_family = ""


def family() -> str:
    """Oxanium, the square display font that comes with the Orb (SIL Open Font License)."""
    global _family
    if not _family:
        i = QFontDatabase.addApplicationFont(str(Path(__file__).with_name("fonts") / "Oxanium.ttf"))
        names = QFontDatabase.applicationFontFamilies(i) if i >= 0 else []
        _family = names[0] if names else "DejaVu Sans"
    return _family


def font(px: float, bold: bool = False) -> QFont:
    f = QFont(family())
    f.setPixelSize(max(1, round(px)))
    f.setWeight(QFont.Bold if bold else QFont.Medium)
    return f


def col(name: str, alpha: int = 255) -> QColor:
    c = QColor(name)
    c.setAlpha(alpha)
    return c


def glow(p: QPainter, path: QPainterPath, colour: str, width: float, spread: float = 14) -> None:
    """A lit tube: wide faint strokes under a narrow bright one."""
    p.setBrush(Qt.NoBrush)
    for k, a in ((1.0, 16), (0.6, 28), (0.3, 60)):
        p.setPen(QPen(col(colour, a), width + spread * k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    p.setPen(QPen(col(colour), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


def write(p: QPainter, r: QRectF, words: str, px: float, colour: str = PALE, align=Qt.AlignLeft | Qt.AlignVCenter,
          bold: bool = False, alpha: int = 255) -> None:
    p.setFont(font(px, bold))
    p.setPen(col(colour, alpha))
    p.drawText(r, align | Qt.TextSingleLine, p.fontMetrics().elidedText(words, Qt.ElideRight, int(r.width()) + 1))


def chip(r: QRectF, cut: float = 8) -> QPolygonF:
    """A rectangle with two corners cut off."""
    return QPolygonF([QPointF(r.left() + cut, r.top()), QPointF(r.right(), r.top()), QPointF(r.right(), r.bottom() - cut),
                      QPointF(r.right() - cut, r.bottom()), QPointF(r.left(), r.bottom()), QPointF(r.left(), r.top() + cut)])


def plate(p: QPainter, r: QRectF, edge: str = BLUE, cut: float = 8, strong: bool = False) -> None:
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor(18, 52, 76, 235))
    g.setColorAt(1, QColor(6, 18, 30, 235))
    p.setBrush(QBrush(g))
    p.setPen(QPen(col(edge, 230 if strong else 120), 1.6 if strong else 1))
    p.drawPolygon(chip(r, cut))


def graph(p: QPainter, r: QRectF, values, colour: str, top: float) -> None:
    n = len(values)
    if n < 2:
        return
    pts = [QPointF(r.left() + r.width() * i / (n - 1), r.bottom() - r.height() * min(1.0, v / top if top else 0))
           for i, v in enumerate(values)]
    p.setPen(Qt.NoPen)
    p.setBrush(col(colour, 60))
    p.drawPolygon(QPolygonF([r.bottomLeft(), *pts, r.bottomRight()]))
    p.setPen(QPen(col(colour), 1.3))
    p.setBrush(Qt.NoBrush)
    p.drawPolyline(QPolygonF(pts))


def bar(p: QPainter, r: QRectF, percent: float, colour: str = BLUE) -> None:
    p.setPen(Qt.NoPen)
    p.setBrush(col("#ffffff", 30))
    p.drawRect(r)
    p.setBrush(col(RED if percent >= 90 else colour))
    p.drawRect(QRectF(r.left(), r.top(), r.width() * min(100.0, max(0.0, percent)) / 100, r.height()))


# ------------------------------------------------------------------------------------------ parts
class Part(QAbstractButton):
    """Something on the screen at a place given in 1600 x 900 terms. draw() paints it at that size.
    Real buttons, so the Tab key, Enter and screen readers all work."""

    def __init__(self, hud, x, y, w, h, name: str, fn=None, tip: str = "") -> None:
        super().__init__(hud.stage)
        self.hud, self.place, self.name = hud, (x, y, w, h), name
        self.setAccessibleName(tr(name))
        self.setToolTip(tr(tip))
        if fn is None:
            self.setFocusPolicy(Qt.NoFocus)
            self.setAttribute(Qt.WA_TransparentForMouseEvents, not tip)
        else:
            self.setFocusPolicy(Qt.StrongFocus)
            self.setCursor(Qt.PointingHandCursor)
            self.clicked.connect(lambda: fn())
        self.live = fn is not None

    def sizeHint(self) -> QSize:
        return QSize(*self.place[2:])

    @property
    def hot(self) -> bool:
        return self.live and (self.underMouse() or self.by_keys)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.hud.scale, self.hud.scale)
        self.draw(p, *self.place[2:])
        if self.by_keys:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(col(PALE, 200), 1, Qt.DotLine))
            p.drawRect(QRectF(1, 1, self.place[2] - 2, self.place[3] - 2))

    def draw(self, p: QPainter, w: float, h: float) -> None:
        raise NotImplementedError

    by_keys = False                 # reached with the Tab key, so show where the focus is

    def focusInEvent(self, e) -> None:
        self.by_keys = e.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(e)

    def focusOutEvent(self, e) -> None:
        self.by_keys = False
        super().focusOutEvent(e)

    def enterEvent(self, e) -> None:
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e) -> None:
        self.update()
        super().leaveEvent(e)


class Link(Part):
    """A line of the lists beside the core."""

    def __init__(self, hud, x, y, name, fn, right: bool, tip="") -> None:
        super().__init__(hud, x, y, 190, 31, name, fn, tip)
        self.right = right

    def draw(self, p, w, h) -> None:
        cx = 14 if self.right else w - 14
        p.setPen(QPen(col(RED if self.hot else BLUE), 2))
        p.setBrush(col(BLUE, 120 if self.hot else 30))
        p.drawEllipse(QPointF(cx, h / 2), 7, 7)
        p.setBrush(col(PALE))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(cx, h / 2), 2.5, 2.5)
        r = QRectF(30, 0, w - 30, h) if self.right else QRectF(0, 0, w - 30, h)
        write(p, r, self.name.upper(), 17, "#ffffff" if self.hot else BLUE,
              (Qt.AlignLeft if self.right else Qt.AlignRight) | Qt.AlignVCenter, True)


class Slot(Part):
    """An app in the docks at the edges. Empty when the app isn't installed."""

    def __init__(self, hud, x, y, short, app) -> None:
        self.entry = commands.find_app(app)
        super().__init__(hud, x, y, 64, 66, app if self.entry else "Empty",
                         (lambda: hud.launch(commands.app_command(self.entry))) if self.entry else None,
                         tr("Open {app}", app=app) if self.entry else "")
        self.short = short

    def draw(self, p, w, h) -> None:
        r = QRectF(5, 4, w - 10, h - 8)
        plate(p, r, RED if self.hot else BLUE, 7, self.hot)
        if self.entry:
            write(p, QRectF(5, 8, w - 10, 30), self.short, 24, "#ffffff" if self.hot else BLUE, Qt.AlignCenter, True)
            write(p, QRectF(7, 40, w - 14, 14), self.name.replace("Future ", ""), 10, PALE, Qt.AlignCenter)


class DrivePart(Part):
    """One of the four drive bays round the core: a dial on the outside, the figures on the inside."""

    def __init__(self, hud, x, y, i: int, right: bool) -> None:
        super().__init__(hud, x, y, 290, 84, tr("Drive {i_1}", i_1=i + 1), self.open, "Open this drive")
        self.i, self.right = i, right

    @property
    def drive(self):
        d = self.hud.drive_list
        return d[self.i] if self.i < len(d) else None

    def open(self) -> None:
        if self.drive:
            self.hud.open_folder(self.drive.mount)

    def draw(self, p, w, h) -> None:
        d = self.drive
        pc = d.percent if d else 0
        c = QPointF(w - 40 if self.right else 40, h / 2)
        r = QRectF(c.x() - 30, c.y() - 30, 60, 60)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(col("#ffffff", 40), 6))
        p.drawEllipse(r)
        if d:
            p.setPen(QPen(col(RED if pc >= 90 else BLUE), 6, Qt.SolidLine, Qt.FlatCap))
            p.drawArc(r, 90 * 16, int(-360 * 16 * pc / 100))
        write(p, r, f"{pc}%" if d else "–", 15, PALE, Qt.AlignCenter, True)
        box = QRectF(6 if self.right else w - 206, 4, 200, h - 8)
        plate(p, box, RED if self.hot and d else BLUE, 8, self.hot and d is not None)
        write(p, QRectF(box.left() + 12, 8, 176, 24), (d.name if d else tr("Bay {i_1}", i_1=self.i + 1)).upper(), 17, "#ffffff" if d else "#6f8aa0",
              bold=True)
        bar(p, QRectF(box.left() + 12, 34, 176, 4), pc)
        if d:
            write(p, QRectF(box.left() + 12, 41, 176, 17), f"FREE  {sysinfo.size(d.free)}", 13, BLUE)
            write(p, QRectF(box.left() + 12, 58, 176, 17), f"SIZE  {sysinfo.size(d.total)}" + ("   USB" if d.removable else ""), 13, BLUE)
        else:
            write(p, QRectF(box.left() + 12, 44, 176, 20), "No drive", 13, "#6f8aa0")


class Glyph(Part):
    """A small round button with a drawn sign."""

    def __init__(self, hud, x, y, size, sign, name, fn) -> None:
        super().__init__(hud, x, y, size, size, name, fn, name)
        self.sign = sign

    def draw(self, p, w, h) -> None:
        p.translate(w / 2, h / 2)
        s = w / 2 - 6
        p.setPen(QPen(col("#ffffff" if self.hot else PALE), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(col(RED, 130 if self.hot else 0))
        if self.hot:
            p.drawEllipse(QPointF(0, 0), s + 3, s + 3)
        p.setBrush(Qt.NoBrush)
        k = s * 0.7
        r = QRectF(-k, -k, 2 * k, 2 * k)
        if self.sign == "power":
            p.drawArc(r, 125 * 16, 290 * 16)
            p.drawLine(QPointF(0, -k * 1.15), QPointF(0, -k * 0.1))
        elif self.sign == "restart":
            p.drawArc(r, 60 * 16, 290 * 16)
            p.drawPolyline(QPolygonF([QPointF(k * 0.05, -k * 1.35), QPointF(k * 0.55, -k * 0.85), QPointF(0, -k * 0.45)]))
        elif self.sign == "leave":
            p.drawPolyline(QPolygonF([QPointF(0, -k), QPointF(-k, -k), QPointF(-k, k), QPointF(0, k)]))
            p.drawLine(QPointF(-k * 0.3, 0), QPointF(k, 0))
            p.drawPolyline(QPolygonF([QPointF(k * 0.5, -k * 0.5), QPointF(k, 0), QPointF(k * 0.5, k * 0.5)]))
        elif self.sign == "lock":
            p.drawRect(QRectF(-k * 0.8, -k * 0.1, k * 1.6, k * 1.1))
            p.drawArc(QRectF(-k * 0.5, -k, k, k * 1.6), 0, 180 * 16)
        elif self.sign == "bin":
            p.drawPolyline(QPolygonF([QPointF(-k * 0.7, -k * 0.5), QPointF(-k * 0.5, k), QPointF(k * 0.5, k), QPointF(k * 0.7, -k * 0.5)]))
            p.drawLine(QPointF(-k, -k * 0.6), QPointF(k, -k * 0.6))
            n = self.hud.trash
            if n:
                write(p, QRectF(-k, -k * 0.5, 2 * k, k * 1.5), str(min(n, 999)), 12, RED, Qt.AlignCenter, True)
        elif self.sign == "minus":
            p.drawLine(QPointF(-k * 0.7, 0), QPointF(k * 0.7, 0))
        elif self.sign == "square":
            p.drawRect(QRectF(-k * 0.6, -k * 0.6, k * 1.2, k * 1.2))
        elif self.sign == "cross":
            p.drawLine(QPointF(-k * 0.6, -k * 0.6), QPointF(k * 0.6, k * 0.6))
            p.drawLine(QPointF(-k * 0.6, k * 0.6), QPointF(k * 0.6, -k * 0.6))


class Plate(Part):
    """A plain labelled button."""

    def draw(self, p, w, h) -> None:
        words = self.name
        if self.name == "Talk":
            words = {"off": "Talk", "speaking": "Cut in"}.get(self.hud.orb.voice, "Stop")
        plate(p, QRectF(2, 2, w - 4, h - 4), RED if self.hot else BLUE, 9, self.hot)
        write(p, QRectF(2, 2, w - 4, h - 4), words.upper(), 18, "#ffffff" if self.hot else PALE, Qt.AlignCenter, True)


class VolumePart(Part):
    """Click to mute; the wheel or the up and down keys change it."""

    def draw(self, p, w, h) -> None:
        plate(p, QRectF(2, 2, w - 4, h - 4), RED if self.hot else BLUE, 9, self.hot)
        v = self.hud.volume
        off = v is None or v[1]
        p.setPen(QPen(col("#6f8aa0" if off else BLUE), 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        y = h / 2
        p.drawPolygon(QPolygonF([QPointF(18, y - 6), QPointF(26, y - 6), QPointF(36, y - 14), QPointF(36, y + 14),
                                 QPointF(26, y + 6), QPointF(18, y + 6)]))
        for i in range(3):
            if not off and v[0] > i * 33:
                p.drawArc(QRectF(30 - i * 6, y - 8 - i * 6, 16 + i * 12, 16 + i * 12), -45 * 16, 90 * 16)
        words = "NO SOUND" if v is None else "MUTED" if v[1] else f"{v[0]} %"
        write(p, QRectF(72, 0, w - 80, h - 12), words, 17, PALE, bold=True)
        if v is not None:
            bar(p, QRectF(72, h - 18, w - 90, 4), 0 if v[1] else v[0])

    def wheelEvent(self, e) -> None:
        self.hud.change_volume(5 if e.angleDelta().y() > 0 else -5)
        e.accept()

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key_Up, Qt.Key_Down):
            self.hud.change_volume(5 if e.key() == Qt.Key_Up else -5)
        else:
            super().keyPressEvent(e)


class MusicPart(Part):
    def draw(self, p, w, h) -> None:
        plate(p, QRectF(2, 2, w - 4, h - 4), RED if self.hot else BLUE, 9, self.hot)
        t = self.hud.track
        p.setPen(Qt.NoPen)
        p.setBrush(col(PALE if t.get("title") else "#6f8aa0"))
        if t.get("playing"):
            p.drawRect(QRectF(18, h / 2 - 9, 6, 18))
            p.drawRect(QRectF(29, h / 2 - 9, 6, 18))
        else:
            p.drawPolygon(QPolygonF([QPointF(18, h / 2 - 10), QPointF(36, h / 2), QPointF(18, h / 2 + 10)]))
        write(p, QRectF(48, 6, w - 58, 16), "NOW PLAYING" if t.get("playing") else "MUSIC", 11, BLUE)
        write(p, QRectF(48, 21, w - 58, 20), t.get("title") or tr("Nothing playing"), 15, "#ffffff", bold=True)
        write(p, QRectF(48, 39, w - 58, 14), t.get("artist") or "", 11, PALE)


class TopMeters(Part):
    def draw(self, p, w, h) -> None:
        plate(p, QRectF(2, 2, w - 4, h - 4), RED if self.hot else BLUE, 12, True)
        s = self.hud.sampler.now
        cores = s.cores[:8]
        cols = 2 if len(cores) > 4 else 1
        for i, c in enumerate(cores):
            x, y = 16 + (i // 4) * 66, 14 + (i % 4) * 18
            wide = 58 if cols == 2 else 124
            write(p, QRectF(x, y - 2, wide, 12), f"C{i + 1}  {c:.0f} %", 10, BLUE)
            bar(p, QRectF(x, y + 10, wide, 3), c)
        self._tank(p, 158, "SWAP", s.swap, s.swap_total - s.swap_free, s.swap_total)
        mid = QRectF(256, 28, w - 512, h - 40)
        p.setPen(QPen(col(BLUE, 60), 1))
        p.setBrush(col("#000000", 90))
        p.drawRect(mid)
        graph(p, mid, self.hud.sampler.cpu_history, BLUE, 100)
        write(p, QRectF(256, 8, w - 512, 18), f"PROCESSOR  {s.cpu:.0f} %", 14, "#ffffff", Qt.AlignCenter, True)
        self._tank(p, w - 240, "MEMORY", s.ram, s.ram_total - s.ram_free, s.ram_total)
        write(p, QRectF(w - 128, 14, 112, 14), "ON FOR", 11, BLUE)
        write(p, QRectF(w - 128, 28, 112, 18), sysinfo.uptime(), 15, PALE, bold=True)
        t = self.hud.heat
        write(p, QRectF(w - 128, 52, 112, 14), "HEAT", 11, BLUE)
        write(p, QRectF(w - 128, 66, 112, 18), f"{t} °C" if t else "Not known", 15, PALE, bold=True)

    @staticmethod
    def _tank(p, x, name, percent, used, total) -> None:
        r = QRectF(x, 14, 16, 70)
        p.setPen(QPen(col(BLUE, 150), 1))
        p.setBrush(col("#000000", 90))
        p.drawRect(r)
        full = 68 * min(100, percent) / 100
        p.setPen(Qt.NoPen)
        p.setBrush(col(RED if percent >= 90 else PALE, 220))
        p.drawRect(QRectF(x + 1, 83 - full, 14, full))
        write(p, QRectF(x + 23, 12, 66, 14), name, 11, BLUE)
        write(p, QRectF(x + 23, 27, 66, 18), f"{percent:.0f} %", 16, "#ffffff", bold=True)
        write(p, QRectF(x + 23, 47, 66, 14), sysinfo.size(used) if total else "None", 11, PALE)
        write(p, QRectF(x + 23, 62, 66, 14), f"of {sysinfo.size(total)}" if total else "", 11, PALE)


class NetMeters(Part):
    def draw(self, p, w, h) -> None:
        plate(p, QRectF(2, 2, w - 4, h - 4), RED if self.hot else BLUE, 12, True)
        s, sm = self.hud.sampler.now, self.hud.sampler
        top = max(100_000, *sm.down_history, *sm.up_history)
        c = QPointF(w / 2, h / 2)
        side = w / 2 - 52
        for x, name, speed, total, hist, colour in (
                (14, "DOWNLOAD", s.down, s.received, sm.down_history, BLUE),
                (w / 2 + 38, "UPLOAD", s.up, s.sent, sm.up_history, RED)):
            write(p, QRectF(x, 8, side, 16), name, 12, BLUE, bold=True)
            write(p, QRectF(x, 8, side, 16), f"{sysinfo.size(speed)}/s", 14, "#ffffff", Qt.AlignRight | Qt.AlignVCenter, True)
            write(p, QRectF(x, 25, side, 14), tr("{x} since start", x=sysinfo.size(total)), 11, PALE, Qt.AlignRight | Qt.AlignVCenter)
            graph(p, QRectF(x, 42, side, h - 54), hist, colour, top)
        on = self.hud.net.connected
        p.setBrush(col(BLUE, 40 if on else 0))
        p.setPen(QPen(col(BLUE if on else "#6f8aa0"), 1.5))
        p.drawEllipse(c, 27, 27)                            # a globe
        for k in (10, 20):
            p.drawEllipse(c, k, 27)
        for y in (-13, 0, 13):
            x = math.sqrt(27 * 27 - y * y)
            p.drawLine(QPointF(c.x() - x, c.y() + y), QPointF(c.x() + x, c.y() + y))


class SideBars(Part):
    """Two thin gauges beside the core."""

    def draw(self, p, w, h) -> None:
        s = self.hud.sampler.now
        for x, name, v in ((12, "CPU", s.cpu), (w - 24, "RAM", s.ram)):
            write(p, QRectF(x - 14, 0, 40, 14), f"{v:.0f}%", 11, PALE, Qt.AlignCenter)
            p.setPen(QPen(col(BLUE, 130), 1))
            p.setBrush(col("#000000", 120))
            p.drawRect(QRectF(x, 18, 12, h - 38))
            p.setPen(Qt.NoPen)
            p.setBrush(col(RED if v >= 90 else BLUE))
            full = (h - 40) * min(100, v) / 100
            p.drawRect(QRectF(x + 1, h - 21 - full, 10, full))
            write(p, QRectF(x - 14, h - 16, 40, 14), name, 11, PALE, Qt.AlignCenter)


class DayPart(Part):
    def draw(self, p, w, h) -> None:
        now = time.localtime()
        write(p, QRectF(0, 0, w, 48), time.strftime("%A", now), 42, RED, Qt.AlignRight | Qt.AlignVCenter)
        write(p, QRectF(0, 46, w, 24), f"{now.tm_mday} {time.strftime('%B', now)}", 19, BLUE, Qt.AlignRight | Qt.AlignVCenter)


class ShieldPart(Part):
    """The antivirus in one line, always in sight."""

    def draw(self, p, w, h) -> None:
        words, colour = self.hud.shield
        path = QPainterPath(QPointF(20, 6))
        path.lineTo(34, 12)
        path.quadTo(34, 32, 20, 40)
        path.quadTo(6, 32, 6, 12)
        path.closeSubpath()
        p.setPen(QPen(col(colour), 2.4))
        p.setBrush(col(colour, 90 if self.hot else 40))
        p.drawPath(path)
        write(p, QRectF(46, 4, w - 48, 16), "ANTIVIRUS", 11, BLUE)
        write(p, QRectF(46, 20, w - 48, 20), words, 15, "#ffffff" if self.hot else PALE, bold=True)


class TaskPart(Part):
    """What Ultron is doing, always in sight."""

    def draw(self, p, w, h) -> None:
        run = self.hud.tasks.running()
        wait = len(self.hud.tasks.waiting())
        colour = BLUE if run else "#6f8aa0"
        p.setPen(QPen(col(colour), 3))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(6, 9, 28, 28), int(-self.hud.phase * 57.3 * 16) if run else 0, (250 if run else 360) * 16)
        write(p, QRectF(46, 4, w - 48, 16), f"AI TASKS{f'  +{wait} WAITING' if wait else ''}", 11, BLUE)
        write(p, QRectF(46, 20, w - 48, 20), f"{clock(run[0].seconds)}  {run[0].title}" if run else "Nothing running", 15,
              "#ffffff" if self.hot else PALE, bold=True)


class Caption(Part):
    """The last thing said, under the core."""

    def draw(self, p, w, h) -> None:
        who, words = self.hud.said
        if not words:
            return
        p.setFont(font(17))
        fm = p.fontMetrics()
        lines, line = [], ""
        for word in f"{who}: {words}".split():
            if fm.horizontalAdvance(f"{line} {word}") > w - 10 and line:
                lines.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        lines = (lines + [line])[-2:]
        for i, ln in enumerate(lines):
            write(p, QRectF(0, i * 23, w, 23), ln, 17, PALE if who != "You" else BLUE, Qt.AlignCenter)


class CorePart(Part):
    """Ultron himself. Red at rest, green when the microphone is on, blue thinking, amber speaking."""

    def draw(self, p, w, h) -> None:
        hud, c = self.hud, QPointF(w / 2, h / 2)
        state = hud.orb.voice
        main = CORE.get(state, RED)
        t, loud = hud.phase, hud.orb.loud
        beat = 0.5 + 0.5 * math.sin(t * (3 if state == "speaking" else 1.2))
        g = QRadialGradient(c, 196)
        g.setColorAt(0, col("#ffffff", 235))
        g.setColorAt(0.16, col("#ffffff", 150))
        g.setColorAt(0.34, col(main, 120 + int(50 * beat)))
        g.setColorAt(0.7, col(main, 34))
        g.setColorAt(1, col(main, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(c, 196, 196)
        p.setBrush(QColor(6, 4, 8, 215))
        p.drawEllipse(c, 74, 74)

        def ring(radius, width, colour, alpha, start, *spans) -> None:
            p.setBrush(Qt.NoBrush)
            r = QRectF(c.x() - radius, c.y() - radius, 2 * radius, 2 * radius)
            p.setPen(QPen(col(colour, alpha), width, Qt.SolidLine, Qt.FlatCap))
            a = start
            for on, off in spans:
                p.drawArc(r, int(a * 16), int(on * 16))
                a += on + off
        ring(178, 3, main, 120, 0, (360, 0))
        ring(166, 1.5, PALE, 90, -t * 6, *[(1, 5)] * 60)
        ring(152 + 8 * loud, 9, main, 255, t * 14, (100, 20), (100, 20), (100, 20))
        ring(152 + 8 * loud, 20, main, 60, t * 14, (100, 20), (100, 20), (100, 20))
        ring(130, 4, "#ffffff", 230, -t * 24, (70, 30), (140, 20), (80, 20))
        ring(116, 13, PALE, 120, t * 34, (36, 9), (90, 14), (50, 40), (100, 21))
        ring(99, 3, main, 255, -t * 48, (150, 30), (150, 30))
        ring(88, 7 + 9 * loud, "#ffffff", 200, t * 20, (24, 6), (24, 6), (24, 6), (24, 6), (24, 156))
        if self.hot:
            ring(186, 2, "#ffffff", 200, 0, (360, 0))
        write(p, QRectF(c.x() - 70, c.y() - 30, 140, 40), time.strftime("%H:%M"), 40, "#ffffff", Qt.AlignCenter, True)
        write(p, QRectF(c.x() - 66, c.y() + 12, 132, 18), STATE[state] if hud.can_talk or state != "off" else "ULTRON",
              12, main if state != "off" else PALE, Qt.AlignCenter, True)


# ------------------------------------------------------------------------------------------ window
class Hud(QWidget):
    closed = Signal()

    def __init__(self, orb) -> None:
        super().__init__(None, Qt.Window)
        self.orb, self.panel, self.tasks = orb, orb.panel, orb.panel.tasks
        self.setWindowTitle(tr("Ultron"))
        self._opened = QTimer(self, singleShot=True, interval=60_000,       # apps start slowly on a small PC
                              timeout=lambda: self.setWindowTitle(tr("Ultron")))
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setMinimumSize(960, 540)
        self.scale, self.back, self.phase = 1.0, None, 0.0
        self.sampler = sysinfo.Sampler()
        self.sampler.sample()
        self.drive_list = sysinfo.drives()
        self.net, self.volume = sysinfo.Network(), None
        self.track: dict = {}
        self.trash, self.heat = sysinfo.trash_count(), sysinfo.temperature()
        self.shield, self.said = ("Checking…", "#8fa3b8"), ("", "")
        self.can_talk = voiceconf.available()
        self.stage = QWidget(self)
        self.pages: dict[str, QWidget] = {}
        self._build()
        self._styled = 0.0
        self._ticks = 0
        self._busy = False
        self.anim = QTimer(self, interval=FRAME_MS)
        self.anim.timeout.connect(self._frame)
        self.second = QTimer(self, interval=1000)
        self.second.timeout.connect(self._second)
        self.panel.caption.connect(self._said)
        self.tasks.changed.connect(self._tasks_changed)
        orb.panel.talk.state.connect(self._voice)
        for keys, fn in (("F11", self.toggle_full), ("Esc", self.back_or_close), ("F1", lambda: self.go("home")),
                         ("F2", lambda: self.go("system")), ("F3", lambda: self.go("security")),
                         ("F4", lambda: self.go("tasks")), ("F5", lambda: self.go("chat")), ("F6", self.talk)):
            QShortcut(QKeySequence(keys), self, activated=fn)

    # ----- what is on it -----
    def _build(self) -> None:
        D = QStandardPaths
        self.top = TopMeters(self, 470, 6, 660, 98, "Processor and memory", lambda: self.go("system"), "Open System")
        self.bottom = NetMeters(self, 530, 780, 540, 92, "Network", lambda: self.launch(["systemsettings", "kcm_networkmanagement"]),
                                "Network settings")
        self.docks = [Slot(self, 10, 190 + i * 74, s, a) for i, (s, a) in enumerate(DOCK_LEFT)] + \
                     [Slot(self, W - 74, 190 + i * 74, s, a) for i, (s, a) in enumerate(DOCK_RIGHT)]
        Glyph(self, W - 148, 10, 36, "minus", "Minimise", self.showMinimized)
        Glyph(self, W - 104, 10, 36, "square", "Window or full screen (F11)", self.toggle_full)
        Glyph(self, W - 60, 10, 36, "cross", "Close the command screen", self.close)
        self.trash_part = Glyph(self, 1090, 800, 56, "bin", "Recycle bin", lambda: self.open_url("trash:/"))
        self.login = Plate(self, 1290, 846, 236, 34, "", self._login)
        self._login_words()
        self.shield_part = ShieldPart(self, 110, 14, 345, 46, "Antivirus", lambda: self.go("security"), "Open Antivirus")
        self.task_part = TaskPart(self, 1146, 14, 296, 46, "AI tasks", lambda: self.go("tasks"), "Open AI tasks")

        folder = lambda kind: (lambda: self.open_folder(D.writableLocation(kind)))
        browser = commands.find_app("browser")
        self.home = [
            DayPart(self, 270, 126, 262, 76, "Day and date"),
            *[Glyph(self, 700 + i * 52, 164 + (0 if i in (1, 2) else 8), 44, s, n, fn) for i, (s, n, fn) in enumerate((
                ("power", "Shut down", lambda: self.leave("promptShutDown")), ("restart", "Restart", lambda: self.leave("promptReboot")),
                ("leave", "Log out", lambda: self.leave("promptLogout")), ("lock", "Lock the screen", self.lock)))],
            *[Link(self, 330, 302 + i * 34, n, fn, False) for i, (n, fn) in enumerate((
                ("Computer", lambda: self.open_folder("/")), ("Home folder", folder(D.HomeLocation)),
                ("Documents", folder(D.DocumentsLocation)), ("Downloads", folder(D.DownloadLocation)),
                ("Pictures", folder(D.PicturesLocation)), ("Videos", folder(D.MoviesLocation)),
                ("Browser", lambda: self.launch(commands.app_command(browser)) if browser else self.open_url("https://"))))],
            *[Link(self, 1080, 302 + i * 34, n, fn, True) for i, (n, fn) in enumerate((
                ("System", lambda: self.go("system")), ("Antivirus", lambda: self.go("security")),
                ("AI tasks", lambda: self.go("tasks")), ("Chat", lambda: self.go("chat")),
                ("Virus scan", lambda: self.go("scan")), ("Updates", lambda: self.launch(["future-control", "--page=updates"])),
                ("Settings", lambda: self.launch(["future-control"]))))],
            Caption(self, 540, 640, 520, 50, "What was said"),
            Plate(self, 676, 706, 120, 56, "Talk", self.talk), Plate(self, 804, 706, 120, 56, "Type", lambda: self.go("chat")),
        ]
        self.bays = [DrivePart(self, 100, 208, 0, False), DrivePart(self, 1210, 208, 1, True),
                     DrivePart(self, 100, 560, 2, False), DrivePart(self, 1210, 560, 3, True)]
        self.music = MusicPart(self, 446, 706, 222, 56, "Play or pause music", self.play_pause)
        self.speaker = VolumePart(self, 932, 706, 222, 56, "Volume", self.mute, "Click to mute, scroll to change")
        self.gauges = SideBars(self, 985, 350, 62, 150, "Processor and memory gauges")
        self.core = CorePart(self, CX - 200, CY - 200, 400, 400, "Ultron", self.talk, "Talk to Ultron (F6)")
        self.core.lower()
        self.home += [*self.bays, self.music, self.speaker, self.gauges, self.core]

        self.inner = QFrame(self.stage)
        self.inner.setObjectName("inner")
        v = QVBoxLayout(self.inner)
        row = QHBoxLayout()
        self.tabs = {}
        for key, words in (("home", "‹ HOME"), ("system", "SYSTEM"), ("security", "ANTIVIRUS"), ("tasks", "AI TASKS"), ("chat", "CHAT")):
            b = QPushButton(tr(words))
            b.setObjectName("tab")
            b.setCheckable(key != "home")
            b.clicked.connect(lambda _c, k=key: self.go(k))
            row.addWidget(b)
            self.tabs[key] = b
        row.addStretch()
        self.talk_button = QPushButton(tr("TALK"))
        self.talk_button.setObjectName("primary")
        self.talk_button.clicked.connect(self.talk)
        row.addWidget(self.talk_button)
        v.addLayout(row)
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)
        self.inner.hide()
        self.message = QLabel(self.stage)
        self.message.setObjectName("message")
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignCenter)
        self.message.setTextFormat(Qt.PlainText)
        self.message.hide()
        self._hush = QTimer(self, singleShot=True, interval=7000)
        self._hush.timeout.connect(self.message.hide)

    # ----- opening, moving, closing -----
    def open(self) -> None:
        self.panel.hide()
        self.showFullScreen()
        self.core.setFocus(Qt.OtherFocusReason)
        self.anim.start()
        self.second.start()
        QTimer.singleShot(0, self._slow)
        self._page("security")      # its check fills in the antivirus line; don't hide() it, or it stays blank in go()

    def front(self) -> None:
        if self.isMinimized():
            self.showFullScreen()
        self.show()
        self.raise_()
        self.activateWindow()

    def toggle_full(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def back_or_close(self) -> None:
        if self.inner.isVisible():
            self.go("home")
        elif self.panel.talk.on:
            self.panel.talk.stop()
        else:
            self.close()

    def closeEvent(self, e) -> None:
        self.anim.stop()
        self.second.stop()
        page = self.pages.get("security")
        if page is not None:
            page.stop()
        self._undock()
        self.panel.talk.stop()
        e.accept()
        self.closed.emit()

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.ActivationChange and self.second.isActive():
            # one of its own questions on top still counts as here, or the Orb would cover the question
            here = self.isActiveWindow() or QApplication.activeModalWidget() is not None
            # behind other windows: stop moving, and let the Orb show whether the microphone is on
            self.anim.start() if here else self.anim.stop()
            if not here:                                    # it has opened
                self._opened.stop()
                self.setWindowTitle(tr("Ultron"))
            self.orb.setVisible(not here)

    def go(self, where: str) -> None:
        """Show the home screen or an inner screen. "scan" opens Antivirus and starts a quick scan."""
        scan, where = where == "scan", "security" if where == "scan" else where
        inner = where != "home"
        self.setFocus(Qt.OtherFocusReason)                  # or Qt "tabs" on from a part that is being hidden
        for w in self.home:
            w.setVisible(not inner)
        if inner:
            self.stack.setCurrentWidget(self._page(where))
            for k, b in self.tabs.items():
                b.setChecked(k == where)
            if where == "chat":
                self.panel.show()
                self.panel.entry.setFocus()
            elif where == "security" and not scan:
                self.pages[where].refresh()
            else:
                getattr(self.pages[where], "tick", lambda: None)()
        self.inner.setVisible(inner)
        if where != "chat":
            (self.tabs[where] if inner else self.core).setFocus(Qt.OtherFocusReason)
        self.current = where
        if scan:
            self.pages["security"].scan("quick")
        self.update()

    current = "home"

    def _page(self, key: str) -> QWidget:
        if key not in self.pages:
            if key == "chat":
                p = QWidget()
                v = QVBoxLayout(p)
                self.panel.docked = True
                self.panel.setWindowFlags(Qt.Widget)
                self.panel.setStyleSheet(CHAT)
                self.panel.dock_button.hide()
                v.addWidget(self.panel)
            else:
                p = {"system": SystemPage, "security": SecurityPage, "tasks": TasksPage}[key](self)
            self.pages[key] = p
            self.stack.addWidget(p)
        return self.pages[key]

    def _undock(self) -> None:
        if self.panel.docked:
            self.panel.hide()
            self.panel.setParent(None)
            self.panel.setWindowFlags(self.panel.FLAGS)
            self.panel.setStyleSheet(self.panel.LOOK)
            self.panel.resize(400, 440)
            self.panel.dock_button.show()
            self.panel.docked = False

    # ----- figures -----
    def _frame(self) -> None:
        busy = self.orb.voice != "off"
        self.phase += FRAME_MS / 1000 * (1.8 if busy else 1)
        if self.current == "home":
            self.core.update()
        if self.tasks.running():
            self.task_part.update()

    def _second(self) -> None:
        if self.isMinimized():
            return
        self._ticks += 1
        self.sampler.sample()
        if self._ticks % 5 == 0:
            self._slow()
        if self._ticks % 10 == 0:
            self.drive_list = sysinfo.drives()
            self.trash, self.heat = sysinfo.trash_count(), sysinfo.temperature()
            for b in (*self.bays, self.trash_part):
                b.update()
        for w in (self.top, self.bottom, self.gauges, self.task_part):
            w.update()
        if self.current in ("system", "tasks") and self._ticks % 2 == 0:
            self.pages[self.current].tick()

    def _slow(self) -> None:
        """The figures that need another program: off the main thread, one at a time."""
        if not self._busy:
            self._busy = True
            self._bg = Background(self).start(
                lambda: (sysinfo.network(), sysinfo.volume(), music.send({"cmd": "now"}, 1.0) or {}), self._slow_done)

    def _slow_done(self, got) -> None:
        self._busy = False
        if not isinstance(got, Exception):
            self.net, self.volume, self.track = got
            for w in (self.music, self.speaker, self.bottom):
                w.update()
            self.update(0, round(self.oy + 872 * self.scale), self.width(), self.height())

    def _said(self, who: str, words: str) -> None:
        self.said = (who, words)
        if who == "Ultron" and words.startswith("Opening "):         # "open the browser", spoken or typed
            self.opening()
        for w in self.home:
            if isinstance(w, Caption):
                w.update()

    def _tasks_changed(self) -> None:
        self.task_part.update()

    def _voice(self, state: str) -> None:
        self.talk_button.setText({"off": "TALK", "speaking": "CUT IN"}.get(state, "STOP"))
        self.can_talk = voiceconf.available()
        for w in self.home:
            w.update()

    def security_state(self, words: str, colour: str) -> None:
        self.shield = (words, colour)
        self.shield_part.update()

    # ----- doing things -----
    def tell(self, words: str) -> None:
        self.message.setText(tr(words))
        self._place_message()
        self.message.show()
        self.message.raise_()
        self._hush.start()

    def ask(self, words: str) -> bool:
        return QMessageBox.question(self, tr("Ultron"), tr(words), QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def talk(self) -> None:
        if not self.panel.talk.on and not voiceconf.available():
            self.go("chat")                                  # no voice on this PC: type instead
            return
        self.panel.press_talk()

    def opening(self) -> None:
        """Says in the window's title that something is being opened. On Wayland the new window would come up
        behind this one; the KWin script "future-orb" sees the title and brings it to the front."""
        self.setWindowTitle(OPENING)
        self._opened.start()

    def launch(self, cmd: list[str]) -> None:
        self.opening()
        try:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, cwd=Path.home())
        except OSError:
            self.tell(tr("{name} isn't installed on this PC.", name=cmd[0]))

    def open_folder(self, path: str) -> None:
        self.opening()
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def open_url(self, url: str) -> None:
        self.opening()
        QDesktopServices.openUrl(QUrl(url))

    def leave(self, how: str) -> None:
        """KDE's own question, which also lets open apps save first."""
        from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage
        i = QDBusInterface("org.kde.LogoutPrompt", "/LogoutPrompt", "org.kde.LogoutPrompt", QDBusConnection.sessionBus())
        if i.call(how).type() == QDBusMessage.MessageType.ErrorMessage:
            self.tell(tr("That didn't work. Use the app menu instead."))

    def lock(self) -> None:
        if not commands._run("loginctl", "lock-session"):
            self.tell(tr("I couldn't lock the screen."))

    def mute(self) -> None:
        self._sound("set-mute", "@DEFAULT_AUDIO_SINK@", "toggle")

    def change_volume(self, by: int) -> None:
        self._sound("set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{abs(by)}%{'+' if by > 0 else '-'}")

    def _sound(self, *args: str) -> None:
        commands._run("wpctl", *args)
        self.volume = sysinfo.volume()
        self.speaker.update()

    def play_pause(self) -> None:
        reply = music.send({"cmd": "toggle"}, 1.0)
        if reply is None:
            self.launch([music.APP])
        else:
            QTimer.singleShot(400, self._slow)

    def _login(self) -> None:
        hudconf.set_at_login(not hudconf.at_login())
        self._login_words()

    def _login_words(self) -> None:
        self.login.name = "Open at login: " + ("on" if hudconf.at_login() else "off")
        self.login.setAccessibleName(self.login.name)
        self.login.update()

    # ----- drawing -----
    ox = oy = 0.0

    def resizeEvent(self, e) -> None:
        s = self.scale = min(self.width() / W, self.height() / H)
        self.ox, self.oy = (self.width() - W * s) / 2, (self.height() - H * s) / 2
        self.stage.setGeometry(round(self.ox), round(self.oy), round(W * s), round(H * s))
        for w in self.stage.findChildren(Part, options=Qt.FindDirectChildrenOnly):
            x, y, pw, ph = w.place
            w.setGeometry(round(x * s), round(y * s), math.ceil(pw * s), math.ceil(ph * s))
        self.inner.setGeometry(round(100 * s), round(114 * s), round(1400 * s), round(654 * s))
        self._place_message()
        if s != self._styled:
            self._styled = s
            self.stage.setStyleSheet(style(s))
        self.back = None
        super().resizeEvent(e)

    def _place_message(self) -> None:
        s = self.scale
        self.message.setGeometry(round(450 * s), round(560 * s), round(700 * s), round(70 * s))

    def paintEvent(self, _e) -> None:
        if self.back is None:
            self.back = self._backdrop()
        p = QPainter(self)
        p.drawPixmap(0, 0, self.back)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.ox, self.oy)
        p.scale(self.scale, self.scale)
        if self.current != "home":
            p.fillRect(QRectF(-self.ox / self.scale, -self.oy / self.scale, self.width() / self.scale, self.height() / self.scale),
                       QColor(0, 0, 0, 120))
        n = self.net
        words = [("NETWORK", (n.name or "Connected") if n.connected else "Not connected"),
                 ("SIGNAL", f"{n.signal} %" if n.wifi else ""), ("THIS PC'S ADDRESS", n.address)]
        x = 90.0
        for k, v in words:
            if v:
                write(p, QRectF(x, 876, 200, 18), k, 12, "#8fa3b8")
                x += p.fontMetrics().horizontalAdvance(k) + 8
                write(p, QRectF(x, 876, 260, 18), v, 12, BLUE, bold=True)
                x += p.fontMetrics().horizontalAdvance(v) + 28

    def _backdrop(self) -> QPixmap:
        """The still part: black, a red glow and the lit frame round the core."""
        dpr = self.devicePixelRatioF()
        pm = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor("#050203"))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(self.ox, self.oy)
        p.scale(self.scale, self.scale)
        g = QRadialGradient(QPointF(CX, CY + 20), 760)
        g.setColorAt(0, QColor(120, 10, 8, 230))
        g.setColorAt(0.4, QColor(62, 6, 6, 200))
        g.setColorAt(1, QColor(8, 2, 3, 0))
        p.fillRect(QRectF(-600, -400, W + 1200, H + 800), QBrush(g))
        p.setPen(QPen(QColor(255, 80, 60, 13), 1))
        for i in range(60):                                 # a faint hexagon mesh
            for j in range(38):
                x, y = i * 27.0, j * 31.2 + (15.6 if i % 2 else 0)
                p.drawPolyline(QPolygonF([QPointF(x + 9, y), QPointF(x + 18, y + 15.6), QPointF(x + 36, y + 15.6)]))
        for side in (-1, 1):
            p.save()
            p.translate(CX, CY)
            p.scale(side, 1)
            # the armour: two curved blades from the top meters round the core to the network meters
            outer = QPainterPath(QPointF(60, -316))
            outer.cubicTo(110, -262, 150, -258, 206, -236)
            outer.cubicTo(330, -150, 330, 150, 214, 232)
            outer.cubicTo(150, 262, 120, 300, 70, 360)
            edge = QPainterPath(outer)
            outer.lineTo(170, 360)
            outer.cubicTo(200, 310, 250, 290, 288, 246)
            outer.cubicTo(420, 130, 420, -140, 276, -250)
            outer.cubicTo(230, -276, 200, -280, 160, -316)
            outer.closeSubpath()
            g = QLinearGradient(190, 0, 390, 0)
            for at, c in ((0, "#1a0304"), (0.35, "#8c0f0b"), (0.55, "#e0261c"), (0.68, "#5a0907"), (1, "#120203")):
                g.setColorAt(at, QColor(c))
            p.setOpacity(0.55)
            p.setPen(QPen(QColor(255, 90, 70, 60), 1))
            p.setBrush(QBrush(g))
            p.drawPath(outer)
            p.setOpacity(1)
            glow(p, edge, "#ff4a3c", 2.5, 24)
            for r, a0, span, wide in ((262, -32, 64, 5), (300, -20, 40, 2), (330, 26, 22, 3), (330, -48, 22, 3)):
                arc = QPainterPath()
                box = QRectF(-r, -r, 2 * r, 2 * r)
                arc.arcMoveTo(box, a0)
                arc.arcTo(box, a0, span)
                glow(p, arc, "#ff3b30", wide, 16)
            for x, y in ((228, -226), (236, 222)):          # bright joints
                g = QRadialGradient(QPointF(x, y), 34)
                g.setColorAt(0, QColor(255, 235, 225, 240))
                g.setColorAt(0.25, QColor(255, 90, 70, 150))
                g.setColorAt(1, QColor(255, 60, 48, 0))
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(g))
                p.drawEllipse(QPointF(x, y), 34, 34)
            rail = QPainterPath(QPointF(716, -246))         # behind the docks
            rail.lineTo(716, 296)
            rail.lineTo(690, 322)
            rail.moveTo(716, -246)
            rail.lineTo(690, -272)
            glow(p, rail, "#ff4a3c", 1.6, 10)
            p.restore()
        p.end()
        return pm


CHAT = f"""
#panel {{ background: transparent; border: none; }}
QTextBrowser {{ background: rgba(18, 52, 76, 90); border: 1px solid rgba(85, 200, 255, 70); }}
#status {{ color: {GREEN}; }}
#talk {{ background: #b3231b; border-color: {RED}; color: white; }}
"""


def style(s: float) -> str:
    """The inner screens' look, with sizes for this window."""
    px = lambda n: f"{max(1, round(n * s))}px"
    return f"""
    * {{ font-family: '{family()}'; font-size: {px(16)}; font-weight: 500; color: {PALE}; }}
    #inner {{ background: rgba(5, 13, 22, 238); border: {px(1.5)} solid #2a7ea6; border-top: {px(3)} solid {RED}; }}
    #box {{ background: rgba(18, 52, 76, 90); border: 1px solid rgba(85, 200, 255, 70); }}
    #head {{ color: {BLUE}; font-size: {px(15)}; font-weight: 700; }}
    #big {{ font-size: {px(26)}; font-weight: 700; }}
    #dim {{ color: #9fb6c9; font-size: {px(14)}; }}
    #message {{ background: rgba(20, 4, 5, 245); border: {px(2)} solid {RED}; padding: {px(8)}; font-size: {px(17)}; }}
    QPushButton {{ background: rgba(18, 60, 88, 200); border: 1px solid #2a7ea6; padding: {px(7)} {px(15)}; font-weight: 700; }}
    QPushButton:hover, QPushButton:focus {{ border-color: {RED}; color: white; }}
    QPushButton:disabled {{ color: #6f8aa0; }}
    #primary {{ background: #b3231b; border-color: {RED}; color: white; }}
    #tab {{ background: transparent; border: none; border-bottom: {px(3)} solid transparent; font-size: {px(18)}; color: {BLUE}; }}
    #tab:hover, #tab:focus {{ color: white; border-bottom-color: #2a7ea6; }}
    #tab:checked {{ color: white; border-bottom-color: {RED}; }}
    QLineEdit {{ background: rgba(0, 0, 0, 130); border: 1px solid #2a7ea6; padding: {px(8)}; color: white; }}
    QLineEdit:focus {{ border-color: {RED}; }}
    QTableWidget {{ background: transparent; border: none; selection-background-color: #7a1712; outline: none; }}
    QTableWidget::item {{ padding: {px(3)} {px(8)}; }}
    QHeaderView, QHeaderView::section, QTableCornerButton::section {{ background: transparent; border: none; color: #9fb6c9;
        font-size: {px(13)}; padding: {px(3)} {px(8)}; text-align: left; }}
    QProgressBar {{ background: rgba(255, 255, 255, 30); border: none; height: {px(8)}; max-height: {px(8)}; }}
    QProgressBar::chunk {{ background: {BLUE}; }}
    QScrollBar:vertical {{ background: transparent; width: {px(8)}; }}
    QScrollBar::handle:vertical {{ background: #2a7ea6; min-height: {px(24)}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    """
