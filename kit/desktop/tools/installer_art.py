# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The installer's pictures: the sun and a padlock on a glass tile.
Run in the kit's folder: python tools/installer_art.py (needs Pillow)"""
from pathlib import Path

from PIL import Image, ImageDraw

B = Path("config/includes.chroot/etc/calamares/branding")


def sun(d, s):
    c, r, top = s / 2, s * .235, s * .47
    d.pieslice((c - r, top - r, c + r, top + r), 180, 360, fill=(255, 172, 74, 255))
    for i, (w, col) in enumerate(((.33, (255, 205, 122)), (.25, (255, 146, 66)), (.17, (236, 92, 72)))):
        y, h = s * (.525 + i * .075), s * .04
        d.rounded_rectangle((c - s * w, y, c + s * w, y + h), h / 2, fill=col + (255,))


def lock(d, s):
    c = s / 2
    d.arc((c - s * .13, s * .23, c + s * .13, s * .49), 180, 360, fill=(255, 205, 122, 255), width=int(s * .045))
    for x in (c - s * .13, c + s * .085):
        d.rectangle((x, s * .355, x + s * .045, s * .47), fill=(255, 205, 122, 255))
    d.rounded_rectangle((c - s * .2, s * .45, c + s * .2, s * .75), s * .05, fill=(255, 160, 70, 255))
    d.ellipse((c - s * .035, s * .54, c + s * .035, s * .61), fill=(60, 50, 90, 255))
    d.rounded_rectangle((c - s * .014, s * .58, c + s * .014, s * .67), s * .014, fill=(60, 50, 90, 255))


def tile(n, draw):
    s = n * 4
    shape, glass = Image.new("L", (s, s)), Image.new("RGBA", (s, s))
    ImageDraw.Draw(shape).rounded_rectangle((s * .04, s * .04, s * .96, s * .96), s * .23, fill=255)
    d = ImageDraw.Draw(glass)
    for y in range(s):
        t = y / s
        d.line((0, y, s, y), fill=(int(52 + 30 * t), int(58 + 22 * t), int(104 + 36 * t), 255))
    shine, edge, sign = (Image.new("RGBA", (s, s)) for _ in range(3))
    ImageDraw.Draw(shine).ellipse((-s * .25, -s * .62, s * 1.25, s * .42), fill=(255, 255, 255, 46))
    ImageDraw.Draw(edge).rounded_rectangle((s * .045, s * .045, s * .955, s * .955), s * .225, outline=(255, 255, 255, 120), width=int(s * .014))
    draw(ImageDraw.Draw(sign), s)
    for x in (shine, edge, sign):
        glass = Image.alpha_composite(glass, x)
    out = Image.new("RGBA", (s, s))
    out.paste(glass, (0, 0), shape)
    return out.resize((n, n), Image.LANCZOS)


tile(256, sun).save(B / "futureos/logo.png", optimize=True)
tile(208, lock).save(B / "futureos/sign-lock.png", optimize=True)
w = Image.new("RGBA", (600, 260))
w.alpha_composite(tile(220, sun), (190, 20))
w.save(B / "futureos/welcome.png", optimize=True)

