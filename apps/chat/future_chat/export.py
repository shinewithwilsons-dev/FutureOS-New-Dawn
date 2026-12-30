# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Saving a whole chat as Markdown or PDF: the branch being looked at, without the thinking."""
from __future__ import annotations

import time
from html import escape
from pathlib import Path

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPdfWriter, QTextDocument

from . import highlight, markdown
from .store import Message
from future_lang import tr

WHO = {"user": "You", "assistant": "Ultron", "summary": "Summary of the messages above"}
PAPER = {"soft": "#f3f4f6", "line": "#c9ced6", "link": "#b5441a", "muted": "#5d6673"}


def _facts(m: Message) -> str:
    when = time.strftime("%d %B %Y, %H:%M", time.localtime(m.created)).lstrip("0")
    return " · ".join(x for x in (when, m.model) if x)


def _did(m: Message) -> list[str]:
    says = {"done": "done", "refused": "you said no", "failed": "didn't work", "stopped": "stopped"}
    return [f"{a.get('title', '')} ({'undone' if a.get('undone') else says.get(a.get('state'), a.get('state', ''))})"
            for a in m.extra.get("actions", [])]


def to_markdown(title: str, path: list[Message]) -> str:
    out = [f"# {' '.join(title.split())}"]
    for m in path:
        out.append(f"## {WHO[m.role]}\n\n*{_facts(m)}*")
        if m.extra.get("files"):
            out.append(tr("Attached: ") + ", ".join(a["name"] for a in m.extra["files"]))
        out += ["- " + d for d in _did(m)]
        if m.text:
            out.append(m.text.strip())
        if m.extra.get("sources"):
            out.append(tr("Passages given to Ultron:\n\n") + "\n".join(f"- [{n}] {s['file']}, {s['where']}" for n, s in enumerate(m.extra["sources"], 1)))
    return "\n\n".join(out) + "\n"


def to_html(title: str, path: list[Message]) -> str:
    out = [f"<h1>{escape(title)}</h1>"]
    for m in path:
        out.append(f'<h3 style="margin-top:18px">{WHO[m.role]} <span style="font-weight:normal; font-size:8pt; color:{PAPER["muted"]}">'
                   f'{escape(_facts(m))}</span></h3>')
        if m.extra.get("files"):
            out.append(tr("<p style=\"color:{paper_muted}\">Attached: {x}</p>", paper_muted=PAPER['muted'], x=escape(', '.join((a['name'] for a in m.extra['files'])))))
        out += [f'<p style="color:{PAPER["muted"]}">• {escape(d)}</p>' for d in _did(m)]
        for p in markdown.pieces(m.text, PAPER):
            if p[0] == "html":
                out.append(p[1])
            else:
                out.append(f'<table width="100%" cellpadding="8" style="background-color:{PAPER["soft"]}"><tr><td><pre style="font-family:JetBrains '
                           f'Mono,monospace; font-size:8pt; white-space:pre-wrap; margin:0">{highlight.html(p[1], p[2], False)}</pre></td></tr></table>')
        if m.extra.get("sources"):
            out.append(tr("<p style=\"color:{paper_muted}; font-size:8pt\">Passages given to Ultron: ", paper_muted=PAPER['muted']) + escape("; ".join(
                f"[{n}] {s['file']}, {s['where']}" for n, s in enumerate(m.extra["sources"], 1))) + "</p>")
    return f'<body style="color:#16191d">{"".join(out)}</body>'


def _print(title: str, html: str, file: str) -> None:
    w = QPdfWriter(file)
    w.setTitle(tr(title))
    w.setCreator("Ultron Chat, FutureOS New Dawn")
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(18, 16, 18, 16), QPageLayout.Millimeter))
    d = QTextDocument()
    d.setDefaultFont(QFont("Inter", 10))
    d.documentLayout().setPaintDevice(w)
    d.setPageSize(QSizeF(w.width(), w.height()))
    d.setDocumentMargin(0)
    d.setHtml(html)
    d.print_(w)


def to_pdf(title: str, path: list[Message], file: str) -> None:
    _print(title, to_html(title, path), file)


def text_pdf(title: str, words: str, file: str) -> None:
    """A document of its own, from Markdown."""
    with open(file, "ab"):
        pass
    _print(title, to_html_of(words), file)


def to_html_of(words: str) -> str:
    out = []
    for p in markdown.pieces(words, PAPER):
        out.append(p[1] if p[0] == "html" else f'<pre style="font-family:JetBrains Mono,monospace; white-space:pre-wrap">{highlight.html(p[1], p[2], False)}</pre>')
    return f'<body style="color:#16191d">{"".join(out)}</body>'


def plain_html(words: str) -> str:
    """For Future Write: Qt's own rich text, so headings and lists stay headings and lists there."""
    d = QTextDocument()
    d.setMarkdown(words)
    return d.toHtml()


def save(title: str, path: list[Message], file: str) -> None:
    """Raises OSError when it can't be written."""
    if file.lower().endswith(".pdf"):
        with open(file, "ab"):                                # Qt doesn't say why a PDF couldn't be made
            pass
        to_pdf(title, path, file)
    else:
        Path(file).write_text(to_markdown(title, path), encoding="utf-8")
