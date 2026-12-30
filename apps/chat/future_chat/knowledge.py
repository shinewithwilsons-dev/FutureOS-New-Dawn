# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""A project's documents, cut into passages and searched by their words. No AI model is needed and nothing leaves the PC.

The files stay where they are. Only their text is kept here, in its own file, and it is brought up to date when a
document changes.
"""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path

from . import approve, context, readers
from .store import data_dir

SCHEMA = """
create table if not exists sources(id integer primary key, project integer not null, path text not null, unique(project, path));
create table if not exists docs(id integer primary key, source integer not null references sources(id) on delete cascade,
    project integer not null, path text not null, mtime integer, size integer, problem text default '', unique(source, path));
create table if not exists passages(id integer primary key, doc integer not null references docs(id) on delete cascade, place text, text text);
create index if not exists by_doc on passages(doc);
create virtual table if not exists words using fts5(text, content='passages', content_rowid='id', tokenize='porter unicode61 remove_diacritics 2');
create trigger if not exists p_add after insert on passages begin insert into words(rowid, text) values(new.id, new.text); end;
create trigger if not exists p_del after delete on passages begin
    insert into words(words, rowid, text) values('delete', old.id, old.text); end;
"""
SIZE = 900                       # characters in a passage
FILES = 2000                     # most files taken from one folder
SMALL_WORDS = set("""a about all also am an and any are as at be because been but by can could did do does for from get had has have
he her him his how i if in into is it its just like may me more most my no not of on one or our out over please she should so some
tell than that the their them then there these they this those to too up us was we were what when where which who why will with
would you your""".split())


def cut(parts: list[tuple[str, str]], table: bool = False) -> list[tuple[str, str]]:
    """Passages of about SIZE characters, each with where it came from. Tables carry their first row along."""
    out = []
    for where, text in parts:
        lines = text.split("\n")
        head = lines[0] if table and len(lines) > 1 and len(lines[0]) < 300 else ""
        now, start, size = [], 1, 0

        def done(end: int) -> None:
            body = "\n".join(now).strip()
            if body:
                place = where or (f"lines {start} to {end}" if end > start else f"line {start}")
                out.append((place, f"{head}\n{body}" if head and start > 1 else body))
        for n, line in enumerate(lines, 1):
            for piece in _split(line):
                full = size + len(piece) > SIZE
                if now and (full or (size > SIZE * 0.55 and not piece.strip()) or (size > SIZE * 0.3 and re.match(r"#{1,6} ", piece))):
                    done(n - 1 if n > start else n)
                    now, start, size = [], n, 0
                now.append(piece)
                size += len(piece) + 1
        done(len(lines))
    return out


def _split(line: str) -> list[str]:
    if len(line) <= SIZE:
        return [line]
    out, now = [], ""
    for s in re.split(r"(?<=[.!?;]) +", line):
        while len(s) > SIZE:
            out += [now] if now else []
            now, s = "", s
            at = s.rfind(" ", SIZE // 2, SIZE)
            at = at if at > 0 else SIZE
            out.append(s[:at])
            s = s[at:].lstrip()
        if now and len(now) + len(s) > SIZE:
            out.append(now)
            now = ""
        now = f"{now} {s}" if now else s
    return out + ([now] if now else [])


def words(question: str) -> list[str]:
    found = re.findall(r"\w+", question.lower())
    return list(dict.fromkeys(w for w in found if w not in SMALL_WORDS and (len(w) > 1 or w.isdigit())))[:40]


class Knowledge:
    def __init__(self, path: Path | str | None = None) -> None:
        if path is None:
            data_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
            path = data_dir() / "knowledge.db"
        self.db = sqlite3.connect(path, timeout=20)
        if path != ":memory:":
            os.chmod(path, 0o600)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("pragma journal_mode=wal; pragma foreign_keys=on; pragma secure_delete=on;" + SCHEMA)

    def close(self) -> None:
        self.db.close()

    # ---- what is in it
    def add(self, project: int, path: str) -> None:
        with self.db:
            self.db.execute("insert or ignore into sources(project, path) values(?,?)", (project, os.path.abspath(path)))

    def remove(self, source: int) -> None:
        with self.db:
            self.db.execute("delete from sources where id=?", (source,))

    def forget(self, project: int) -> None:
        with self.db:
            self.db.execute("delete from sources where project=?", (project,))

    def sources(self, project: int) -> list[dict]:
        """Each file or folder added, with how many documents could be read and what went wrong."""
        out = []
        for s in self.db.execute("select * from sources where project=? order by path collate nocase", (project,)):
            docs = self.db.execute("select path, problem from docs where source=?", (s["id"],)).fetchall()
            out.append({"id": s["id"], "path": s["path"], "folder": os.path.isdir(s["path"]), "here": os.path.exists(s["path"]),
                        "read": sum(1 for d in docs if not d["problem"]), "problems": [d["problem"] for d in docs if d["problem"]]})
        return out

    @staticmethod
    def files(path: str) -> list[str]:
        """The documents in a folder. Hidden files, links and places that hold keys or settings are left alone."""
        if not os.path.isdir(path):
            return [path]
        out = []
        for root, dirs, names in os.walk(path):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__", "venv")
                             and not os.path.islink(os.path.join(root, d)))
            for n in sorted(names):
                f = os.path.join(root, n)
                if not n.startswith(".") and Path(n).suffix.lower() in readers.CAN_READ and os.path.isfile(f) \
                        and not os.path.islink(f) and not approve.touchy(os.path.realpath(f)):
                    out.append(f)
                    if len(out) >= FILES:
                        return out
        return out

    def sync(self, project: int, report=None, stop=lambda: False) -> int:
        """Read what is new or changed. Returns how many documents were read."""
        read = 0
        for s in self.db.execute("select * from sources where project=?", (project,)).fetchall():
            if not os.path.exists(s["path"]):
                continue                                      # an unplugged drive: keep what was read
            have = {d["path"]: d for d in self.db.execute("select * from docs where source=?", (s["id"],))}
            files = self.files(s["path"])
            with self.db:
                for gone in set(have) - set(files):
                    self.db.execute("delete from docs where id=?", (have[gone]["id"],))
            for f in files:
                if stop():
                    return read
                try:
                    st = os.stat(f)
                except OSError:
                    continue
                old = have.get(f)
                if old and (old["mtime"], old["size"]) == (st.st_mtime_ns, st.st_size):
                    continue
                if report:
                    report(os.path.basename(f))
                problem, passages = "", []
                try:
                    kind = Path(f).suffix.lower()
                    passages = cut(readers.parts_of(f), kind in (".csv", ".tsv", ".xlsx", ".ods", ".mysheet"))
                except readers.CantRead as e:
                    problem = str(e)
                with self.db:
                    if not self.db.execute("select 1 from sources where id=?", (s["id"],)).fetchone():
                        break                                 # removed while it was being read
                    if old:
                        self.db.execute("delete from docs where id=?", (old["id"],))
                    d = self.db.execute("insert into docs(source, project, path, mtime, size, problem) values(?,?,?,?,?,?)",
                                        (s["id"], project, f, st.st_mtime_ns, st.st_size, problem)).lastrowid
                    self.db.executemany("insert into passages(doc, place, text) values(?,?,?)", ((d, p, t) for p, t in passages))
                read += 1
        return read

    # ---- finding things
    def search(self, project: int, question: str, room: int, most: int = 6, leave: set[int] = frozenset()) -> list[dict]:
        """The passages that best match the question's words, as many as fit in `room` tokens."""
        w = words(question)
        if not w:
            return []
        rows = self.db.execute("""select p.id, p.place, p.text, d.path, bm25(words) as score from words
            join passages p on p.id=words.rowid join docs d on d.id=p.doc where words match ? and d.project=? order by score limit 40""",
                               (" OR ".join(f'"{x}"' for x in w), project)).fetchall()
        out, texts = [], set()
        for r in rows:
            if r["id"] in leave or r["text"] in texts:
                continue
            if len(out) >= most or r["score"] > rows[0]["score"] * 0.4:
                break
            cost = context.guess(r["text"]) + 12
            if cost > room:
                continue
            room -= cost
            texts.add(r["text"])
            out.append({"id": r["id"], "file": os.path.basename(r["path"]), "path": r["path"], "where": r["place"], "text": r["text"]})
        return out


