# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The Future Glass look for the newer Office windows: soft light behind clear panes and keys."""
from __future__ import annotations

from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget


def rgba(c: str, a: float) -> str:
    q = QColor(c)
    return f"rgba({q.red()},{q.green()},{q.blue()},{round(a * 255)})"


class Glass(QWidget):
    """The soft coloured light behind the glass keys."""

    def __init__(self, dark: bool) -> None:
        super().__init__()
        self.dark = dark
        self.pic = None

    def paintEvent(self, _e) -> None:
        if self.pic is None or self.pic.size() != self.size():
            self.pic = QPixmap(self.size())
            p = QPainter(self.pic)
            w, h = self.width(), self.height()
            g = QLinearGradient(0, 0, w, h)
            for at, c in ((0, "#1c2333"), (.5, "#2b2236"), (1, "#16202e")) if self.dark else ((0, "#ffe6d6"), (.45, "#f9dbe8"), (1, "#cfe2ff")):
                g.setColorAt(at, QColor(c))
            p.fillRect(self.rect(), g)
            for x, y, r, c in ((.12, .1, .5, "#f26b3a"), (.95, .35, .55, "#5b8dff"), (.3, 1.0, .6, "#c86bd8")):
                q = QRadialGradient(x * w, y * h, r * max(w, h))
                k = QColor(c)
                k.setAlphaF(.20 if self.dark else .26)
                q.setColorAt(0, k)
                k.setAlphaF(0)
                q.setColorAt(1, k)
                p.fillRect(self.rect(), q)
            p.end()
        QPainter(self).drawPixmap(0, 0, self.pic)


def sheet(dark: bool, accent: str) -> str:
    ink, soft = ("#f3f5f8", "#b9c1cd") if dark else ("#14181d", "#4c5663")
    top, low, edge = (.17, .07, .22) if dark else (.86, .50, .95)
    key = f"qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {rgba('#ffffff', top)}, stop:0.5 {rgba('#ffffff', (top + low) / 2)}, stop:1 {rgba('#ffffff', low)})"
    a = QColor(accent)
    strong = QColor(accent).darker(135).name()
    return f"""
* {{ color:{ink}; }}
QPushButton#key, QPushButton#op, QPushButton#fn, QPushButton#eq, QPushButton#bit {{ background:{key}; border:1px solid {rgba('#ffffff', edge)}; border-radius:14px; font-size:18px; padding:2px; }}
QPushButton#fn {{ font-size:15px; }} QPushButton#bit {{ font-size:13px; border-radius:6px; font-family:monospace; }}
QPushButton#op {{ font-size:21px; color:{'#ffb594' if dark else strong}; font-weight:600; }}
QPushButton#eq {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 {a.darker(118).name()}, stop:1 {a.darker(145).name()}); color:white; font-size:23px; font-weight:bold; border:1px solid {rgba('#ffffff', .5)}; }}
QPushButton#key:hover, QPushButton#op:hover, QPushButton#fn:hover, QPushButton#bit:hover {{ background:{rgba('#ffffff', .30 if dark else 1)}; }}
QPushButton#key:pressed, QPushButton#op:pressed, QPushButton#fn:pressed, QPushButton#eq:pressed {{ background:{rgba(accent, .45)}; }}
QPushButton:focus, QToolButton:focus, QComboBox:focus {{ border:2px solid {'#ffb594' if dark else strong}; }}
QPushButton:disabled {{ color:{rgba(ink, .32)}; }}
QPushButton#fn:checked, QPushButton#bit:checked, QToolButton#tab:checked {{ background:{rgba(accent, .34)}; border:1px solid {rgba(accent, .9)}; font-weight:600; }}
QToolButton#tab {{ background:{rgba('#ffffff', low)}; border:1px solid {rgba('#ffffff', edge * .7)}; border-radius:12px; padding:6px 11px; font-size:13px; }}
QFrame#pane {{ background:{rgba('#ffffff', .10 if dark else .62)}; border:1px solid {rgba('#ffffff', edge)}; border-radius:18px; }}
QLineEdit#entry {{ background:transparent; border:none; font-size:20px; color:{soft}; padding:0 4px; }}
QLabel#answer {{ font-size:38px; font-weight:300; }} QLabel#note {{ font-size:13px; color:{soft}; }}
QLineEdit#field, QComboBox {{ background:{rgba('#ffffff', .12 if dark else .78)}; border:1px solid {rgba('#ffffff', edge)}; border-radius:10px; padding:6px 10px; font-size:16px; }}
QComboBox QAbstractItemView {{ background:{'#232a35' if dark else '#ffffff'}; }}
QListWidget {{ background:transparent; border:none; font-size:14px; outline:0; }}
QListWidget::item {{ padding:7px 6px; border-radius:9px; }} QListWidget::item:hover {{ background:{rgba('#ffffff', .12 if dark else .6)}; }}
QTreeWidget {{ background:transparent; border:none; font-size:14px; outline:0; }} QTreeWidget::item {{ padding:6px 3px; border-radius:8px; }}
QTreeWidget::item:selected {{ background:{rgba(accent, .30)}; color:{ink}; }}
QLabel#head {{ font-size:21px; font-weight:600; }}
QPushButton#act {{ background:{key}; border:1px solid {rgba('#ffffff', edge)}; border-radius:11px; padding:7px 13px; font-size:13px; }}
QPushButton#act:hover {{ background:{rgba('#ffffff', .30 if dark else 1)}; }}
QPushButton#go {{ background:{a.darker(130).name()}; color:white; border:1px solid {rgba('#ffffff', .5)}; border-radius:11px; padding:7px 15px; font-weight:600; font-size:13px; }}
QTableView {{ background:{rgba('#ffffff', .07 if dark else .82)}; alternate-background-color:{rgba('#ffffff', .12 if dark else .55)}; border:none; border-radius:12px; gridline-color:{rgba(ink, .13)}; font-size:13px; selection-background-color:{rgba(accent, .30)}; selection-color:{ink}; }}
QHeaderView::section {{ background:{'#2b3340' if dark else '#f3ece9'}; border:none; border-right:1px solid {rgba(ink, .13)}; padding:7px; font-weight:600; }}
QHeaderView, QTableCornerButton::section {{ background:{'#2b3340' if dark else '#f3ece9'}; border:none; }}
QScrollBar:vertical {{ background:transparent; width:12px; margin:2px; }} QScrollBar:horizontal {{ background:transparent; height:12px; margin:2px; }}
QScrollBar::handle {{ background:{rgba(ink, .28)}; border-radius:4px; min-height:36px; min-width:36px; }} QScrollBar::handle:hover {{ background:{rgba(ink, .45)}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }} QScrollBar::add-page, QScrollBar::sub-page {{ background:transparent; }}
QScrollArea, QWidget#clear {{ background:transparent; border:none; }}
QPlainTextEdit {{ background:{rgba('#ffffff', .12 if dark else .78)}; border:1px solid {rgba('#ffffff', edge)}; border-radius:10px; padding:6px; }}
QListWidget::item:selected {{ background:{rgba(accent, .30)}; color:{ink}; }}
QMenu {{ background:{'#232a35' if dark else '#ffffff'}; }}
"""