# the look of the pages; Qt style sheets have no names for colours, so both files are made from one text
QSS = """/* Made by tools/installer_art.py: change it there. */
#mainApp { background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 @TOP, stop:.5 @MIDDLE, stop:1 @BOTTOM); }
QWidget { color: @INK; font-size: 10pt; }
QStackedWidget { background: @GLASS; border: 1px solid @EDGE; border-radius: 18px; }
QStackedWidget > QWidget, QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }
QLabel, QCheckBox, QRadioButton { background: transparent; }
QDialog, QMessageBox { background: @SOLID; }
QToolTip { background: @SOLID; color: @INK; border: 1px solid @LINE; border-radius: 8px; padding: 5px; }

QPushButton, QToolButton, QComboBox { background: @KEY; color: @INK; border: 1px solid @LINE; border-radius: 11px; padding: 7px 16px; min-height: 18px; }
QPushButton:hover, QToolButton:hover, QComboBox:hover { background: @KEYOVER; border-color: @ACCENT; }
QPushButton:pressed, QToolButton:pressed, QPushButton:checked, QToolButton:checked { background: @TINT; border-color: @ACCENT; }
QPushButton:focus, QToolButton:focus, QComboBox:focus { border: 2px solid @ACCENT; }
QPushButton:default { background: @ACCENT; color: @ONACCENT; border-color: @ACCENT; font-weight: 600; }
QPushButton:default:hover { background: @ACCENTOVER; }
QPushButton:disabled, QToolButton:disabled, QComboBox:disabled { color: @FAINT; background: @KEYOFF; border-color: @LINEOFF; }
QComboBox::drop-down { border: 0; width: 26px; }
QComboBox::down-arrow { image: url(/etc/calamares/branding/@NAME/down.png); width: 12px; height: 12px; }

QLineEdit, QSpinBox, QPlainTextEdit, QTextEdit, QTextBrowser { background: @FIELD; color: @INK; border: 1px solid @LINE; border-radius: 10px; padding: 6px 9px; selection-background-color: @ACCENT; selection-color: @ONACCENT; }
QLineEdit:focus, QSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus { border: 2px solid @ACCENT; }
QLineEdit:disabled { color: @FAINT; background: @KEYOFF; }
QListView, QTreeView, QTableView { background: @FIELD; color: @INK; border: 1px solid @LINE; border-radius: 12px; padding: 4px; outline: 0; }
QComboBox QAbstractItemView { background: @SOLID; color: @INK; border: 1px solid @LINE; selection-background-color: @ACCENT; selection-color: @ONACCENT; }
QListView::item, QTreeView::item { padding: 5px; border-radius: 7px; }
QListView::item:hover, QTreeView::item:hover { background: @TINT; }
QListView::item:selected, QTreeView::item:selected { background: @ACCENT; color: @ONACCENT; }
QHeaderView::section { background: @KEY; color: @INK; border: 0; border-bottom: 1px solid @LINE; padding: 6px; }

QCheckBox::indicator, QRadioButton::indicator { width: 17px; height: 17px; border: 2px solid @MARK; background: @FIELD; }
QCheckBox::indicator { border-radius: 6px; }
QRadioButton::indicator { border-radius: 10px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover, QCheckBox::indicator:focus, QRadioButton::indicator:focus { border-color: @ACCENT; }
QCheckBox::indicator:checked { background: @ACCENT; border-color: @ACCENT; image: url(/etc/calamares/branding/@NAME/tick.png); }
QRadioButton::indicator:checked { border-color: @ACCENT; background: qradialgradient(cx:.5, cy:.5, radius:.5, fx:.5, fy:.5, stop:0 @ACCENT, stop:.55 @ACCENT, stop:.62 @FIELD, stop:1 @FIELD); }
QCheckBox:disabled, QRadioButton:disabled { color: @FAINT; }

QGroupBox { background: @GLASS; border: 1px solid @LINE; border-radius: 14px; margin-top: 12px; padding: 12px; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 4px; }
QTabWidget::pane { border: 0; background: transparent; }
QProgressBar { background: @KEY; color: @INK; border: 1px solid @LINE; border-radius: 9px; min-height: 18px; text-align: center; }
QProgressBar::chunk { background: @BAR; border-radius: 8px; }
QScrollBar:vertical { background: transparent; width: 11px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 2px; }
QScrollBar::handle { background: @MARK; border-radius: 4px; min-height: 28px; min-width: 28px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
"""
LIGHT = dict(NAME="futureos", INK="#20262f", SOLID="#f7f9fc", GLASS="rgba(255,255,255,165)", LINE="rgba(32,38,47,64)", LINEOFF="rgba(32,38,47,28)", KEY="rgba(255,255,255,190)",
             KEYOVER="rgba(255,255,255,240)", KEYOFF="rgba(255,255,255,90)", FAINT="#6a727e", FIELD="rgba(255,255,255,225)", ACCENT="#c2410c", ACCENTOVER="#a3360a", ONACCENT="#ffffff",
             TINT="rgba(194,65,12,38)", MARK="#7b8491", BAR="#f7a27f",
             TOP="#fbd9c3", MIDDLE="#f6d5df", BOTTOM="#c5d8f6", EDGE="rgba(255,255,255,230)")
DARK = dict(NAME="futureos-dark", INK="#f0f3f8", SOLID="#1a1f28", GLASS="rgba(26,31,40,150)", LINE="rgba(255,255,255,56)", LINEOFF="rgba(255,255,255,24)", KEY="rgba(58,66,80,190)",
            KEYOVER="rgba(76,86,104,220)", KEYOFF="rgba(58,66,80,80)", FAINT="#949dab", FIELD="rgba(18,22,29,215)", ACCENT="#ff8a5c", ACCENTOVER="#ffa37e", ONACCENT="#1b130e",
            TINT="rgba(255,138,92,50)", MARK="#8b95a5", BAR="#b4502a",
            TOP="#4a2c22", MIDDLE="#33222f", BOTTOM="#18263f", EDGE="rgba(255,255,255,56)")
for c in (LIGHT, DARK):
    q = QSS
    for k in sorted(c, key=len, reverse=True):
        q = q.replace("@" + k, c[k])
    if c is DARK:           # the installer's own pictures and lists are drawn in dark ink: a light plate behind them
        q += """PartitionLabelsView { background: #dde3ec; border-radius: 9px; }
Calamares--Widgets--PrettyRadioButton QRadioButton { background: #dde3ec; border-radius: 12px; padding: 3px 5px; }
Calamares--Widgets--PrettyRadioButton QRadioButton::indicator { background: #ffffff; border-color: #5b6573; }
Calamares--Widgets--PrettyRadioButton QRadioButton::indicator:checked { border-color: #c2410c; background: qradialgradient(cx:.5, cy:.5, radius:.5, fx:.5, fy:.5, stop:0 #c2410c, stop:.55 #c2410c, stop:.62 #ffffff, stop:1 #ffffff); }
"""
    assert "@" not in q
    (B / c["NAME"] / "stylesheet.qss").write_text(q, encoding="utf-8", newline="\n")
    for name, line, col in (("down", ((8, 18), (24, 34), (40, 18)), c["INK"]), ("tick", ((9, 25), (20, 36), (39, 13)), c["ONACCENT"])):
        im = Image.new("RGBA", (192, 192))
        ImageDraw.Draw(im).line([(x * 4, y * 4) for x, y in line], fill=col, width=26, joint="curve")
        im.resize((48, 48), Image.LANCZOS).save(B / c["NAME"] / f"{name}.png", optimize=True)
