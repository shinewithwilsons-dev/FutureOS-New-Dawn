# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Draws the charts kept inside Word and PowerPoint files (DrawingML charts) as pictures: columns, bars, lines, areas, pies, rings and dots."""
from __future__ import annotations

import math

KINDS = {"barChart": "bar", "bar3DChart": "bar", "lineChart": "line", "line3DChart": "line", "stockChart": "line", "radarChart": "line", "areaChart": "area", "area3DChart": "area",
         "pieChart": "pie", "pie3DChart": "pie", "ofPieChart": "pie", "doughnutChart": "ring", "scatterChart": "dots", "bubbleChart": "dots"}
COLOURS = ["#4472c4", "#ed7d31", "#a5a5a5", "#ffc000", "#5b9bd5", "#70ad47"]


def _name(e) -> str:
    return e.tag.rsplit("}", 1)[-1].rsplit(":", 1)[-1] if isinstance(e.tag, str) else ""


def _kid(e, *path):
    for n in path:
        e = next((x for x in e if _name(x) == n), None) if e is not None else None
    return e


def _all(e, n):
    return [x for x in (e if e is not None else ()) if _name(x) == n]


def _points(e) -> dict[int, str]:
    out = {}
    for p in (x for x in (e.iter() if e is not None else ()) if _name(x) == "pt"):
        v = _kid(p, "v")
        try:
            i = int(p.get("idx", len(out)))
        except ValueError:
            continue
        if v is not None and v.text is not None and 0 <= i < 5000:
            out[i] = out[i] + " " + v.text if i in out else v.text
    return out


def _number(s) -> float | None:
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _words(e) -> str:
    return "".join(x.text or "" for x in e.iter() if _name(x) == "t").strip() if e is not None else ""


def read(root, colour) -> dict | None:
    """What the chart says. colour(box) gives the colour written in a fill, or None."""
    chart = next((x for x in root.iter() if _name(x) == "chart"), None)
    plot = _kid(chart, "plotArea")
    out = {"series": [], "labels": [], "title": _words(_kid(chart, "title")), "legend": None, "stack": "", "across": False, "money": ""}
    if plot is None:
        return None
    g = _kid(chart, "legend")
    if g is not None:
        out["legend"] = (_kid(g, "legendPos").get("val", "r") if _kid(g, "legendPos") is not None else "r")
    for group in plot:
        kind = KINDS.get(_name(group))
        if not kind:
            continue
        if kind == "bar":
            d, s = _kid(group, "barDir"), _kid(group, "grouping")
            out["across"] = d is not None and d.get("val") == "bar"
            out["stack"] = {"stacked": "sum", "percentStacked": "share"}.get(s.get("val") if s is not None else "", "")
        elif kind == "area":
            s = _kid(group, "grouping")
            out["stack"] = {"stacked": "sum", "percentStacked": "share"}.get(s.get("val") if s is not None else "", "")
        for ser in _all(group, "ser"):
            say = _points(_kid(ser, "cat")) or (_points(_kid(ser, "xVal")) if kind == "dots" else {})
            val = {i: _number(v) for i, v in _points(_kid(ser, "yVal") if kind == "dots" else _kid(ser, "val")).items()}
            if not any(v is not None for v in val.values()):
                continue
            pr = _kid(ser, "spPr")
            fill = colour(_kid(pr, "solidFill")) if kind != "line" else colour(_kid(pr, "ln", "solidFill"))
            parts = {}
            for p in _all(ser, "dPt"):
                i, c = _number(_kid(p, "idx").get("val")) if _kid(p, "idx") is not None else None, colour(_kid(p, "spPr", "solidFill"))
                if i is not None and c:
                    parts[int(i)] = c
            shown = _kid(ser, "dLbls") if _kid(ser, "dLbls") is not None else _kid(group, "dLbls")
            on = lambda w: _kid(shown, w) is not None and _kid(shown, w).get("val") in ("1", "true")
            out["series"].append({"kind": kind, "name": " ".join(_points(_kid(ser, "tx")).values()), "values": val, "say": say, "colour": fill, "parts": parts,
                                  "tell": "share" if on("showPercent") else "value" if on("showVal") else ""})
            if len(say) > len(out["labels"]):
                out["labels"] = [say.get(i, "") for i in range(max(say) + 1)]
    return out if out["series"] else None


