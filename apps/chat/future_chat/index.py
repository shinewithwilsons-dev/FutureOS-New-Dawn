# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Finding things in a code folder: words (ranked) and symbols, kept in a small file of this app's own. Nothing leaves the PC."""
from __future__ import annotations

import ast
import os
import re
import sqlite3
import warnings
from dataclasses import dataclass
from pathlib import Path

from . import repo

BIGGEST = 1_000_000
CHUNK = 40                                       # lines
BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".xz", ".zst", ".7z", ".woff", ".woff2", ".ttf", ".otf", ".mp3", ".mp4", ".ogg", ".wav",
          ".so", ".o", ".a", ".dll", ".exe", ".pyc", ".class", ".jar", ".db", ".sqlite", ".lock"}
_W = r"[A-Za-z_$][\w$]*"
_C = [("class", rf"^\s*(?:export\s+)?(?:public\s+|private\s+|protected\s+|abstract\s+|final\s+|static\s+|sealed\s+|default\s+)*(?:class|interface|enum|struct|record|trait)\s+({_W})")]
PATTERNS = {
    (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"): _C + [
        ("function", rf"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*({_W})"), ("type", rf"^\s*(?:export\s+)?type\s+({_W})"),
        ("function", rf"^\s*(?:export\s+)?(?:const|let|var)\s+({_W})\s*(?::[^=]+)?=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*(?::[^=]+)?=>|{_W}\s*=>)"),
        ("method", rf"^\s+(?:static\s+|async\s+|get\s+|set\s+)*({_W})\s*\([^)]*\)\s*(?::[^{{]+)?\{{\s*$")],
    (".rs",): [("function", rf"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:const\s+|async\s+|unsafe\s+|extern\s+\"\w+\"\s+)*fn\s+({_W})"),
               ("class", rf"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait|union|mod|type)\s+({_W})"), ("macro", rf"^\s*macro_rules!\s*({_W})")],
    (".go",): [("function", rf"^func\s+(?:\([^)]*\)\s*)?({_W})"), ("class", rf"^type\s+({_W})")],
    (".java", ".kt", ".cs", ".scala", ".swift", ".dart"): _C + [
        ("function", rf"^\s*(?:\w+\s+)*(?:fun|func|def)\s+({_W})"),
        ("method", rf"^\s+(?:(?:public|private|protected|static|final|async|override|virtual|internal|synchronized)\s+)+[\w<>\[\],.? ]+\s+({_W})\s*\(")],
    (".c", ".h", ".cc", ".cpp", ".hpp", ".cxx"): _C + [("function", rf"^(?!\s|return|else|typedef|#)[\w:*&<>,\s]+?[\s*&]((?:{_W}::)*~?{_W})\s*\([^;]*$"),
                                                       ("macro", rf"^#\s*define\s+({_W})"), ("class", rf"^\s*typedef\s+.*\b({_W})\s*;")],
    (".rb",): [("class", rf"^\s*(?:class|module)\s+([\w:]+)"), ("function", r"^\s*def\s+([\w.?!]+)")],
    (".php",): _C + [("function", rf"^\s*(?:\w+\s+)*function\s+&?({_W})")],
    (".sh", ".bash", ".zsh"): [("function", rf"^\s*(?:function\s+)?([\w-]+)\s*\(\)\s*\{{?")],
    (".lua",): [("function", r"^\s*(?:local\s+)?function\s+([\w.:]+)")],
    (".css", ".scss"): [("rule", r"^([.#][\w-]+)")],
    (".sql",): [("class", r"(?i)^\s*create\s+(?:or\s+replace\s+)?(?:table|view|function|procedure|trigger|index)\s+(?:if\s+not\s+exists\s+)?([\w.\"`]+)")],
    (".md",): [("heading", r"^#{1,3}\s+(.+?)\s*#*$")],
}
_BY = {end: [(k, re.compile(p)) for k, p in ps] for ends, ps in PATTERNS.items() for end in ends}


@dataclass
class Found:
    name: str                                    # the file
    line: int                                    # counted from 1
    text: str
    kind: str = ""
    symbol: str = ""


def symbols(name: str, text: str) -> list[tuple[str, str, int]]:
    """(symbol, kind, line) in one file."""
    end = os.path.splitext(name)[1].lower()
    if end in (".py", ".pyi"):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            out = []
            for n, line in enumerate(text.split("\n"), 1):
                if m := re.match(r"\s*(?:async\s+)?(def|class)\s+(\w+)", line):
                    out.append((m[2], "class" if m[1] == "class" else "function", n))
            return out
        out = []

        def walk(node, inside: bool) -> None:
            for x in ast.iter_child_nodes(node):
                if isinstance(x, ast.ClassDef):
                    out.append((x.name, "class", x.lineno))
                    walk(x, True)
                elif isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out.append((x.name, "method" if inside else "function", x.lineno))
                    walk(x, False)
                elif isinstance(x, (ast.If, ast.Try, ast.With)):
                    walk(x, inside)
        walk(tree, False)
        return out
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        for kind, p in _BY.get(end, ()):
            if len(line) < 400 and (m := p.match(line)):
                if m[1] not in ("if", "for", "while", "switch", "catch", "return", "function"):
                    out.append((m[1], kind, n))
                    break
    return out


