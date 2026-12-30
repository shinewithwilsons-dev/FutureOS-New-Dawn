# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Marks the words people see in a Future app for translation, and lists them.

  python tools/mark_text.py PACKAGE_FOLDER [--write]      wraps words in tr("...") where Qt shows them
  python tools/mark_text.py PACKAGE_FOLDER --sentences [--write] [--not NAME,NAME..] [--also CALL,CALL..]   sentences with a value in them (f"...") anywhere in the code;
                                                           NAME is a file, file.py:LINE, or a call whose words nobody sees; words without a value are taken too for CALL
  python tools/mark_text.py --list FOLDER... > texts.json  lists every text that is, or can end up, inside tr()

English is what the code says; the wrapping changes nothing until a translation is installed."""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

# Qt classes and calls that show words
MAKE = {"QLabel", "QPushButton", "QCheckBox", "QRadioButton", "QGroupBox", "QToolButton", "QAction", "QMenu", "QCommandLinkButton", "QDockWidget"}
SAY = {"setWindowTitle", "setToolTip", "setPlaceholderText", "setAccessibleName", "setAccessibleDescription", "setStatusTip", "addAction", "addMenu", "addTab", "addRow", "addButton",
       "setTitle", "setLabelText", "setHeaderLabels", "setHorizontalHeaderLabels", "showMessage", "information", "warning", "question", "critical", "about", "getText", "getItem", "getInt", "getDouble",
       "getOpenFileName", "getSaveFileName", "getExistingDirectory", "getOpenFileNames", "setInformativeText", "setWhatsThis", "QProgressDialog", "announce", "setDescription", "notify"}
PUT = {"setText", "append", "setHtml"}                       # wrapped only for words written in the code, or on a widget made here from MAKE
ITEMS = {"QListWidgetItem", "QTreeWidgetItem", "QTableWidgetItem", "setTabText"}      # words written in the code only
NOT = re.compile(r"^\s*(#?[\w.:-]+\s*\{\{?\s*[a-z-]+\s*:\s*[\w#]|[\w-]+\s*:\s*[^ ].*;|font|color:|background|border|padding|https?://|/|~|\*|[a-z_]+(/[a-z_.-]+)+$)|\(\*\.|^[a-z0-9_.-]+$|^Q[A-Z]\w+ ?[{:]|\{ ?(color|background|border|font)")


def words(s: str) -> bool:
    return bool(re.search(r"[A-Za-z]{2}", re.sub(r"<[^>]*>|&\w+;|\{[^}]*\}", "", s))) and not NOT.search(s)


def lit(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


class Marker:
    def __init__(self, src: str) -> None:
        self.src, self.tree, self.edits = src, ast.parse(src), []
        self.fn = "tr_" if any(isinstance(n, ast.Name) and n.id == "tr" and isinstance(n.ctx, ast.Store) or isinstance(n, ast.arg) and n.arg == "tr" for n in ast.walk(self.tree)) else "tr"
        self.lines = [0]
        self.raw = src.encode("utf-8")
        for ln in self.raw.split(b"\n"):
            self.lines.append(self.lines[-1] + len(ln) + 1)
        self.widgets = set()                     # names of labels and buttons made in this file
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and name_of(n.value.func) in MAKE:
                for t in n.targets:
                    self.widgets.add(ast.unparse(t))
        self.skip = set()
        for n in ast.walk(self.tree):
            if isinstance(n, ast.Call) and name_of(n.func) in ("tr", "tr_", "_", "translate"):
                self.skip.update(id(x) for x in ast.walk(n))
        self.inside(self.tree, False)

    def pos(self, line: int, col: int) -> int: return self.lines[line - 1] + col

    def inside(self, node, in_func: bool) -> None:
        for n in ast.iter_child_nodes(node):
            f = in_func or isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
            if isinstance(n, ast.Call) and f:
                self.call(n)
            self.inside(n, f)

    def call(self, n: ast.Call) -> None:
        name = name_of(n.func)
        args = list(n.args) + [k.value for k in n.keywords if k.arg in (None, "text", "title", "tooltip", "placeholderText", "statusTip", "toolTip")]
        if name in MAKE or name in SAY:
            for a in args:
                self.mark(a, True)
        elif name in PUT:
            on = ast.unparse(n.func.value) if isinstance(n.func, ast.Attribute) else ""
            if name != "append" or on.endswith(("log", "view", "out")):
                for a in args:
                    self.mark(a, on in self.widgets)
        elif name in ITEMS:
            for a in args:
                self.mark(a, False)

    def mark(self, a, variables: bool) -> None:
        if id(a) in self.skip:
            return
        if isinstance(a, ast.Constant):
            if isinstance(a.value, str) and words(a.value):
                self.wrap(a)
        elif isinstance(a, ast.JoinedStr):
            self.fstring(a)
        elif isinstance(a, ast.IfExp):
            self.mark(a.body, variables)
            self.mark(a.orelse, variables)
        elif isinstance(a, ast.BoolOp):
            for v in a.values:
                self.mark(v, variables)
        elif isinstance(a, ast.BinOp) and isinstance(a.op, ast.Add):
            self.mark(a.left, False)
            self.mark(a.right, False)
        elif isinstance(a, (ast.List, ast.Tuple)):
            for v in a.elts:
                self.mark(v, False)
        elif variables and isinstance(a, ast.Name) and re.search(r"text|title|name|label|desc|head|sub|tip|msg|message|note|what|word|hint|caption|say|body", a.id):
            self.wrap(a)

    def wrap(self, a) -> None:
        self.skip.add(id(a))
        self.edits.append((self.pos(a.lineno, a.col_offset), 0, self.fn + "("))
        self.edits.append((self.pos(a.end_lineno, a.end_col_offset), 1, ")"))

    def fstring(self, a: ast.JoinedStr) -> None:
        text, values = "", {}
        for v in a.values:
            if isinstance(v, ast.Constant):
                text += v.value.replace("{", "{{").replace("}", "}}")
                continue
            if v.format_spec and any(not isinstance(x, ast.Constant) for x in v.format_spec.values):
                return
            src = ast.unparse(v.value)
            nm = re.sub(r"\W+", "_", re.sub(r"\b(self|len|str|p|path|e|html|escape)\b", "", src)).strip("_").lower()
            if isinstance(v.value, ast.IfExp) and isinstance(v.value.body, ast.Constant) and v.value.body.value == "s":
                nm = "s_if"
            nm = nm if re.fullmatch(r"[a-z][a-z0-9_]{0,15}", nm) and nm not in ("text", "if", "for", "in", "or", "and", "not") else "x"
            while nm in values and values[nm] != src:
                nm = nm.rstrip("0123456789") + str(int(re.search(r"\d*$", nm).group() or 1) + 1)
            values[nm] = src
            text += "{" + nm + ("!" + chr(v.conversion) if v.conversion > 0 else "") + (":" + v.format_spec.values[0].value if v.format_spec and v.format_spec.values else "") + "}"
        if not words(text):
            return
        self.skip.update(id(x) for x in ast.walk(a))
        s, e = self.pos(a.lineno, a.col_offset), self.pos(a.end_lineno, a.end_col_offset)
        self.edits.append((s, 0, f"{self.fn}({lit(text)}" + "".join(f", {k}={v}" for k, v in values.items()) + ")", e))

    def sentences(self, leave: set[str], also: set[str] = frozenset()) -> list[tuple[int, str, str]]:
        """Every f"..." that reads as a sentence and is not in tr() yet, wherever it goes. Not SQL, styles or words for the computer."""
        found = []

        def go(n, call):
            if id(n) in self.skip:
                return
            if isinstance(n, ast.Call):
                for a in [n.func, *n.args, *(k.value for k in n.keywords)]:
                    go(a, name_of(n.func))
                return
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and call in also and re.match(r"\s*[A-Z\u201c]", n.value) and words(n.value):
                found.append((n.lineno, call, n.value))
                self.wrap(n)
                return
            if isinstance(n, ast.JoinedStr):
                s = "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in n.values)
                if call not in leave and re.match(r"\s*[A-Z\u201c{]", s) and re.search(r"[a-z]{2,}", s.replace("{}", "")) and " " in s.strip() and words(s) and f"{self.file}:{n.lineno}" not in leave and not re.search(r"<\w+ |</|\bSELECT\b|\bFROM\b", s):
                    found.append((n.lineno, call, s))
                    self.fstring(n)
                return
            for c in ast.iter_child_nodes(n):
                go(c, call if not isinstance(n, ast.stmt) else "")

        go(self.tree, "")
        return found

    def result(self) -> str:
        raw = self.raw
        for e in sorted(self.edits, key=lambda e: (e[0], e[1]), reverse=True):
            raw = raw[:e[0]] + e[2].encode("utf-8") + raw[e[3] if len(e) > 3 else e[0]:]
        out = raw.decode("utf-8")
        ast.parse(out)
        return out


def name_of(f) -> str:
    return getattr(f, "attr", getattr(f, "id", ""))


def add_import(src: str, line: str) -> str:
    if re.search(r"^from .*import .*\btr\b(?! as)", src, re.M):
        return src
    t = ast.parse(src)
    last = None
    for n in t.body:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            last = n
        elif not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)):
            break
    ls = src.split("\n")
    i = last.end_lineno if last else 0
    return "\n".join(ls[:i] + [line] + ls[i:])


def mark(folder: Path, write: bool) -> None:
    for p in sorted(folder.rglob("*.py")):
        if "tests" in p.parts or "templates" in p.parts:
            continue
        src = p.read_text(encoding="utf-8")
        m = Marker(src)
        if not m.edits:
            continue
        print(f"{p.name}: {sum(1 for e in m.edits if e[1] == 0)} texts", file=sys.stderr)
        if write:
            line = "from future_lang import tr" + (" as tr_" if m.fn == "tr_" else "")
            p.write_text(add_import(m.result(), line), encoding="utf-8", newline="\n")


def listing(folders) -> dict[str, list[str]]:
    """Words inside tr(), plus words in the code that a variable can carry there (lists and tables of names)."""
    out: dict[str, list[str]] = {}
    for folder in folders:
        for p in sorted(Path(folder).rglob("*.py")):
            if "tests" in p.parts:
                continue
            t = ast.parse(p.read_text(encoding="utf-8"))
            pieces = {id(v) for n in ast.walk(t) if isinstance(n, ast.JoinedStr) for v in n.values}       # half sentences are never asked for
            docs = {id(n.body[0].value) for n in ast.walk(t) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body and isinstance(n.body[0], ast.Expr)}
            sure, var = set(), False
            for n in ast.walk(t):
                if isinstance(n, ast.Call) and name_of(n.func) in ("tr", "tr_", "_") and n.args:
                    if isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                        sure.add(n.args[0].value)
                    else:
                        var = True
                if isinstance(n, ast.Call) and name_of(n.func) == "template":
                    sure.update(a.value for a in n.args[2:4] if isinstance(a, ast.Constant))
            if var:                                 # tables: a capital letter and letters, in a list, tuple, dict or call
                for n in ast.walk(t):
                    if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and id(n) not in pieces and re.match(r"[A-Z+]", n.value) and words(n.value) and len(n.value) < 400:
                        sure.add(n.value)
            for s in sure:
                out.setdefault(s, []).append(p.parts[-2] + "/" + p.name)
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "--list":
        sys.stdout.reconfigure(encoding="utf-8")
        print(json.dumps(listing(a[1:]), ensure_ascii=False, indent=0))
    elif "--sentences" in a:
        leave = set(a[a.index("--not") + 1].split(",")) if "--not" in a else set()
        for p in sorted(Path(a[0]).rglob("*.py")):
            if {"tests", "templates"} & set(p.parts) or p.name in leave:
                continue
            m = Marker(p.read_text(encoding="utf-8"))
            m.edits, m.file = [], p.name
            also = set(a[a.index("--also") + 1].split(",")) if "--also" in a else set()
            for x in m.sentences(leave | {"setStyleSheet", "execute", "executemany", "executescript", "print", "search", "compile", "match", "write_text"}, also):
                print(p.name, *x, sep=" | ")
            if m.edits and "--write" in a:
                p.write_text(add_import(m.result(), "from future_lang import tr" + (" as tr_" if m.fn == "tr_" else "")), encoding="utf-8", newline="\n")
    else:
        mark(Path(a[0]), "--write" in a)