def _steps(lo: float, hi: float) -> tuple[float, float, float]:
    lo, hi = min(0, lo), max(0, hi)
    if hi == lo:
        hi = lo + 1
    raw = (hi - lo) / 5
    p = 10 ** math.floor(math.log10(raw))
    s = next(m * p for m in (1, 2, 2.5, 5, 10) if m * p >= raw * .999)
    return math.floor(lo / s + 1e-9) * s, math.ceil(hi / s - 1e-9) * s, s


def _text(v: float) -> str:
    return f"{v:,.0f}" if abs(v) >= 1000 or v == int(v) else f"{v:.3g}"


def picture(root, w: float, h: float, colour, ink: str = "#404040", accents=None) -> bytes | None:
    """The chart as a PNG, w by h points of the page, twice as fine."""
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QPointF, QRectF, Qt
        from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPolygonF
    except ImportError:
        return None
    d = read(root, colour)
    if d is None or w < 20 or h < 20 or QGuiApplication.instance() is None:
        return None
    k = min(2.0, 3000 / max(w, h))
    img = QImage(round(w * k), round(h * k), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    p.scale(k, k)
    f = QFont("Carlito")
    f.setPixelSize(max(8, min(16, round(min(w, h) / 19))))
    fm, line = QFontMetricsF(f), QFontMetricsF(f).height()
    accents = [a for a in (accents or []) if a] or COLOURS
    pal = lambda i: accents[i % len(accents)] if i < len(accents) else QColor(accents[i % len(accents)]).lighter(100 + 35 * (i // len(accents))).name()
    se, first = d["series"], d["series"][0]
    pie = first["kind"] in ("pie", "ring")
    n = max(max(s["values"]) for s in se) + 1
    labels = (d["labels"] + [""] * n)[:n]
    if not any(labels):
        labels = [str(i + 1) for i in range(n)]
    col = lambda i: se[i]["colour"] or pal(i)
    part = lambda i: first["parts"].get(i) or pal(i)
    box = QRectF(4, 4, w - 8, h - 8)
    title = d["title"] or (first["name"] if pie and len(se) == 1 else "")
    p.setPen(QColor(ink))
    if title:
        g = QFont(f)
        g.setPixelSize(round(f.pixelSize() * 1.35))
        p.setFont(g)
        p.drawText(QRectF(box.x(), box.y(), box.width(), line * 1.6), Qt.AlignCenter, title)
        box.setTop(box.top() + line * 1.8)
    p.setFont(f)
    names = [(labels[i], part(i)) for i in range(n)] if pie else [(s["name"] or str(i + 1), col(i)) for i, s in enumerate(se)]
    if d["legend"] and names:
        wide = [fm.horizontalAdvance(t) + line * 1.4 for t, _ in names]
        if d["legend"] in ("t", "b"):
            rows, x = [[]], 0.0
            for it, ww in zip(names, wide):
                if x + ww > box.width() and rows[-1]:
                    rows.append([])
                    x = 0
                rows[-1].append((it, ww))
                x += ww
            y = box.top() if d["legend"] == "t" else box.bottom() - line * len(rows)
            for r in rows:
                x = box.center().x() - sum(q for _, q in r) / 2
                for (t, c), ww in r:
                    p.fillRect(QRectF(x, y + line * .3, line * .5, line * .5), QColor(c))
                    p.drawText(QPointF(x + line * .7, y + fm.ascent()), t)
                    x += ww
                y += line
            box.setTop(box.top() + line * (len(rows) + .4)) if d["legend"] == "t" else box.setBottom(box.bottom() - line * (len(rows) + .4))
        else:
            ww = min(max(wide), box.width() * .4)
            x, y = (box.left() if d["legend"] == "l" else box.right() - ww), max(box.top(), box.center().y() - line * len(names) / 2)
            for t, c in names:
                if y + line > box.bottom():
                    break
                p.fillRect(QRectF(x, y + line * .3, line * .5, line * .5), QColor(c))
                p.drawText(QPointF(x + line * .7, y + fm.ascent()), fm.elidedText(t, Qt.ElideRight, ww - line * .7))
                y += line
            box.setLeft(box.left() + ww + 6) if d["legend"] == "l" else box.setRight(box.right() - ww - 6)
    if pie:
        size = min(box.width(), box.height()) * .92
        q = QRectF(box.center().x() - size / 2, box.center().y() - size / 2, size, size)
        for j, s in enumerate(se[::-1] if first["kind"] == "ring" else se[:1]):
            cut = 1 - j / (len(se) + 1) if first["kind"] == "ring" else 1
            r = QRectF(q.center().x() - size * cut / 2, q.center().y() - size * cut / 2, size * cut, size * cut)
            total, at = sum(abs(v or 0) for v in s["values"].values()) or 1, 90.0
            for i in range(n):
                v = abs(s["values"].get(i) or 0)
                sweep = 360 * v / total
                p.setPen(QPen(QColor("#ffffff"), 1.2))
                p.setBrush(QColor(s["parts"].get(i) or part(i)))
                p.drawPie(r, round(at * 16), round(-sweep * 16))
                if s["tell"] and sweep > 12:
                    a = math.radians(at - sweep / 2)
                    c = QColor(part(i))
                    p.setPen(QColor("#ffffff" if c.lightness() < 150 else "#202020"))
                    pt = QPointF(r.center().x() + math.cos(a) * r.width() * .35, r.center().y() - math.sin(a) * r.width() * .35)
                    p.drawText(QRectF(pt.x() - 40, pt.y() - line, 80, 2 * line), Qt.AlignCenter, f"{100 * v / total:.0f}%" if s["tell"] == "share" else _text(v))
                at -= sweep
        if first["kind"] == "ring":
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.setBrush(Qt.black)
            p.drawEllipse(q.center(), size / (2 * (len(se) + 1)), size / (2 * (len(se) + 1)))
    else:
        val = [[s["values"].get(i) for i in range(n)] for s in se]
        if d["stack"] == "share":
            for i in range(n):
                t = sum(abs(v[i] or 0) for v in val) or 1
                for v in val:
                    v[i] = 100 * (v[i] or 0) / t
        if d["stack"]:
            tops = [sum(max(0, v[i] or 0) for v in val) for i in range(n)] + [sum(min(0, v[i] or 0) for v in val) for i in range(n)]
        else:
            tops = [x for v in val for x in v if x is not None]
        lo, hi, st = _steps(min(tops), max(tops))
        if d["stack"] == "share":
            lo, hi, st = 0, 100, 20
        marks = [lo + i * st for i in range(round((hi - lo) / st) + 1)]
        said = [_text(m) + ("%" if d["stack"] == "share" else "") for m in marks]
        side = d["across"]
        down = max(fm.horizontalAdvance(t) for t in (labels if side else said)) + 8
        box.setLeft(box.left() + min(down, box.width() * .35))
        box.setBottom(box.bottom() - line * 1.3)
        box.setTop(box.top() + line * .5)
        box.setRight(box.right() - line * .5)
        place = (lambda v: box.left() + (v - lo) / (hi - lo) * box.width()) if side else (lambda v: box.bottom() - (v - lo) / (hi - lo) * box.height())
        for m, t in zip(marks, said):
            p.setPen(QPen(QColor(128, 128, 128, 90), 1))
            a = place(m)
            p.drawLine(QPointF(a, box.top()), QPointF(a, box.bottom())) if side else p.drawLine(QPointF(box.left(), a), QPointF(box.right(), a))
            p.setPen(QColor(ink))
            p.drawText(QRectF(a - 40, box.bottom() + 2, 80, line), Qt.AlignCenter, t) if side else p.drawText(QRectF(0, a - line / 2, box.left() - 5, line), Qt.AlignRight | Qt.AlignVCenter, t)
        slot = (box.height() if side else box.width()) / n
        every = 1 if side else max(1, math.ceil(max(fm.horizontalAdvance(t) for t in labels) / max(1, slot) * .6)) if n > 12 else 1
        xs = None
        if all(s["kind"] == "dots" for s in se):
            got = [{i: _number(v) for i, v in s["say"].items()} for s in se]
            nums = [v for g in got for v in g.values() if v is not None]
            if nums and max(nums) > min(nums):
                a, b = min(nums), max(nums)
                xs = lambda j, i: box.left() + ((got[j].get(i) if got[j].get(i) is not None else a) - a) / (b - a) * box.width()
                for q in range(5):
                    p.drawText(QRectF(box.left() + box.width() * q / 4 - 40, box.bottom() + 2, 80, line), Qt.AlignCenter, _text(a + (b - a) * q / 4))
        for i in range(0, n if xs is None else 0, every):
            if side:
                p.drawText(QRectF(0, box.bottom() - slot * (i + 1), box.left() - 5, slot), Qt.AlignRight | Qt.AlignVCenter, fm.elidedText(labels[i], Qt.ElideRight, box.left() - 5))
            else:
                p.drawText(QRectF(box.left() + slot * i - slot * (every - 1) / 2, box.bottom() + 2, slot * every, line), Qt.AlignCenter, fm.elidedText(labels[i], Qt.ElideRight, slot * every))
        bars = [j for j, s in enumerate(se) if s["kind"] == "bar"]
        up, dn = [0.0] * n, [0.0] * n
        for j, s in enumerate(se):
            c = QColor(col(j))
            pts = []
            for i in range(n):
                v = val[j][i]
                if v is None:
                    continue
                if s["kind"] == "bar":
                    one = slot * .7 / (1 if d["stack"] else len(bars))
                    off = slot * .15 + (0 if d["stack"] else one * bars.index(j))
                    base = (up if v >= 0 else dn)[i] if d["stack"] else 0
                    a, b = place(max(lo, base)), place(base + v)
                    if d["stack"]:
                        (up if v >= 0 else dn)[i] += v
                    r = QRectF(min(a, b), box.bottom() - slot * i - off - one, abs(b - a), one) if side else QRectF(box.left() + slot * i + off, min(a, b), one, abs(b - a))
                    p.fillRect(r.adjusted(.5, 0, -.5, 0) if not side else r.adjusted(0, .5, 0, -.5), QColor(s["parts"].get(i) or c))
                    if s["tell"]:
                        inside = bool(d["stack"])
                        p.setPen(QColor(("#ffffff" if c.lightness() < 150 else "#202020") if inside else ink))
                        p.drawText(QRectF(r.center().x() - 40, r.center().y() - line / 2 if inside else r.top() - line, 80, line) if not side else
                                   QRectF(r.center().x() - 40 if inside else r.right() + 3, r.center().y() - line / 2, 80, line), Qt.AlignCenter if inside or not side else Qt.AlignLeft | Qt.AlignVCenter, _text(v))
                else:
                    if s["kind"] == "area" and d["stack"]:
                        up[i] += v
                        v = up[i]
                    pts.append(QPointF(xs(j, i) if xs else box.left() + slot * (i + .5), place(v)))
            if s["kind"] == "area" and pts:
                low = [QPointF(box.left() + slot * (i + .5), place(max(lo, up[i] - (val[j][i] or 0)) if d["stack"] else max(lo, 0))) for i in range(n) if val[j][i] is not None]
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(c.red(), c.green(), c.blue(), 255 if d["stack"] else 170))
                p.drawPolygon(QPolygonF(pts + low[::-1]))
            elif s["kind"] == "line" and pts:
                q = QPainterPath(pts[0])
                for a in pts[1:]:
                    q.lineTo(a)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(c, 2.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPath(q)
            elif s["kind"] == "dots":
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                for a in pts:
                    p.drawEllipse(a, 3.5, 3.5)
        p.setPen(QPen(QColor(ink), 1))
        a = place(max(lo, 0))
        p.drawLine(QPointF(a, box.top()), QPointF(a, box.bottom())) if side else p.drawLine(QPointF(box.left(), a), QPointF(box.right(), a))
    p.end()
    a = QByteArray()
    b = QBuffer(a)
    b.open(QBuffer.WriteOnly)
    img.save(b, "PNG")
    return bytes(a)
