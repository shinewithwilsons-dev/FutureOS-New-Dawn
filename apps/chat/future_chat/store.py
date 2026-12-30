# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""Everything the user keeps: projects, chats and messages, in one SQLite file on this PC.

A chat is a tree. Every message knows the one before it (`parent`), so editing a question or asking for another
answer adds a sibling and nothing is ever overwritten. `leaf` is the end of the branch being looked at.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = """
create table if not exists projects(id integer primary key, name text not null, folder text default '',
    instructions text default '', memory text default '', tools text default '',
    created real);
create table if not exists chats(id integer primary key, title text not null, project integer references projects(id)
    on delete set null, pinned integer default 0, leaf integer, model text default '', style text default 'Normal',
    thinking integer default 0, actions integer default 1, named integer default 0, off text default '',
    making integer default 0, workspace text default '', tools text default '', code text default '',
    created real, updated real);
create table if not exists messages(id integer primary key, chat integer not null references chats(id) on delete cascade,
    parent integer, role text not null, text text default '', thinking text default '', think_ms integer default 0,
    ms integer default 0, tokens_in integer default 0, tokens_out integer default 0, model text default '',
    state text default 'done', hidden integer default 0, extra text default '{}', created real);
create index if not exists by_parent on messages(chat, parent);
create virtual table if not exists found using fts5(text, content='messages', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
create trigger if not exists m_add after insert on messages begin insert into found(rowid, text) values(new.id, new.text); end;
create trigger if not exists m_del after delete on messages begin
    insert into found(found, rowid, text) values('delete', old.id, old.text); end;
create trigger if not exists m_upd after update of text on messages begin
    insert into found(found, rowid, text) values('delete', old.id, old.text);
    insert into found(rowid, text) values(new.id, new.text); end;
"""


def data_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "future-os" / "chat"


@dataclass
class Message:
    id: int
    chat: int
    parent: int | None
    role: str                    # user | assistant | summary
    text: str = ""
    thinking: str = ""
    think_ms: int = 0
    ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    model: str = ""
    state: str = "done"          # done | stopped | failed | writing
    hidden: bool = False         # left out of what Ultron is given
    extra: dict = field(default_factory=dict)       # attachments, actions, sources
    created: float = 0


def match(words: str) -> str:
    """What the user typed as a safe FTS query: every word, the last one unfinished."""
    parts = ["".join(c if c.isalnum() else " " for c in w).split() for w in words.split()]
    flat = [p for ps in parts for p in ps]
    return " ".join(f'"{w}"' for w in flat[:-1]) + (f' "{flat[-1]}"*' if flat else "")


