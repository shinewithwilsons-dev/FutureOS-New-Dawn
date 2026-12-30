# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The "New from template" gallery and "Save as template", shared by every Office app."""
from __future__ import annotations

import datetime as dt
import re
import tempfile
from html import escape
from pathlib import Path

from . import look as _look
from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QTextDocument
from PySide6.QtWidgets import QDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QVBoxLayout

from . import templates as T
from .glasslook import Glass, sheet
from .page_html import set_html
from .i18n import tr

SIZE = QSize(210, 158)


# ---- pictures of the first page
def paper(w: int, h: int) -> tuple[QImage, QPainter]:
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    return img, p


def html_page(html: str, w: int, h: int, margin: int, media: dict | None = None, scale: float = .5) -> QImage:
    img, p = paper(round(w * scale), round(h * scale))
    d = QTextDocument()
    d.setDefaultFont(QFont("Carlito", 11))
    for name, data in (media or {}).items():
        d.addResource(QTextDocument.ImageResource, QUrl(f"media/{name}"), QImage.fromData(data))
    d.setDocumentMargin(0)
    set_html(d, html)
    d.setTextWidth(w - 2 * margin)
    p.scale(scale, scale)
    p.translate(margin, margin)
    d.drawContents(p, QRectF(0, 0, w - 2 * margin, h - 2 * margin))
    p.end()
    return img


def see_write(path) -> QImage:
    from . import mydoc
    from .writer import MARGINS, PAGE_SIZES
    d = mydoc.load(path)
    pg = d.meta.get("page", {})
    w, h = PAGE_SIZES.get(pg.get("size"), PAGE_SIZES["A4"])
    if pg.get("orientation") == "Landscape":
        w, h = max(w, h), min(w, h)
    k = 96 / 25.4
    return html_page(re.split(r"<p[^>]*page-break-before:\s*always", d.html)[0], round(w * k), round(h * k), round(MARGINS.get(pg.get("margins"), 25.4) * k), d.media)


def see_sheets(path) -> QImage:
    from .workbook import Workbook
    wb = Workbook.load(path)
    s = wb.sheets[0]
    img, p = paper(840, 632)
    y = 0
    for r in range(40):
        rh, x = s.row_heights.get(r, 24), 0
        for c in range(30):
            cw = s.col_widths.get(c, 90)
            st, box = wb.style(0, r, c), QRectF(x, y, cw, rh)
            if st.get("bg"):
                p.fillRect(box, QColor(st["bg"]))
            p.setPen(QColor("#e3e7ea"))
            p.drawRect(box)
            t = wb.display(0, r, c)
            if t:
                f = QFont("Carlito")
                f.setPointSizeF(st.get("size", 11))
                f.setBold(bool(st.get("bold")))
                f.setItalic(bool(st.get("italic")))
                p.setFont(f)
                p.setPen(QColor(st.get("fg") or "#1d232a"))
                number = isinstance(wb.value(0, r, c), (int, float))
                side = {"center": Qt.AlignHCenter, "right": Qt.AlignRight, "left": Qt.AlignLeft}.get(st.get("align"), Qt.AlignRight if number else Qt.AlignLeft)
                p.drawText(box.adjusted(4, 0, -4, 0) if number or wb.raw(0, r, c + 1) else QRectF(x + 4, y, 840 - x, rh), side | Qt.AlignVCenter, t)
            x += cw
            if x > 840:
                break
        y += rh
        if y > 632:
            break
    p.end()
    return img


def see_slides(path) -> QImage:
    from . import deck as D
    from .slides import render_slide
    return render_slide(D.Deck.load(path), 0, 640)


def see_draw(path) -> QImage:
    from .draw_file import Drawing
    from .slides import render_slide
    return render_slide(Drawing.load(path), 0, 560)


def see_data(path) -> QImage:
    from .datafile import DataFile, shown
    d = DataFile(path)
    try:
        out = ""
        for t in d.tables:
            fs = d.fields(t)[:5]
            links = {f["name"]: d.link_names(f.get("to", "")) for f in fs if f["kind"] == "link"}
            rows = "".join("<tr>" + "".join(f"<td>{escape(links[f['name']].get(v, '') if f['kind'] == 'link' else shown(f['kind'], v))}</td>" for f, v in zip(fs, r[1:])) + "</tr>" for r in d.rows(t)[:4])
            out += f"<h3><font color='#7a2f12'>{escape(t)}</font></h3><table border='1' style='border-color:#d9dfe4; border-style:solid;' cellspacing='0' cellpadding='5' width='100%'><tr>" + "".join(f"<td bgcolor='#f3ece9'><b>{escape(f['name'])}</b></td>" for f in fs) + f"</tr>{rows}</table>"
        return html_page(out, 700, 527, 24, scale=.7)
    finally:
        d.close()


