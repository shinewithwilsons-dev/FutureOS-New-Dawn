# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Future Draw templates: diagrams ready to change."""
from __future__ import annotations

import math
from html import escape

from .. import deck as D
from ..i18n import tr as _
from . import template

INK, SOFT, LINE = "#22303c", "#5b6b78", "#6b7a88"
COL = ["#ffd9c7", "#cfe3ff", "#cdeedd", "#ecd6f7", "#fff0c2", "#d8dee6"]
EDGE = ["#c0603a", "#2f6fc4", "#2a8a5b", "#8a4bb0", "#a97b10", "#5b6b78"]


class Page:
    def __init__(self, w: int = 1280, h: int = 720, title: str = "") -> None:
        self.w, self.h, self.under, self.els = w, h, [], []
        if title:
            self.text(title, 40, 24, w - 80, 56, 26, bold=True)

    def shape(self, s, x, y, w, h, c=0, kind="round", size=13, bold=False, fill=None, line=None, line_w=2, colour=INK, align="center"):
        self.els.append(D.new_element(kind, x, y, w, h, fill=COL[c] if fill is None else (fill or None), line=EDGE[c] if line is None else (line or None), line_w=line_w, html=D._text(escape(s).replace("\n", "<br/>"), size, colour, "Carlito", bold, align) if s else ""))
        return x, y, w, h

    def text(self, s, x, y, w, h, size=13, bold=False, colour=INK, align="left"):
        self.els.append(D.new_element("text", x, y, w, h, html=D._text(escape(s).replace("\n", "<br/>"), size, colour, "Carlito", bold, align)))

    def line(self, x1, y1, x2, y2, arrow=False, c=LINE, w=2, dash=False):
        e = D.new_element("line", x1, y1, x2 - x1, y2 - y1, line=c, line_w=w, arrow_end=arrow)
        if dash:
            e["dash"] = True
        self.under.append(e)

    def join(self, a, b, arrow=True, label=""):
        """From the edge of one box to the edge of the next, straight down or across."""
        (ax, ay, aw, ah), (bx, by, bw, bh) = a, b
        if by >= ay + ah:
            p = ax + aw / 2, ay + ah, bx + bw / 2, by
        elif bx >= ax + aw:
            p = ax + aw, ay + ah / 2, bx, by + bh / 2
        elif bx + bw <= ax:
            p = ax, ay + ah / 2, bx + bw, by + bh / 2
        else:
            p = ax + aw / 2, ay, bx + bw / 2, by + bh
        self.line(*p, arrow=arrow)
        if label:
            self.text(label, (p[0] + p[2]) / 2 + 6, (p[1] + p[3]) / 2 - 24, 80, 24, 11, colour=SOFT)

    def save(self, path) -> None:
        from ..draw_file import Drawing
        d = Drawing(size=(self.w, self.h))
        d.slides.append({"layout": "Blank", "notes": "", "bg": None, "transition": "None", "elements": self.under + self.els})
        d.save(path)


@template("draw", "flowchart", "Flowchart", "Diagrams", "process steps decision")
def flowchart(path):
    p = Page(794, 1123, _("Flowchart"))
    a = p.shape(_("Start"), 297, 110, 200, 64, 2, "ellipse", bold=True)
    b = p.shape(_("Customer asks for help"), 277, 220, 240, 76, 1)
    c = p.shape(_("Can we fix it now?"), 257, 350, 280, 150, 4, "diamond")
    d = p.shape(_("Fix it and tell them"), 40, 560, 230, 76, 1)
    e = p.shape(_("Write it down and give a date"), 524, 560, 230, 76, 0)
    f = p.shape(_("Order parts"), 524, 690, 230, 76, 0, "parallelogram")
    g = p.shape(_("Happy?"), 297, 800, 200, 120, 4, "diamond")
    h = p.shape(_("Finish"), 297, 980, 200, 64, 2, "ellipse", bold=True)
    for x, y in ((a, b), (b, c), (e, f), (g, h)):
        p.join(x, y, label=_("Yes") if x is g else "")
    p.line(257, 425, 155, 560, True)
    p.text(_("Yes"), 150, 470, 60, 24, 11, colour=SOFT)
    p.line(537, 425, 639, 560, True)
    p.text(_("No"), 605, 470, 60, 24, 11, colour=SOFT)
    p.line(155, 636, 297, 860, True)
    p.line(639, 766, 497, 860, True)
    p.save(path)


@template("draw", "org-chart", "People chart", "Diagrams", "organisation company team structure family tree")
def org(path):
    p = Page(title=_("Who does what"))
    n = lambda who, what, x, y, c: p.shape(f"{who}\n{what}", x, y, 220, 84, c)
    top = n(_("Name"), _("Director"), 530, 110, 0)
    p.line(640, 194, 640, 240)
    p.line(180, 240, 1100, 240)
    for i, job in enumerate((_("Sales"), _("Making"), _("Money"))):
        x = 70 + i * 460
        c = x + 110
        p.line(c, 240, c, 280)
        n(_("Name"), job, x, 280, 1)
        p.line(c, 364, c, 610)
        for k in range(2):
            y = 420 + k * 130
            p.shape(_("Name") + "\n" + _("Team member"), x + 30, y, 220, 84, 2)
    assert top
    p.save(path)