def split(text: str) -> str:
    """getUserName and get_user_name are found by "user" too."""
    out = []
    for w in set(re.findall(r"[A-Za-z][A-Za-z0-9_]{3,}", text)):
        parts = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", w)
        if len(parts) > 1:
            out += parts
    return " ".join(out)


class Index:
    """Used from one thread at a time; each thread opens its own."""

    def __init__(self, folder: str) -> None:
        self.folder = os.path.realpath(folder)
        self.db = sqlite3.connect(repo.home_of(folder) / "index.db", timeout=20)
        self.db.executescript("""pragma journal_mode=wal; pragma synchronous=off;
            create table if not exists files(id integer primary key, name text unique, mtime integer, size integer);
            create table if not exists symbols(file integer, name text, kind text, line integer);
            create index if not exists by_name on symbols(name collate nocase);
            create index if not exists by_file on symbols(file);
            create table if not exists chunks(id integer primary key, file integer, line integer);
            create index if not exists chunk_file on chunks(file);
            create virtual table if not exists words using fts5(text, parts, name, content='', contentless_delete=1, tokenize="unicode61 tokenchars '_'");""")

    def close(self) -> None:
        self.db.close()

    def sync(self, stopped=lambda: False) -> int:
        """Read what is new or changed. Returns how many files that was."""
        had = {n: (i, m, s) for i, n, m, s in self.db.execute("select id, name, mtime, size from files")}
        seen, done = set(), 0
        for name in repo.files(self.folder):
            if stopped():
                break
            p = os.path.join(self.folder, name)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            seen.add(name)
            old = had.get(name)
            if old and old[1:] == (st.st_mtime_ns, st.st_size):
                continue
            if old:
                self._drop(old[0])
            i = self.db.execute("insert into files(name, mtime, size) values(?,?,?)", (os.fsencode(name).decode("utf-8", "replace"), st.st_mtime_ns, st.st_size)).lastrowid
            done += 1
            text = "" if os.path.islink(p) or st.st_size > BIGGEST or os.path.splitext(name)[1].lower() in BINARY else self._text(p)
            self.db.executemany("insert into symbols values(?,?,?,?)", [(i, s, k, n) for s, k, n in symbols(name, text)[:5000]])
            rows = text.split("\n") if text else [""]
            for at in range(0, len(rows), CHUNK):
                part = "\n".join(rows[at:at + CHUNK])[:20_000]
                c = self.db.execute("insert into chunks(file, line) values(?,?)", (i, at + 1)).lastrowid
                self.db.execute("insert into words(rowid, text, parts, name) values(?,?,?,?)", (c, part, split(part), name.replace("/", " ").replace(".", " ")))
            if done % 200 == 0:
                self.db.commit()
        else:
            for n in had.keys() - seen:
                self._drop(had[n][0])
                done += 1
        self.db.commit()
        return done

    def _drop(self, i: int) -> None:
        self.db.execute("delete from words where rowid in (select id from chunks where file=?)", (i,))
        for t in ("chunks", "symbols"):
            self.db.execute(f"delete from {t} where file=?", (i,))
        self.db.execute("delete from files where id=?", (i,))

    @staticmethod
    def _text(p: str) -> str:
        try:
            with open(p, "rb") as f:
                b = f.read(BIGGEST)
        except OSError:
            return ""
        return "" if b"\0" in b[:8000] else b.decode("utf-8", "replace")

    # ---- asking
    def names(self, part: str = "", most: int = 50) -> list[str]:
        """Files whose name has these letters, the closest first."""
        part = part.lower()
        rows = [r[0] for r in self.db.execute("select name from files")]
        hit = [n for n in rows if part in n.lower()]
        return sorted(hit, key=lambda n: (not os.path.basename(n).lower().startswith(part), part not in os.path.basename(n).lower(), len(n), n))[:most]

    def symbol(self, part: str, most: int = 20, whole: bool = False) -> list[Found]:
        like = part.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = self.db.execute("""select f.name, s.line, s.kind, s.name from symbols s join files f on f.id=s.file where s.name like ? escape '\\'
            order by s.name=? desc, s.kind='heading', length(s.name), f.name limit ?""", (like if whole else like + "%", part, most))
        return [Found(n, line, f"{k} {s}", k, s) for n, line, k, s in rows]

    def search(self, words: str, most: int = 12) -> list[Found]:
        """The lines that fit best: the exact words first, then ranked passages."""
        out, seen = [], set()
        want = [w for w in re.findall(r"\w+", words) if len(w) > 1][:12]
        if not want:
            return []
        for how in (" AND ", " OR "):
            q = how.join(f'"{w}"*' for w in want)
            rows = self.db.execute("""select f.name, c.line from words w join chunks c on c.id=w.rowid join files f on f.id=c.file
                where words match ? order by bm25(words, 1.0, 0.5, 2.0) limit ?""", (q, most * 2)).fetchall()
            for name, at in rows:
                if (name, at) in seen or len(out) >= most:
                    continue
                seen.add((name, at))
                part = self._text(os.path.join(self.folder, name)).split("\n")[at - 1:at - 1 + CHUNK]
                if not part:
                    continue
                low = [w.lower() for w in want]
                score = [((words.lower() in line.lower()) * 10 + sum(w in line.lower() for w in low)) for line in part]
                best = max(range(len(part)), key=lambda i: score[i])
                out.append(Found(name, at + best, "\n".join(x[:200] for x in part[max(best - 1, 0):best + 3])))
            if out:
                break
        return out