class Loose(Knowledge):
    """The same search over attached files that are too long to give to the model whole."""

    def __init__(self) -> None:
        super().__init__(":memory:")
        self.known: dict[tuple[str, int, int], int] = {}

    def pick(self, files: list[dict], question: str, room: int) -> list[dict]:
        for a in files:
            key = (a["name"], len(a["text"]), hash(a["text"]))
            if key not in self.known:
                n = self.known[key] = len(self.known) + 1
                with self.db:
                    s = self.db.execute("insert into sources(project, path) values(?,?)", (n, a["name"])).lastrowid
                    d = self.db.execute("insert into docs(source, project, path) values(?,?,?)", (s, n, a.get("path") or a["name"])).lastrowid
                    self.db.executemany("insert into passages(doc, place, text) values(?,?,?)",
                                        ((d, p, t) for p, t in cut([("", a["text"])])))
        out = []
        for a in files:
            n = self.known[(a["name"], len(a["text"]), hash(a["text"]))]
            got = self.search(n, question, room // len(files))
            if not got:                                       # "what is this about?": the beginning
                r = self.db.execute("select p.* from passages p join docs d on d.id=p.doc where d.project=? order by p.id limit 1", (n,)).fetchone()
                got = [{"id": r["id"], "where": r["place"], "text": r["text"], "path": a.get("path", "")}] if r else []
            out += [{**g, "file": a["name"], "id": -g["id"]} for g in got]
        return out
