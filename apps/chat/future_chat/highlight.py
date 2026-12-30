# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Colours for code blocks: comments, strings, numbers and keywords, which is what helps the eye most."""
from __future__ import annotations

import re
from html import escape

C_LIKE = ("abstract as async await bool boolean break case catch char class const constexpr continue default delete do double "
          "else enum export extends extern false final finally float fn for foreach from func function goto if implements "
          "import in instanceof int interface let long match mod mut namespace new nil null nullptr package private "
          "protected public pub return self short signed sizeof static string struct super switch template this throw "
          "throws trait true try type typedef typeof union unsafe unsigned use using var virtual void volatile where while yield")
WORDS = {
    "python": "False None True and as assert async await break case class continue def del elif else except finally for from "
              "global if import in is lambda match nonlocal not or pass raise return self try while with yield",
    "sh": "if then else elif fi for in do done while until case esac function return local export set unset echo exit cd source "
          "sudo test read shift trap",
    "sql": "select from where insert into values update set delete create table drop alter add primary key foreign references "
           "not null default and or in is like join left right inner outer on group by order having limit offset union as "
           "distinct case when then else end index view trigger begin commit rollback",
    "json": "true false null", "yaml": "true false null yes no on off", "ini": "true false yes no on off",
    "css": "important inherit initial none auto", "c": C_LIKE,
}
SAME = {"py": "python", "python3": "python", "bash": "sh", "shell": "sh", "zsh": "sh", "console": "sh", "fish": "sh", "yml": "yaml",
        "toml": "ini", "conf": "ini", "cfg": "ini", "desktop": "ini", "jsonc": "json"}
HASH = {"python", "sh", "yaml", "ini"}


def family(lang: str) -> str:
    lang = SAME.get(lang.lower(), lang.lower())
    return lang if lang in WORDS or lang in ("html", "xml", "svg", "diff", "text", "") else "c"


def pattern(fam: str) -> re.Pattern:
    notes = (r"\#[^\n]*" if fam in HASH else r"--[^\n]*|/\*.*?(?:\*/|\Z)" if fam == "sql" else
             r"/\*.*?(?:\*/|\Z)" if fam == "css" else r"//[^\n]*|/\*.*?(?:\*/|\Z)" if fam == "c" else r"(?!)")
    strings = r'"(?:\\.|[^"\\\n])*"?|' + r"'(?:\\.|[^'\\\n])*'?" + (r"|`(?:\\.|[^`\\])*`?" if fam == "c" else "")
    if fam == "python":
        strings = r'"""(?:.*?)(?:"""|\Z)|' + r"'''(?:.*?)(?:'''|\Z)|" + strings
    return re.compile(rf"(?P<note>{notes})|(?P<text>{strings})|(?P<number>\b\d[\w.]*)|(?P<word>[A-Za-z_]\w*)", re.S)


TAG = re.compile(r"(?P<note><!--.*?(?:-->|\Z))|(?P<word></?[\w:-]+|/?>)|(?P<text>\"[^\"]*\"|'[^']*')", re.S)
CACHE: dict[str, re.Pattern] = {}


def colours(dark: bool) -> dict[str, str]:
    return ({"note": "#8b97a6", "text": "#8fd19e", "number": "#f0b37e", "word": "#8ab8ff", "add": "#8fd19e", "cut": "#ff9d94"} if dark
            else {"note": "#667080", "text": "#1f7a3d", "number": "#a4480f", "word": "#1a56b0", "add": "#1f7a3d", "cut": "#b3261e"})


def html(code: str, lang: str = "", dark: bool = False) -> str:
    """The code as HTML for a <pre>, coloured. Always the same text as went in."""
    fam, c = family(lang), colours(dark)
    span = lambda kind, s: f'<span style="color:{c[kind]}">{escape(s)}</span>'
    if fam == "diff":
        return "\n".join(span("add", x) if x.startswith("+") else span("cut", x) if x.startswith("-") else escape(x)
                         for x in code.split("\n"))
    if fam in ("text", "") or len(code) > 60000:
        return escape(code)
    words = set(WORDS.get(fam, "").split())
    rx = TAG if fam in ("html", "xml", "svg") else CACHE.setdefault(fam, pattern(fam))
    out, at = [], 0
    for m in rx.finditer(code):
        if not m.group():
            continue
        out.append(escape(code[at:m.start()]))
        kind, s = m.lastgroup, m.group()
        plain = kind == "word" and rx is not TAG and (s.lower() if fam == "sql" else s) not in words
        out.append(escape(s) if plain else span(kind, s))
        at = m.end()
    return "".join(out) + escape(code[at:])
