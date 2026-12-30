# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Markdown as the chat shows it: a list of pieces, so an answer being written only redraws its last one.

pieces() gives ("html", text) for prose and ("code", text, language, closed) for code blocks. Anything that looks
like HTML in the answer is shown as text, and pictures are shown as links: an answer can't load anything.
"""
from __future__ import annotations

import re
from html import escape

FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})\s*([\w+#.-]*)[^`]*$")
HEAD = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
RULE = re.compile(r"^ {0,3}([-*_])(\s*\1){2,}\s*$")
ITEM = re.compile(r"^(\s*)([-*+•]|\d{1,9}[.)])\s+(.*)$")
QUOTE = re.compile(r"^ {0,3}>\s?(.*)$")
ROW = re.compile(r"^\s*\|?(.+\|.*?)\|?\s*$")
DASHES = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")

MATHS = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "theta": "θ", "lambda": "λ", "mu": "μ", "pi": "π",
         "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "omega": "ω", "Delta": "Δ", "Sigma": "Σ", "Omega": "Ω", "times": "×",
         "cdot": "·", "div": "÷", "pm": "±", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈",
         "infty": "∞", "sum": "∑", "prod": "∏", "int": "∫", "partial": "∂", "nabla": "∇", "in": "∈", "to": "→", "rightarrow": "→",
         "Rightarrow": "⇒", "forall": "∀", "exists": "∃", "cup": "∪", "cap": "∩", "ldots": "…", "dots": "…", "quad": " ", "left": "",
         "right": "", "circ": "∘", "degree": "°"}


def maths(s: str) -> str:
    """Everyday formulas in ordinary letters. Not typesetting: a fraction becomes a/b."""
    for _ in range(4):
        s = re.sub(r"\\d?frac\s*{([^{}]*)}\s*{([^{}]*)}", r"(\1)/(\2)", s)
        s = re.sub(r"\\sqrt\s*{([^{}]*)}", r"√(\1)", s)
        s = re.sub(r"\\(?:text|mathrm|mathbf|operatorname)\s*{([^{}]*)}", r"\1", s)
    s = re.sub(r"\\([A-Za-z]+)", lambda m: MATHS.get(m[1], m[1]), s)
    s = re.sub(r"\\([,;! {}%])", lambda m: m[1] if m[1] in "{}%" else " ", s)
    s = escape(s)
    s = re.sub(r"\^{([^{}]*)}|\^(\w)", lambda m: f"<sup>{m[1] or m[2]}</sup>", s)
    s = re.sub(r"_{([^{}]*)}|_(\w)", lambda m: f"<sub>{m[1] or m[2]}</sub>", s)
    return f"<i>{s.strip()}</i>"


def link(words: str, url: str, colour: str) -> str:
    if not re.match(r"(https?://|mailto:)", url, re.I):
        return words
    return f'<a href="{escape(url, quote=True)}" style="color:{colour}">{words}</a>'


def inline(s: str, c: dict) -> str:
    keep: list[str] = []

    def hold(x: str) -> str:
        keep.append(x)
        return f"\x00{len(keep) - 1}\x00"

    s = s.replace("\x00", "")
    s = re.sub(r"(`+)(.+?)(?<!`)\1(?!`)", lambda m: hold(
        f'<span style="font-family:\'JetBrains Mono\',monospace; background-color:{c["soft"]}">\u2009{escape(m[2].strip())}\u2009</span>'), s)
    s = re.sub(r"\\\((.+?)\\\)|\\\[(.+?)\\\]|\$\$(.+?)\$\$", lambda m: hold(maths(m[1] or m[2] or m[3])), s)
    s = re.sub(r"(?<![\w$])\$(?=[^\s$])([^$\n]*?[\\^_=+*/][^$\n]*?)(?<=\S)\$(?![\w$])", lambda m: hold(maths(m[1])), s)
    s = re.sub(r"\\([\\`*_{}\[\]()#+.!|~>-])", lambda m: hold(escape(m[1])), s)
    s = re.sub(r"!?\[([^\]\n]*)\]\(\s*<?([^\s)<>]+)>?(?:\s+[\"'][^)]*)?\)",
               lambda m: hold(link(marks(escape(m[1] or m[2])), m[2], c["link"])), s)
    s = re.sub(r"<?(https?://[^\s<>\x00]*[^\s<>\x00.,;:!?)\]'\"*])>?", lambda m: hold(link(escape(m[1]), m[1], c["link"])), s)
    s = marks(escape(s, quote=False))
    for _ in range(3):
        s = re.sub("\x00(\\d+)\x00", lambda m: keep[int(m[1])], s)
    return s


def marks(s: str) -> str:
    s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", lambda m: f"<b>{m[1] or m[2]}</b>", s)
    s = re.sub(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])|(?<!\w)_(?=\S)(.+?)(?<=\S)_(?!\w)", lambda m: f"<i>{m[1] or m[2]}</i>", s)
    return re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<s>\1</s>", s)


def cells(line: str) -> list[str]:
    line = re.sub(r"^\s*\||\|\s*$", "", line.replace("\\|", "\x01"))
    return [x.strip().replace("\x01", "|") for x in line.split("|")]


def table(rows: list[str], c: dict) -> str:
    head, sides = cells(rows[0]), [("center" if x.startswith(":") and x.endswith(":") else "right" if x.endswith(":") else "left")
                                   for x in cells(rows[1])]
    n = len(head)
    side = lambda i: sides[i] if i < len(sides) else "left"
    out = "".join(f'<th align="{side(i)}" bgcolor="{c["soft"]}">{inline(h, c)}</th>' for i, h in enumerate(head))
    body = "".join("<tr>" + "".join(f'<td align="{side(i)}">{inline(x, c)}</td>' for i, x in enumerate((cells(r) + [""] * n)[:n])) + "</tr>"
                   for r in rows[2:])
    return (f'<table border="1" cellspacing="0" cellpadding="6" style="border-collapse:collapse; border-style:solid; border-color:{c["line"]}; '
            f'margin-top:4px; margin-bottom:8px"><tr>{out}</tr>{body}</table>')


def lists(lines: list[str], c: dict) -> str:
    """Nested lists from (indent, marker, words)."""
    out, open_ = [], []                              # open_: (indent, tag)
    for line in lines:
        m = ITEM.match(line)
        if not m:
            out.append("<br>" + inline(line.strip(), c))
            continue
        indent, tag, words = len(m[1].expandtabs(4)), "ol" if m[2][0].isdigit() else "ul", m[3]
        while open_ and (indent < open_[-1][0] or (indent == open_[-1][0] and open_[-1][1] != tag)):
            out.append(f"</li></{open_.pop()[1]}>")
        if not open_ or indent > open_[-1][0] + 1:
            start = f' start="{int(m[2][:-1])}"' if tag == "ol" else ""
            out.append(f"<{tag}{start}>")
            open_.append((indent, tag))
        else:
            out.append("</li>")
        box = re.match(r"\[([ xX])\]\s+(.*)", words)
        out.append("<li>" + ((("☑ " if box[1] in "xX" else "☐ ") + inline(box[2], c)) if box else inline(words, c)))
    while open_:
        out.append(f"</li></{open_.pop()[1]}>")
    return "".join(out)


def pieces(text: str, c: dict) -> list[tuple]:
    """c: colours "soft", "line", "link", "muted"."""
    out: list[tuple] = []
    html: list[str] = []
    lines, i = text.replace("\r\n", "\n").expandtabs(4).split("\n"), 0

    def flush() -> None:
        if html:
            out.append(("html", "".join(html)))
            html.clear()

    para = lambda s: f'<p style="margin-top:0; margin-bottom:10px; line-height:140%">{s}</p>'
    while i < len(lines):
        line = lines[i]
        f = FENCE.match(line)
        if f:
            flush()
            i, code, closed = i + 1, [], False
            while i < len(lines):
                if re.match(rf"^ {{0,3}}{re.escape(f[2][0])}{{{len(f[2])},}}\s*$", lines[i]):
                    closed, i = True, i + 1
                    break
                code.append(lines[i][min(len(f[1]), len(lines[i]) - len(lines[i].lstrip())):])
                i += 1
            out.append(("code", "\n".join(code), f[3], closed))
            continue
        if not line.strip():
            i += 1
            continue
        h = HEAD.match(line)
        if h:
            size = {1: 21, 2: 18, 3: 16}.get(len(h[1]), 15)
            n = min(len(h[1]) + 1, 6)
            html.append(f'<h{n} style="font-size:{size}px; font-weight:700; margin-top:10px; margin-bottom:6px">{inline(h[2], c)}</h{n}>')
            i += 1
        elif RULE.match(line):
            html.append("<hr>")
            i += 1
        elif QUOTE.match(line):
            q = []
            while i < len(lines) and QUOTE.match(lines[i]):
                q.append(inline(QUOTE.match(lines[i])[1], c))
                i += 1
            html.append(f'<table cellpadding="6"><tr><td bgcolor="{c["line"]}" width="3"></td>'
                        f'<td style="color:{c["muted"]}">{"<br>".join(q)}</td></tr></table>')
        elif ITEM.match(line):
            block = []
            while i < len(lines) and (ITEM.match(lines[i]) or (lines[i].startswith("  ") and lines[i].strip() and not FENCE.match(lines[i])) or
                                      (not lines[i].strip() and i + 1 < len(lines) and ITEM.match(lines[i + 1]))):
                if lines[i].strip():
                    block.append(lines[i])
                i += 1
            html.append(lists(block, c))
        elif ROW.match(line) and i + 1 < len(lines) and DASHES.match(lines[i + 1]) and "-" in lines[i + 1]:
            block = []
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                block.append(lines[i])
                i += 1
            html.append(table(block, c))
        else:
            block = []
            while i < len(lines) and lines[i].strip() and not (block and (FENCE.match(lines[i]) or HEAD.match(lines[i]) or
                                                               ITEM.match(lines[i]) or QUOTE.match(lines[i]) or RULE.match(lines[i]))):
                block.append(lines[i])
                i += 1
            joined = " ".join(x.strip() + ("\x02" if x.endswith("  ") else "") for x in block)
            html.append(para(inline(joined, c).replace("\x02", "<br>")))
    flush()
    return out


def plain(text: str) -> str:
    """The words without the marks, for copying into something that doesn't read Markdown."""
    out = []
    for p in pieces(text, {"soft": "", "line": "", "link": "", "muted": ""}):
        if p[0] == "code":
            out.append(p[1])
            continue
        s = re.sub(r"</t[hd]>(?=<t[hd])", "\t", p[1])
        s = re.sub(r"<li>", "• ", s)
        s = re.sub(r"<hr>", "---\n", s)
        s = re.sub(r"</(p|h\d|tr|li)>|<br>|<(?:ul|ol)[^>]*>", "\n", s)
        s = re.sub(r"<[^>]+>", "", s).replace("\u2009", "")
        s = s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&#x27;", "'").replace("&amp;", "&")
        out.append(re.sub(r"\n{2,}", "\n", s).strip())
    return "\n\n".join(x for x in out if x)