def see_notes(path) -> QImage:
    from .notebook import Notebook
    nb = Notebook.load(path)
    side = "".join(f"<p style='margin:7px'><font color='{s.colour}'>█</font> {escape(s.title)}</p>" for s in nb.sections)
    pg = nb.sections[0].pages[0]
    return html_page(f"<table width='100%' cellpadding='10'><tr><td width='30%' bgcolor='#f6f2f4'><b>{escape(nb.title)}</b>{side}</td><td><h2>{escape(pg.title)}</h2>{pg.html}</td></tr></table>", 760, 572, 6, scale=.7)


def see_mail(path) -> QImage:
    subject, _, body = Path(path).read_text(encoding="utf-8").partition("\n")
    return html_page((f"<h3>{escape(subject)}</h3><hr/>" if subject else "") + f"<p style='font-size:13pt'>{escape(body.strip()).replace(chr(10), '<br/>')}</p>", 600, 452, 26, scale=.8)


def see_calendar(path) -> QImage:
    from .events import Calendar
    c = Calendar.from_ics(Path(path).read_text(encoding="utf-8"))
    a = dt.datetime.combine(dt.date.today(), dt.time())
    oc = sorted((o for e in c.events for o in e.occurrences(a, a + dt.timedelta(days=370))), key=lambda o: o.start)[:9]
    rows = "".join(f"<tr><td width='26%'><b>{o.start:%d/%m/%Y}</b></td><td bgcolor='{D_mix(c.colour)}'>{'' if o.all_day else f'{o.start:%H:%M} '}{escape(o.event.title)}</td></tr>" for o in oc)
    return html_page(f"<h2><font color='{c.colour}'>{escape(c.name)}</font></h2><table width='100%' cellspacing='4' cellpadding='6'>{rows}</table>", 560, 422, 20, scale=.8)


def D_mix(c: str) -> str:
    from .deck import mix
    return mix(c, "#ffffff", .82)


def picture(t: T.Template) -> QImage:
    """The first page of a template, as a picture."""
    with tempfile.TemporaryDirectory(prefix="future-template-") as d:
        p = Path(d) / ("t" + T.EXT[t.kind])
        t.make(p)
        return globals()["see_" + t.kind](p)