@template("draw", "floor-plan", "Floor plan", "Plans", "house room layout furniture")
def floor(path):
    p = Page(title=_("Floor plan · 1 metre = 80"))
    wall = "#37424d"
    room = lambda s, x, y, w, h, c: p.shape("", x, y, w, h, c, "rect", line=wall, line_w=8) and p.text(s, x + 14, y + 10, w - 28, 28, 14, True)
    room(_("Living room"), 80, 110, 480, 320, 4)
    room(_("Kitchen"), 560, 110, 320, 320, 2)
    room(_("Bedroom"), 80, 430, 400, 250, 1)
    room(_("Bathroom"), 480, 430, 200, 250, 5)
    room(_("Hall"), 680, 430, 200, 250, 0)
    f = lambda s, x, y, w, h, k="round": p.shape(s, x, y, w, h, 5, k, 10, fill="#ffffff", line=SOFT)
    f(_("Sofa"), 110, 350, 220, 60)
    f(_("Table"), 180, 230, 120, 70)
    f(_("TV"), 170, 150, 140, 20, "rect")
    f(_("Table"), 640, 230, 120, 120, "ellipse")
    f(_("Cooker"), 800, 150, 60, 60, "rect")
    f(_("Sink"), 700, 135, 80, 50)
    f(_("Bed"), 110, 490, 160, 170)
    f(_("Wardrobe"), 380, 490, 80, 160, "rect")
    f(_("Bath"), 500, 480, 70, 170)
    f(_("Basin"), 600, 480, 60, 50, "ellipse")
    for x, y, w, h in ((556, 300, 8, 80), (300, 426, 80, 8), (740, 426, 80, 8), (676, 540, 8, 70), (740, 676, 80, 8)):
        p.els.append(D.new_element("rect", x - 2, y - 2, w + 4, h + 4, fill="#ffffff"))
    p.text(_("Bits to copy:"), 930, 110, 280, 30, 14, True)
    for i, (s, w, h, k) in enumerate(((_("Chair"), 50, 50, "round"), (_("Desk"), 130, 60, "rect"), (_("Single bed"), 80, 160, "round"), (_("Plant"), 50, 50, "ellipse"))):
        f(s, 930 + (i % 2) * 160, 160 + (i // 2) * 90, w, h, k)
    p.text(_("White gaps are doors. Drag things about; they snap into line."), 930, 450, 290, 90, 12, colour=SOFT)
    p.save(path)


@template("draw", "mind-map", "Mind map", "Diagrams", "ideas brainstorm spider")
def mind(path):
    p = Page()
    mid = p.shape(_("Main idea"), 520, 300, 240, 120, 0, "ellipse", 20, True)
    for i, (name, x, y) in enumerate(((_("People"), 190, 130), (_("Places"), 890, 130), (_("Time"), 960, 330), (_("Money"), 890, 530), (_("Things"), 190, 530), (_("Questions"), 120, 330))):
        c = 1 + i % 5
        left = x < 600
        p.shape(name, x, y, 200, 64, c, bold=True, size=15)
        p.line(640, 360, x + 100, y + 32, c=EDGE[c], w=4)
        for k in range(2):
            tx, ty = (x - 118 if left else x + 218), y - 22 + k * 62
            p.text(_("idea"), tx, ty, 100, 28, 12, colour=SOFT, align="right" if left else "left")
            p.line(x if left else x + 200, y + 32, x - 16 if left else x + 216, ty + 15, c=EDGE[c])
    assert mid
    p.save(path)


@template("draw", "network", "Network diagram", "Diagrams", "computers internet wifi router home office")
def network(path):
    p = Page(title=_("Our network"))
    net = p.shape(_("Internet"), 540, 90, 200, 90, 5, "ellipse", bold=True)
    r = p.shape(_("Router") + "\n192.168.1.1", 540, 230, 200, 80, 0, bold=True)
    sw = p.shape(_("Switch"), 230, 380, 200, 70, 1)
    wifi = p.shape(_("Wi-Fi"), 850, 380, 200, 70, 1)
    p.join(net, r, False)
    p.line(560, 310, 330, 380)
    p.line(720, 310, 950, 380)
    for i, s in enumerate((_("Desktop"), _("Printer"), _("Storage"))):
        b = p.shape(s + f"\n192.168.1.{10 + i}", 60 + i * 200, 550, 170, 80, 2)
        p.line(330, 450, b[0] + 85, 550)
    for i, s in enumerate((_("Laptop"), _("Phone"), _("TV"))):
        b = p.shape(s, 690 + i * 200, 550, 170, 80, 3)
        p.line(950, 450, b[0] + 85, 550, dash=True)
    p.text(_("Solid line: cable. Dashed line: wireless."), 40, 665, 600, 30, 12, colour=SOFT)
    assert sw and wifi
    p.save(path)


@template("draw", "timeline", "Timeline", "Plans", "history dates events project")
def timeline(path):
    p = Page(title=_("Timeline"))
    p.line(70, 390, 1220, 390, True, w=6, c=EDGE[1])
    for i in range(6):
        x, up = 130 + i * 190, i % 2 == 0
        p.line(x, 390, x, 290 if up else 490, c=EDGE[i % 5])
        p.shape("", x - 13, 377, 26, 26, i % 5, "ellipse", fill=EDGE[i % 5], line="#ffffff", line_w=3)
        p.shape(_("What happened"), x - 88, 200 if up else 490, 176, 90, i % 5)
        p.text(_("Date"), x - 60, 420 if up else 338, 120, 28, 14, True, align="center")
    p.save(path)


@template("draw", "venn", "Venn diagram", "Diagrams", "circles compare overlap sets")
def venn(path):
    p = Page(title=_("What they share"))
    for i, (x, y) in enumerate(((330, 100), (580, 100), (455, 290))):
        p.shape("", x, y, 380, 380, i, "ellipse", fill="#99" + COL[i][1:], line_w=4)
    for s, x, y, b in ((_("Only A"), 385, 230, True), (_("Only B"), 775, 230, True), (_("Only C"), 580, 570, True), (_("A and B"), 580, 170, False), (_("A and C"), 455, 390, False), (_("B and C"), 710, 390, False), (_("All three"), 580, 330, True)):
        p.text(s, x, y, 130, 40, 15 if b else 13, b, align="center")
    p.save(path)


@template("draw", "board", "Task board", "Plans", "kanban to do doing done cards")
def board(path):
    p = Page(title=_("Task board"))
    for i, s in enumerate((_("To do"), _("Doing"), _("Checking"), _("Done"))):
        x = 40 + i * 305
        p.shape("", x, 100, 285, 580, 5, fill="#f2f4f7")
        p.text(s, x + 18, 112, 250, 36, 18, True)
        for k in range(4 - i):
            p.shape(_("Job"), x + 18, 165 + k * 100, 249, 82, (i + k) % 5)
    p.save(path)


@template("draw", "poster", "Poster", "Posters", "notice event sale sign")
def poster(path):
    p = Page(794, 1123)
    p.shape("", 0, 0, 794, 1123, 0, "rect", fill="#ffe9dc", line="")
    for x, y, r, c in ((560, -120, 420, 0), (-140, 760, 420, 1), (620, 900, 260, 3)):
        p.shape("", x, y, r, r, c, "ellipse", fill="#b0" + COL[c][1:], line="#ffffff", line_w=5)
    p.text(_("SUMMER FAIR"), 60, 210, 674, 110, 58, True, "#7a2f12", "center")
    p.text(_("Games · food · music · stalls"), 60, 340, 674, 50, 22, align="center")
    p.shape(_("Saturday\n1 pm to 5 pm"), 197, 460, 400, 170, 0, size=30, bold=True, fill="#7a2f12", line="", colour="#ffffff")
    p.text(_("Village green, Anytown"), 60, 680, 674, 60, 28, True, align="center")
    p.text(_("Free to come in. Everyone welcome.\nWant a stall? Ring 01632 960050"), 60, 780, 674, 110, 18, align="center")
    p.save(path)


@template("draw", "cards", "Business cards", "Posters", "visiting card contact print")
def cards(path):
    p = Page(794, 1123)
    w, h = 321, 208                                     # 85 x 55 mm
    for i in range(10):
        x, y = 62 + (i % 2) * (w + 28), 28 + (i // 2) * (h + 8)
        p.shape("", x, y, w, h, 1, "rect", fill="#ffffff", line="#c9d2dc", line_w=1)
        p.shape("", x + w - 74, y + 14, 56, 56, i % 3, "ellipse", line="#ffffff", line_w=3)
        p.text(_("Your Name"), x + 18, y + 44, 220, 38, 18, True)
        p.text(_("What you do"), x + 18, y + 80, 260, 28, 11, colour=SOFT)
        p.text("01632 960060\nyou@example.com\n" + _("www.example.com"), x + 18, y + 124, 280, 70, 10)
    p.save(path)


def arc(cx, cy, r, a): return cx + r * math.cos(a), cy + r * math.sin(a)


@template("draw", "cycle", "Circle of steps", "Diagrams", "cycle process loop repeat")
def cycle(path):
    p = Page(title=_("Round and round"))
    pts = [arc(640, 385, 235, -math.pi / 2 + i * 2 * math.pi / 5) for i in range(5)]
    for i, s in enumerate((_("Plan"), _("Do"), _("Check"), _("Learn"), _("Change"))):
        (x, y), (nx, ny) = pts[i], pts[(i + 1) % 5]
        k = 95 / math.hypot(nx - x, ny - y)
        p.line(x + (nx - x) * k, y + (ny - y) * k, nx - (nx - x) * k, ny - (ny - y) * k, True, EDGE[i], 4)
        p.shape(s, x - 80, y - 48, 160, 96, i, "ellipse", 17, True)
    p.save(path)