class Store:
    def __init__(self, path: Path | str | None = None) -> None:
        if path is None:
            data_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
            path = data_dir() / "chats.db"
        self.db = sqlite3.connect(path)
        if path != ":memory:":
            os.chmod(path, 0o600)                       # other people on this PC can't read it
        self.db.row_factory = sqlite3.Row
        self.db.executescript("pragma journal_mode=wal; pragma foreign_keys=on; pragma secure_delete=on;" + SCHEMA)
        # an answer that was being written when the PC went off
        self.db.execute("update messages set state='stopped' where state='writing'")
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    def _do(self, sql: str, *args) -> sqlite3.Cursor:
        with self.db:
            return self.db.execute(sql, args)

    def _set(self, table: str, ident: int, **values) -> None:
        keys = ",".join(f"{k}=?" for k in values)
        self._do(f"update {table} set {keys} where id=?", *values.values(), ident)

    # ---- projects
    def add_project(self, name: str, folder: str = "") -> int:
        return self._do("insert into projects(name, folder, created) values(?,?,?)", name, folder, time.time()).lastrowid

    def projects(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("select * from projects order by name collate nocase")]

    def project(self, ident: int | None) -> dict | None:
        r = self.db.execute("select * from projects where id=?", (ident,)).fetchone()
        return dict(r) if r else None

    def set_project(self, ident: int, **values) -> None:
        self._set("projects", ident, **values)

    def delete_project(self, ident: int) -> None:
        """Its chats stay, outside any project."""
        self._do("delete from projects where id=?", ident)

    # ---- chats
    def add_chat(self, title: str = "New chat", project: int | None = None, **values) -> int:
        now = time.time()
        i = self._do("insert into chats(title, project, created, updated) values(?,?,?,?)", title, project, now, now).lastrowid
        if values:
            self._set("chats", i, **values)
        return i

    def chat(self, ident: int) -> dict | None:
        r = self.db.execute("select * from chats where id=?", (ident,)).fetchone()
        return dict(r) if r else None

    def chats(self, search: str = "") -> list[dict]:
        """Pinned first, then the newest. A search looks in titles and in everything said."""
        if not search.strip():
            rows = self.db.execute("select * from chats order by pinned desc, updated desc, id desc")
        else:
            q = match(search)
            like = "%" + search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            inside = "or id in (select m.chat from found f join messages m on m.id=f.rowid where found match ?)" if q else ""
            rows = self.db.execute(f"select * from chats where title like ? escape '\\' {inside} "
                                   "order by pinned desc, updated desc, id desc", (like, q) if q else (like,))
        return [dict(r) for r in rows]

    def set_chat(self, ident: int, **values) -> None:
        self._set("chats", ident, **values)

    def rename(self, ident: int, title: str) -> None:
        if title.strip():
            self._set("chats", ident, title=title.strip()[:120], named=1)

    def delete_chat(self, ident: int) -> None:
        self._do("delete from chats where id=?", ident)

    # ---- messages
    @staticmethod
    def _message(r: sqlite3.Row) -> Message:
        d = dict(r)
        d["hidden"], d["extra"] = bool(d["hidden"]), json.loads(d["extra"] or "{}")
        return Message(**d)

    def add(self, chat: int, role: str, text: str = "", parent: int | None = None, **values) -> Message:
        """Add after `parent` and look at the new branch."""
        if "extra" in values:
            values["extra"] = json.dumps(values["extra"])
        cols = {"chat": chat, "parent": parent, "role": role, "text": text, "created": time.time(), **values}
        i = self._do(f"insert into messages({','.join(cols)}) values({','.join('?' * len(cols))})", *cols.values()).lastrowid
        self._set("chats", chat, leaf=i, updated=time.time())
        return self.message(i)

    def message(self, ident: int) -> Message | None:
        r = self.db.execute("select * from messages where id=?", (ident,)).fetchone()
        return self._message(r) if r else None

    def update(self, ident: int, **values) -> None:
        if "extra" in values:
            values["extra"] = json.dumps(values["extra"])
        self._set("messages", ident, **values)

    def path(self, leaf: int | None) -> list[Message]:
        """The conversation that ends at `leaf`, oldest first."""
        rows = self.db.execute("""with recursive up(id, n) as (select ?, 0 union all
            select m.parent, n+1 from messages m join up on m.id=up.id where m.parent is not null)
            select m.* from messages m join up on m.id=up.id order by up.n desc""", (leaf,))
        return [self._message(r) for r in rows]

    def versions(self, ident: int) -> list[int]:
        """This message and the others that were asked or answered in its place."""
        m = self.message(ident)
        return [r[0] for r in self.db.execute("select id from messages where chat=? and parent is ? and role=? order by id",
                                              (m.chat, m.parent, m.role))]

    def look_at(self, ident: int) -> int:
        """Show the branch through this message, down to its newest end. Returns the end."""
        chat = self.message(ident).chat
        while True:
            r = self.db.execute("select max(id) from messages where chat=? and parent=?", (chat, ident)).fetchone()[0]
            if r is None:
                break
            ident = r
        self._set("chats", chat, leaf=ident)
        return ident