def framed(img: QImage | None, ratio: float) -> QPixmap:
    """The picture on a clear glass tile, sharp on dense screens."""
    k = max(1.0, ratio)
    pm = QPixmap(SIZE * k)
    pm.setDevicePixelRatio(k)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    w, h = SIZE.width(), SIZE.height()
    tile = QPainterPath()
    tile.addRoundedRect(QRectF(1, 1, w - 2, h - 2), 14, 14)
    p.fillPath(tile, QColor(255, 255, 255, 70))
    p.setPen(QPen(QColor(255, 255, 255, 190), 1.4))
    p.drawPath(tile)
    if img is not None and not img.isNull():
        s = img.size().scaled(QSize(w - 22, h - 22), Qt.KeepAspectRatio)
        r = QRectF((w - s.width()) / 2, (h - s.height()) / 2, s.width(), s.height())
        p.fillRect(r.translated(1.5, 2.5), QColor(0, 0, 0, 45))
        p.drawImage(r, img.scaled(s * k, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
    p.end()
    return pm


def icon(pm: QPixmap) -> QIcon:
    """The same picture when chosen: Qt would tint it blue."""
    i = QIcon()
    for mode in (QIcon.Normal, QIcon.Selected, QIcon.Active):
        i.addPixmap(pm, mode)
    return i


class Gallery(QDialog):
    def __init__(self, parent, kind: str) -> None:
        super().__init__(parent)
        self.kind, self.picked, self.pics = kind, None, {}
        self.setWindowTitle(tr("New from template"))
        self.resize(1010, 660)
        dark = _look.user_dark()
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        root = Glass(dark)
        root.setStyleSheet(sheet(dark, _look.colours()["accent"]))
        out.addWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(18, 16, 18, 14)
        top = QHBoxLayout()
        head = QLabel(tr("New from template"))
        head.setObjectName("head")
        top.addWidget(head)
        top.addStretch()
        self.search = QLineEdit()
        self.search.setObjectName("field")
        self.search.setPlaceholderText(tr("Search templates"))
        self.search.setAccessibleName(tr("Search templates"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(280)
        self.search.textChanged.connect(self.fill)
        top.addWidget(self.search)
        v.addLayout(top)
        mid = QHBoxLayout()
        self.groups = QListWidget()
        self.groups.setFixedWidth(180)
        self.groups.setAccessibleName(tr("Kinds of template"))
        self.groups.currentRowChanged.connect(lambda _=0: self.fill())
        mid.addWidget(self.groups)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Templates"))
        self.list.setViewMode(QListView.IconMode)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setIconSize(SIZE)
        self.list.setGridSize(SIZE + QSize(22, 48))
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(True)
        self.list.itemDoubleClicked.connect(lambda _it: self.accept())
        self.list.currentItemChanged.connect(lambda *_: self.go.setEnabled(self.list.currentItem() is not None))
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.menu)
        mid.addWidget(self.list, 1)
        v.addLayout(mid, 1)
        low = QHBoxLayout()
        self.note = QLabel(" ")
        self.note.setObjectName("note")
        low.addWidget(self.note)
        low.addStretch()
        cancel = QPushButton(tr("Cancel"))
        cancel.setObjectName("act")
        cancel.clicked.connect(self.reject)
        self.go = QPushButton(tr("Use this one"))
        self.go.setObjectName("go")
        self.go.setDefault(True)
        self.go.setEnabled(False)
        self.go.clicked.connect(self.accept)
        low.addWidget(cancel)
        low.addWidget(self.go)
        v.addLayout(low)
        self.timer = QTimer(self, interval=0, timeout=self.draw_one)
        self.load()
        self.search.setFocus()

    def load(self) -> None:
        self.all = T.templates(self.kind)
        self.groups.blockSignals(True)
        self.groups.clear()
        self.groups.addItem(tr("All"))
        for g in dict.fromkeys(t.group for t in self.all):
            it = QListWidgetItem(tr(g))
            it.setData(Qt.UserRole, g)
            self.groups.addItem(it)
        self.groups.setCurrentRow(0)
        self.groups.blockSignals(False)
        self.fill()

    def fill(self) -> None:
        g = self.groups.currentItem().data(Qt.UserRole) if self.groups.currentItem() else None
        self.list.clear()
        for t in self.all:
            if (not g or t.group == g) and t.fits(self.search.text()):
                it = QListWidgetItem(icon(self.pics.get(t.id) or framed(None, self.devicePixelRatioF())), t.name)
                it.setData(Qt.UserRole, t)
                it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
                it.setToolTip(f"{t.name}\n{t.category}")
                self.list.addItem(it)
        self.note.setText(tr("{n} templates", n=self.list.count()) if self.list.count() else tr("Nothing fits those words."))
        if self.list.count():
            self.list.setCurrentRow(0)
        self.go.setEnabled(self.list.count() > 0)
        self.timer.start()

    def draw_one(self) -> None:
        """One picture at a time, so the window answers at once."""
        for i in range(self.list.count()):
            it = self.list.item(i)
            t = it.data(Qt.UserRole)
            if t.id not in self.pics:
                try:
                    img = picture(t)
                except Exception:  # noqa: BLE001 - one of the person's own templates may be damaged
                    img = None
                self.pics[t.id] = framed(img, self.devicePixelRatioF())
                it.setIcon(icon(self.pics[t.id]))
                return
        self.timer.stop()

    def menu(self, at) -> None:
        it = self.list.itemAt(at)
        t = it.data(Qt.UserRole) if it else None
        if t is None or t.mine is None:
            return
        m = QMenu(self)
        m.addAction(tr("Delete this template…"), lambda: self.delete(t))
        m.exec(self.list.mapToGlobal(at))

    def delete(self, t) -> None:
        if QMessageBox.question(self, self.windowTitle(), tr("Delete your template {name}?", name=t.name)) == QMessageBox.Yes:
            t.mine.unlink(missing_ok=True)
            self.load()

    def accept(self) -> None:
        it = self.list.currentItem()
        if it is not None:
            self.picked = it.data(Qt.UserRole)
            super().accept()


def choose(parent, kind: str) -> T.Template | None:
    g = Gallery(parent, kind)
    return g.picked if g.exec() else None


def use(parent, kind: str):
    """Lets the person choose, and gives (template, a fresh copy in a folder that goes away by itself), or None."""
    t = choose(parent, kind)
    if t is None:
        return None
    folder = tempfile.TemporaryDirectory(prefix="future-template-")
    p = Path(folder.name) / (re.sub(r'[\\/:*?"<>|]', "-", t.name) + T.EXT[kind])
    t.make(p)
    return t, p, folder


def save_as_template(parent, kind: str, name: str, write) -> Path | None:
    """write(path) puts the document there."""
    s, ok = QInputDialog.getText(parent, tr("Save as template"), tr("Name of the template"), text=tr(name))
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", s).strip(" .")[:80]
    if not ok or not s:
        return None
    p = T.folder(kind) / (s + T.EXT[kind])
    if p.exists() and QMessageBox.question(parent, tr("Save as template"), tr("You already have a template called {name}. Replace it?", name=s)) != QMessageBox.Yes:
        return None
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        write(p)
    except (OSError, ValueError, RuntimeError) as exc:
        QMessageBox.warning(parent, tr("Save as template"), str(exc))
        return None
    return p
