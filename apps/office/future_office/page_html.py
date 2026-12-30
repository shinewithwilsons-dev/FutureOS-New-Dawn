# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Puts HTML in a document with the letter sizes it asks for."""
from __future__ import annotations

import re

from PySide6.QtGui import QTextCharFormat, QTextCursor, QTextDocument, QTextFormat

HEADING = re.compile(r"<h([1-6])\b.*?</h\1>", re.S | re.I)
POINTS = re.compile(r"(<span\b[^>]*?font-size:\s*)([\d.]+)pt", re.I)
BODY = re.compile(r"<body\b[^>]*?font-size:\s*([\d.]+)pt", re.I)


def set_html(doc: QTextDocument, html: str) -> None:
    """setHtml, but a heading with its own size keeps it. Qt gives every <h1> to <h6> a fixed step up from the page's
    size, and that step wins over a size in points, so a 28 point title came back at 24 and a 10 point one at 24 too.
    A heading without a size of its own has the page's size there: it keeps the step and loses the points, as otherwise
    saving would write the points alone and the heading would come back small."""
    usual = {round(doc.defaultFont().pointSizeF(), 2)}
    if m := BODY.search(html[:4000]):
        usual.add(round(float(m[1]), 2))

    def own(m) -> str:                      # a heading that asks for just the page's size: a hair more tells them apart
        n = float(m[2])
        return f"{m[1]}{n + 0.05 if round(n, 2) in usual else n:g}pt"

    doc.setHtml(HEADING.sub(lambda h: POINTS.sub(own, h[0]), html))

    def wants(c) -> bool:
        return c.fontPointSize() > 0 and c.hasProperty(QTextFormat.FontSizeAdjustment)

    found, b = [], doc.begin()
    while b.isValid():
        if b.blockFormat().headingLevel():
            if wants(b.charFormat()):
                found.append((b.position(), None, b.charFormat()))
            for it in b:
                f = it.fragment()
                if wants(f.charFormat()):
                    found.append((f.position(), f.length(), f.charFormat()))
        b = b.next()
    if not found:
        return
    undo, changed = doc.isUndoRedoEnabled(), doc.isModified()
    doc.setUndoRedoEnabled(False)
    k = QTextCursor(doc)
    for at, n, c in found:
        c = QTextCharFormat(c)
        c.clearProperty(QTextFormat.FontPointSize if round(c.fontPointSize(), 2) in usual else QTextFormat.FontSizeAdjustment)
        k.setPosition(at)
        if n is None:
            k.setBlockCharFormat(c)
        else:
            k.setPosition(at + n, QTextCursor.KeepAnchor)
            k.setCharFormat(c)
    doc.setUndoRedoEnabled(undo)
    doc.setModified(changed)
